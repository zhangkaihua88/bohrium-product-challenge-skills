"""Locate the text of a bounded proposal review and reread its finished JSON.
Python 3.9+. No network. The CLI never decides whether a claim is true.
"""
import argparse
from copy import deepcopy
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


def flat(x, loc):
    """Return exact string leaves, with RFC 6901 escaping. Do not normalize evidence."""
    if isinstance(x, str):
        if x.strip():
            yield loc, x
    elif isinstance(x, dict):
        for k, value in x.items():
            yield from flat(value, loc + "/" + k.replace("~", "~0").replace("/", "~1"))
    elif isinstance(x, list):
        for i, value in enumerate(x):
            yield from flat(value, loc + "/" + str(i))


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
    book = {"files": {}, "text": {}, "warnings": []}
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
                    rows.update(flat(parse(txt), name + "#"))
                elif suffix in (".jsonl", ".ndjson"):
                    for i, line in enumerate(txt.splitlines(), 1):
                        if not line.strip():
                            continue
                        loc = name + "#L" + str(i)
                        try:
                            rows.update(flat(parse(line), loc))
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


SOURCE = ("source_id", "source", "sid")


def walk(x, loc="$", inherited=None):
    if isinstance(x, dict):
        sid = next((str(x[k]) for k in SOURCE if type(x.get(k)) in (str, int)), inherited)
        yield loc, x, sid
        for key, value in x.items():
            yield from walk(value, loc + "/" + key, sid)
    elif isinstance(x, list):
        for i, value in enumerate(x):
            yield from walk(value, loc + "/" + str(i), inherited)


QKEYS = {"quote", "exact_quote", "excerpt", "verbatim", "source_quote", "evidence_quote", "原文", "引文"}


def owner(book, ref):
    file, sep, rest = ref.partition("#")
    while sep and "/" in rest:
        rest = rest.rsplit("/", 1)[0]
        for k in SOURCE:
            val = book["text"].get(file + "#" + rest + "/" + k)
            if val:
                return val
    return None


def attribution(book, paths, ref, sid):
    """Return True only with explicit provenance, None if it needs manual review."""
    if not sid:
        return None
    origin = owner(book, ref)
    if origin and sid != origin:
        return False
    filename = ref.partition("#")[0]
    if sid in paths and filename not in paths[sid]:
        return False
    if origin:
        return True
    assigned = {key for key, files in paths.items() if filename in files}
    return True if assigned == {sid} else None


def linked(case, draft, book):
    """Add loc only for uniquely grounded exact quotes. Never rewrite analyst text."""
    clean = deepcopy(draft)
    paths = source_files(case, book["files"])
    added, pending = [], []
    for path, row, sid in walk(clean):
        phrases = [v for k, v in row.items() if k.lower() in QKEYS and isinstance(v, str)]
        if not phrases or "loc" in row:
            continue
        places = [r for r in hits(book, phrases[0])
                  if attribution(book, paths, r, sid) is True
                  and all(q.strip() and q in book["text"][r] for q in phrases)]
        if len(places) != 1:
            pending.append({"field": path, "matches": len(places)})
            continue
        row["loc"] = places[0]
        added.append(path)
    return clean, added, pending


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
            sid = row.get("source_id", row.get("source", row.get("sid")))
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
    for loc, row, sid in walk(result):
        for key, phrase in row.items():
            if key.lower() not in QKEYS or not isinstance(phrase, str):
                continue
            count += 1
            ref = row.get("loc")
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
            found = [r for r in found if attribution(book, paths, r, sid) is not False]
            if found and pinned and sid and attribution(book, paths, ref, sid) is None:
                if ref.rsplit("/", 1)[-1] != sid:
                    notes.append(loc + ": manually confirm source " + sid + " at " + ref)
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


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="op", required=True)
    for name in ("scan", "check"):
        s = sub.add_parser(name)
        s.add_argument("input", type=Path)
        s.add_argument("path", type=Path, help="new working index for scan, existing result for check")
        if name == "check":
            s.add_argument("--linked", type=Path, help="write an optional new copy with exact loc fields")
    a = p.parse_args()
    root, dest = a.input.resolve(strict=True), a.path.resolve()
    book = collect(root)
    if a.op == "check":
        case, original = load(root / "case.json"), load(dest)
        if a.linked is None:
            result = audit(case, original, book)
        else:
            output = a.linked.resolve()
            if output.is_relative_to(root) or output.exists():
                raise ValueError("use a fresh output outside input")
            linked_result, added, pending = linked(case, original, book)
            result = audit(case, linked_result, book)
            result.update(added=len(added), pending=pending, written=False)
            if not result["issues"]:
                output.parent.mkdir(parents=True, exist_ok=True)
                with output.open("x", encoding="utf8") as f:
                    json.dump(linked_result, f, ensure_ascii=False, indent=2, allow_nan=False)
                result["written"] = True
        emit(result)
        return 1 if result["issues"] else 0
    if dest.is_relative_to(root) or dest.exists():
        raise ValueError("use a fresh index outside input")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("x", encoding="utf8") as f:
        json.dump(book, f, ensure_ascii=False, indent=1)
    emit({"files": book["files"], "warnings": book["warnings"], "index": str(a.path)})
    for loc, value in list(book["text"].items())[:8]:
        emit([loc, value[:100]])
    return 0


if __name__ == "__main__":
    try:
        sys.exit(cli())
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        emit({"error": str(exc)[:320]})
        sys.exit(2)
