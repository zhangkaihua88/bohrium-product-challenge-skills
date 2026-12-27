"""Read-only checks for a selected source and a delivered text. Python 3.8+."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata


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



def edit_windows(text, planfile):
    """Resolve all windows against the same untouched string. Never chain replacements."""
    plan = json.loads(Path(planfile).read_bytes().decode("utf-8-sig"),
                      object_pairs_hook=unique_keys, parse_constant=invalid_constant)
    if not isinstance(plan, list) or not plan:
        raise ValueError("edits must be a non-empty JSON array")
    windows = []
    for number, rule in enumerate(plan, 1):
        prefix = "edit %d: " % number
        if not isinstance(rule, dict) or set(rule) - {"old", "new", "left", "right", "offset"}:
            raise ValueError(prefix + "bad keys")
        old, new = rule.get("old"), rule.get("new")
        left, right = rule.get("left", ""), rule.get("right", "")
        if not all(isinstance(x, str) for x in (old, new, left, right)) or not old:
            raise ValueError(prefix + "old/new and literal context must be strings, old nonempty")
        if "offset" in rule:
            start = rule["offset"]
            if (type(start) is not int or start < len(left)
                    or not text.startswith(left + old + right, start - len(left))):
                raise ValueError(prefix + "anchor or offset mismatch")
        else:
            anchor = left + old + right
            first = text.find(anchor)
            if first < 0 or text.find(anchor, first + 1) != -1:
                raise ValueError(prefix + "missing or repeated anchor, narrow context or specify offset")
            start = first + len(left)
        windows.append((start, start + len(old), new))
    pos, parts, spans = 0, [], []
    for start, stop, new in sorted(windows):
        if start < pos:
            raise ValueError("overlapping edit spans")
        parts.extend([text[pos:start], new])
        spans.append([start, stop])
        pos = stop
    parts.append(text[pos:])
    return "".join(parts), spans


def mismatch(a, b):
    return next((i for i, (x, y) in enumerate(zip(a, b)) if x != y),
                None if len(a) == len(b) else min(len(a), len(b)))


# Inspect the assignment of quantities within each physical unit in addition
# to the count of numeric literals. Order differences are review hints only.
UNITS = {
    "h":"h", "hr":"h", "hrs":"h", "hour":"h", "hours":"h", "小时":"h",
    "min":"min", "mins":"min", "minute":"min", "minutes":"min", "分钟":"min",
    "秒":"s", "second":"s", "seconds":"s", "天":"d", "day":"d", "days":"d",
    "毫米":"mm", "厘米":"cm", "米":"m", "微米":"μm", "纳米":"nm", "千克":"kg",
    "摄氏度":"°C", "毫升":"mL", "毫克":"mg", "克":"g", "个百分点":"pp",
    "percentage points":"pp", "percent":"%", "per cent":"%"
}
for unit in ("%", "‰", "°C", "°F", "K", "s", "ms", "μs", "ns", "d", "Pa", "kPa",
             "MPa", "GPa", "m", "cm", "mm", "nm", "μm", "km", "V", "mV", "A",
             "mA", "μA", "Hz", "kHz", "MHz", "GHz", "mL", "μL", "L", "mg", "g",
             "kg", "μg", "ng", "mol", "mmol", "μmol", "mM", "μM", "ppm"):
    UNITS[unit] = unit
TOKEN = re.compile(
    r"(?:(?P<op><=|>=|[<>=≤≥±])\s*)?(?P<n>[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?)"
    r"(?:\s*(?P<u>" + "|".join(map(re.escape, sorted(UNITS, key=len, reverse=True)))
    + r")(?![a-zA-Zμ]))?"
)


def quantities(text):
    norm = unicodedata.normalize("NFKC", text).replace("−", "-")
    norm = re.sub(r"(?<=\d)[–—-](?=\d)", " to ", norm)
    norm = re.sub(r"°\s+([CF])", r"°\1", norm)
    for m in TOKEN.finditer(norm):
        op = m["op"] or ""
        yield (m["n"], UNITS.get(m["u"], ""), {">=":"≥", "<=":"≤"}.get(op, op))


def whole_rows(text):
    """Recognize fully moved records, each with one value per distinct unit."""
    rows = []
    for sentence in re.split(r"[。；;!\n]|\.(?=\s|$)", text):
        fields = list(quantities(sentence))
        if not fields:
            continue
        if len(fields) < 2 or len({q[1] for q in fields}) != len(fields):
            return None
        rows.append(tuple(sorted(fields)))
    return Counter(rows) if len(rows) > 1 else None


def compare_numbers(source, actual, report):
    a, b = list(quantities(source)), list(quantities(actual))
    def symbol(q):
        n, unit, op = q
        return op + n + (unit if unit in ("%", "‰") else "")
    x, y = Counter(map(symbol, a)), Counter(map(symbol, b))
    flags = report["flags"]
    report.update(source_only=dict(x-y), delivery_only=dict(y-x), manual_semantic_review=True)
    if x != y:
        flags.append("inspect_numeric_literals")
    if Counter(a) != Counter(b):
        if x == y:
            flags.append("inspect_units")
        report["quantity_changes"] = {"source": list((Counter(a)-Counter(b)).elements())[:5],
                                      "delivery": list((Counter(b)-Counter(a)).elements())[:5]}
        return
    def grouped(items):
        by_unit = {}
        for n, unit, op in items:
            by_unit.setdefault(unit, []).append(op+n)
        return by_unit
    left, right = grouped(a), grouped(b)
    shifts = []
    for unit, before in left.items():
        for j, (u, v) in enumerate(zip(before, right[unit]), 1):
            if u != v:
                shifts.append({"unit":unit, "position":j, "source":u, "delivery":v})
                break
    if shifts:
        rows = whole_rows(source)
        if rows and rows == whole_rows(actual):
            report["whole_records_reordered"] = True
            return
        flags.append("inspect_assignment_order")
        report["first_reordering_by_unit"] = shifts[:5]


def outer_shape(text):
    """Classify external framing, not the claims inside a translation."""
    t = text.strip()
    if len(t) >= 2 and (t[0],t[-1]) in {('"','"'),('“','”'),('「','」'),('«','»')}:
        return 'quotation'
    if (t.startswith('~~~') and t.endswith('~~~')) or (t.startswith(chr(96)*3) and t.endswith(chr(96)*3)):
        return 'code_fence'
    if re.match(r'^(?:#{1,6}|>)\s+\S',t):
        return 'markdown'
    if len(t)>=2 and t[0] in '{[' and t[-1] in '}]':
        try:
            if isinstance(json.loads(t), (dict,list)):
                return 'container'
        except (RecursionError, ValueError):
            pass
    # Only match at the outer boundary. Ordinary use of these terms is permitted.
    if re.match(r'^(?:(?:here(?: is|[’\x27]s)\s+(?:(?:the|your)\s+)?)?'
                r'(?:(?:faithful|english|chinese|full|complete|literal|requested)\s+){0,3}translation'
                r'|(?:以下(?:是|为)|这是)?(?:完整|忠实|英文|中文|原文|参考|核对|最终)*译文)'
                r'\s*[:：]\s*\S',t,re.I):
        return 'preface'
    return None


def extra_frame(source, actual):
    src, dst = outer_shape(source), outer_shape(actual)
    if dst and dst != src:
        return dst
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["read", "patch", "check", "review"])
    parser.add_argument("source")
    parser.add_argument("delivery", nargs="?")
    parser.add_argument("--at", help="JSON pointer to the source text")
    parser.add_argument("--to", help="JSON pointer to the delivered text")
    parser.add_argument("--sha256", help="expected whole source file digest")
    parser.add_argument("--edit", nargs=2, metavar=("OLD", "NEW"), help="single literal replacement")
    parser.add_argument("--edits", help="JSON array of disjoint literal edits, anchored in the same source")
    parser.add_argument("--offset", type=int, help="source character offset of OLD, counting from zero")
    parser.add_argument("--keep", action="append", default=[], help="required delivered literal, repeatable")
    parser.add_argument("--one", action="store_true", help="require a single line, also review newly added wrappers for translations")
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
    if a.edits and (a.edit or a.offset is not None or a.mode not in {"patch", "check"}):
        parser.error("--edits is for patch/check only, without --edit or --offset")
    if a.mode == "patch" and not (a.edit or a.edits):
        parser.error("patch requires --edit OLD NEW or --edits FILE")
    if (a.edit and a.mode not in {"patch", "check"}) or (a.offset is not None and not a.edit):
        parser.error("use --edit [and --offset] with patch or check")
    source, sha, source_rest = get_text(a.source, a.at)
    if a.sha256 and a.sha256.lower() != sha:
        raise ValueError("source fingerprint mismatch")
    expected, region = replace_span(source, *a.edit, a.offset) if a.edit else (source, None)
    if a.edits:
        expected, region = edit_windows(source, a.edits)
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
        report["edit_spans" if a.edits else "edit_span"] = region
        report["first_difference"] = diff
        if diff is not None:
            flags.append("text_mismatch")
    else:
        compare_numbers(source, actual, report)
    if a.lock_rest and source_rest != delivery_rest:
        flags.append("changed_other_fields")
    if not actual.strip():
        flags.append("empty_delivery")
    if a.one and (not actual.strip() or len(actual.splitlines()) != 1):
        flags.append("not_single_line")
    elif a.one and a.mode == "review":
        frame = extra_frame(source, actual)
        if frame:
            report["added_frame"] = frame
            flags.append("inspect_response_boundary")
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
