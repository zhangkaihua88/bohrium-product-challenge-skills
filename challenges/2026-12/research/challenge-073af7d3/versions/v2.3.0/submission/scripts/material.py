"""Read the supplied corpus and bind each short extract to one source."""

import csv
import datetime
import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
import unicodedata
from pathlib import Path


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def save(path, obj):
    path.parent.mkdir(exist_ok=True, parents=True)
    data = (
        json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"
        if path.name in ("result.json", "frontier-audit.json")
        else encode(obj)
    )
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as f:
        f.write(data)
    os.replace(f.name, path)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def compact(text):
    return " ".join(unicodedata.normalize("NFC", str(text)).split())


def first(row, keys):
    for k in keys.split():
        if row.get(k) not in (None, "", []):
            return row[k]


def year(x):
    """Reject date spans and impossible dates, even when they start with a plausible year."""
    if isinstance(x, dict):
        parts = x.get("date-parts")
        if isinstance(parts, list) and len(parts) == 1 and isinstance(parts[0], list):
            x = "-".join(map(str, parts[0]))
    s = str(x).strip()
    if re.fullmatch(r"\d{4}年", s):
        s = s[:-1]
    s = s.replace("年", "-").replace("月", "-").removesuffix("日").removesuffix("-") if "月" in s else s
    m = re.fullmatch(
        r"([12]\d{3})(?:[-/.](\d{1,2})(?:[-/.](\d{1,2})(?:[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:?\d\d)?)?)?)?",
        s,
    )
    if m and 1000 <= int(m[1]) <= 2100:
        try:
            return datetime.date(int(m[1]), int(m[2] or 1), int(m[3] or 1)).year
        except ValueError:
            pass
    return None


def escape(key):
    return str(key).replace("~", "~0").replace("/", "~1")


DATE_KEYS = {
    "online": "online online_year published_online online_date year_online published-online online_first",
    "print": "print print_year published_print year_print issue_year published-print print_date",
    "preprint": "preprint preprint_year posted posted_date first_posted",
    "reported": "year publication_year pub_year date published publication_date issued reported",
}


def date_fields(rec, loc, source, source_loc):
    dates, provenance, warnings = {}, {}, {}
    containers = [(loc, rec), (source_loc, source)]
    for where, obj in list(containers):
        for name in ("dates", "publication_dates", "metadata"):
            if isinstance(obj.get(name), dict):
                containers.append((where + "/" + name, obj[name]))
    for basis, keys in DATE_KEYS.items():
        values = []
        for where, obj in containers:
            for key in keys.split():
                raw = obj.get(key)
                if raw is None or raw == "" or raw == []:
                    continue
                values.append((where + "/" + escape(key), raw, year(raw)))
        if not values:
            continue
        unique = {v for _, _, v in values if v}
        if len(unique) == 1:
            dates[basis] = unique.pop()
            provenance[basis] = next(p for p, _, v in values if v)
        else:
            warnings[basis] = [{"locator": p, "raw": str(v)[:100]} for p, v, _ in values]
    return dates, provenance, warnings


def doi(x):
    return re.sub(r"^(?:https?://(?:dx\.)?doi.org/|doi:\s*)", "", str(x or "").strip().lower()).rstrip(
        "."
    )


def source_table(path):
    return path.endswith(
        ("/sources", "/documents", "/materials", "/source_documents", "/source_materials")
    ) or (path.endswith("#") and Path(path[:-1]).stem.lower() in ("sources", "documents", "materials"))


def find_lists(x, path, lists):
    if isinstance(x, list) and x and all(isinstance(z, dict) for z in x):
        fields = set().union(*(z.keys() for z in x[:10]))
        key = path.split("/")[-1].lower()
        score = 12 * (
            key
            in (
                "records",
                "candidates",
                "papers",
                "studies",
                "literature",
                "screening_records",
                "candidate_records",
            )
            or Path(path.split("#")[0]).stem in ("records", "candidates", "papers", "studies")
        )
        score += 6 * ("record_id" in fields)
        score += 4 * source_table(path)
        score += len(
            fields
            & set(
                "record_id id title year doi source_id abstract text path authors source_path".split()
            )
        )
        if score:
            lists[path] = (score, x)
    elif isinstance(x, dict):
        if source_table(path) and x and all(isinstance(v, dict) for v in x.values()):
            lists[path] = (4, x)
        for key, value in x.items():
            if key not in {"output_contract", "example", "schema", "rubric"}:
                find_lists(value, path + "/" + escape(key), lists)


def items(collection):
    return collection.items() if isinstance(collection, dict) else enumerate(collection)


def load(root, selection=None):
    case = read(root / "case.json")
    lists, docs, files = {}, {}, {}
    find_lists(case, "case.json#", lists)
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.is_symlink():
            continue
        rel = p.relative_to(root).as_posix()
        info = files[rel] = {}
        try:
            if p.stat().st_size > 100_000_000:
                raise ValueError("large file: extract a scoped subset explicitly")
            raw = p.read_bytes()
            info.update(sha256=sha(raw), bytes=len(raw))
            ext = p.suffix.lower()
            if rel in {"case.json", "task.md"}:
                continue
            if ext == ".pdf":
                r = subprocess.run(
                    ["pdftotext", "-layout", "-enc", "UTF-8", str(p), "-"],
                    timeout=35,
                    capture_output=True,
                    check=True,
                )
                pages = r.stdout.decode("utf-8").rstrip("\f").split("\f")
                info.update(
                    pages=len(pages), blank_pages=[i + 1 for i, t in enumerate(pages) if not t.strip()]
                )
            elif ext in {
                ".txt",
                ".md",
                ".tsv",
                ".csv",
                ".json",
                ".jsonl",
                ".xml",
                ".htm",
                ".html",
                ".bib",
                ".ris",
            }:
                text = raw.decode("utf-8-sig")
                pages = [text]
                if ext == ".json":
                    find_lists(json.loads(text), rel + "#", lists)
                if ext == ".jsonl":
                    find_lists(
                        [json.loads(s) for s in text.splitlines() if s.strip()], rel + "#", lists
                    )
                if ext in {".csv", ".tsv"}:
                    find_lists(
                        list(
                            csv.DictReader(io.StringIO(text), delimiter="," if ext == ".csv" else "\t")
                        ),
                        rel + "#",
                        lists,
                    )
            else:
                raise ValueError("unsupported: inspect separately")
            if not any(t.strip() for t in pages):
                raise ValueError("no text layer")
            docs[rel] = pages
        except (OSError, ValueError, csv.Error, subprocess.SubprocessError) as exc:
            info["error"] = type(exc).__name__ + ": " + str(exc).replace(str(root), "<input>")[:160]
    key = selection or max(lists, key=lambda k: (lists[k][0], len(lists[k][1])), default=None)
    if selection and key not in lists:
        raise ValueError("choose a listed records path")
    raw_rows = lists[key][1] if key else [{"path": p} for p in docs]
    source_map = {}
    for path, (_, records) in lists.items():
        if path != key and source_table(path):
            for j, item in items(records):
                identity = first(item, "source_id id doc_id document_id source_key")
                if identity is None and isinstance(records, dict):
                    identity = j
                if identity is not None:
                    source_map.setdefault(str(identity), []).append((path + "/" + escape(j), item))
    rows, locs, seen, titles = [], {}, {}, {}
    for i, (idx, rec) in enumerate(items(raw_rows)):
        ref = first(rec, "source_id doc_id document_id source_ref source_key source")
        linked = source_map.get(str(ref), []) if ref is not None else []
        source_loc, source = linked[0] if len(linked) == 1 else ("", {})
        x = {**source, **{k: v for k, v in rec.items() if v not in (None, "", [])}}
        raw_id = first(rec, "record_id id paper_id uid source_id doc_id")
        rid = str(raw_id if raw_id is not None else idx if isinstance(raw_rows, dict) else f"R{i+1}")
        orig = rid
        while rid in locs:
            rid += f"~{i+1}"
        loc = f"{key}/{escape(idx)}" if key else rec["path"]
        locs[rid] = (loc, rec, source_loc, source)
        path = first(
            x,
            "path file source_file file_path relative_path local_path document_path pdf_path text_path filename source_path source_file_path original_path",
        )
        path = str(path or "").replace("\\", "/").removeprefix("/input/").removeprefix("./")
        if path not in docs and path:
            hits = [f for f in docs if "/" not in path and Path(f).name == Path(path).name]
            if len(hits) == 1:
                path = hits[0]
        ident = doi(first(x, "doi DOI"))
        possible = None
        if re.match(r"10\.\d{4,9}/\S+$", ident):
            possible = seen.setdefault(ident, rid)
        title = first(x, "title name paper_title")
        titlekey = compact(title or "").casefold()
        same_title = titles.setdefault(titlekey, rid) if titlekey else rid
        dates, date_locators, date_warnings = date_fields(rec, loc, source, source_loc)
        row = dict(
            id=rid,
            title=title,
            author=first(x, "author authors first_author"),
            doi=ident,
            source_id=ref,
            file=path or loc,
            dates=dates,
            decision="review",
            reason="",
            topics=[],
            quote="",
            fact="",
        )
        if date_locators:
            row["date_locators"] = date_locators
        if date_warnings:
            row["date_warnings"] = date_warnings
        if source_loc:
            row["source_locator"] = source_loc
        if len(linked) > 1:
            row["source_ambiguity"] = [p for p, _ in linked]
        if orig != rid:
            row["original_id"] = orig
        if possible and possible != rid:
            row["same_doi"] = possible
        if same_title != rid:
            row["same_title"] = same_title
        rows.append(row)
    references = {r["file"] for r in rows if r["file"] != locs[r["id"]][0]}
    for name in sorted(references - set(files)):
        files[name] = {"error": "missing referenced file"}
    inventory = dict(
        selected=key,
        choices={k: len(v[1]) for k, v in lists.items()},
        files=files,
        rows=len(rows),
        ids=list(locs),
        output_contract=case.get("output_contract", {}),
    )
    return case, inventory, docs, locs, rows


def leaves(x, path):
    if isinstance(x, dict):
        for k, v in x.items():
            yield from leaves(v, path + "/" + escape(k))
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from leaves(v, path + "/" + str(i))
    elif isinstance(x, str):
        yield path, x


def passages(row, docs, locs):
    name = row["file"]
    loc, rec, source_loc, source = locs[row["id"]]
    if source_loc and name == source_loc.split("#/")[0]:
        # An explicitly named multi-record source table is not a single document.
        yield from leaves(source, source_loc)
        return
    if name in docs and (name != loc or "#" not in loc):
        for i, page in enumerate(docs[name], 1):
            yield name + (f"#p{i}" if name.lower().endswith(".pdf") else ""), page
    elif name == loc:
        if source_loc:
            yield from leaves(source, source_loc)
        yield from leaves(rec, loc)


def cards(row, docs, locs):
    """Bounded reading aid. Numbers are local to a record, never generated claims."""
    out = []
    for loc, text in passages(row, docs, locs):
        if "#/" in loc and loc.rsplit("/", 1)[-1].lower() in {
            "id",
            "record_id",
            "source_id",
            "doc_id",
            "title",
            "name",
            "authors",
            "author",
            "path",
            "file",
            "url",
            "doi",
            "year",
            "date",
            "domain",
            "label",
            "keywords",
            *{k for keys in DATE_KEYS.values() for k in keys.split()},
        }:
            continue
        for para in re.split(r"\n\s*\n", text):
            s = compact(para)
            if len(s) < 4:
                continue
            for part in [s] if len(s) <= 200 else re.split(r"(?<=[。！？])|(?<=[.!?])\s+", s):
                if len(part) >= 4:
                    out.append({"at": loc, "quote": part[:200]})
                if len(out) == 3:
                    return out
    return out


def proof(q, row, docs, locs):
    if type(q) is int:
        excerpts = cards(row, docs, locs)
        if not 1 <= q <= len(excerpts):
            return None
        q = excerpts[q - 1]
    if isinstance(q, str):
        q = {"quote": q}
    if not isinstance(q, dict):
        return None
    target = compact(q.get("quote", ""))
    if len(target) < 4:
        return None
    for loc, text in passages(row, docs, locs):
        if q.get("at") and q["at"] != loc:
            continue
        if q.get("page") is not None and not loc.endswith("#p" + str(q["page"])):
            continue
        if q.get("field") and not loc.endswith("/" + escape(q["field"])):
            continue
        normalized = compact(text)
        start = normalized.find(target)
        if q.get("paragraph") is not None:
            paras = [compact(p) for p in re.split(r"\n\s*\n", text) if compact(p)]
            n = int(q["paragraph"])
            if not 1 <= n <= len(paras) or paras[n - 1] != target:
                continue
            start = sum(len(p) + 1 for p in paras[: n - 1])
        if start < 0:
            continue
        end = start + len(target)
        line1 = line2 = 1
        offset = 0
        for num, line in enumerate(text.splitlines(), 1):
            s = compact(line)
            if not s:
                continue
            if offset <= start:
                line1 = num
            if offset + len(s) >= end:
                line2 = num
                break
            offset += len(s) + 1
        return dict(
            quote=target,
            locator=f"{loc}:L{line1}-L{line2}",
            span=[start, end],
            repeated=normalized.count(target) > 1,
        )
    return None


def readback(rows, root, docs):
    """Resolve each final pointer afresh, not through the joined metadata view."""
    tables, errors = {}, []
    for row in rows:
        for hit in row["evidence"]:
            try:
                where, lines = hit["locator"].rsplit(":L", 1)
                if "#/" in where:
                    file, pointer = where.split("#/", 1)
                    if file not in tables:
                        text = (root / file).read_text(encoding="utf-8-sig")
                        ext = Path(file).suffix.lower()
                        if ext == ".jsonl":
                            tables[file] = [json.loads(v) for v in text.splitlines() if v.strip()]
                        elif ext in (".csv", ".tsv"):
                            tables[file] = list(
                                csv.DictReader(
                                    io.StringIO(text), delimiter="," if ext == ".csv" else "\t"
                                )
                            )
                        else:
                            tables[file] = json.loads(text)
                    value = tables[file]
                    for raw in pointer.split("/"):
                        key = raw.replace("~1", "/").replace("~0", "~")
                        value = value[int(key)] if isinstance(value, list) else value[key]
                elif re.search(r"#p\d+$", where):
                    file, page = where.rsplit("#p", 1)
                    value = docs[file][int(page) - 1]
                else:
                    value = docs[where][0]
                a, b = hit["span"]
                first_line, last_line = map(int, lines.split("-L"))
                excerpt = compact("\n".join(value.splitlines()[first_line - 1 : last_line]))
                if hit["quote"] != compact(value)[a:b] or hit["quote"] not in excerpt:
                    errors.append(row["id"] + " bad span: " + where)
            except (IndexError, KeyError, TypeError, ValueError, AttributeError, OSError):
                errors.append(row["id"] + " unresolved: " + hit["locator"])
    return errors
