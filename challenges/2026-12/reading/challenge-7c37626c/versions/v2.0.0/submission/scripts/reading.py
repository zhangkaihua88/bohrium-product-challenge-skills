"""One case, selected equations, evidence pointers. No inference about author intent."""
from collections import defaultdict
import re

from evidence import build_index, evidence_by_id, read_json, write_json
from mathml import GREEK, apply_inherited_variants, render, symbol_occurrences
from numbers_check import compile_math, scalar_keys, split_equation


def checks(node, path="1"):
    kids = node.get("children", [])
    tag = node["tag"]
    if tag == "mfrac" and len(kids) == 2:
        den = render(kids[1]).strip()
        if re.fullmatch(r"0+(?:\.0+)?(?:[a-z%]+)?", node.get("attrs", {}).get("linethickness", "1")):
            yield (path, "barless layout: verify meaning")
        else:
            yield (path + ".2", "denominator: (" + den + ") ≠ 0")
    if tag == "msqrt":
        yield (path, "real root: (" + "".join(render(k) for k in kids) + ") ≥ 0")
    if tag in ("msubsup", "munderover") and len(kids) == 3 and kids[0].get("text") in {"∑", "∏"}:
        yield (path, "check every index: " + render(kids[1]) + " … " + render(kids[2]))
    for i, child in enumerate(kids, 1):
        yield from checks(child, path + "." + str(i))


def symbol_pattern(name):
    # Preserve script boundaries. Flattening x_i to xi would match a separate variable.
    surface = re.sub(r"\\mathrm\{([A-Za-z0-9]+)\}", r"\1", name)
    surface = re.sub(r"_\{([A-Za-z0-9]+)\}", r"_\1", surface)
    reverse = {"\\"+v:k for k,v in GREEK.items()}
    surface = re.sub(r"\\[a-zA-Z]+", lambda m: reverse.get(m[0], m[0]), surface)
    return re.compile(r"(?<![a-zA-Z0-9_])" + re.escape(surface) + r"(?![a-zA-Z0-9_])")


DEFINES = re.compile(r"表示|定义|是|为|记作|称为|\b(is|are|denotes?|represents?|means?|defined|where|respectively)\b", re.I)
ASSUMES = re.compile(r"假定|假设|稳态|边界|近似|前提|\b(assum\w+|neglect\w+|approx\w+|boundary|provided|steady)\b", re.I)


def inspect_formula(f, by_file, by_key, links, keep):
    src = f["source"]
    result = {"key": f["key"], "id":src["node_id"], "math_id":src.get("math_id"),
              "label":src["label"], "latex":f["latex"]}
    for field in ("issue", "transcription_notes"):
        if field in f:
            result[field] = f[field]
    symbols = [item["symbol"] for item in f["symbols"]]
    if f.get("tree") and f["latex"]:
        tree = apply_inherited_variants(f["tree"])
        result["domain_by_tree_path"] = dict(checks(tree))
        try:
            left, right, _ = split_equation(tree)
            # An upright metric name is sometimes split into many tokens,
            # including a text hyphen and a digit. Keep the original transcription.
            label = render(left).strip()
            if re.fullmatch(r"(?:\\mathrm\{[A-Za-z]\}|\\text\{-\}|[0-9]){3,}", label):
                title = re.sub(r"\\(?:mathrm|text)\{(.)\}", r"\1", label)
                result["possible_name"] = title
                symbols = [title, *(s["symbol"] for s in symbol_occurrences(right))]
            lhs, rhs = compile_math(left), compile_math(right)
            result["scalar_keys"] = list(dict.fromkeys([*scalar_keys(lhs), *scalar_keys(rhs)]))
        except (ValueError, KeyError, RecursionError) as problem:
            result["review_arithmetic"] = str(problem)
    related = []
    for link in links:
        if f["key"] in link["candidate_keys"] or f["key"] == link["derived_key"]:
            for key in [link["derived_key"], *link["candidate_keys"]]:
                if key == f["key"]:
                    continue
                peer = by_key[key]
                record = {"key":key, "id":peer["source"]["node_id"], "status":link["status"]}
                if link["status"] != "same_structure":
                    record.update(latex=peer["latex"], unresolved_ids=link.get("unresolved_ids"))
                related.append(record)
    if related:
        result["compare"] = related
    names = {symbol:symbol_pattern(symbol) for symbol in symbols}
    choices = defaultdict(list)
    context = []
    material = by_file[src["file"]]
    for r in material:
        text = re.sub("⟦formula:.*?⟧", " ", r["text"])
        same = r.get("section") == src["section"]
        explicit = set(r.get("xrefs", [])) & {src["node_id"], src.get("math_id"), *src.get("alternative_ids", [])}
        nearby = r["id"] in f["candidate_evidence_ids"]
        distance = abs(src["document_order"] - r["document_order"])
        defines = bool(DEFINES.search(text))
        base = 4*same + 6*bool(explicit) + 2*nearby
        if (explicit or nearby or (same and ASSUMES.search(text))) and len(text.strip()) >= 4:
            context.append((-(base+5*bool(ASSUMES.search(text))+2*defines), distance, r["id"]))
        inlines = [x.get("latex") for x in r.get("inline", []) if x["key"] != f["key"]]
        for name, pattern in names.items():
            inline = name in inlines
            if inline or pattern.search(text):
                score = base + 9*inline + 7*defines
                choices[name].append((-score, distance, r["id"]))
    result["symbol_leads"] = {}
    for name in names:
        leads = sorted(choices[name])[:2]
        result["symbol_leads"][name] = [keep(item[-1]) for item in leads]
    result["context"] = [keep(item[-1]) for item in sorted(context)[:4]]
    if len(src.get("section") or []):
        result["section"] = src["section"][-1]
    return result


def read_case(case, work, selectors, limit):
    summary = build_index(case, work)
    index = read_json(work/"index.json")
    records = evidence_by_id(work)
    forms, links = index["formulas"], index["crosswalk"]
    by_file = defaultdict(list)
    for r in records.values():
        if "xpath" in r:
            by_file[r["file"]].append(r)
    by_key = {f["key"]:f for f in forms}
    selected = set()
    for f in forms:
        src = f["source"]
        if any(q in (f["key"], src.get("node_id"), src.get("math_id"), src.get("label"))
               for q in selectors):
            selected.add(f["key"])
    derived = {link["derived_key"] for link in links}
    originals = {key for link in links if not selectors or link["derived_key"] in selected
                 for key in link["candidate_keys"]}
    if selectors:
        selected.update(originals)
    else:
        selected.update(f["key"] for f in forms if f["placement"] == "display" and f["key"] not in derived)
        selected.update(originals)
        selected.update(link["derived_key"] for link in links if not link["candidate_keys"])
        if not selected:
            selected.update(by_key)
    chosen = sorted((f for f in forms if f["key"] in selected),
                    key=lambda f: (f["key"] in derived, f["key"] not in originals, f["placement"] != "display"))
    evidence, references = {}, {}
    def keep(eid):
        if eid not in references:
            tag = "E" + str(len(evidence)+1)
            item = records[eid]
            evidence[tag] = {k:item[k] for k in ("id", "node_id", "text", "inline") if item.get(k)}
            references[eid] = tag
        return references[eid]

    sheet = {"case_id":index.get("case_id"), "representation":summary["representation"],
             "files":{e["file"]:e["status"] for e in summary["files"]},
             "selected":len(chosen), "equations":[inspect_formula(f,by_file,by_key,links,keep) for f in chosen[:limit]]}
    if not forms:
        # Distinguish text-only material from parsing failures. Preserve adjacent
        # nonnumeric rows too: they frequently define cohorts, units or exceptions.
        rows = [r for r in records.values() if r["file"] not in {"case.json","task.md"}]
        sheet["material_rows"] = len(rows)
        for row in rows[:max(25, limit)]:
            keep(row["id"])
    sheet["evidence"] = evidence
    write_json(work/"brief.json", sheet)
    return sheet, index, records


def preview(sheet):
    # Only the terminal preview is clipped. All locator strings survive in brief.json.
    rows, size = {}, 0
    for key, row in sheet["evidence"].items():
        if size >= 4800:
            break
        rows[key] = dict(row)
        if len(row["text"]) > 760:
            rows[key].update(text=row["text"][:760], truncated=True)
        size += len(rows[key]["text"])
    output = {**sheet, "evidence": rows}
    if len(rows) < len(sheet["evidence"]) or sheet["selected"] > len(sheet["equations"]):
        output["more"] = "See brief.json and catalog.json, or re-run read with exact IDs."
    return output
