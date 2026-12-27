"""Inventory the supplied materials and replay text anchors against original files."""

import hashlib
import json
import re
import shutil
import subprocess
import unicodedata
from html.parser import HTMLParser
from pathlib import Path


TEXT = {".txt", ".md", ".csv", ".tsv", ".json", ".jsonl", ".xml", ".html", ".htm", ".yaml", ".yml", ".rst", ".log"}
VISUAL = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".svg"}
MAX_BYTES = 64 * 1024 * 1024


def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def local_path(root, name):
    if not isinstance(name, str) or not name.strip():
        return None
    candidate = Path(name)
    if candidate.is_absolute() or candidate.drive or ".." in candidate.parts:
        return None
    path = (root / candidate).resolve()
    return path if path.is_relative_to(root.resolve()) else None


class VisibleHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "template"}:
            self.hidden += 1
        if not self.hidden and tag in {"p", "li", "br", "tr", "div", "h1", "h2", "h3", "h4", "section"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "template"}:
            self.hidden = max(0, self.hidden - 1)
        if not self.hidden and tag in {"td", "th"}:
            self.parts.append("\t")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def decoded_text(data):
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    return data.decode("utf-8-sig")


def pdf_pages(path, data, preferred=None):
    tool = shutil.which("pdftotext")
    if tool and preferred in (None, "pdftotext -layout"):
        try:
            result = subprocess.run([tool, "-layout", "-enc", "UTF-8", "-", "-"], input=data, capture_output=True, timeout=45)
        except (OSError, subprocess.TimeoutExpired):
            result = None
        if result and result.returncode == 0:
            pages = decoded_text(result.stdout).split("\f")
            if len(pages) > 1 and not pages[-1]:
                pages.pop()
            if preferred or any(page.strip() for page in pages):
                return [[i, page] for i, page in enumerate(pages, 1)], "pdftotext -layout"
            fallback = [[i, page] for i, page in enumerate(pages, 1)], "pdftotext -layout"
        else:
            fallback = None
    else:
        fallback = None
    if preferred in (None, "PyMuPDF"):
        try:
            import fitz
            with fitz.open(stream=data, filetype="pdf") as document:
                return [[i, page.get_text(sort=True)] for i, page in enumerate(document, 1)], "PyMuPDF"
        except (ImportError, RuntimeError, ValueError):
            pass
    if preferred not in (None, "pypdf"):
        raise ValueError(f"Recorded PDF extraction method unavailable: {preferred}")
    try:
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError
    except ImportError:
        if fallback:
            return fallback
        raise ValueError("PDF extraction unavailable or failed; inspect with a PDF reader/OCR or record inaccessible pages") from None
    try:
        reader = PdfReader(path)
        return [[i, page.extract_text() or ""] for i, page in enumerate(reader.pages, 1)], "pypdf"
    except PyPdfError as error:
        raise ValueError(f"PDF cannot be read: {error}") from error


def extracted(path, data, preferred=None):
    extension = path.suffix.lower()
    if extension == ".pdf" or data.startswith(b"%PDF-"):
        return pdf_pages(path, data, preferred)
    if extension in VISUAL:
        return [], "visual inspection required"
    if extension not in TEXT:
        return [], "unsupported file type"
    body = decoded_text(data)
    if extension in {".html", ".htm"}:
        parser = VisibleHTML()
        parser.feed(body)
        return [[None, "".join(parser.parts)]], "visible HTML text"
    if extension == ".json":
        try:
            # Create replayable line numbers for compact API responses while retaining every field.
            return [[None, json.dumps(json.loads(body), ensure_ascii=False, indent=2)]], "indented JSON"
        except ValueError:
            return [[None, body]], "raw text (invalid JSON)"
    return [[None, body]], "original text"


def metadata_index(path, data):
    if path.suffix.lower() != ".json":
        return False
    try:
        data = json.loads(decoded_text(data))
    except ValueError:
        return False
    return isinstance(data, dict) and (data.get("message-type") in ("work", "work-list") or ("resultList" in data and "hitCount" in data))


def build_inventory(root, case_path, work):
    root = root.resolve()
    corpus = work / "indexed"
    corpus.mkdir(parents=True, exist_ok=True)
    records = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root):
            continue
        if path.resolve().is_relative_to(work.resolve()):
            continue
        name = path.relative_to(root).as_posix()
        size = path.stat().st_size
        record = {"path": name, "bytes": size, "status": "unreadable"}
        records.append(record)
        if size > MAX_BYTES:
            record["note"] = "file exceeds automatic indexing limit; inspect explicitly"
            continue
        try:
            data = path.read_bytes()
            record["sha256"] = digest(data)
            pages, method = extracted(path, data)
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            record["note"] = f"{type(error).__name__}: {error}"
            continue
        record.update(method=method, page_count=len(pages) if pages and pages[0][0] else None)
        if path.resolve() == case_path.resolve() or path.name.lower() == "task.md":
            record["kind"] = "case_instruction"
        elif metadata_index(path, data):
            record["kind"] = "bibliographic_api_snapshot"
        if not any(page.strip() for _, page in pages):
            record["status"] = "visual_only" if pages or path.suffix.lower() in VISUAL else "unsupported"
            record["note"] = "no searchable text; inspect image/PDF or acknowledge missing evidence" if pages else method
            continue
        index_id = digest(name.encode("utf-8"))[:20]
        label = f"indexed/{index_id}"
        record.update(status="indexed", index=label + ".json", locator=label + ".txt")
        record["pages_without_text"] = [number for number, page in pages if number and not page.strip()]
        dump(work / record["index"], pages)
        with (work / record["locator"]).open("w", encoding="utf-8", newline="\n") as handle:
            for number, page in pages:
                prefix = f"p{number:04d} " if number is not None else ""
                for line, value in enumerate(page.splitlines(), 1):
                    if value.strip():
                        handle.write(f"{prefix}L{line:04d} {value}\n")
    dump(work / "inventory.json", {"files": records})
    return records


def normalized(value):
    # Whitespace and presentation differences only; retain case, punctuation and numeric signs.
    value = unicodedata.normalize("NFC", value).replace("\u00ad", "")
    for ligature, plain in zip("ﬀﬁﬂﬃﬄ", ("ff", "fi", "fl", "ffi", "ffl")):
        value = value.replace(ligature, plain)
    return " ".join(value.split())


def join_lines(lines, first, stop, unwrap=False):
    joined = []
    offsets = []
    position = 0
    for index in range(first, stop):
        part = normalized(lines[index])
        if not part:
            continue
        if unwrap and re.search(r"[A-Za-z]-$", part) and index + 1 < stop and re.match(r"[a-z]", normalized(lines[index + 1])):
            part, separator = part[:-1], ""
        else:
            separator = " "
        offsets.append((position, position + len(part), index + 1))
        joined.extend((part, separator))
        position += len(part) + len(separator)
    return "".join(joined), offsets


class EvidenceIndex:
    def __init__(self, work, files):
        self.work = work
        self.files = {source["path"]: source for source in files}
        self.cache = {}

    def pages(self, source):
        name = source["path"]
        if name not in self.cache:
            index_file = local_path(self.work, source.get("index"))
            self.cache[name] = read_json(index_file) if index_file else []
        return self.cache[name]

    def locate(self, item):
        """Recover a missing PDF page only when the whole document has one exact occurrence."""
        source = self.files.get(item.get("path"), {})
        if (not source.get("page_count") or source.get("status") != "indexed" or
                "page" in item or "line_start" in item or "line_end" in item or
                item.get("role") == "visual" or not item.get("quote")):
            return self.anchor(item)
        hits = []
        for page, _ in self.pages(source):
            match = self.anchor({**item, "page": page}, hints=False)
            if match["verification"] in ("matched", "ambiguous_quote"):
                hits.append(match)
            elif match["verification"] != "quote_not_at_locator":
                return self.anchor(item)
        if len(hits) == 1 and hits[0]["verification"] == "matched":
            return {**hits[0], "page_source": "unique_text_match"}
        if hits:
            return {**item, "verification": "ambiguous_quote", "possible_pages": [hit["page"] for hit in hits][:12]}
        return {**item, "verification": "quote_not_at_locator"}

    def anchor(self, evidence, hints=True):
        path, page = evidence.get("path"), evidence.get("page")
        source = self.files.get(path)
        quote = normalized(str(evidence.get("quote") or ""))
        if evidence.get("role") not in {"full_text", "supplement", "protocol", "abstract", "metadata", "graph", "local_state", "visual"}:
            return {**evidence, "verification": "invalid_source_role"}
        if evidence.get("stance") not in {"supports", "counter", "context"}:
            return {**evidence, "verification": "invalid_stance"}
        if not source or source.get("kind") == "case_instruction":
            return {**evidence, "verification": "not_a_material_source"}
        if source.get("kind") == "bibliographic_api_snapshot" and evidence.get("role") in {"full_text", "supplement", "protocol"}:
            return {**evidence, "verification": "metadata_is_not_primary_text"}
        if evidence.get("role") == "visual":
            # Visual findings remain available for a human to re-open without claiming text replay.
            locator = evidence.get("locator")
            valid_page = type(page) is int and page > 0 and (not source.get("page_count") or page <= source["page_count"])
            if isinstance(locator, str) and locator.strip() and (valid_page or Path(path).suffix.lower() in VISUAL):
                return {**evidence, "verification": "visual_pending", "source_sha256": source.get("sha256")}
            return {**evidence, "verification": "visual_locator_missing"}
        if source.get("status") != "indexed" or len(quote) < 8:
            return {**evidence, "verification": "text_or_quote_unavailable"}
        if source.get("page_count") and (type(page) is not int or page < 1):
            return {**evidence, "verification": "pdf_page_required"}
        if not source.get("page_count") and page is not None:
            return {**evidence, "verification": "unexpected_page"}
        start, end = evidence.get("line_start"), evidence.get("line_end")
        if start is not None and (type(start) is not int or start < 1):
            return {**evidence, "verification": "invalid_line_range"}
        if end is not None and (type(end) is not int or start is None or end < start):
            return {**evidence, "verification": "invalid_line_range"}
        pattern = re.escape(quote)
        if quote[0].isascii() and quote[0].isalnum():
            pattern = r"(?<![A-Za-z0-9])" + pattern
        if quote[0].isdigit():
            pattern = r"(?<![+−.-])" + pattern
        if quote[-1].isascii() and quote[-1].isalnum():
            pattern += r"(?![A-Za-z0-9])"
        if quote[-1].isdigit():
            pattern += r"(?!\.\d)"
        for number, content in self.pages(source):
            if number != page:
                continue
            lines = content.splitlines()
            if start is not None and (start > len(lines) or (end or start) > len(lines)):
                break
            first, stop = (start or 1) - 1, (end or start or len(lines))
            joined, offsets = join_lines(lines, first, stop)
            hits = list(re.finditer(pattern, joined))
            if not hits and source.get("page_count"):
                joined, offsets = join_lines(lines, first, stop, unwrap=True)
                hits = list(re.finditer(pattern, joined))
            if not hits:
                break
            if len(hits) > 1:
                return {**evidence, "verification": "ambiguous_quote"}
            found, end_at = hits[0].span()
            hit_lines = [line for low, high, line in offsets if high > found and low < end_at]
            return {**evidence, "verification": "matched", "line_start": hit_lines[0], "line_end": hit_lines[-1], "source_sha256": source["sha256"]}
        failed = {**evidence, "verification": "quote_not_at_locator"}
        if hints and source.get("page_count") and len(quote) >= 20:
            hints = [number for number, content in self.pages(source) if number != page and re.search(pattern, normalized(content))]
            if hints:
                failed["possible_pages"] = hints
        return failed
