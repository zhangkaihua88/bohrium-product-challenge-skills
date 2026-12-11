"""Index source pages and possible claim starts for visual verification."""

import hashlib
import re
import shutil
import subprocess
from pathlib import Path

from identity import document_id


CLAIMS = re.compile(r"^\s*(?:what (?:is|we) claimed(?: is)?|the invention claimed is|we claim|claims)\s*[:.]?\s*$", re.I)
START = re.compile(r"^\s*(\d{1,3})[.)](?:\s+\S|(?=[A-Za-z]))")
CANCELED = re.compile(r"^\s*(\d{1,3})\s*[-–]\s*(\d{1,3})\s*[.)]?\s*\(cancel(?:l)?ed\)\s*$", re.I)


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(256 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def pdf_text(path):
    if shutil.which("pdftotext"):
        try:
            text = subprocess.run(
                ["pdftotext", "-enc", "UTF-8", str(Path(path).resolve()), "-"],
                check=True, capture_output=True, timeout=45,
            ).stdout.decode("utf-8", errors="replace")
            return text, "pdftotext"
        except (OSError, subprocess.TimeoutExpired, subprocess.CalledProcessError):
            pass
    try:
        import pymupdf
    except ImportError as exc:
        raise ValueError("PDF extraction unavailable. Use the runtime PDF/OCR tool and index its page-marked text.") from exc
    with pymupdf.open(path) as document:
        return "\f".join(page.get_text(sort=False) for page in document) + "\f", "PyMuPDF"


def identifier_pattern(value):
    return re.compile(r"(?<![A-Z0-9])" + r"[ \t,./-]*".join(map(re.escape, value)) + r"(?![A-Z0-9])", re.I)


def inspect_pages(path, known, *, ocr=False, page_texts=None, first_claim_page=None):
    known_ids = [document_id(value) for value in known]
    if not known_ids or None in known_ids:
        raise ValueError("Supply at least one source-backed document number including kind code with --known.")
    patterns = {value: identifier_pattern(value) for value in known_ids}
    if ocr:
        text = path.read_text(encoding="utf-8-sig")
        method = "provided_ocr_text"
    else:
        text, method = pdf_text(path)
    segmented = "\f" in text.rstrip("\f")
    segments = re.split(r"\f", text)
    if segments[-1] == "" and len(segments) > 1:
        segments.pop()
    page_texts = page_texts or {}
    for page, text_path in page_texts.items():
        if not 1 <= page <= len(segments):
            raise ValueError(f"Page {page} is outside the PDF")
        provided = text_path.read_text(encoding="utf-8-sig")
        if "\f" in provided.strip("\f"):
            raise ValueError("Each --page-text file must represent exactly one physical PDF page.")
        segments[page - 1] = provided.strip("\f")

    owner = None
    claim_block = False
    previous_claim = 0
    line_offset = 0
    pages, claim_starts = [], []
    for page_index, segment in enumerate(segments, 1):
        lines = segment.splitlines()
        top = "\n".join(lines[:24])
        header_hits = [value for value, pattern in patterns.items() if pattern.search(top)]
        all_hits = [value for value, pattern in patterns.items() if pattern.search(segment)]
        conflicts = len(header_hits) > 1 or (ocr and len(all_hits) > 1)
        if conflicts or (ocr and not header_hits):
            owner, claim_block, previous_claim = None, False, 0
        elif len(header_hits) == 1 and header_hits[0] != owner:
            owner, claim_block, previous_claim = header_hits[0], False, 0
        row = {
            "page": None if ocr else page_index,
            "segment": page_index,
            "start_line": line_offset + 1,
            "end_line": line_offset + len(lines),
            "header_matches": header_hits,
            "identifier_mentions": all_hits,
            "candidate_document_id": owner,
            "extraction_method": "provided_page_ocr" if page_index in page_texts else method,
            "quality": "boundary_ambiguous" if conflicts else "text_missing" if not segment.strip()
                else "unattributed" if owner is None else "review_required",
        }
        if ocr and not segmented:
            row["quality"] = "boundary_ambiguous" if conflicts else "original_pages_unverified"
        pages.append(row)
        if segment.strip():
            if page_index == first_claim_page:
                claim_block, previous_claim = True, 0
            for line_number, line in enumerate(lines, 1):
                if CLAIMS.fullmatch(line):
                    claim_block, previous_claim = True, 0
                canceled = CANCELED.fullmatch(line) if claim_block else None
                if canceled and int(canceled[1]) == previous_claim + 1 and int(canceled[2]) >= int(canceled[1]):
                    previous_claim = int(canceled[2])
                    continue
                match = START.match(line) if claim_block else None
                if match:
                    number = int(match[1])
                    if number > previous_claim:
                        claim_starts.append({
                            "number": number, "candidate_document_id": owner if not ocr or segmented else None,
                            "page": None if ocr else page_index, "segment": page_index,
                            "page_line": line_number, "line": line_offset + line_number,
                            "quality": "sequence_gap_review" if number > previous_claim + 1 else "review_required",
                        })
                        previous_claim = number
        line_offset += len(lines)

    return {
        "file": path.name, "sha256": sha256(path), "method": method,
        "provided_page_ocr": [{"page": page, "file": item.name, "sha256": sha256(item)}
                              for page, item in sorted(page_texts.items())],
        "page_index_basis": "physical_pdf_pages_1_based" if not ocr else
            "provided_form_feed_segments_unverified" if segmented else "no_verified_page_breaks",
        "pages": pages, "claim_start_candidates": claim_starts,
        "limits": ["Index hints require source visual verification. Document number mentions are not identities.",
                   "Page indexes are separate from printed page/column labels. Do not join claims across versions or uncertain OCR boundaries."],
    }
