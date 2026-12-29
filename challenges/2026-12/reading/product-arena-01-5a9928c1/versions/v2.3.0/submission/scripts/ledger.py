"""A local, reviewable handoff between a research translator and deterministic checks."""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unicodedata


TOKEN = re.compile(r"⟦(\d+)⟧")
FORMULA = r"\\\[.*?\\\]|\\\(.*?\\\)|\$\$.*?\$\$|(?<!\\)\$(?:\\.|[^$\\\n])+\$"
REF = r"\[\s*\d+(?:\s*[,;–−-]\s*\d+)*\s*\]|\((?:[A-Z][\w'-]+(?: et al\.)?,?\s+)?(?:19|20)\d\d[a-z]?\)"
NUMBER = r"(?:[<>≤≥≈~]=?\s*)?[+\-−±]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+−-]?\d+)?"
UNIT_BASE = r"(?:dB(?:m|W|i|V|µV|μV)?|ppm|Å|min|h|d|[fpnumkMGµμ]?(?:mol|g|m|L|l|s|A|V|Wh|W|Hz|Pa|J|N|K|T|eV|Da|M|Ω))"
EXPONENT = r"(?:[⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+|(?:\^?[−-]|\^)\d+)"
UNIT_PART = UNIT_BASE + EXPONENT + r"?(?![A-Za-z])"
UNIT = r"(?:%|‰|°[CF]|" + UNIT_PART + r"(?:(?:[ ·⋅/]+)" + UNIT_PART + r")*)"
FROZEN = re.compile(
    r"(?P<formula>" + FORMULA + r")|(?P<reference>" + REF + r")|"
    r"(?P<code>" + chr(96) + r"[^" + chr(96) + r"\n]+" + chr(96) + r"|https?://[^\s<>()]+|10\.\d{4,9}/[-._;()/:\w]+)|"
    r"(?P<quantity>" + NUMBER + r"(?:\s*" + UNIT + r")?)", re.S)
SEMANTIC = {
    "negation": r"\b(?:not|no|neither|nor|never|without|failed to|didn['’]t|cannot|lack(?:s|ed)?|absen(?:t|ce))\b|不|未|无|非|缺乏|没有|并非|无法",
    "hedge": r"\b(?:may|might|could|perhaps|likely|possibly|suggests?|suggested|appears?|potentially|seems?)\b|或可|可能|提示|或许|似乎|倾向|有望",
    "scope": r"\b(?:only|solely|exclusively|restricted to|except|unless|limited to)\b|仅|只|限于|除非|例外|唯有|除.+外",
    "contrast": r"\b(?:although|whereas|but|however|despite|nevertheless|even though)\b|尽管|虽然|然而|而|不过|但|即使",
    "direction_up": r"\b(?:increas\w*|higher|rose|rises?|elevated|greater)\b|升高|升至|增加|提高|高于|增大|更大|上升",
    "direction_down": r"\b(?:decreas\w*|lower|fell|drops?|declin\w*|reduc\w*)\b|下降|降低|低于|降至|减少|减小|下调",
    "causal": r"\b(?:caus\w*|leads? to|led to|resulted in|due to|attribut\w* to)\b|因果|导致|引起|归因|源于|造成|由于",
    "ordering": r"\brespectively\b|分别|依次|各自",
}
LABEL = re.compile(r"(\b(?:fig(?:ure)?|table|equation|eq)\.?|图|表|式)\s*\(?(\d+[a-z]?)\)?", re.I)


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, value):
    """Do not leave a broken JSON file on disk if a write is interrupted."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as out:
        json.dump(value, out, ensure_ascii=False, indent=2)
        out.write("\n")
        staged = out.name
    os.replace(staged, path)


def fingerprint(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def indexed(rows, label):
    if not isinstance(rows, list):
        raise ValueError(f"{label} must be an ordered JSON list")
    result = {}
    for row in rows:
        if not isinstance(row, dict) or type(row.get("id")) not in (str, int) or not str(row["id"]).strip():
            raise ValueError(f"{label} requires string or integer IDs")
        key = str(row["id"])
        if key in result:
            raise ValueError(f"duplicate {label} id {key}")
        result[key] = row
    return result


def units(path):
    if path.suffix.lower() == ".json":
        rows = load(path)
    else:
        if path.suffix.lower() == ".pdf":
            proc = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"],
                                  check=True, timeout=90, capture_output=True)
            text = proc.stdout.decode("utf-8")
        elif path.suffix.lower() in (".md", ".txt"):
            text = path.read_text(encoding="utf-8-sig")
        else:
            raise ValueError("extract the source into UTF-8 units.json first")
        pages = text.replace("\r\n", "\n").split("\f")
        if len(pages) > 1 and not pages[-1].strip():
            pages.pop()
        rows = []
        for page, body in enumerate(pages, 1):
            paragraphs = re.split(r"\n[ \t]*\n+", body.strip())
            for ordinal, paragraph in enumerate(paragraphs, 1):
                row = {"id": f"p{page}.{ordinal}", "source": paragraph,
                       "locator": {"file": path.name, "page": page, "paragraph": ordinal}}
                if not paragraph:
                    row["note"] = "No extractable text. Inspect page image or verify blank page."
                rows.append(row)
    ids = indexed(rows, "source")
    if not ids:
        raise ValueError("source contains no units")
    for row in rows:
        if not isinstance(row.get("source"), str) or not row.get("locator"):
            raise ValueError(f"missing source or locator at {row['id']}")
        if not row["source"].strip() and not row.get("note"):
            raise ValueError(f"empty source without a reason at {row['id']}")
        if TOKEN.search(row["source"]):
            raise ValueError("source contains reserved translation tokens; use raw units with escaped brackets")
    return rows


def validate_terms(terms, keys):
    if not isinstance(terms, list):
        raise ValueError("glossary must be a JSON list")
    assignments = {}
    for term in terms:
        if not isinstance(term, dict) or not all(isinstance(term.get(k), str) and term[k].strip()
                                                 for k in ("source", "target")):
            raise ValueError("each glossary term needs nonempty source and target")
        for field in ("aliases", "forbidden", "ids"):
            if not isinstance(term.get(field, []), list):
                raise ValueError(f"{field} must be a list")
        if not all(isinstance(v, str) and v.strip() for v in term.get("aliases", []) + term.get("forbidden", [])):
            raise ValueError("aliases and forbidden forms must be nonempty strings")
        active = set(map(str, term["ids"])) if "ids" in term else keys
        if not active or not active <= keys:
            raise ValueError("glossary scope must reference existing source IDs")
        for spelling in [term["source"], *term.get("aliases", [])]:
            for key in active:
                pair = (key, spelling)
                if pair in assignments and assignments[pair] != term["target"]:
                    raise ValueError(f"conflicting term {spelling!r} in unit {key}")
                assignments[pair] = term["target"]


def term_pattern(value):
    left = r"(?<![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", value[0]) else ""
    right = r"(?![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", value[-1]) else ""
    return left + re.escape(value) + right


def protect(row, terms):
    source = row["source"]
    chunks = []
    hits = []
    for m in FROZEN.finditer(source):
        hits.append((m.start(), m.end(), m.lastgroup, m.group(), None))
    for number, term in enumerate(terms):
        if "ids" in term and str(row["id"]) not in map(str, term["ids"]):
            continue
        for spelling in [term["source"], *term.get("aliases", [])]:
            for m in re.finditer(term_pattern(spelling), source):
                hits.append((m.start(), m.end(), "term", term["target"], number))
    cursor = 0
    locks = []
    for start, end, kind, target, index in sorted(hits, key=lambda x: (x[0], x[0]-x[1])):
        if start < cursor:
            continue
        placeholder = f"⟦{len(locks)+1}⟧"
        locks.append({"token": placeholder, "start": start, "end": end, "source": source[start:end],
                      "kind": kind, "target": target, "term_index": index})
        chunks += [source[cursor:start], placeholder]
        cursor = end
    chunks.append(source[cursor:])
    return {**row, "source_sha256": fingerprint(source), "protected": "".join(chunks), "locks": locks}


def prepare(args):
    rows = units(args.source)
    terms = load(args.terms) if args.terms else []
    validate_terms(terms, set(indexed(rows, "source")))
    plan = {"source_file": args.source.name, "source_sha256": hashlib.sha256(args.source.read_bytes()).hexdigest(),
            "glossary": terms, "units": [protect(row, terms) for row in rows]}
    save(args.plan, plan)
    return {"units": len(rows), "terms": len(terms), "plan": str(args.plan)}


def batch(args):
    plan = load(args.plan)
    if args.start < 1 or args.count < 1:
        raise ValueError("start and count must be positive")
    rows = plan["units"]
    draft = indexed(load(args.draft), "draft") if args.draft else {}
    if set(draft) - set(indexed(rows, "source")):
        raise ValueError("draft contains foreign IDs")
    indices = [i for i in range(args.start-1, len(rows)) if not
               str(draft.get(str(rows[i]["id"]), {}).get("target") or "").strip()][:args.count]
    if not indices:
        return {"units": []}
    selected = []
    for i in indices:
        row = rows[i]
        before = rows[i-1] if i else None
        selected.append({"position": i+1, "id": row["id"], "source": row["source"],
                         "locator": row["locator"], "note": row.get("note"), "protected": row["protected"],
                         "restore": {item["token"]: item["target"] for item in row["locks"]},
                         "previous": before["source"][-260:] if before else None,
                         "previous_translation": draft.get(str(before["id"]), {}).get("target") if before else None,
                         "next": rows[i+1]["source"][:260] if i+1 < len(rows) else None})
    return {"units": selected, "next_position": indices[-1]+2 if indices[-1]+1 < len(rows) else None}


def semantic_flags(text):
    return {name for name, pattern in SEMANTIC.items() if re.search(pattern, text, re.I)}


def canonical(text):
    value = unicodedata.normalize("NFKC", text).replace("−", "-")
    return re.sub(r"\s+", "", value)


def atoms(text):
    return Counter((match.lastgroup, canonical(match.group())) for match in FROZEN.finditer(text))


def label_ids(text):
    categories = {"figure": "图", "fig": "图", "table": "表", "eq": "式", "equation": "式"}
    return Counter((categories.get(label.lower().rstrip("."), label), number.lower())
                   for label, number in LABEL.findall(text))


def check_pair(row, draft, terms):
    flags = []
    source = row["source"]
    target = draft.get("target", "")
    if not isinstance(target, str):
        raise ValueError(f"expected a string target for {row['id']}")
    if not source.strip():
        flags.append("unreadable source" if not target.strip() else "unsupported target for missing source")
    elif not target.strip():
        flags.append("missing translation")
    if row.get("note"):
        flags.append("source note requires review")
    replacements = {lock["token"]: lock["target"] for lock in row["locks"]}
    if TOKEN.search(target):
        tokens = Counter(match.group() for match in TOKEN.finditer(target))
        if tokens != Counter(replacements.keys()):
            flags.append("token count or identity changed")
        target = TOKEN.sub(lambda match: replacements.get(match.group(), match.group()), target)
    if "⟦" in target or "⟧" in target:
        flags.append("unresolved token")
    if target.strip():
        if not str(draft.get("basis") or "").strip():
            flags.append("missing translation basis")
        if target.strip() == source.strip() and re.search(r"[a-zA-Z]{3,}|[\u3400-\u9fff]", source):
            flags.append("unchanged source")
        if atoms(source) != atoms(target):
            flags.append("quantity, formula, citation or identifier changed")
        if label_ids(source) != label_ids(target):
            flags.append("figure, table or equation label changed")
        for cue in sorted(semantic_flags(source) ^ semantic_flags(target)):
            flags.append("review cue: " + cue)
        if draft.get("review"):
            flags.append("translator requested review")
    required = Counter(lock["target"] for lock in row["locks"] if lock["kind"] == "term")
    hits = {}
    for translation, n in required.items():
        actual = len(re.findall(term_pattern(translation), target))
        hits[translation] = {"expected": n, "observed": actual}
        if actual != n:
            flags.append(f"term count {translation!r}: {actual}/{n}")
    for lock in row["locks"]:
        if lock["kind"] != "term":
            continue
        for alt in terms[lock["term_index"]].get("forbidden", []):
            if re.search(term_pattern(alt), target):
                flags.append(f"unapproved term {alt!r}")
    return {**row, "target": target, "basis": draft.get("basis"), "review": draft.get("review"),
            "changes": draft.get("changes", []), "term_counts": hits, "warnings": list(dict.fromkeys(flags))}


def check(args):
    plan = load(args.plan)
    sources = indexed(plan["units"], "source")
    drafts = []
    for path in args.translations:
        values = load(path)
        if not isinstance(values, list):
            raise ValueError("translations must be a JSON list")
        drafts.extend(values)
    translations = indexed(drafts, "target")
    unknown = set(translations) - set(sources)
    if unknown:
        raise ValueError("unknown translation IDs: " + ", ".join(sorted(unknown)))
    output = []
    for key, row in sources.items():
        if fingerprint(row["source"]) != row["source_sha256"]:
            raise ValueError("plan source changed at " + key)
        output.append(check_pair(row, translations.get(key, {}), plan["glossary"]))
    requested = sum(item["expected"] for row in output for item in row["term_counts"].values())
    correct = sum(min(item["observed"], item["expected"]) for row in output for item in row["term_counts"].values())
    counts = {"expected_units": len(output), "translated_units": sum(bool(row["target"].strip() and row["source"].strip()) for row in output),
              "flagged_units": sum(bool(row["warnings"]) for row in output),
              "required_term_hits": requested, "covered_term_hits": correct}
    audit = {"status": "review" if counts["flagged_units"] else "mechanical_pass",
             "source_file": plan["source_file"], "source_sha256": plan["source_sha256"],
             "counts": counts, "glossary": plan["glossary"], "units": output}
    save(args.out, audit)
    return {"status": audit["status"], **counts}


def verify(args):
    rows = load(args.audit)["units"]
    native = load(args.result)
    if args.rows:
        if not args.rows.startswith("/"):
            raise ValueError("rows must be a JSON pointer")
        for field in args.rows[1:].split("/"):
            field = field.replace("~1", "/").replace("~0", "~")
            native = native[int(field)] if isinstance(native, list) else native[field]
    if not isinstance(native, list):
        raise ValueError("the selected result field is not a list")
    expected = [(row["id"], row["target"]) for row in rows]
    delivered = [(item[args.key], item[args.text]) for item in native]
    match = expected == delivered
    return {"status": "projection_match" if match else "review",
            "expected_units": len(expected), "delivered_units": len(delivered),
            "order_and_text_match": match}


def export_pairs(args):
    audit = load(args.audit)
    pairs = []
    for row in audit["units"]:
        pairs.append({"id": row["id"], "source": row["source"], "locator": row["locator"],
                      "translation": row["target"], "basis": row["basis"], "changes": row["changes"],
                      "review": row["review"], "warnings": row["warnings"], "note": row.get("note")})
    result = {"case_id": args.case_id, "status": "partial", "target_language": args.language,
              "source_files": [{"file": audit["source_file"], "sha256": audit["source_sha256"]}],
              "paragraphs": pairs, "glossary": audit["glossary"], "checks": audit["counts"],
              "changes": [{"id": row["id"], "edits": row["changes"]} for row in pairs if row["changes"]],
              "uncertainty": [{"id": row["id"], "locator": row["locator"], "note": row["note"],
                               "review": row["review"], "checks": row["warnings"]}
                              for row in pairs if row["warnings"] or row["review"] or row["note"]],
              "artifacts": [], "reason": "Translator must complete semantic readback and bind task-specific fields."}
    save(args.out, result)
    return {"status": "partial", "units": len(pairs), "out": str(args.out)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    p = commands.add_parser("prepare")
    p.add_argument("source", type=Path)
    p.add_argument("--terms", type=Path)
    p.add_argument("--plan", required=True, type=Path)
    p.set_defaults(run=prepare)
    p = commands.add_parser("batch")
    p.add_argument("plan")
    p.add_argument("--draft")
    p.add_argument("--start", type=int, default=1)
    p.add_argument("--count", type=int, default=12)
    p.set_defaults(run=batch)
    p = commands.add_parser("check")
    p.add_argument("plan")
    p.add_argument("translations", nargs="+")
    p.add_argument("--out", required=True)
    p.set_defaults(run=check)
    p = commands.add_parser("verify")
    p.add_argument("audit")
    p.add_argument("result")
    p.add_argument("--rows", default="/paragraphs")
    p.add_argument("--key", default="id")
    p.add_argument("--text", default="translation")
    p.set_defaults(run=verify)
    p = commands.add_parser("export")
    p.add_argument("audit")
    p.add_argument("--case-id", required=True)
    p.add_argument("--language", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(run=export_pairs)
    args = parser.parse_args()
    try:
        result = args.run(args)
    except (ValueError, OSError, KeyError, IndexError, TypeError, subprocess.SubprocessError) as exc:
        print(json.dumps({"status": "invalid_input", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(result.get("status") == "review")


if __name__ == "__main__":
    sys.exit(main())
