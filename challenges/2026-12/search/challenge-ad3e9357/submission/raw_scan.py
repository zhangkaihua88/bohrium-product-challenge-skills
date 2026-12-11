"""Produce compact, source-located inspection evidence from authorized original files."""

import re
import subprocess

from cover import cover_observations
from ocr_pages import recognize
from pdf_pages import inspect_pages, pdf_page_count, pdf_text, segments_of
from search import document_versions, in_root


def cover_clues(text):
    clues = []
    marker = re.compile(r"\(\s*(10|11|21|22|30|31|32|33|43|45|51|54|57|60|62|63|65|71|73|86|87)\s*\)")
    lines = text.splitlines()
    for index, line in enumerate(lines):
        match = marker.search(line)
        if match:
            clues.append({"inid_as_observed": match[1], "line": index + 1,
                          "text_hint": " ".join(lines[index:index + 3]).strip()[:360]})
    return clues


def claim_windows(starts, pages):
    """Give the reviewer a compact first-claim witness and explicit continuation pages."""
    by_page = {row["page"]: row for row in pages}
    windows = []
    for index, start in enumerate(starts):
        if start["number"] != 1 or not start["candidate_document_id"]:
            continue
        page = start["page"]
        following = next((item for item in starts[index + 1:]
                          if item["candidate_document_id"] == start["candidate_document_id"]), None)
        last = following["page"] if following else page
        if last - page > 2 or any(not by_page.get(p, {}).get("text_available") for p in range(page, last + 1)):
            last, following = page, None
        excerpts = []
        for physical in range(page, last + 1):
            lines = by_page[physical]["text"].splitlines()
            start_line = start["page_line"] if physical == page else 1
            end_line = following["page_line"] - 1 if following and physical == last else len(lines)
            piece = "\n".join(lines[start_line - 1:end_line]).strip()
            if piece:
                excerpts.append({"page": physical, "start_line": start_line, "end_line": end_line,
                                 "text_hint": piece[:1600], "truncated": len(piece) > 1600})
        windows.append({
            "document_id_hint": start["candidate_document_id"], "claim_number_hint": start["number"],
            "physical_pages_to_review": [row["page"] for row in excerpts],
            "quality": "extraction_hint_requires_original_review", "segments": excerpts,
        })
    return windows


def scan_pdf(path, source, use_ocr, tail):
    extracted = pdf_text(path)
    segments = segments_of(extracted[0])
    count = len(segments)
    actual_count = source.get("page_count") or pdf_page_count(path)
    if actual_count is not None and actual_count != count:
        return {"source_id": source["id"], "path": source["path"], "source_sha256": source["sha256"],
                "status": "physical_page_mapping_unverified", "page_count": actual_count,
                "text_segments": count, "limits": ["Extracted segments do not align with the original PDF. Inspect the original pages."]}
    physical = sorted({1, *range(max(1, count - tail + 1), count + 1)})
    if use_ocr:
        thin = [page for page in physical if len(re.findall(r"\w", segments[page - 1])) < 80]
        recovered, engine, issues = recognize(path, thin) if thin else ({}, None, {})
    else:
        recovered, engine, issues = {}, None, {}
    versions = document_versions(source)
    known = next(iter(versions)) if len(versions) == 1 else None
    index = inspect_pages(path, [known] if known else [], extracted=extracted, recognized=recovered, engine=engine)
    likely = {item["page"] for item in index["claim_start_candidates"] if item["page"] is not None}
    selected = sorted({1, min(2, count), *physical, *likely, *(page + 1 for page in likely if page < count)})
    excerpts = []
    for page in selected:
        text = recovered.get(page, segments[page - 1])
        row = index["pages"][page - 1]
        excerpts.append({"page": page, "method": row["extraction_method"], "text_available": bool(text.strip()),
                         "cover_clues": cover_clues(text) if page <= 2 else [],
                         "text": text[:11000], "text_truncated": len(text) > 11000})
    identity_pages = [row["page"] for row in index["pages"] if known and known in row["header_matches"]]
    return {
        "source_id": source["id"], "path": source["path"], "source_sha256": source["sha256"],
        "status": "indexed" if any(row["text_available"] for row in excerpts) else "text_unavailable",
        "page_count": count, "text_layer": extracted[1], "ocr_backend": engine,
        "physical_page_count_source": "pdf_metadata" if actual_count is not None else "text_extraction_segments",
        "text_segments": count, "ocr_requested_pages": physical if use_ocr else [],
        "pages_outside_prioritized_window": [page for page in range(1, count + 1) if page not in physical],
        "ocr_pages": sorted(recovered), "ocr_issues": issues,
        "declared_document_id": known, "identity_hint_pages": identity_pages,
        "conflicting_declared_versions": sorted(versions) if len(versions) > 1 else [],
        "cover_observations": cover_observations(excerpts[0]["text"], known, excerpts[0]["method"]),
        "claim_start_candidates": index["claim_start_candidates"],
        "first_claim_review": claim_windows(index["claim_start_candidates"], excerpts),
        "selected_physical_pages": excerpts, "limits": [
            *index["limits"], "OCR is restricted to the prioritized pages. Inspect earlier pages if claims continue into the window.",
        ],
    }


def scan_source(source, root, known_documents, use_ocr, tail):
    if source["tier"] != "green" or source["state"] != "available":
        return None
    if not source.get("path"):
        return {"status": "local_file_unavailable"}
    path = in_root(root, source["path"])
    try:
        if path.suffix.lower() == ".pdf":
            return scan_pdf(path, source, use_ocr, tail)
        if source["kind"] == "ocr":
            index = inspect_pages(path, known_documents, ocr=True)
            return {"status": "indexed", **index}
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        return {"status": "inspection_failed", "reason": type(error).__name__}
    return {"status": "read_structured_source_directly"}
