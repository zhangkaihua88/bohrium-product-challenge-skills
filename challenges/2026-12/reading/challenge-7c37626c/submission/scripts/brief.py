"""One-pass retrieval for a set of requested equations. All source locations remain in the index."""
from pathlib import Path
from evidence import build_index, evidence_by_id, read_json, write_json
from numbers_check import rhs_tree, compile_math
from mathml import apply_inherited_variants, render


def requirements(tree):
    """Record *mathematical* restrictions for candidate operators, separate from author claims."""
    checks = []
    def visit(node):
        kids = node.get("children",[])
        kind = node["tag"]
        if kind == "mfrac" and len(kids)==2 and not node.get("attrs",{}).get("linethickness","").startswith("0"):
            checks.append({"if_division_nonzero":render(kids[1]).strip()})
        elif kind == "msqrt":
            checks.append({"real_root_nonnegative":"".join(render(c) for c in kids)})
        elif kind in {"munderover","msubsup"} and len(kids)==3 and kids[0].get("text") in {"∑","∏"}:
            checks.append({"lower":render(kids[1]),"upper":render(kids[2]),"requires":"index domain and complete terms"})
        for child in kids:
            visit(child)
    visit(tree)
    return checks


def brief(case_path, work, selectors):
    summary = build_index(case_path, work)
    index = read_json(work/"index.json")
    evidence = evidence_by_id(work)
    formulas = index["formulas"]
    by_key = {a["key"]:a for a in formulas}
    def labels(f):
        src = f["source"]
        return {f["key"],src["node_id"],src.get("math_id"),src["label"]}
    direct = [f for f in formulas if labels(f).intersection(selectors)] if selectors else [
        f for f in formulas if f["placement"]=="display" and Path(f["source"]["file"]).name!="source-formulas.xml"]
    chosen = {f["key"] for f in direct[:8]}
    for link in index["crosswalk"]:
        if link["derived_key"] in chosen:
            chosen.update(link["candidate_keys"])
    selected = [f for f in formulas if f["key"] in chosen]
    links = [dict(link, derived_id=by_key[link["derived_key"]]["source"]["node_id"],
                  derived_latex=by_key[link["derived_key"]]["latex"]) for link in index["crosswalk"]
             if link["derived_key"] in chosen or chosen.intersection(link["candidate_keys"])]
    out = {"case_id":index["case_id"], "files":[[f["file"],f["status"],f.get("reason")] for f in summary["files"]],
           "representation":summary["representation"],"selection_count":len(direct),
           "remaining_after_eight":max(0,len(direct)-8),
           "not_found":[s for s in selectors if not any(s in labels(f) for f in direct)],
           "formulas":[], "crosswalk":links,"evidence":{}}
    def cite(eid):
        row = evidence[eid]
        if eid not in out["evidence"]:
            text = row["text"]
            out["evidence"][eid] = {"ref":"r"+str(len(out["evidence"])+1), "id":eid,
                "node_id":row.get("node_id"), "text":text[:800], **({"truncated":True} if len(text)>800 else {}),
                "inline":[{"id":a["id"] or a["key"],"latex":a["latex"]} for a in row.get("inline_math",[])][:15]}
        return out["evidence"][eid]["ref"]
    for f in selected:
        src = f["source"]
        item = {k:f[k] for k in ("key","latex","transcription","issue","transcription_notes") if k in f}
        item.update(formula_id=src["node_id"], math_id=src.get("math_id"), label=src["label"],
                    section=[s["title"] for s in src["section"]], fingerprint=f["fingerprint"])
        if f.get("same_label_and_structure_other_files"):
            item["independent"] = [{"key":k,"id":by_key[k]["source"]["node_id"],
                "nearby":[cite(e) for e in by_key[k]["candidate_evidence_ids"][:2]]}
                for k in f["same_label_and_structure_other_files"]]
        item["nearby"] = [cite(e) for e in f["candidate_evidence_ids"][:5]]
        item["symbol_candidates"] = {s["symbol"]:[cite(e) for e in s["candidate_definition_evidence_ids"][:2]]
                                     for s in f["symbols"]}
        if f.get("tree") and f.get("latex"):
            tree = apply_inherited_variants(f["tree"])
            try:
                item["math_checks"] = requirements(tree)
                rhs,_ = rhs_tree(tree)
                item["replay_expression"] = compile_math(rhs)
            except (ValueError, KeyError, RecursionError) as ex:
                item["review_arithmetic"] = str(ex)
        out["formulas"].append(item)
    if not selected:
        out["catalog_preview"] = [[f["source"]["node_id"],f["source"]["label"],(f["latex"] or "")[:100]]
                                  for f in formulas[:16]]
        for row in evidence.values():
            if row["file"] not in {"case.json","task.md"} and len(out["evidence"])<12:
                cite(row["id"])
    out["evidence"] = list(out["evidence"].values())
    write_json(work/"brief.json",out)
    return out
