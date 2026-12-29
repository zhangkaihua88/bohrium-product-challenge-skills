"""Pair a source with its actual translated manuscript. No prompt, network or model calls."""
import argparse
from collections import Counter
from pathlib import Path
import json
import re
import sys

from ledger import FROZEN, atoms, canonical, label_ids, save, term_pattern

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


def term_matcher(word):
    return re.compile(term_pattern(word), re.I if word.islower() and len(word) > 2 else 0)


def glossary_for(rows, terms, issues):
    """Limit a sense to physical source lines, including a single header inside a table."""
    glossary = []
    for term in terms:
        name, sep, preferred = term.partition("=")
        name, preferred = name.strip(), preferred.strip()
        if not sep or not name or not preferred:
            raise ValueError("use --term 'name=translation'")
        scope = re.search(r"@(\d+)(?:-(\d+))?$", name)
        bounds = [1, rows[-1]["locator"]["lines"][1]]
        if scope:
            bounds = [int(scope[1]), int(scope[2] or scope[1])]
            if not 1 <= bounds[0] <= bounds[1] <= rows[-1]["locator"]["lines"][1]:
                raise ValueError("use the original file's one-based line numbers in --term")
            name = name[:scope.start()]
        aliases = [s.strip() for s in name.split("|")]
        if not all(aliases):
            raise ValueError("glossary entry contains an empty spelling")
        patterns = [term_matcher(s) for s in aliases]
        check = term_matcher(preferred)
        entry = dict(source=aliases[0],aliases=aliases[1:],target=preferred,ids=[],lines=[])
        for row in rows:
            start = row["locator"]["lines"][0]
            original = row["source"].splitlines()
            target = row["translation"].splitlines()
            table = len(original)>1 and RULE.fullmatch(original[1]) is not None
            for index, line in enumerate(original):
                at = start+index
                if not bounds[0] <= at <= bounds[1]:
                    continue
                for column, piece in enumerate(cells(line) if table else [line],1):
                    if not any(p.search(piece) for p in patterns):
                        continue
                    if row["id"] not in entry["ids"]:
                        entry["ids"].append(row["id"])
                    if at not in entry["lines"]:
                        entry["lines"].append(at)
                    recipient = row["translation"]
                    if table:
                        candidates = cells(target[index]) if index < len(target) else []
                        recipient = candidates[column-1] if column <= len(candidates) else ""
                    elif scope and len(original)==len(target):
                        recipient = target[index]
                    if not check.search(recipient):
                        where = f"L{at}C{column}" if table else f"L{at}"
                        issues.append(dict(id=row["id"], check=f"{where}: check {name} → {preferred}"))
        glossary.append(entry)
    return glossary


def citation_context(text, names):
    """Pair a numeric citation with a nearby observable token, never an inferred claim."""
    seen = {}
    since = 0
    candidates = []
    for m in FROZEN.finditer(text):
        if m.lastgroup != "reference":
            candidates.append((m.start(),m.end(),canonical(m.group())))
            continue
        local = text[since:m.start()]
        boundary = max((cut.end() for cut in re.finditer(r"[。！？；;]|\.(?=\s+[A-Z])",local)),default=0)
        start = since+boundary
        near = [p for p in candidates if p[0]>=start]
        # In a labelled value the number is stable, even when the translated noun
        # follows the value instead of preceding it.
        if not near:
            for name, term in names:
                near.extend((s.start(),s.end(),term) for s in name.finditer(text,start,m.start()))
        anchor = max(near,key=lambda p:(p[1],-p[0])) if near else None
        seen.setdefault(canonical(m.group()),[]).append((m.start(),anchor))
        since = m.end()
        candidates = []
    return seen


def pair_citations(rows, glossary, issues):
    for row in rows:
        if "[" not in row["source"] and "(" not in row["source"]:
            continue
        active = [item for item in glossary if row["id"] in item["ids"]]
        left = [(term_matcher(word), t["target"]) for t in active for word in [t["source"],*t["aliases"]]]
        right = [(term_matcher(t["target"]),t["target"]) for t in active]
        a = citation_context(row["source"],left)
        b = citation_context(row["translation"],right)
        evidence = []
        for ref, entries in a.items():
            if len(entries)!=1 or len(b.get(ref,[]))!=1:
                continue
            (src_at, before), (dst_at, after) = entries[0], b[ref][0]
            line = row["locator"]["lines"][0]+row["source"][:src_at].count("\n")
            target_line = row["translation_lines"][0]+row["translation"][:dst_at].count("\n")
            detail = dict(reference=ref,source_line=line,translation_line=target_line)
            if before and after:
                detail.update(source_anchor=row["source"][before[0]:before[1]],
                              translation_anchor=row["translation"][after[0]:after[1]])
                if before[2] != after[2]:
                    issues.append(dict(id=row["id"],check=f"L{line} {ref}: check {before[2]} → {after[2]}"))
            evidence.append(detail)
        if evidence:
            row["citations"] = evidence


def align(source, translation, case_id, terms=(), reviewed=False):
    src, dst = blocks(source), blocks(translation)
    if not src:
        raise ValueError("empty original; inspect the source material")
    indices, issues = match(src, dst)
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
    glossary = glossary_for(rows,terms,issues)
    pair_citations(rows,glossary,issues)
    return dict(case_id=case_id,status="complete" if reviewed and not issues else "partial",
                paragraphs=rows,glossary=glossary,uncertainty=issues,changes=[],
                artifacts=[translation.name],semantic_readback=reviewed)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path)
    p.add_argument("translation",type=Path)
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--case-id",required=True)
    p.add_argument("--term",action="append",default=[])
    p.add_argument("--reviewed",action="store_true",help="Translator has already read the complete pair for meaning.")
    args=p.parse_args()
    try:
        if args.out.resolve() in {args.source.resolve(), args.translation.resolve()}:
            raise ValueError("output must not overwrite either manuscript")
        report = align(args.source, args.translation, args.case_id, args.term, args.reviewed)
        save(args.out, report)
        alerts = report["uncertainty"]
        print(json.dumps(dict(status=report["status"],blocks=len(report["paragraphs"]),
                              findings=len(alerts),first=alerts[:4]),ensure_ascii=False))
        return 1 if alerts else 0
    except (OSError,ValueError) as e:
        print(str(e),file=sys.stderr)
        return 2


if __name__=="__main__":
    sys.exit(main())
