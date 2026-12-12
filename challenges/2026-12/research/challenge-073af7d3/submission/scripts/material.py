"""Read the supplied corpus and bind each short extract to one source."""

import csv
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
    data = encode(obj)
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
    match = re.match(r"^([12]\d{3})(?:$|[-/ T.年])", str(x).strip())
    if match and 1000 <= int(match[1]) <= 2100:
        return int(match[1])


def doi(x):
    return re.sub(r"^(?:https?://(?:dx\.)?doi.org/|doi:\s*)", "", str(x or "").strip().lower()).rstrip(
        "."
    )


def find_lists(x, path, lists):
    if isinstance(x, list) and x and all(isinstance(z, dict) for z in x):
        fields = set().union(*(z.keys() for z in x[:10]))
        score = 8 * (path.split("/")[-1] in ("records", "candidates", "papers", "studies", "literature"))
        score += 4 * (path.endswith("/sources") or path.endswith("/documents"))
        score += len(
            fields & set("record_id id title year doi source_id abstract text path authors".split())
        )
        if score:
            lists[path] = (score, x)
    elif isinstance(x, dict):
        for key, value in x.items():
            if key not in {"output_contract", "example", "schema", "rubric"}:
                find_lists(value, path + "/" + key, lists)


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
                    find_lists([json.loads(s) for s in text.splitlines() if s.strip()], rel + "#", lists)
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
        if path != key and path.endswith(("/sources", "/documents", "/materials")):
            for item in records:
                identity = first(item, "source_id id doc_id")
                if identity is not None:
                    source_map[str(identity)] = item
    rows, locs, seen, titles = [], {}, {}, {}
    for i, rec in enumerate(raw_rows):
        ref = first(rec, "source_id doc_id source")
        x = {**source_map.get(str(ref), {}), **rec}
        rid = str(first(rec, "record_id id paper_id uid source_id doc_id") or f"R{i+1}")
        orig = rid
        while rid in locs:
            rid += f"~{i+1}"
        loc = f"{key}/{i}" if key else rec["path"]
        locs[rid] = (loc, x)
        path = first(
            x,
            "path file source_file file_path relative_path local_path document_path pdf_path text_path filename",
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
        dates = {
            k: year(first(x, keys))
            for k, keys in {
                "online": "online online_year published_online online_date year_online",
                "print": "print print_year published_print year_print issue_year",
                "preprint": "preprint preprint_year posted posted_date",
                "reported": "year publication_year pub_year date published publication_date issued",
            }.items()
        }
        row = dict(
            id=rid,
            title=title,
            author=first(x, "author authors first_author"),
            doi=ident,
            source_id=ref,
            file=path or loc,
            dates={k: v for k, v in dates.items() if v},
            decision="review",
            reason="",
            topics=[],
            quote="",
            fact="",
        )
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
            yield from leaves(v, path + "/" + str(k))
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from leaves(v, path + "/" + str(i))
    elif isinstance(x, str):
        yield path, x


def passages(row, docs, locs):
    name = row["file"]
    loc, x = locs[row["id"]]
    if name == loc:
        yield from leaves(x, loc)
    elif name in docs:
        for i, page in enumerate(docs[name], 1):
            yield name + (f"#p{i}" if name.lower().endswith(".pdf") else ""), page


def proof(q, row, docs, locs):
    if isinstance(q, str):
        q = {"quote": q}
    target = compact(q.get("quote", ""))
    if len(target) < 4:
        return None
    for loc, text in passages(row, docs, locs):
        if q.get("page") is not None and not loc.endswith("#p" + str(q["page"])):
            continue
        if q.get("field") and not loc.endswith("/" + q["field"]):
            continue
        normalized = compact(text)
        start = normalized.find(target)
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
