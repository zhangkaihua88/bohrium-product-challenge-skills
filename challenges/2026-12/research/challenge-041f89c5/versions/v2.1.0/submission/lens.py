"""Locate the text of a bounded proposal review and reread its finished JSON.
Python 3.9+. No network. The CLI never decides whether a claim is true.
"""
import argparse
import calendar
from datetime import date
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


IDENTIFIERS = (("source_id", "source", "sid"), ("version", "version_id", "edition"))
QKEYS = {"quote", "exact_quote", "excerpt", "verbatim", "source_quote", "evidence_quote", "原文", "引文"}


def named_id(row, names):
    return next((str(row[k]) for k in names if type(row.get(k)) in (str, int)
                 and str(row[k]).strip()), None)


def walk(x, path="$", context=(None, None)):
    if isinstance(x, dict):
        sid, edition = (named_id(x, names) for names in IDENTIFIERS)
        if sid and sid != context[0]:
            context = (sid, None)
        if context[0] and edition:
            context = (context[0], edition)
        yield path, x, context
        for k, item in x.items():
            yield from walk(item, path + "/" + k, context)
    elif isinstance(x, list):
        for i, item in enumerate(x):
            yield from walk(item, path + "/" + str(i), context)


def identity(book, ref):
    """Resolve the innermost named source and its edition, never the file's global version."""
    base, mark, ptr = ref.partition("#")
    edition = None
    if mark:
        while "/" in ptr:
            ptr = ptr.rsplit("/", 1)[0]
            prefix = base + "#" + ptr + "/"
            nearby = {k: book["text"].get(prefix + k) for names in IDENTIFIERS for k in names}
            sid = named_id(nearby, IDENTIFIERS[0])
            edition = edition or named_id(nearby, IDENTIFIERS[1])
            if sid:
                return sid, edition
    return None, None


def span(value):
    """The published year or month is an interval, not an invented day."""
    try:
        parts = str(value).split("-")
        if len(parts) == 1 and len(parts[0]) == 4:
            return date(int(value), 1, 1), date(int(value), 12, 31)
        if len(parts) == 2 and len(parts[0]) == 4:
            y, m = map(int, parts)
            return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])
        day = date.fromisoformat(str(value))
        return day, day
    except (ValueError, OverflowError):
        return None


def versions(case, cutoff=None):
    """Read explicit replacement links only. Never infer supersession from a shared title."""
    end = span(cutoff or case.get("cutoff") or case.get("as_of"))
    if not end:
        return {"review": ["Missing or ambiguous cutoff. Check the proposal or supply --as-of."]}
    end = end[-1]
    group = "sources" if isinstance(case.get("sources"), list) and case["sources"] else "records"
    entries = case.get(group, [])
    if not isinstance(entries, list):
        return {"review": ["No source list. Read the original files."]}
    revisions, warnings, retired = {}, [], {}
    for i, item in enumerate(entries):
        if not isinstance(item, dict):
            warnings.append(f"inspect {group}/{i}")
            continue
        key = named_id(item, ("rid", "record_id", "id", "source_id", "source", "sid"))
        if not key or key in revisions:
            warnings.append(f"ambiguous id at {group}/{i}")
            if key in revisions:
                revisions[key]["state"] = "review"
            continue
        when = span(item.get("date", item.get("published", item.get("year"))))
        state = "review" if not when or when[0] <= end < when[1] else (
            "outside" if when[0] > end else "in_window")
        revisions[key] = {"state": state, "when": when, "replaces": item.get("replaces"),
                          "at": f"case.json#/{group}/{i}"}
    for key, item in revisions.items():
        ref = item["replaces"]
        if ref is None or item["state"] == "outside":
            continue
        for old in (ref if isinstance(ref,list) else [ref]):
            old = str(old)
            target = revisions.get(old)
            if not target or key == old or not item["when"] or not target["when"] or (
                    item["state"] != "in_window" or target["state"] != "in_window"
                    or item["when"][0] <= target["when"][1]):
                warnings.append(f"verify replacement and dates {key} -> {old}")
                continue
            retired.setdefault(old, []).append(key)
    return {"cutoff": end.isoformat(), "entries": [
        [key, "superseded" if key in retired else row["state"], row["at"]] for key,row in revisions.items()],
        "replaced_by": retired, "review": warnings}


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
    record_versions = {}
    raw = case.get("records")
    for row in raw if isinstance(raw, list) else []:
        if isinstance(row, dict):
            rid = named_id(row, ("record_id", "rid"))
            ed = named_id(row, IDENTIFIERS[1])
            if rid and ed:
                record_versions.setdefault(rid, set()).add(ed)
    count, bound = 0, 0
    for loc, row, (source, edition) in walk(result):
        rid = named_id(row, ("record_id", "rid"))
        candidates = record_versions.get(rid, set())
        if len(candidates) == 1:
            expected = next(iter(candidates))
            if edition and edition != expected:
                errors.append(loc + ": record and edition disagree")
            edition = expected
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
            if source:
                found = [r for r in found if identity(book, r)[0] in (None, source)
                         and (source not in paths or r.partition("#")[0] in paths[source])]
                if found and edition:
                    found = [r for r in found if identity(book, r)[1] in (None, edition)]
                    if not found:
                        errors.append(loc + "/" + key + ": quote belongs to another edition")
                        continue
                    if any(identity(book, r)[1] is None for r in found):
                        notes.append(loc + ": verify edition " + edition)
                if pinned and found and source not in paths and identity(book, ref)[0] is None:
                    if ref.rsplit("/", 1)[-1] != source:
                        notes.append(loc + ": manually confirm source " + source + " at " + ref)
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
    s = sub.add_parser("versions", help="as-of check for dated sources with explicit replacement links")
    s.add_argument("case", type=Path)
    s.add_argument("--as-of", dest="cutoff")
    a = p.parse_args()
    if a.op == "versions":
        emit(versions(load(a.case), a.cutoff))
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
    emit({"files": book["files"], "warnings": book["warnings"], "index": str(a.path)})
    compact = sum(len(k) + len(v) for k, v in book["text"].items()) < 7000
    if not compact:
        emit({"partial_view": True, "note": "Read full index and nearby original passages."})
    for loc, value in list(book["text"].items())[:None if compact else 8]:
        emit([loc, value if compact else value[:100]])
    return 0


if __name__ == "__main__":
    try:
        sys.exit(cli())
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        emit({"error": str(exc)[:320]})
        sys.exit(2)
