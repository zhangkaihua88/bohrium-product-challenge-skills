"""Index source pages and possible claim starts for visual verification."""

import hashlib
import re
import shutil
import subprocess
from pathlib import Path

from identity import document_id, publication


CLAIMS = re.compile(r"^\s*(?:what [i1]s claimed(?: [i1]s)?|what we claim(?: [i1]s)?|the invention claimed [i1]s|we claim|claims|权利要求书|請求の範囲)\s*[:：.]?\s*$", re.I)
START = re.compile(r"^\s*(\d{1,3})[.)](?:\s+\S|(?=[A-Za-z]))")
CANCELED = re.compile(r"^\s*(\d{1,3})\s*[-–]\s*(\d{1,3})\s*[.)]?\s*\(cancel(?:l)?ed\)\s*$", re.I)
DEPENDENT_ONE = re.compile(r"\b(?:of|according to|as (?:set forth|claimed) in)\s+(?:the\s+)?claim\s+1\b", re.I)
MARKER = re.compile(r"(?im)^(?=[ \t]*[-=]{2,}[ \t]*(?:ocr[ \t]+)?(?:segment|page)[ \t]*#?\d+[ \t]*[-=]{2,}[ \t]*$)")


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


def pdf_page_count(path):
    tool = shutil.which("pdfinfo")
    if tool:
        try:
            result = subprocess.run([tool, str(path)], check=True, capture_output=True, timeout=15)
            match = re.search(rb"(?m)^Pages:\s+([1-9]\d*)", result.stdout)
            if match:
                return int(match[1])
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        import pymupdf
        with pymupdf.open(path) as document:
            return len(document)
    except (ImportError, OSError, RuntimeError, ValueError):
        return None


def identifier_pattern(value):
    separator = r"[ \t,./-]*"
    parts = publication(value)
    if parts and parts[0] == "US" and parts[1].isdigit() and len(parts[1]) <= 8:
        body = separator.join(parts[0]) + separator + rf"(?:0{separator})*" + separator.join(parts[1] + parts[2])
    else:
        body = separator.join(map(re.escape, value))
    return re.compile(r"(?<![A-Z0-9])" + body + r"(?![A-Z0-9])", re.I)


def segments_of(text):
    segments = text.split("\f")
    if len(segments) > 1 and not segments[-1]:
        segments.pop()
    return segments


def ocr_segments(text):
    """Return raw segment text and half-open character positions in the decoded source."""
    separators = re.finditer(r"\f", text)
    boundaries = [0, *(match.start() + 1 for match in separators), len(text)]
    spans = []
    for start, stop in zip(boundaries, boundaries[1:]):
        end = stop - 1 if stop > start and text[stop - 1] == "\f" else stop
        local = text[start:end]
        if stop == len(text) and start and "\f" not in text[start:stop] and not local.strip() and text[start - 1] == "\f":
            continue
        anchors = [start, *(start + match.start() for match in MARKER.finditer(local) if match.start()), end]
        spans.extend(zip(anchors, anchors[1:]))
    return spans or [(0, 0)]


def source_line(text, offset):
    return text.count("\n", 0, offset) + 1


def claim_sequence_hint(lines):
    """Recover a likely start when OCR has dropped a claim heading."""
    for line_number, line in enumerate(lines):
        match = START.match(line)
        if not match or match[1] != "1":
            continue
        for index in range(line_number + 1, min(len(lines), line_number + 22)):
            second = START.match(lines[index])
            if second and second[1] == "2" and DEPENDENT_ONE.search(" ".join(lines[index:index + 3])):
                return line_number + 1
    return None


def cover_ranges(lines, patterns):
    """Return tentative ranges between distinct cover cues, without declaring an OCR page boundary."""
    markers = []
    for line_number, line in enumerate(lines, 1):
        neighborhood = " ".join(lines[max(0, line_number - 3):line_number])
        if not re.search(r"(?i)\bcover\b|封面|\binternational publication number\b|\(\s*(?:10|11)\s*\)", neighborhood):
            continue
        hits = [key for key, pattern in patterns.items() if pattern.search(line)]
        if len(hits) == 1 and (not markers or markers[-1][0] != hits[0]):
            markers.append((hits[0], line_number))
    if len(markers) < 2:
        return []
    return [{"candidate_document_id": key, "start_line": start,
             "end_line": markers[index + 1][1] - 1 if index + 1 < len(markers) else len(lines),
             "page": None, "quality": "cover_cue_requires_original_verification"}
            for index, (key, start) in enumerate(markers)]


def inspect_pages(path, known, *, ocr=False, page_texts=None, first_claim_page=None,
                  extracted=None, recognized=None, engine=None):
    known_ids = list(dict.fromkeys(document_id(value) for value in known))
    if None in known_ids:
        raise ValueError("Every known document number needs a country/office, number and kind code.")
    patterns = {value: identifier_pattern(value) for value in known_ids}
    if ocr:
        text = path.read_text(encoding="utf-8-sig")
        method = "provided_ocr_text"
    else:
        text, method = extracted if extracted is not None else pdf_text(path)
    spans = ocr_segments(text) if ocr else []
    segments = [text[start:end] for start, end in spans] if ocr else segments_of(text)
    segmented = len(segments) > 1
    for page, text_value in (recognized or {}).items():
        segments[page - 1] = text_value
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
    inferred = False
    ocr_heading = False
    previous_claim = 0
    line_offset = 0
    pages, claim_starts = [], []
    for page_index, segment in enumerate(segments, 1):
        lines = segment.splitlines()
        extracted_method = "provided_page_ocr" if page_index in page_texts else engine if recognized and page_index in recognized else method
        offset = spans[page_index - 1][0] if ocr else None
        end = spans[page_index - 1][1] if ocr else None
        row_start = source_line(text, offset) if ocr else line_offset + 1
        row_end = source_line(text, end - 1) if ocr and end > offset else row_start + len(lines) - 1
        top = "\n".join(lines[:24])
        header_hits = [value for value, pattern in patterns.items() if pattern.search(top)]
        all_hits = [value for value, pattern in patterns.items() if pattern.search(segment)]
        conflicts = len(header_hits) > 1 or (ocr and len(all_hits) > 1)
        if conflicts or (ocr and not header_hits):
            owner, claim_block, previous_claim = None, False, 0
            inferred = False
            ocr_heading = False
        elif len(header_hits) == 1 and header_hits[0] != owner:
            owner, claim_block, previous_claim = header_hits[0], False, 0
            inferred = False
            ocr_heading = False
        row = {
            "page": None if ocr else page_index,
            "segment": page_index,
            "start_line": row_start if lines else None,
            "end_line": row_end if lines else None,
            "start_char": offset, "end_char": end,
            "header_matches": header_hits,
            "identifier_mentions": all_hits,
            "header_observations": [
                {"line": row_start + index - 1, "document_ids": hits}
                for index, line in enumerate(lines, 1)
                if (hits := [value for value, pattern in patterns.items() if pattern.search(line)])
                and (index <= 24 or re.match(r"^\s*(?:\(?1[01]\)?\s*)?(?:WO|US|EP)\s*[/ ]?\s*\d", line, re.I))
            ] if ocr else [],
            "candidate_document_id": owner,
            "extraction_method": extracted_method,
            "quality": "boundary_ambiguous" if conflicts else "text_missing" if not segment.strip()
                else "unattributed" if owner is None else "review_required",
        }
        if ocr and not segmented:
            row["quality"] = "boundary_ambiguous" if conflicts else "original_pages_unverified"
        pages.append(row)
        if segment.strip():
            if page_index == first_claim_page:
                claim_block, previous_claim = True, 0
                inferred = False
                ocr_heading = False
            start_hint = claim_sequence_hint(lines) if not ocr and owner and not claim_block else None
            for line_number, line in enumerate(lines, 1):
                if CLAIMS.fullmatch(line):
                    claim_block, previous_claim = True, 0
                    inferred = False
                    ocr_heading = bool(re.search(r"\b1s\b", line, re.I))
                elif line_number == start_hint and not claim_block:
                    claim_block, previous_claim = True, 0
                    inferred = True
                    ocr_heading = False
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
                            "page_line": line_number, "line": row_start + line_number - 1,
                            "quality": "sequence_gap_review" if number > previous_claim + 1 else
                                "review_missing_claim_heading" if inferred else
                                "review_ocr_claim_heading" if ocr_heading else "review_required",
                        })
                        previous_claim = number
        line_offset += len(lines)

    return {
        "file": path.name, "sha256": sha256(path), "method": method,
        "provided_page_ocr": [{"page": page, "file": item.name, "sha256": sha256(item)}
                              for page, item in sorted(page_texts.items())],
        "page_index_basis": "physical_pdf_pages_1_based" if not ocr else
            ("provided_form_feed_segments_unverified" if "\f" in text.rstrip("\f") else "explicit_text_markers_unverified")
            if segmented else "no_verified_page_breaks",
        "ocr_locator_basis": "LF-based lines, 1-based; decoded text character offsets, 0-based and half-open" if ocr else None,
        "pages": pages, "claim_start_candidates": claim_starts,
        "tentative_cover_ranges": cover_ranges(text.splitlines(), patterns) if ocr and not segmented else [],
        "limits": ["Index hints require source visual verification. Document number mentions are not identities.",
                   "Page indexes are separate from printed page/column labels. Do not join claims across versions or uncertain OCR boundaries."],
    }
