"""Index the actual material with reproducible page and line coordinates."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path


TEXT_SUFFIXES = {".txt", ".md", ".csv", ".tsv", ".json", ".jsonl", ".xml", ".html", ".tex", ".rst"}
LIGATURES = str.maketrans({"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl", "\u00ad": None})
CHUNK = 1024 * 1024


def read_json(path):
    def bad_constant(value):
        raise ValueError(f"Non-JSON constant: {value}")

    def unique_keys(pairs):
        data = {}
        for key, value in pairs:
            if key in data:
                raise ValueError(f"Duplicate key: {key}")
            data[key] = value
        return data

    return json.loads(Path(path).read_text(encoding="utf-8-sig"),
                      parse_constant=bad_constant, object_pairs_hook=unique_keys)


def write_text(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent,
                                     delete=False) as staging:
        temporary = Path(staging.name)
        try:
            staging.write(content)
        except BaseException:
            staging.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_json(path, data):
    write_text(path, json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")


def digest_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stable_id(prefix, data):
    encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return prefix + "-" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:20]


def normalize(text):
    return " ".join(unicodedata.normalize("NFC", text.translate(LIGATURES)).split())


def contains_text(text):
    return any(character.isalnum() for character in text)


def command_output(command, timeout):
    binary = shutil.which(command[0])
    if binary is None:
        raise FileNotFoundError(command[0])
    # On Windows, avoid launching an untrusted command script for a PDF path.
    if Path(binary).suffix.lower() in {".bat", ".cmd", ".ps1"}:
        raise OSError(f"Native executable required for {command[0]}")
    return subprocess.run([binary, *command[1:]], check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=timeout).stdout


def poppler_pages(path):
    raw = command_output(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"], 60)
    parts = raw.decode("utf-8").split("\f")
    if parts[-1] == "":
        parts.pop()
    if not parts:
        raise ValueError("No PDF page boundaries")
    return parts


def pymupdf_pages(path):
    import fitz

    with fitz.open(path) as pdf:
        if pdf.needs_pass:
            raise ValueError("Encrypted PDF")
        return [page.get_text(sort=True) for page in pdf]


def ocr_page(path, page, language):
    with tempfile.TemporaryDirectory(prefix="nano-ocr-") as temporary:
        target = Path(temporary) / "page"
        image = target.with_suffix(".png")
        try:
            command_output(["pdftoppm", "-f", str(page), "-l", str(page), "-r", "220",
                            "-singlefile", "-png", str(path), str(target)], 35)
        except (OSError, subprocess.SubprocessError):
            import fitz

            with fitz.open(path) as pdf:
                pdf[page - 1].get_pixmap(dpi=220).save(image)
        try:
            raw = command_output(["tesseract", str(image), "stdout", "-l", language, "--psm", "6"], 45)
            return raw.decode("utf-8")
        except FileNotFoundError:
            import tesserocr

            options = {"path": os.environ["TESSDATA_PREFIX"]} if os.environ.get("TESSDATA_PREFIX") else {}
            with tesserocr.PyTessBaseAPI(lang=language, psm=tesserocr.PSM.SINGLE_BLOCK, **options) as engine:
                engine.SetImageFile(str(image))
                return engine.GetUTF8Text()


def read_pdf(path, ocr, language, limit, ocr_pages=()):
    try:
        pages, extractor = poppler_pages(path), "pdftotext-layout"
    except (OSError, ValueError, subprocess.SubprocessError):
        try:
            pages, extractor = pymupdf_pages(path), "pymupdf-sorted"
        except ImportError as error:
            raise ValueError("PDF text extraction failed and PyMuPDF is unavailable") from error
    units, issues = [], []
    attempts = 0
    for number, text in enumerate(pages, 1):
        method = "pdf_text" if contains_text(text) else "image_or_blank"
        if (number in ocr_pages or (ocr and method == "image_or_blank")) and attempts < limit:
            attempts += 1
            try:
                transcribed = ocr_page(path, number, language)
                if contains_text(transcribed):
                    text, method = transcribed, "ocr"
                else:
                    issues.append({"page": number, "reason": "ocr_no_readable_text"})
            except (ImportError, RuntimeError, OSError, ValueError, subprocess.SubprocessError) as error:
                issues.append({"page": number, "reason": "ocr_failed", "detail": type(error).__name__})
        units.append({"page": number, "method": method, "lines": text.splitlines()})
    missing = [unit["page"] for unit in units if unit["method"] == "image_or_blank"]
    state = "needs_visual_review" if len(missing) == len(units) else "partial_text" if missing else "readable"
    return units, extractor, state, issues


def relative_source(root, supplied):
    candidate = Path(os.path.abspath(root / Path(supplied)))
    try:
        candidate.resolve().relative_to(root)
        return candidate.relative_to(root).as_posix()
    except ValueError as error:
        raise ValueError(f"Source must be inside the input root: {supplied}") from error


def index_files(root, files, *, ocr=False, language="eng", ocr_limit=6, ocr_pages=()):
    root = Path(root).resolve(strict=True)
    records = {}
    for supplied in files:
        ref = relative_source(root, supplied)
        if ref in records:
            continue
        path = root / ref
        suffix = path.suffix.lower()
        record = {"ref": ref, "source_id": stable_id("missing-src", ref), "sha256": None,
                  "format": suffix.removeprefix("."), "state": "missing", "extractor": None,
                  "units": [], "issues": []}
        records[ref] = record
        if not path.is_file():
            continue
        try:
            digest = digest_file(path)
            record.update(sha256=digest, source_id="src-" + digest[:20])
            if suffix == ".pdf":
                units, extractor, state, issues = read_pdf(path, ocr, language, ocr_limit, ocr_pages)
                record.update(units=units, extractor=extractor, state=state, issues=issues)
            elif suffix in TEXT_SUFFIXES:
                text = path.read_text(encoding="utf-8-sig")
                record.update(extractor="utf8", state="readable" if contains_text(text) else "empty",
                              units=[{"page": None, "method": "text", "lines": text.splitlines()}])
            else:
                record["state"] = "unsupported_format"
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            record.update(state="unreadable", issues=[{"reason": type(error).__name__}])
    return {"index_version": "1", "sources": sorted(records.values(), key=lambda record: record["ref"])}


def source_by_ref(index, ref):
    return next((entry for entry in index["sources"] if entry["ref"] == ref), None)


def unit_text(unit, lower, upper):
    fragments, offsets, length = [], [], 0
    for number, original in enumerate(unit["lines"][lower - 1:upper], lower):
        fragment = normalize(original)
        if fragment:
            offsets.append((length, length + len(fragment), number))
            fragments.append(fragment)
            length += len(fragment) + 1
    return " ".join(fragments), offsets


def completes_token(text, start, end):
    before = text[start - 1] if start else ""
    after = text[end:end + 1]
    first, last = text[start], text[end - 1]
    if (before and before.isascii() and before.isalnum() and first.isascii() and first.isalnum()) or (
        after and after.isascii() and after.isalnum() and last.isascii() and last.isalnum()
    ):
        return False
    if first.isdigit() and (before in {"-", "+", "−"} or (
        before in {".", ","} and start >= 2 and text[start - 2].isdigit()
    )):
        return False
    return not (last.isdigit() and after in {".", ","} and text[end + 1:end + 2].isdigit())


def quote_matches(source, quote, page=None, line_start=None, line_end=None, json_pointer=None, paragraph_id=None):
    matches = []
    for unit in source["units"]:
        if page is not None and page != unit["page"]:
            continue
        if json_pointer is not None and unit.get("json_pointer") != json_pointer:
            continue
        if paragraph_id is not None and unit.get("paragraph_id") != paragraph_id:
            continue
        lower, upper = line_start or 1, line_end or len(unit["lines"])
        text, offsets = unit_text(unit, lower, upper)
        offset = text.find(quote)
        while offset != -1:
            end = offset + len(quote)
            if completes_token(text, offset, end):
                coordinates = [number for start, stop, number in offsets if stop > offset and start < end]
                location = {name: unit[name] for name in ("json_pointer", "paragraph_id", "section") if name in unit}
                # Slice from the recovered lines. Only advertise raw offsets for unique, literal spans.
                original = "\n".join(unit["lines"][coordinates[0] - 1:coordinates[-1]])
                first = original.find(quote)
                if first >= 0 and original.find(quote, first + 1) == -1:
                    location.update(char_start=first, char_end=first + len(quote))
                matches.append({**location, "page": unit["page"], "line_start": coordinates[0],
                                "line_end": coordinates[-1], "prefix": text[max(0, offset - 32):offset],
                                "suffix": text[end:end + 32], "method": unit["method"]})
                if len(matches) >= 8:
                    return matches
            offset = text.find(quote, offset + 1)
    return matches


def show(index, ref, page, lower, upper, needle):
    source = source_by_ref(index, ref)
    if source is None:
        raise ValueError(f"Source is absent from the index: {ref}")
    print(f"{ref} [{source['state']}]")
    hits = 0
    for unit in source["units"]:
        if page is not None and page != unit["page"]:
            continue
        for number, line in enumerate(unit["lines"], 1):
            if lower <= number and (upper is None or number <= upper):
                if needle is None or needle.casefold() in line.casefold():
                    location = f"P{unit['page']:03d}:" if unit["page"] is not None else ""
                    print(f"{location}L{number:04d} {line}")
                    hits += 1
                    if hits >= 200:
                        print("Stopped after 200 lines. Narrow the page, line range or search.")
                        return


def inventory(index):
    return [{**{key: value for key, value in entry.items() if key not in {"units", "pdf_tables"}},
             "pages": len(entry["units"]) if entry["format"] == "pdf" else None,
             "pages_without_text": [unit["page"] for unit in entry["units"]
                                    if unit["method"] == "image_or_blank"],
             "ocr_pages": [unit["page"] for unit in entry["units"] if unit["method"] == "ocr"]}
            for entry in index["sources"]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    index = actions.add_parser("index")
    index.add_argument("--root", required=True)
    index.add_argument("--out", required=True)
    index.add_argument("--ocr", action="store_true")
    index.add_argument("--ocr-lang", default="eng")
    index.add_argument("--ocr-limit", type=int, default=6)
    index.add_argument("--ocr-page", action="append", type=int, default=[])
    index.add_argument("sources", nargs="*")
    view = actions.add_parser("show")
    view.add_argument("--index", required=True)
    view.add_argument("--source", required=True)
    view.add_argument("--page", type=int)
    view.add_argument("--from-line", type=int, default=1)
    view.add_argument("--to-line", type=int)
    view.add_argument("--find")
    args = parser.parse_args()
    try:
        if args.action == "index":
            if not re.fullmatch(r"[A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+)*", args.ocr_lang) or (
                args.ocr_limit < 0 or any(page < 1 for page in args.ocr_page)
            ):
                raise ValueError("Invalid OCR language or page limit")
            data = index_files(args.root, args.sources, ocr=args.ocr, language=args.ocr_lang,
                               ocr_limit=args.ocr_limit, ocr_pages=args.ocr_page)
            write_json(args.out, data)
            print(json.dumps(inventory(data), ensure_ascii=False))
        else:
            show(read_json(args.index), args.source, args.page, args.from_line, args.to_line, args.find)
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main()
