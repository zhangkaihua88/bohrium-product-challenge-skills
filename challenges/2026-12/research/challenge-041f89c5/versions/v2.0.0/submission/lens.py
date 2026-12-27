"""Locate the text of a bounded proposal review and reread its finished JSON.
Python 3.9+. No network. The CLI never decides whether a claim is true.
"""
import argparse
import csv
import hashlib
import io
import math
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path


def unique(items):
    row = {}
    for key, value in items:
        if key in row:
            raise ValueError("duplicate JSON key: " + key)
        row[key] = value
    return row


def bad(value):
    raise ValueError("invalid JSON number: " + value)


def as_float(token):
    x = float(token)
    return x if math.isfinite(x) else bad(token)


def parse(s):
    return json.loads(s, object_pairs_hook=unique, parse_constant=bad, parse_float=as_float)


def load(path):
    return parse(Path(path).read_text(encoding="utf-8-sig"))


def emit(value):
    print(json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False))


def flat(x, loc, numbers=None):
    """Return exact string leaves, with RFC 6901 escaping. Do not normalize evidence."""
    if isinstance(x, str):
        if x.strip():
            yield loc, x
    elif isinstance(x, dict):
        for k, value in x.items():
            yield from flat(value, loc + "/" + k.replace("~", "~0").replace("/", "~1"), numbers)
    elif isinstance(x, list):
        for i, value in enumerate(x):
            yield from flat(value, loc + "/" + str(i), numbers)
    elif numbers is not None and type(x) in (int, float, bool):
        numbers[loc] = x


def pages(path):
    try:
        import pymupdf
        with pymupdf.open(path) as doc:
            if doc.needs_pass:
                raise ValueError("PDF permission or password needed")
            return [p.get_text() for p in doc], "pymupdf"
    except Exception as exc:
        exe = shutil.which("pdftotext")
        if not exe:
            raise ValueError("PDF text failed and pdftotext unavailable: " + str(exc))
        p = subprocess.run([exe, "-layout", "-enc", "UTF-8", str(path.resolve()), "-"],
                           capture_output=True, timeout=75, check=True)
        text = p.stdout.decode("utf8").split("\f")
        if text and text[-1] == "":
            text.pop()
        return text, "pdftotext"


def collect(root):
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("input must be a directory")
    book = {"files": {}, "text": {}, "numbers": {}, "warnings": []}
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root).as_posix()
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            book["warnings"].append(name + ": skipped link")
            continue
        if not path.is_file():
            continue
        info = book["files"][name] = {}
        try:
            data = path.read_bytes()
            info["sha256"] = hashlib.sha256(data).hexdigest()
            suffix = path.suffix.lower()
            rows = {}
            if suffix == ".pdf":
                parts, info["reader"] = pages(path)
                for i, text in enumerate(parts, 1):
                    loc = name + "#p" + str(i)
                    if len(text.strip()) < 20:
                        book["warnings"].append(loc + ": sparse page, inspect image")
                    rows[loc] = text
            else:
                txt = data.decode("utf-8-sig")
                if suffix == ".json":
                    rows.update(flat(parse(txt), name + "#", book["numbers"]))
                elif suffix in (".jsonl", ".ndjson"):
                    for i, line in enumerate(txt.splitlines(), 1):
                        if not line.strip():
                            continue
                        loc = name + "#L" + str(i)
                        try:
                            rows.update(flat(parse(line), loc, book["numbers"]))
                        except ValueError as exc:
                            book["warnings"].append(loc + ": invalid line, " + str(exc))
                elif suffix in (".csv", ".tsv"):
                    reader = csv.reader(io.StringIO(txt), delimiter="\t" if suffix == ".tsv" else ",", strict=True)
                    for i, row in enumerate(reader, 1):
                        rows.update(flat(row, name + "#R" + str(i)))
                elif suffix in (".md", ".txt", ".rst", ".xml", ".html", ".htm", ".bib", ".yaml", ".yml"):
                    for i, line in enumerate(txt.splitlines(), 1):
                        if line.strip():
                            rows[name + "#L" + str(i)] = line
                else:
                    raise ValueError("unsupported, read original with a suitable tool")
            info["spans"] = len(rows)
            if not any(v.strip() for v in rows.values()):
                book["warnings"].append(name + ": no text, verify original")
            book["text"].update(rows)
        except (OSError, ValueError, csv.Error, subprocess.SubprocessError) as exc:
            book["warnings"].append(name + ": " + str(exc)[:240])
    if not book["files"]:
        book["warnings"].append("no readable files")
    return book


def hits(book, quote, prefix=""):
    if not isinstance(quote, str) or not quote.strip():
        return []
    return [k for k, v in book["text"].items() if k.startswith(prefix) and quote in v]


def pin(book, quote, prefix=""):
    locs = hits(book, quote, prefix)
    if len(locs) != 1:
        raise ValueError("expected one exact location, found %d: %s" % (len(locs), locs[:6]))
    return {"loc": locs[0], "quote": quote}


def contract_fields(contract):
    if isinstance(contract, dict):
        for key in ("required", "required_fields", "required_keys"):
            if isinstance(contract.get(key), list):
                return contract_fields(contract[key])
    elif isinstance(contract, list):
        keys = []
        for x in contract:
            k = x if isinstance(x, str) else x.get("name", x.get("field")) if isinstance(x, dict) else None
            if isinstance(k, str) and re.fullmatch(r"[\w.-]+", k):
                keys.append(k)
        return list(dict.fromkeys(keys))
    return []


def owner(row):
    for key in ("source_id", "sid", "source"):
        value = row.get(key)
        if type(value) in (int, str) and str(value).strip():
            return str(value)
    return None


def walk(x, loc="$", source=None):
    if isinstance(x, dict):
        source = owner(x) or source
        yield loc, x, source
        for key, value in x.items():
            yield from walk(value, loc + "/" + key, source)
    elif isinstance(x, list):
        for i, value in enumerate(x):
            yield from walk(value, loc + "/" + str(i), source)


QKEYS = {"quote", "exact_quote", "excerpt", "verbatim", "source_quote", "evidence_quote", "原文", "引文"}


def source_at(book, location):
    """Follow the closest declared source up through nested results and paragraphs."""
    base, mark, ptr = location.partition("#")
    if mark:
        while "/" in ptr:
            ptr = ptr.rsplit("/", 1)[0]
            for key in ("source_id", "sid", "source"):
                path = base + "#" + ptr + "/" + key
                sid = book["text"].get(path, book.get("numbers", {}).get(path))
                if type(sid) in (str, int):
                    return str(sid)
    return None


def records(rows):
    """Recognize explicit record/source pairs only. Ignore unrelated identifiers."""
    out = {}
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict):
                rid = row.get("rid", row.get("record_id"))
                sid = row.get("source_id", row.get("source"))
                if isinstance(rid, (str, int)) and isinstance(sid, (str, int)):
                    out.setdefault(rid, []).append(sid)
    return out


def declared(value, spec, errors, at="$"):
    """Check explicit JSON Schema primitives only. Descriptive prose stays human-reviewed."""
    if not isinstance(spec, dict):
        return
    kind = spec.get("type")
    kinds = {"object": dict, "array": list, "string": str, "integer": int,
             "number": (int, float), "boolean": bool, "null": type(None)}
    if isinstance(kind, str) and kind in kinds:
        if not isinstance(value, kinds[kind]) or (isinstance(value, bool) and kind in ("number", "integer")):
            errors.append(at + " expected " + kind)
    if isinstance(spec.get("enum"), list) and not any(
            type(v) == type(value) and v == value for v in spec["enum"]):
        errors.append(at + " outside declared enum")
    if isinstance(value, dict):
        fields = spec.get("properties", {})
        enums = spec.get("enums", {})
        if at != "$":
            for key in contract_fields(spec):
                if key not in value:
                    errors.append(at + " missing " + key)
        for key, item in value.items():
            if isinstance(fields, dict) and key in fields:
                declared(item, fields[key], errors, at + "/" + key)
            if isinstance(enums, dict) and key in enums:
                declared(item, {"enum": enums[key]}, errors, at + "/" + key)
    elif isinstance(value, list) and isinstance(spec.get("items"), dict):
        for i, item in enumerate(value):
            declared(item, spec["items"], errors, at + "/" + str(i))


def source_files(case, files):
    paths = {}
    for group in ("sources", "records"):
        values = case.get(group)
        if not isinstance(values, list):
            continue
        for row in values:
            if not isinstance(row, dict):
                continue
            sid = owner(row)
            if not isinstance(sid, str):
                continue
            for field in ("file", "path", "file_path", "source_path"):
                filename = row.get(field)
                if isinstance(filename, str) and filename in files:
                    paths.setdefault(sid, set()).add(filename)
    return paths


def audit(case, result, book):
    errors, notes = [], list(book["warnings"])
    if not isinstance(result, dict):
        raise ValueError("result must be an object")
    if "case_id" not in case or type(case.get("case_id")) is not type(result.get("case_id")) or case["case_id"] != result.get("case_id"):
        errors.append("missing or different case_id")
    keys = contract_fields(case.get("output_contract"))
    if not keys:
        notes.append("no explicit top-level required list found, check case manually")
    for key in keys:
        if key not in result:
            errors.append("missing key " + key)
        elif result[key] is None or result[key] in ("", [], {}):
            notes.append("inspect empty field " + key)
    declared(result, case.get("output_contract"), errors)
    paths = source_files(case, book["files"])
    given = records(case.get("records"))
    checked_pairing = False
    if given:
        for field in ("ledger", "evidence_matrix", "records", "evidence"):
            observed = records(result.get(field))
            if not observed:
                continue
            checked_pairing = True
            for rid, refs in observed.items():
                if rid not in given or any(r not in given[rid] for r in refs):
                    errors.append(f"{field}: inspect record/source pairing of {rid}")
                elif len(given[rid]) != len(refs):
                    notes.append(f"{field}: check multiplicity of {rid}")
            missing = [rid for rid in given if rid not in observed]
            if missing:
                notes.append(f"{field}: no explicit pairing for {missing}")
    if given and not checked_pairing:
        notes.append(f"check all original record/source pairs manually ({len(given)} IDs)")
    count, bound = 0, 0
    for loc, row, source in walk(result):
        for key, phrase in row.items():
            if key.lower() not in QKEYS or not isinstance(phrase, str):
                continue
            count += 1
            ref = row.get("loc")
            # A row locator is sufficient if exactly one of its descendants contains the quote.
            if isinstance(ref, str) and "#" in ref and ref not in book["text"]:
                children = hits(book, phrase, ref.rstrip("/") + "/")
                if len(children) == 1:
                    ref = children[0]
            pinned = isinstance(ref, str) and ref in book["text"]
            if pinned:
                found = [ref] if phrase.strip() and phrase in book["text"][ref] else []
            else:
                if isinstance(ref, str) and "#" in ref:
                    errors.append(loc + "/" + key + ": unknown index location " + ref)
                found = hits(book, phrase)
            if not found:
                errors.append(loc + "/" + key + ": quote not matched, inspect original")
                continue
            if source is not None:
                found = [f for f in found if source_at(book, f) in (None, source)
                         and (source not in paths or f.split("#")[0] in paths[source])]
                if pinned and found and source not in paths and source_at(book, ref) is None:
                    if ref.rsplit("/", 1)[-1] != source:
                        notes.append(loc + ": manually confirm source " + source + " → " + ref)
            if not found:
                errors.append(loc + "/" + key + ": quote belongs to another source")
            elif pinned:
                bound += 1
            else:
                at = row.get("at")
                if isinstance(at, str) and re.fullmatch(r"[\w-]+", at):
                    if not any(f.endswith("/" + at) for f in found):
                        notes.append(loc + ": check at=" + at)
                notes.append(loc + "/" + key + " check source manually: " + ", ".join(found[:3]))
    if not count:
        notes.append("no recognized exact quote fields, check source links manually")
    return {"required_seen_in_contract": keys, "quote_fields": count, "bound_to_loc": bound,
            "issues": errors, "manual_review": notes}


def preview(book, words=(), limit=12500):
    """Budgeted source-balanced reading. Full exact spans stay in the local index."""
    groups = {}
    terms = [w.lower() for w in words if w]
    used = 0
    for loc, value in list(book["text"].items()) + list(book.get("numbers", {}).items()):
        text = str(value)
        lower = text.lower()
        positions = [lower.find(t) for t in terms if t in lower]
        if terms and not positions:
            continue
        center = min(positions, default=0)
        file = loc.partition("#")[0]
        src = source_at(book, loc) or ""
        # One turn per source before any one source gets a second turn.
        groups.setdefault((file, src), []).append((len(positions), center, loc, value))
        used += len(loc) + len(text) + 9
    if not groups:
        emit({"matching_spans": 0, "scope": "indexed fields only"})
        return
    if used <= limit:
        for group in groups.values():
            for _, _, loc, value in group:
                emit([loc, value])
        return
    emit({"partial_view": True, "message": "Use find on the work index and read the surrounding original."})
    for group in groups.values():
        group.sort(key=lambda item: -item[0])
    total = 0
    width = max(100, min(440, limit // (len(groups) * 2)))
    i = 0
    while any(i < len(group) for group in groups.values()):
        for group in groups.values():
            if i >= len(group):
                continue
            _, center, loc, value = group[i]
            if isinstance(value, str) and len(value) > width:
                start = max(0, min(center-width//3, len(value)-width))
                row = [loc, value[start:start+width], {"start": start, "full_length": len(value)}]
            else:
                row = [loc, value]
            total += len(json.dumps(row, ensure_ascii=False))
            if total > limit:
                return
            emit(row)
        i += 1


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="op", required=True)
    for name in ("scan", "check"):
        s = sub.add_parser(name)
        s.add_argument("input", type=Path)
        s.add_argument("path", type=Path, help="new working index for scan, existing result for check")
    s = sub.add_parser("find", help="find literal terms in a saved index, by source")
    s.add_argument("index", type=Path)
    s.add_argument("terms", nargs="+")
    a = p.parse_args()
    if a.op == "find":
        preview(load(a.index), a.terms)
        return 0
    root, dest = a.input.resolve(strict=True), a.path.resolve()
    book = collect(root)
    if a.op == "check":
        result = audit(load(root / "case.json"), load(dest), book)
        emit(result)
        return 1 if result["issues"] else 0
    if dest.is_relative_to(root) or dest.exists():
        raise ValueError("use a fresh index outside input")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("x", encoding="utf8") as f:
        json.dump(book, f, ensure_ascii=False, indent=1)
    emit({"files": list(book["files"]), "warnings": book["warnings"], "index": str(a.path)})
    preview(book)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(cli())
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        emit({"error": str(exc)[:320]})
        sys.exit(2)
