"""Build a portable index of exact locations in source material."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from pathlib import Path
import posixpath
import re
import shutil
import subprocess
import tempfile
import time
from urllib.parse import quote
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile


TEXT = {".md", ".txt", ".rst", ".log", ".bib", ".ris", ".tex", ".xml", ".yaml", ".yml"}
IMAGES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".svg", ".bmp"}
CASE_CONTROL = {"output_contract", "case_id", "domain_label", "title", "rubric", "reference_answer"}
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
SHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
MAX_SOURCE = 128 * 1024 * 1024
MAX_WORD_XML = 32 * 1024 * 1024
MAX_RECORDS = 150_000


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def atomic_text(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", newline="\n",
                                     delete=False) as temporary:
        name = Path(temporary.name)
        try:
            temporary.write(content)
            temporary.close()
            name.replace(path)
        finally:
            name.unlink(missing_ok=True)


def write_json(path, value):
    atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def local_file(root, given):
    if not isinstance(given, str) or not given or "\\" in given or ":" in given:
        return None
    path = Path(given)
    if path.is_absolute() or ".." in path.parts:
        return None
    candidate = root / path
    if not candidate.resolve().is_relative_to(root.resolve()):
        return None
    return candidate if candidate.is_file() else None


def read_text(path):
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    return data.decode("utf-8-sig")


def json_records(value, base=""):
    if isinstance(value, dict) and value:
        for key, item in value.items():
            escaped = key.replace("~", "~0").replace("/", "~1")
            yield from json_records(item, f"{base}/{escaped}")
    elif isinstance(value, list) and value:
        for number, item in enumerate(value):
            yield from json_records(item, f"{base}/{number}")
    else:
        yield f"json:{base}", value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def csv_records(path, text):
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    for row_number, row in enumerate(reader, 1):
        if not row:
            continue
        yield f"row:{row_number}", json.dumps(row, ensure_ascii=False)
        for column, value in enumerate(row, 1):
            if value:
                yield f"row:{row_number}/col:{column}", value


def word_text(element):
    if element.tag in {W + "del", W + "moveFrom"}:
        return ""
    if element.tag == W + "t":
        return element.text or ""
    if element.tag == W + "tab":
        return "\t"
    if element.tag in {W + "br", W + "cr"}:
        return "\n"
    return "".join(word_text(child) for child in element)


def word_records(path):
    with ZipFile(path) as document:
        root = office_xml(document, "word/document.xml")
        notes = []
        for group in ("footnote", "endnote"):
            member = f"word/{group}s.xml"
            if member not in document.namelist():
                continue
            for note in office_xml(document, member).findall(W + group):
                identifier = note.get(W + "id")
                if identifier and note.get(W + "type", "normal") == "normal":
                    text = "\n".join(word_text(p) for p in note.iter(W + "p"))
                    if text:
                        notes.append((f"{group}:{identifier}", text))
    body = root.find(W + "body")
    if body is None:
        raise ValueError("DOCX has no main body")
    records = []
    # Number paragraphs and tables independently in the main document body.
    paragraphs, tables = 0, 0
    for block in body:
        if block.tag == W + "p":
            paragraphs += 1
            records.append((f"para:{paragraphs}", word_text(block)))
        elif block.tag == W + "tbl":
            tables += 1
            for row_number, row in enumerate(block.findall(W + "tr"), 1):
                cells = ["\n".join(word_text(p) for p in cell.findall(W + "p")) for cell in row.findall(W + "tc")]
                at = f"table:{tables}/row:{row_number}"
                records.append((at, json.dumps(cells, ensure_ascii=False)))
                records.extend((f"{at}/col:{number}", text) for number, text in enumerate(cells, 1))
    unindexed = any(root.find(f".//{W}{tag}") is not None
                    for tag in ("drawing", "pict", "footnoteReference", "endnoteReference", "sdt", "txbxContent"))
    records.extend(notes)
    return records, "Inspect drawings, embedded content, and mapped note references in the DOCX." if unindexed else ""


def office_xml(document, member):
    info = document.getinfo(member)
    if info.file_size > MAX_WORD_XML:
        raise ValueError(f"{member} exceeds the XML extraction limit")
    return ET.fromstring(document.read(info))


def sheet_records(path):
    """Keep cached worksheet values, formulas and cell addresses distinct."""
    with ZipFile(path) as workbook:
        sheets = office_xml(workbook, "xl/workbook.xml").findall(f"{SHEET}sheets/{SHEET}sheet")
        relations = {
            item.get("Id"): item.get("Target")
            for item in office_xml(workbook, "xl/_rels/workbook.xml.rels")
            if item.get("TargetMode") != "External" and (item.get("Type") or "").endswith("/worksheet")
        }
        shared = []
        if "xl/sharedStrings.xml" in workbook.namelist():
            for value in office_xml(workbook, "xl/sharedStrings.xml").findall(SHEET + "si"):
                shared.append("".join(node.text or "" for node in value.iter(SHEET + "t")))
        for sheet in sheets:
            target = relations.get(sheet.get(REL + "id"))
            if not target:
                continue
            member = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl", target))
            if not member.startswith("xl/worksheets/"):
                raise ValueError("Worksheet reference is outside the workbook's worksheet directory")
            prefix = "sheet:" + quote(sheet.get("name", ""), safe="")
            if sheet.get("state", "visible") != "visible":
                yield prefix + "/state", sheet.get("state")
            for row in office_xml(workbook, member).findall(f"{SHEET}sheetData/{SHEET}row"):
                values = {}
                for cell in row.findall(SHEET + "c"):
                    addr = cell.get("r", "")
                    if not re.fullmatch(r"[A-Z]+[1-9]\d*", addr):
                        continue
                    formula = cell.findtext(SHEET + "f")
                    value = cell.findtext(SHEET + "v")
                    form = cell.get("t")
                    if form == "s" and value is not None:
                        index = int(value)
                        value = shared[index] if 0 <= index < len(shared) else None
                    elif form == "inlineStr":
                        value = "".join(node.text or "" for node in cell.iter(SHEET + "t"))
                    if value is not None and value.strip():
                        yield f"{prefix}/cell:{addr}", value
                        values[addr] = value
                    if formula:
                        note = "=" + formula if value not in (None, "") else f"={formula} [no cached value]"
                        yield f"{prefix}/formula:{addr}", note
                if values:
                    yield f"{prefix}/row:{row.get('r')}", json.dumps(values, ensure_ascii=False)


def pdf_pages(path, remaining):
    error = ""
    if shutil.which("pdftotext"):
        try:
            result = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
                                    capture_output=True, check=True, timeout=min(35, remaining))
            pages = result.stdout.decode("utf-8").split("\f")
            if pages[-1] == "":
                pages.pop()
            return pages, "pdftotext -layout"
        except (subprocess.SubprocessError, UnicodeError) as exc:
            error = f"pdftotext {type(exc).__name__}; "
    try:
        import fitz
        with fitz.open(path) as document:
            stop = time.monotonic() + remaining
            pages = []
            for page in document:
                if time.monotonic() >= stop:
                    raise TimeoutError("PDF text extraction budget expired")
                pages.append(page.get_text(sort=True))
        return pages, "PyMuPDF sorted text"
    except ImportError:
        raise ValueError(error + "PDF text extractor unavailable") from None


def extract(path, remaining):
    suffix = path.suffix.lower()
    if suffix in IMAGES:
        return (), "visual_review", "Inspect the actual image. Record figure/panel, region and observed labels."
    if suffix == ".pdf":
        pages, method = pdf_pages(path, remaining)
        missing = [str(index) for index, page in enumerate(pages, 1) if not page.strip()]
        hint = f"{method}; physical pages, extracted line numbers. Render panels/tables when layout matters."
        if missing:
            hint += " Render or OCR textless pages: " + ", ".join(missing[:50]) + "."
        records = ((f"page:{page}/line:{line}", text)
                   for page, page_text in enumerate(pages, 1)
                   for line, text in enumerate(page_text.splitlines(), 1))
        status = "visual_review" if not pages or len(missing) == len(pages) else "partial" if missing else "indexed"
        return records, status, hint
    if suffix == ".docx":
        records, hint = word_records(path)
        return records, "partial" if hint else "indexed", hint
    if suffix in {".csv", ".tsv"}:
        return csv_records(path, read_text(path)), "indexed", "Rows count logical CSV records, including the header."
    if suffix == ".xlsx":
        return sheet_records(path), "partial", (
            "Worksheet cells are raw or cached values. Use header units. Inspect date/percentage formatting, "
            "uncalculated formulas, charts and hidden worksheets in the original when relevant."
        )
    if suffix == ".json":
        document = load(path)
        if path.name == "case.json" and isinstance(document, dict):
            document = {key: val for key, val in document.items() if key not in CASE_CONTROL}
        return json_records(document), "indexed", "RFC 6901 JSON Pointers; scalar values are decoded."
    if suffix in TEXT:
        return ((f"line:{i}", s) for i, s in enumerate(read_text(path).splitlines(), 1)), "indexed", ""
    return (), "manual_review", "Open in the appropriate reader. Keep formulas and metadata separate from values."


def prepare(input_root, work_root, budget):
    root = input_root.resolve(strict=True)
    work = work_root.resolve()
    if not root.is_dir() or work.is_relative_to(root):
        raise ValueError("Provide an input directory and a work directory outside it.")
    start = time.monotonic()
    items = []
    for current, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(name for name in dirs if not (Path(current) / name).is_symlink())
        items.extend(Path(current) / name for name in sorted(files))
    manifest = []
    for file_id, path in enumerate(sorted(items, key=lambda item: item.relative_to(root).as_posix()), 1):
        relative = path.relative_to(root).as_posix()
        label = f"S{file_id:03}"
        entry = {"file": relative, "id": label,
                 "kind": "instruction" if relative == "task.md" else "case" if relative == "case.json" else "material",
                 "index": f"index/{label}.jsonl", "sha256": None, "records": 0}
        status, hint = "unavailable", ""
        lines = []
        try:
            if path.is_symlink() or not path.is_file():
                raise ValueError("Source is a symlink or is not a regular file.")
            if path.stat().st_size > MAX_SOURCE:
                raise ValueError("Source exceeds automatic extraction limit. Read required regions manually.")
            if time.monotonic() - start >= budget:
                raise TimeoutError("Indexing budget reached. Inspect or index relevant remaining files separately.")
            entry["sha256"] = sha256(path)
            records, status, hint = extract(path, max(1, budget - (time.monotonic() - start)))
            for index, (anchor, text) in enumerate(records):
                if index >= MAX_RECORDS or time.monotonic() - start >= budget:
                    status, hint = "partial", "Indexing stopped at the record or time limit. Inspect remaining material."
                    break
                if text.strip():
                    lines.append(json.dumps({"at": anchor, "text": text}, ensure_ascii=False))
        except (ValueError, OSError, RuntimeError, KeyError, csv.Error, ET.ParseError, BadZipFile) as exc:
            status = "partial" if lines else "unavailable"
            hint = f"{type(exc).__name__}: {exc}"
        if not lines:
            entry["index"] = None
            if status == "indexed":
                status, hint = "empty", "No nonblank records were available."
        else:
            index_path = work / entry["index"]
            atomic_text(index_path, "\n".join(lines) + "\n")
            entry["index_sha256"] = sha256(index_path)
        manifest.append({**entry, "status": status, "hint": hint, "records": len(lines)})
    write_json(work / "inventory.json", {"schema": "paper-source-index/v1", "files": manifest})
    return manifest
