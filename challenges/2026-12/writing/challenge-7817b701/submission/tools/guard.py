"""Read-only checks for a selected source and a delivered text. Python 3.8+."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys


def unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate JSON key: " + key)
        obj[key] = value
    return obj


def invalid_constant(x):
    raise ValueError("invalid JSON numeric constant: " + x)


def get_text(filename, pointer=None):
    """Decode raw UTF-8 without universal newline conversion. Optional JSON pointer."""
    data = Path(filename).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if pointer is None:
        return data.decode("utf-8-sig"), digest, None
    x = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_keys,
                   parse_constant=invalid_constant)
    tree = x
    if pointer and not pointer.startswith("/"):
        raise ValueError("use a JSON pointer starting with /")
    for p in pointer.split("/")[1:]:
        if re.search(r"~(?![01])", p):
            raise ValueError("invalid pointer escape")
        key = p.replace("~1", "/").replace("~0", "~")
        parent = x
        if isinstance(x, dict) and key in x:
            x = x[key]
        elif isinstance(x, list) and re.fullmatch(r"0|[1-9][0-9]*", key) and int(key) < len(x):
            key = int(key)
            x = x[key]
        else:
            raise ValueError("pointer not found: " + pointer)
    if not isinstance(x, str):
        raise ValueError("select one text field")
    x.encode("utf-8")
    # Mask only the selected string, then compare the ordered sibling content.
    if pointer:
        parent[key] = None
    return x, digest, json.dumps(tree, ensure_ascii=False, allow_nan=False) if pointer else None


def replace_span(text, old, new, offset=None):
    """Change a single literal only after binding to the authorized location."""
    if not old:
        raise ValueError("empty edit anchor")
    if offset is None:
        offset = text.find(old)
        if offset < 0 or text.find(old, offset + 1) != -1:
            raise ValueError("anchor absent or repeated, check source and --offset")
    if offset < 0 or not text.startswith(old, offset):
        raise ValueError("anchor mismatch at supplied offset")
    return text[:offset] + new + text[offset + len(old):], [offset, offset + len(old)]


def mismatch(a, b):
    return next((i for i, (x, y) in enumerate(zip(a, b)) if x != y),
                None if len(a) == len(b) else min(len(a), len(b)))


def literals(text):
    return Counter(re.findall(r"[+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+−-]?\d+)?[%‰]?", text))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["read", "patch", "check", "review"])
    parser.add_argument("source")
    parser.add_argument("delivery", nargs="?")
    parser.add_argument("--at", help="JSON pointer to the source text")
    parser.add_argument("--to", help="JSON pointer to the delivered text")
    parser.add_argument("--sha256", help="expected whole source file digest")
    parser.add_argument("--edit", nargs=2, metavar=("OLD", "NEW"), help="single literal replacement")
    parser.add_argument("--offset", type=int, help="source character offset of OLD, counting from zero")
    parser.add_argument("--keep", action="append", default=[], help="required delivered literal, repeatable")
    parser.add_argument("--one", action="store_true", help="require one non-empty line")
    parser.add_argument("--lock-rest", action="store_true", help="also protect every other JSON field and key order")
    parser.add_argument("--quiet", action="store_true", help="suppress check/review reports, retain exit status")
    a = parser.parse_args()
    compare = a.mode in {"check", "review"}
    if compare != bool(a.delivery):
        parser.error("check and review take a delivery file, read and patch do not")
    if not compare and (a.to is not None or a.keep or a.one or a.lock_rest or a.quiet):
        parser.error("--to, --keep, --one, --lock-rest and --quiet require a delivery")
    if a.lock_rest and (not a.at or a.at != a.to):
        parser.error("--lock-rest needs the same non-empty JSON pointer in --at and --to")
    if a.mode == "patch" and not a.edit:
        parser.error("patch requires --edit OLD NEW")
    if (a.edit and a.mode not in {"patch", "check"}) or (a.offset is not None and not a.edit):
        parser.error("use --edit [and --offset] with patch or check")
    source, sha, source_rest = get_text(a.source, a.at)
    if a.sha256 and a.sha256.lower() != sha:
        raise ValueError("source fingerprint mismatch")
    expected, region = replace_span(source, *a.edit, a.offset) if a.edit else (source, None)
    if not compare:
        sys.stdout.buffer.write(expected.encode("utf-8"))
        return 0
    actual, out_sha, delivery_rest = get_text(a.delivery, a.to)
    flags = []
    report = {"source_sha256": sha, "delivery_sha256": out_sha,
              "from": a.at, "to": a.to, "source_chars": len(source),
              "actual_chars": len(actual), "mode": a.mode, "flags": flags}
    if a.mode == "check":
        diff = mismatch(expected, actual)
        report.update(edit_span=region, first_difference=diff)
        if diff is not None:
            flags.append("text_mismatch")
    else:
        report["manual_semantic_review"] = True
        x, y = literals(source), literals(actual)
        report.update(source_only=dict(x-y), delivery_only=dict(y-x))
        if x != y:
            flags.append("inspect_numeric_literals")
    if a.lock_rest and source_rest != delivery_rest:
        flags.append("changed_other_fields")
    if not actual.strip():
        flags.append("empty_delivery")
    if a.one and (not actual.strip() or len(actual.splitlines()) != 1):
        flags.append("not_single_line")
    if a.keep:
        report["missing"] = [s for s in a.keep if not s or s not in actual]
        if report["missing"]:
            flags.append("missing_literal")
    if not a.quiet:
        print(json.dumps(report, ensure_ascii=False))
    return int(bool(flags))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RecursionError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
