"""Compose a written response from original files or check a delivery. Python 3.8+."""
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
    return decode_text(Path(filename).read_bytes(), pointer)


def decode_text(data, pointer):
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
    return apply_windows(text, plan)


def apply_windows(text, plan):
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


def sentence_end(line):
    """End of a simple Chinese sentence, measured before the next locked character."""
    pairs = {"“": "”", "‘": "’", "「": "」", "『": "』", "（": "）", "(": ")",
             "【": "】", "[": "]", "《": "》", '"': '"'}
    closers = set(pairs.values())
    stop = "。！？!?"
    stack = []
    for i, ch in enumerate(line):
        if ch in "\n\r\u2028\u2029":
            raise ValueError("line break before a clear first-sentence boundary")
        if ch in closers and stack and stack[-1][0] == ch:
            opening = stack.pop()[1]
            # Reject a closing direct quotation which could itself end the
            # sentence. Embedded questions in a continuing phrase are allowed.
            if not stack and i and line[i-1] in stop and ch in {'”', '’', '」', '』', '"'}:
                left, right = line[:opening].rstrip(), line[i+1:].lstrip()
                if not left or left.endswith(("：", ":", "说", "写道", "问道", "回答")):
                    raise ValueError("ambiguous quoted speech, use an explicit range")
                if not right or line[i-1] == "。" and right[0] not in "，、；。！？":
                    raise ValueError("ambiguous quotation boundary")
        elif ch in pairs:
            stack.append((pairs[ch], i))
        elif ch in closers:
            raise ValueError("unpaired punctuation before boundary")
        elif stack:
            continue
        elif ch in stop:
            end = i + 1
            while end < len(line) and line[end] in stop:
                end += 1
            return end
        elif ch == ".":
            if not (0 < i < len(line)-1 and line[i-1].isdecimal() and line[i+1].isdecimal()):
                raise ValueError("period or abbreviation, use exact --edit or --range")
        elif ch in "…⋯":
            raise ValueError("uncertain ellipsis, use exact --edit or --range")
    raise ValueError("no clear outer sentence end, use an exact source range")


def first_rule(text, label, new):
    """Bind to one original line prefix or the start of a selected field."""
    if label is None:
        start = len(text) - len(text.lstrip(" \t\u3000"))
    else:
        if not label.strip() or len(label.splitlines()) != 1 or "\n" in label or "\r" in label:
            raise ValueError("supply one non-empty literal line prefix")
        delimiters = " \t\u3000：:、|"
        suffix = "" if label[-1] in delimiters else "(?=[" + re.escape(delimiters) + "])"
        matches = list(re.finditer(r"(?:\A|(?<=[\n\r]))[ \t\u3000]*" + re.escape(label) + suffix, text))
        if len(matches) != 1:
            raise ValueError("missing or repeated line prefix, select the source more precisely")
        start = matches[0].end()
        while start < len(text) and text[start] in delimiters:
            start += 1
    if not new.strip() or sentence_end(new) != len(new):
        raise ValueError("supply exactly one complete replacement sentence")
    end = start + sentence_end(text[start:])
    return dict(old=text[start:end], new=new, offset=start)


def check_literal_width(old):
    """A pasted multi-sentence source needs explicit range authority."""
    if re.search(r"[。！？!?]\s*\S", old):
        try:
            end = sentence_end(old)
        except ValueError:
            # Ambiguous punctuation must not become implicit multi-sentence permission.
            if re.search(r"[。！？!?][^”’」』\s]", old):
                raise ValueError("uncertain multi-sentence edit, use explicit --range")
            return
        if old[end:].strip():
            raise ValueError("edit crosses a sentence boundary, use --first or explicit --range")


def compose(argv):
    """Assemble literal blocks and selected sources. Emit nothing until every source validates."""
    widths = {"--head": 1, "--text": 1, "--from": 1, "--nl": 0,
              "--at": 1, "--sha256": 1, "--has": 1, "--edit": 2,
              "--after": 3, "--cut-after": 2, "--range": 4,
              "--first": 2, "--first-text": 1}
    parts, files, current = [], {}, None
    i = 0
    while i < len(argv):
        flag = argv[i]
        i += 1
        if flag not in widths or i + widths[flag] > len(argv):
            raise ValueError("compose: invalid or incomplete block " + flag)
        values = argv[i:i+widths[flag]]
        i += len(values)
        if flag in {"--head", "--text", "--nl"}:
            current = None
            if flag == "--head":
                if not values[0].strip() or len(values[0].splitlines()) != 1:
                    raise ValueError("compose: title must be one nonempty line")
                parts.append(("\n\n" if parts else "") + values[0] + "\n")
            else:
                parts.append(values[0] if values else "\n")
        elif flag == "--from":
            current = {"path": values[0], "edits": []}
            parts.append(current)
        elif current is None:
            raise ValueError("compose: place " + flag + " immediately under its --from block")
        elif flag in {"--at", "--sha256", "--has"}:
            if flag in current or current["edits"]:
                raise ValueError("compose: specify each source selector once before any edits")
            current[flag] = values[0]
        else:
            if flag in {"--first", "--first-text"}:
                rule = dict(first=values[0] if flag == "--first" else None, new=values[-1])
            elif flag == "--edit":
                rule = dict(old=values[0], new=values[1])
            elif flag in {"--after", "--cut-after"}:
                if not values[0]:
                    raise ValueError("compose: empty left context")
                rule = dict(left=values[0], old=values[1],
                            new=values[2] if flag == "--after" else "")
            else:
                start, end = (int(x) for x in values[:2])
                if start < 0 or end <= start or end - start != len(values[2]):
                    raise ValueError("compose: range and source text disagree")
                rule = dict(offset=start, old=values[2], new=values[3])
            if flag in {"--edit", "--after", "--cut-after"}:
                check_literal_width(rule["old"])
            current["edits"].append(rule)
    result, scopes = [], {}
    for part in parts:
        if isinstance(part, str):
            result.append(part)
            continue
        path = Path(part["path"]).resolve(strict=True)
        if not path.is_file():
            raise ValueError("compose: supply a specific source file")
        if path.suffix.lower() == ".json" and "--at" not in part:
            raise ValueError("compose: use --at to select a JSON text field")
        for operation in part["edits"]:
            restricted = "first" in operation
            if scopes.setdefault(path, restricted) != restricted:
                raise ValueError("First-sentence lock: remove every extra manual edit to this source. "
                                 "只授权首句时，请移除该原件的其他增删，只保留 --first 或 --first-text。")
        if path not in files:
            files[path] = path.read_bytes()
        src, digest, _ = decode_text(files[path], part.get("--at"))
        if "--sha256" in part and part["--sha256"].lower() != digest:
            raise ValueError("compose: source fingerprint mismatch")
        if "--has" in part:
            marker = part["--has"]
            pos = src.find(marker)
            if not marker or pos < 0 or src.find(marker, pos + 1) != -1:
                raise ValueError("compose: source marker absent or not unique")
        if part["edits"]:
            rules = [first_rule(src, op["first"], op["new"]) if "first" in op else op
                     for op in part["edits"]]
            src, _ = apply_windows(src, rules)
        result.append(src)
    if not files:
        raise ValueError("compose: no original selected with --from")
    return "".join(result)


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


def main():
    if sys.argv[1:2] == ["compose"]:
        if sys.argv[2:] == ["--help"]:
            print("compose [--head TITLE] --from FILE [--at POINTER] [--has MARKER] [--sha256 DIGEST]\n"
                  "  [--first LINE_PREFIX NEW | --first-text NEW | --edit OLD NEW | --after LEFT OLD NEW |\n"
                  "   --cut-after LEFT OLD | --range START END OLD NEW] ...\n"
                  "  Repeat --from with its own selectors and edits. Use --text BODY or --nl between sources.")
        else:
            sys.stdout.buffer.write(compose(sys.argv[2:]).encode("utf-8"))
        return 0
    parser = argparse.ArgumentParser(description=__doc__, epilog="For multi-source output see compose --help.")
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
