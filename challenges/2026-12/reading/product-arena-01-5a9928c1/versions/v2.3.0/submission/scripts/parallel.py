"""Pair a source with its actual translated manuscript. No prompt, network or model calls."""
import argparse
from collections import Counter
from pathlib import Path
import json
import re
import sys

from ledger import atoms, label_ids, save, term_pattern

# Retain exact text and physical line numbers. Only a small, explicit Markdown subset is assumed.
HEAD = re.compile(r"^ {0,3}(#{1,6})[ \t]+")
NOTE = re.compile(r"^ {0,3}\[\^([^\]\s]+)\]:")
MARK = re.compile(r"\[\^[^\]\s]+\]")
OBJECT = re.compile(r"(?<![a-zA-Z0-9_])[A-Z]{1,8}[-_]?\d+[a-zA-Z]?(?![a-zA-Z0-9_])")
RULE = re.compile(r"^ *\|? *:?-+:? *(?:\| *:?-+:? *)+\|? *$")
FENCE = re.compile(r"^ {0,3}(\x60{3,}|~{3,})")
DELIM = re.compile(r"\x60[^\x60]*\x60|\\\||(\|)")


def kind(lines, i):
    s = lines[i]
    if HEAD.match(s):
        return HEAD.match(s)[1]
    if NOTE.match(s):
        return "note"
    if FENCE.match(s):
        return "code"
    if i+1 < len(lines) and "|" in s and RULE.fullmatch(lines[i+1]):
        return "table"
    return "text"


def blocks(path):
    lines = path.read_text(encoding="utf-8-sig").split("\n")
    result = []
    i = 0
    while i < len(lines):
        if not lines[i].strip():
            i += 1
            continue
        start, role = i, kind(lines, i)
        i += 1
        if role == "code":
            fence = FENCE.match(lines[start])[1]
            end = re.compile(r"^ {0,3}"+re.escape(fence[0])+"{"+str(len(fence))+r",}\s*$")
            while i < len(lines) and not end.fullmatch(lines[i]):
                i += 1
            if i == len(lines):
                raise ValueError(f"Unclosed code fence in {path.name} at line {start+1}")
            i += 1
        elif role == "table":
            i += 1
            while i < len(lines) and "|" in lines[i] and not NOTE.match(lines[i]):
                i += 1
        elif role in ("note", "text"):
            while i < len(lines) and lines[i].strip() and kind(lines, i) == "text":
                i += 1
        result.append((role, [start+1, i], "\n".join(lines[start:i])))
    return result


def cells(line):
    values = []
    start = 0
    for marker in DELIM.finditer(line):
        if marker[1]:
            values.append(line[start:marker.start()].strip())
            start = marker.end()
    values.append(line[start:].strip())
    if line.lstrip().startswith("|"):
        values = values[1:]
    if values and not values[-1]:
        values.pop()
    return values


def identity(text):
    """Objects and notes have identities independent of their numeric suffixes."""
    tags = Counter(MARK.findall(text) + OBJECT.findall(text))
    plain = MARK.sub(" ", OBJECT.sub(" ", text))
    fixed = atoms(plain)
    fixed.update(("unit", m) for m in re.findall(r"[ÅÅΩ°‰µμ]", plain))
    return fixed, tags, label_ids(text)


def key(unit):
    role, _, raw = unit
    return (role, *(tuple(sorted(items.items())) for items in identity(raw)))


def match(src, dst):
    """Anchor on unique signatures. Never silently shift the tail after a missing block."""
    left, right = list(map(key, src)), list(map(key, dst))
    a, b = Counter(left), Counter(right)
    lookup = {value: i for i, value in enumerate(right) if b[value] == 1}
    anchors = [(i, lookup[k]) for i, k in enumerate(left) if a[k] == 1 and k in lookup]
    messages = []
    if any(j >= jj for (_, j), (_, jj) in zip(anchors, anchors[1:])):
        # Retain every translation at its original position when the two counts agree.
        messages.append("crossed section or object order; check pairs at their original positions")
        anchors = []
    paired = dict(anchors)
    ends = [(-1, -1), *anchors, (len(src), len(dst))]
    for (i, j), (ii, jj) in zip(ends, ends[1:]):
        if ii-i == jj-j:
            paired.update(zip(range(i+1, ii), range(j+1, jj)))
        else:
            messages.append({"source_lines":[p[1] for p in src[i+1:ii]],
                             "translation_lines":[p[1] for p in dst[j+1:jj]],
                             "reason":"different block counts; check omissions, duplicates or paragraph breaks"})
    return paired, messages


def inspect(source, target):
    kind_a, _, left = source
    kind_b, _, right = target
    if kind_a != kind_b:
        return ["block type or heading level changed"]
    if kind_a == "code":
        return [] if left == right else ["code block changed"]
    if kind_a == "table":
        rows = [list(map(cells, text.splitlines())) for text in (left,right)]
        a, b = rows
        if list(map(len, a)) != list(map(len, b)) or not all(len(x) == len(a[0]) for x in a):
            return ["table shape changed"]
        problems = []
        for i, (x, y) in enumerate(zip(a,b)):
            if i == 1:
                if any((s.startswith(":"),s.endswith(":")) != (t.startswith(":"),t.endswith(":"))
                       for s,t in zip(x,y)):
                    problems.append("column alignment changed")
                continue
            for c, (s, t) in enumerate(zip(x,y), 1):
                if bool(s) != bool(t) or identity(s) != identity(t):
                    problems.append(f"R{1 if i==0 else i}C{c}: {s[:56]} → {t[:56]}")
        return problems
    original, translated = identity(left), identity(right)
    reasons = []
    if left.strip() == right.strip() and re.search(r"[a-zA-Z]{3,}\s+[a-zA-Z]{3,}|[\u4e00-\u9fff]{4}",left):
        reasons.append("identical prose; confirm intended scope")
    if original[0] != translated[0]:
        reasons.append("number, unit, code, formula, link or citation")
    # Clarifying a pronoun with a previously defined object is allowed in narrative prose.
    a, b = original[1], translated[1]
    lost, added = a-b, b-a
    if lost or any(MARK.fullmatch(s) for s in added):
        reasons.append("object or note: " + str(dict(a)) + " → " + str(dict(b)))
    if original[2] != translated[2]:
        reasons.append("figure, table or equation reference")
    return reasons


def term_locations(rows, words):
    """Match soft wraps but keep the original text and line coordinates intact."""
    def pattern(text):
        escaped = term_pattern(text).replace(re.escape(" "), r"\s+")
        return re.compile(escaped, re.I if text.islower() and len(text)>2 else 0)
    forms = [pattern(" ".join(w.split())) for w in words]
    for row in rows:
        raw = row["source"]
        first = row["locator"]["lines"][0]
        spans = sorted({m.span() for p in forms for m in p.finditer(raw)})
        if spans:
            lines = sorted({i for a,b in spans for i in range(first+raw.count("\n",0,a),
                                                               first+raw.count("\n",0,b)+1)})
            yield row, lines


def align(source, translation, case_id, terms=(), reviewed=False, prefix=False):
    src, dst = blocks(source), blocks(translation)
    if not src:
        raise ValueError("empty original; inspect the source material")
    indices, issues = match(src, dst)
    resume = None
    if prefix and len(dst)<len(src):
        # The caller confirms translation started at the first block. Keep every saved
        # paragraph even if all prose blocks have identical numerical signatures.
        continuous = all(i == j for i,j in indices.items())
        if continuous and all(x[0]==y[0] for x,y in zip(src,dst)):
            indices = {i:i for i in range(len(dst))}
            issues = []
            resume = dict(next_id=f"b{len(dst)+1}", source_line=src[len(dst)][1][0],
                          remaining=len(src)-len(dst))
        else:
            issues.append("Prefix is not continuous. Check the first skipped block against the original.")
    rows = []
    known = set(OBJECT.findall("\n".join(item[2] for item in src)))
    for i, unit in enumerate(src):
        role, bounds, text = unit
        item = dst[indices[i]] if i in indices else None
        row = dict(id=f"b{i+1}", locator=dict(file=source.name, lines=bounds),
                   source=text, translation=item[2] if item else "", translation_lines=item[1] if item else None)
        if item:
            differences = inspect(unit, item)
            unknown = sorted(set(OBJECT.findall(item[2])) - known)
            if unknown:
                differences.append("unknown object: " + ", ".join(unknown))
            if differences:
                issues.append(dict(id=row["id"],lines=bounds,check=differences))
        rows.append(row)
    glossary = []
    for term in terms:
        name, sep, preferred = term.partition("=")
        name, preferred = name.strip(), preferred.strip()
        if not sep or not name or not preferred:
            raise ValueError("use --term 'name=translation'")
        aliases = [s.strip() for s in name.split("|")]
        if not all(aliases):
            raise ValueError("glossary entry contains an empty spelling")
        hits = list(term_locations(rows, aliases))
        destination = term_pattern(" ".join(preferred.split())).replace(re.escape(" "), r"\s+")
        for row, lines in hits:
            if row["translation_lines"] and not re.search(destination, row["translation"]):
                issues.append(dict(id=row["id"],lines=lines,check="check preferred term "+preferred))
        glossary.append(dict(source=aliases[0],aliases=aliases[1:],target=preferred,
                             ids=[row["id"] for row,_ in hits],source_lines=[n for _,hit in hits for n in hit]))
    result = dict(case_id=case_id,status="complete" if reviewed and not issues and not resume else "partial",
                paragraphs=rows,glossary=glossary,uncertainty=issues,changes=[],
                artifacts=[translation.name],semantic_readback=reviewed and not resume)
    if resume:
        result["resume"] = resume
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path)
    p.add_argument("translation",type=Path)
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--case-id",required=True)
    p.add_argument("--term",action="append",default=[])
    p.add_argument("--prefix",action="store_true",help="Draft starts at block one, with complete blocks in order, no gaps")
    p.add_argument("--reviewed",action="store_true",help="Translator has already read the complete pair for meaning.")
    args=p.parse_args()
    try:
        if args.out.resolve() in {args.source.resolve(), args.translation.resolve()}:
            raise ValueError("output must not overwrite either manuscript")
        report = align(args.source, args.translation, args.case_id, args.term, args.reviewed, args.prefix)
        save(args.out, report)
        alerts = report["uncertainty"]
        print(json.dumps(dict(status=report["status"],blocks=len(report["paragraphs"]),
                              resume=report.get("resume"),findings=len(alerts),first=alerts[:4]),ensure_ascii=False))
        return 1 if alerts else 0
    except (OSError,ValueError) as e:
        print(str(e),file=sys.stderr)
        return 2


if __name__=="__main__":
    sys.exit(main())
