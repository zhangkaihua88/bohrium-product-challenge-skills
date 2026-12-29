"""Run with prepare INPUT WORK, then build or verify INPUT WORK OUTPUT."""
import argparse
import hashlib
import json
from pathlib import Path
from corpus import catalog, load, write, keys, first
from evidence import build_rows, compare, anchor
from deliver import deliver, encoded, size, schema_of, evidence_rows


def digest(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def project(full, plan, contract, errors):
    """Use the real schema. Map unfamiliar output names explicitly. No invented placeholders."""
    names = plan.get("map", {})
    extra = plan.get("extra", {})
    data = deliver(full,plan,contract)
    for dest, src in names.items():
        if src in data and dest not in ("case_id","status"):
            data[dest] = data[src]
        else:
            errors.append(f"Unknown map source {src}")
    for name, val in extra.items():
        if name in ("case_id", "status","core_sha256"):
            errors.append("Do not override case_id, status or evidence hash")
        else:
            data[name] = val
    if isinstance(contract, list):
        required = keys(contract)
        schema = {}
    else:
        schema = schema_of(contract)
        required = keys(first(schema, ("required", "required_fields", "required_keys", "fields"), []))
        if not required and "properties" not in schema:
            required = [k for k in schema if k not in
                        ("result_json","type","files","artifacts","description","notes","format","instructions")]
    for dest,src in names.items():
        if src!=dest and src not in required and src not in schema.get("properties",{}) and dest in data:
            data.pop(src,None)
    for name in required:
        if name not in data:
            errors.append(f"Missing contract key {name}. Set map or extra")
    def adapt(v, s, pointer):
        if not isinstance(s, dict):
            return v
        if "$ref" in s and s["$ref"].startswith("#/"):
            part = schema
            for k in s["$ref"][2:].split("/"):
                part = part.get(k, {}) if isinstance(part, dict) else {}
            s = {**part, **s} if isinstance(part, dict) else s
        if isinstance(v, dict):
            props = s.get("properties", {})
            for k in s.get("required", []):
                if k not in v:
                    errors.append(f"{pointer}.{k} required")
            return {k:adapt(x, props.get(k,{}), pointer+"."+k) for k,x in v.items()
                    if k in props or s.get("additionalProperties") is not False or
                    (pointer == "$" and k == "case_id")}
        if isinstance(v, list):
            return [adapt(x,s.get("items",{}), pointer+"[]") for x in v]
        return v
    result = adapt(data, schema, "$")
    if "core_sha256" in result:
        result["core_sha256"]=digest({k:v for k,v in result.items() if k!="core_sha256"})
    if isinstance(schema, dict) and "properties" in schema:
        try:
            from jsonschema import Draft202012Validator
            # Never resolve network resources supplied by materials.
            import re
            if re.search(r'"\$(?:dynamicRef|ref|recursiveRef)"\s*:\s*"(?!#)', json.dumps(schema)):
                raise ValueError("External schema references disabled")
            def constraints(x):
                if isinstance(x, list):
                    return [constraints(v) for v in x]
                if isinstance(x, dict):
                    return {k:constraints(v) for k,v in x.items()
                            if not (v is None and k in ("minLength","maxLength","minItems","maxItems"))}
                return x
            cleaned = constraints(schema)
            if cleaned != schema:
                print("Null length constraints ignored for structural validation; inspect original contract.")
            for i,e in enumerate(Draft202012Validator(cleaned).iter_errors(result)):
                errors.append("Schema "+str(list(e.path))+" "+e.message[:120])
                if i >= 6:
                    break
        except ImportError:
            print("Optional jsonschema absent. Review types and enums separately.")
        except Exception as e:
            errors.append("Schema needs manual inspection: "+str(e)[:120])
    return result


def compose(cat, plan):
    rows, budget, align, fields, errors = build_rows(cat, plan)
    from origin import reconcile,direct,repeat_test
    citations,cautions=reconcile(rows)
    errors += cat["issues"]
    if not plan.get("reviewed"):
        errors.append("Read all materials and explicitly confirm reviewed")
    try:
        pairs = compare(rows, plan, budget, align, errors,cat.get("tolerance"))
    except (TypeError,ValueError,KeyError) as exc:
        errors.append("Check aliases/confirm: "+str(exc))
        pairs = compare(rows,{**plan,"aliases":{},"confirm":[]},budget,align,errors)
    docs = {r["source_document_id"] for r in rows}
    excluded = plan.get("excluded", {})
    for doc in cat["documents"]:
        if doc not in docs and not excluded.get(str(doc)):
            errors.append(f"No observation or reason for {doc}")
    if len(docs)<2:
        errors.append("Insufficient documents to compare")
    from effects import scope
    decision=scope(rows,pairs,plan.get("decision")) if plan.get("reviewed") else None
    if plan.get("reviewed") and plan.get("replication"):
        decision=repeat_test(rows,pairs,plan["replication"],errors)
        if decision.get("reason"):
            decision.update(statement="证据尚未核实，暂不主张达到重复条件。",
                            follow_up=decision["reason"]+"。",matched=[])
    summary=plan.get("summary") or (decision or {}).get("statement","")
    if decision and decision.get("statement") and plan.get("derive_text"):
        summary=decision["statement"]
    if not summary:
        errors.append("Missing synthesis summary")
    ids = {r["arm_id"]:r for r in rows}
    claims, conflicts = [], []
    additions=list(citations)
    if decision and decision.get("statement") and len(decision["matched"])>=2:
        additions.append(dict(arms=decision["matched"],kind="decision",text=decision["statement"]))
    if plan.get("synthesize"):
        from draft import synthesize
        additions+=synthesize(rows,pairs)
        # All numeric contrasts remain in comparable_subsets, with a short narrative for each metric.
        shown=set()
        short=[]
        for claim in additions:
            group=(claim["kind"],ids[claim["arms"][0]]["metric"])
            if group not in shown or claim["kind"] in ("revision","scope","citation","citation_conflict"):
                short.append(claim)
                shown.add(group)
        additions=short
    for entry in plan.get("claims", [])+additions:
        refs = entry.get("arms", [])
        if not refs or any(x not in ids for x in refs) or not entry.get("text"):
            errors.append(f"Invalid claim: {entry}")
            continue
        c = dict(entry, evidence=[ids[x]["evidence_anchor"] for x in refs])
        claims.append(c)
        if entry.get("kind") in ("conflict","citation_conflict","context_difference"):
            conflicts.append(c)
    if len(docs)>1 and not any(len({ids[x]["source_document_id"] for x in c["arms"]})>1 for c in claims):
        errors.append("Add a cross-document claim with arm IDs")
    answers = plan.get("answers", {})
    if decision and decision.get("statement") and plan.get("derive_text"):
        target=plan["derive_text"]
        if isinstance(target,str) and isinstance(answers,dict):
            answers=dict(answers)
            more="".join(c["text"] for c in citations)
            answers[target]=summary+more+decision["follow_up"]
    for name in (str(first(item, ("id","item_id","workflow_item_id","question_id","key"),item))
                 for item in cat["questions"]):
        if not isinstance(answers,dict) or not answers.get(name):
            errors.append("Unanswered workflow item: "+name)
    if any(r["unreviewed_fields"] for r in rows):
        errors.append("Unreviewed fields remain")
    eligible = [p for p in pairs if not p["blockers"]]
    gaps = [dict(arm_id=r["arm_id"],source_document_id=r["source_document_id"],fields=r["unreported_fields"])
            for r in rows if r["unreported_fields"]]
    partial = bool(errors or plan.get("partial"))
    status = plan.get("partial_status","partial") if partial else plan.get("ok_status","complete")
    counts = dict(documents=len(cat["documents"]), represented=len(docs), arms=len(rows),
                  independent_families=len({r["study_id"] for r in rows if direct(r)}), cells=len(rows)*len(fields),
                  checked_pairs=len(pairs), comparable_pairs=len(eligible),
                  unreported_cells=sum(len(g["fields"]) for g in gaps))
    source_doc = dict(case_id=cat["case_id"],workorder_id=cat["workorder_id"], status=status,
                      summary=summary, common_field_matrix=rows,
                      field_dictionary=plan.get("dictionary",{}), sources=cat["files"], excluded=excluded,
                      normalized_values=[dict(arm_id=r["arm_id"], **r["normalized"])
                                         for r in rows if r["normalized"]],
                      comparability_matrix=pairs,
                      comparable_subsets=[dict(arms=p["arms"], basis=p["review"], **p["contrast"]) for p in eligible],
                      noncomparable_conditions=[dict(arms=p["arms"], reasons=p["blockers"])
                                                for p in pairs if p["blockers"]],
                      unreported_conditions=gaps, conflict_attributions=conflicts, claims=claims,
                      workflow_responses=answers, conservation_summary=counts,
                      change_records=plan.get("changes",[]), uncertainty=plan.get("uncertainty",[])+list(errors)+cautions)
    if citations:
        source_doc["change_records"]=list(source_doc["change_records"])+[
            "转述读数保留原段落、原值和出处，不重复计入独立研究。"]
    if plan.get("replication"):
        source_doc["change_records"]=list(source_doc["change_records"])+[
            "比较使用统一的测量单位和条件，原值不变，换算表达式见 normalized_values。"]
    if decision:
        source_doc["decision"]=decision
        if decision.get("reason"):
            source_doc["uncertainty"].append(decision["reason"])
        blocked={r["arm"]:r["reasons"] for r in decision.get("excluded",[])}
        for row in rows:
            rid=row["arm_id"]
            group=next((k for k in ("support","against","inconclusive","unknown") if rid in decision.get(k,[])),None)
            if group:
                row["applicability"]=group
            elif rid in blocked:
                row["applicability"]="excluded"
                row["excluded_by"]=blocked[rid]
    if any(x.get("id_origin") for r in rows for x in r["cells"].values()):
        source_doc["uncertainty"].append("Paragraph IDs prefixed local: are generated file locations, not supplied IDs.")
    if plan.get("partial"):
        source_doc["uncertainty"].append(str(plan["partial"]))
    if decision and decision.get("follow_up") and plan.get("derive_text") and plan.get("replication"):
        source_doc["uncertainty"].append("只按已报告点值核对是否达标，未推断总体改善、统计显著性或其他条件。")
    elif decision and decision.get("follow_up") and plan.get("derive_text"):
        source_doc["uncertainty"].append(decision["follow_up"])
    if cat.get("superseded"):
        source_doc["change_records"]=list(source_doc["change_records"])+[
            f"{old} → {replacement['by']} ({replacement['source']})" for old,replacement in cat["superseded"].items()]
    for row in rows:
        if row.get("within_study",{}).get("interval",{}).get("state")=="invalid":
            source_doc["uncertainty"].append(row["arm_id"]+" "+row["within_study"]["interval"]["reason"])
        if row.get("secondary_report_of"):
            source_doc["change_records"]=list(source_doc["change_records"])+[
                f"{row['arm_id']} 与 {row['secondary_report_of']} 同研究同条件，仅保留后者用于独立对照。"]
        if row.get("ambiguous_version"):
            source_doc["uncertainty"].append(f"{row['arm_id']} 版本关系或同研究数值未决，保留但暂停定量对照。")
    full = dict(source_doc, core_sha256=digest(source_doc))
    final = project(full, plan, cat["contract"], errors)
    other=cat.get("workorder_contract")
    if other and other!=cat["contract"]:
        second=schema_of(other)
        secondary=keys(other if isinstance(other,list) else first(second,("required","required_fields","required_keys","fields"),[]))
        for name in secondary:
            if name not in final:
                errors.append(f"Resolve workorder output contract key: {name}")
    if errors:
        full["status"] = plan.get("partial_status","partial")
        full["uncertainty"].extend(x for x in errors if x not in full["uncertainty"])
        full["core_sha256"] = digest({k:v for k,v in full.items() if k != "core_sha256"})
        final = project(full, plan, cat["contract"], [])
    audit = dict(counts, errors=list(dict.fromkeys(errors)), fields=fields, budget=budget, align=align,
                 result_bytes=size(final)+1, work_detail_bytes=size(full),
                 source_sha256=digest(cat["index"]), plan_sha256=digest(plan), result_sha256=digest(final))
    return final, full, audit


def report(full):
    def safe(x):
        return str(x).replace("|","&#124;").replace("<","&lt;").replace("\n"," ")
    def unit(v):
        return "个百分点" if v=="percentage points" else v
    lines=["# 跨文档比较","",full["summary"],""]
    decision=full.get("decision",{})
    if decision.get("statement") and decision["statement"]!=full["summary"]:
        lines += [decision["statement"],""]
    rows = full["common_field_matrix"]
    if rows:
        lines+=["## 原始读数与同篇比较","",
                "|来源与结果段|终点|原值|对照|主值减对照|配对差区间|适用性|",
                "|---|---|---|---|---|---|---|"]
        for r in rows:
            shift=r.get("within_study",{})
            eff=shift.get("difference","") + unit(shift.get("unit",""))
            role={"support":"支持","against":"反向","inconclusive":"含零","unknown":"待核",
                  "excluded":"条件不匹配"}.get(r.get("applicability"),"见下文")
            if r.get("source_role")=="secondary":
                role="转引，不另计"
            elif r.get("source_role")=="uncertain":
                role="出处待核"
            elif r.get("superseded"):
                role="更正为 "+str(r["superseded"]["by"])
            elif r.get("secondary_report_of"):
                role="重复记录"
            elif r.get("ambiguous_version"):
                role="版本待核"
            elif r.get("excluded_by"):
                role="不符项 "+"、".join(r["excluded_by"])
            elif "threshold" in decision:
                role={"support":"达标","against":"未达标"}.get(r.get("applicability"),role)
            items=[f"{r['arm_id']} · {r['source_document_id']}[{r['paragraph_id']}]",
                   r.get("metric") or "待核",(r.get("raw_value") or "未定")+" "+(r.get("raw_unit") or ""),
                   r.get("control") or "未报告",eff or "—",r.get("paired_interval") or "未报告",role]
            lines.append("|"+"|".join(map(safe,items))+"|")
    lines += ["","## 证据与解释",""]
    for claim in sorted(full["claims"],key=lambda c:c.get("kind") not in ("conflict","citation_conflict")):
        if claim.get("kind")!="decision":
            lines.append("- "+claim["text"].replace("percentage points","个百分点"))
    if isinstance(full["workflow_responses"],dict) and full["workflow_responses"]:
        lines+=["","## 工单答复",""]+["- "+str(k)+"　"+safe(v) for k,v in full["workflow_responses"].items()]
    if full["uncertainty"]:
        lines += ["", "## 局限与复核", ""]+["- "+str(u) for u in full["uncertainty"]]
    return "\n".join(lines)+"\n"


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=["run","scan","finish","prepare","build","verify","apply"])
    ap.add_argument("--test",nargs=6,metavar=("DOC","PARA","OP","VALUE","UNIT","N"),
                    help="Explicit replication rule around an original, comparable reference paragraph")
    ap.add_argument("--summary",help="Short human conclusion, after reading the supplied sources")
    ap.add_argument("--answer",nargs=2,action="append",metavar=("ID","TEXT"))
    ap.add_argument("--review",type=Path,help="small JSON with reviewed edits to overlay on the generated plan")
    ap.add_argument("input",type=Path)
    ap.add_argument("work",type=Path)
    ap.add_argument("output",type=Path,nargs="?")
    ap.add_argument("--artifacts",action="store_true",help="deliver comparison.md if required")
    ap.add_argument("--evidence",action="store_true",help="deliver separate evidence.json only if required")
    args=ap.parse_args()
    root,w,o=args.input,args.work,args.output
    if not root.is_dir():
        ap.error("Missing input directory")
    if any(p and (root.resolve()==p.resolve() or root.resolve() in p.resolve().parents) for p in (w,o)):
        ap.error("Write outside the input tree")
    cat=catalog(root)
    plan_path=w/"plan.json"
    if args.mode=="verify" and not plan_path.exists() and (w/"applied.json").exists():
        plan_path=w/"applied.json"
    inline=None
    if args.mode=="run":
        inline={"reviewed":True,"answers":dict(args.answer or [])}
        if args.summary:
            inline["summary"]=args.summary
        if args.test:
            inline["replication"]=args.test
            if len(cat["questions"])==1 and not args.answer:
                q=next(iter(cat["questions"]))
                inline["derive_text"]=str(first(q,("id","item_id","workflow_item_id","question_id","key"),q))
        elif args.summary and len(cat["questions"])==1 and not args.answer:
            q=next(iter(cat["questions"]))
            inline["answers"][str(first(q,("id","item_id","workflow_item_id","question_id","key"),q))]=args.summary
    if args.mode in ("apply","run"):
        if (args.mode=="apply" and not args.review) or not args.output:
            ap.error("apply needs OUTPUT and --review FILE")
        from draft import proposals
        plan,warnings,candidates=proposals(cat)
        plan_path=w/"generated.json"
        write(plan_path,plan)
        write(w/"candidates.json",{"issues":warnings,"candidates":candidates})
        print("Review alerts",warnings[:10])
        args.mode="finish"
    if args.mode in ("prepare","scan"):
        write(w/"inventory.json",{k:v for k,v in cat.items() if k!="index"})
        with (w/"paragraphs.jsonl").open("w",encoding="utf-8") as fp:
            for item in cat["index"]:
                fp.write(json.dumps(item,ensure_ascii=False)+"\n")
        if args.mode=="scan":
            from draft import proposals
            draft,alerts,preview=proposals(cat)
            target=plan_path if not plan_path.exists() else w/"new-plan.json"
            write(target,draft)
            write(w/"candidates.json",{"issues":alerts,"candidates":preview})
            print("UNREVIEWED",target.name,"| contract",str(cat["contract"])[:1200],"| questions",cat["questions"])
            print("Superseded",cat["superseded"],"issues",cat["issues"]+alerts)
            for r in cat["index"]:
                if len(cat["index"])<35:
                    print(r["n"],r["source_document_id"],r["paragraph_id"],r["text"][:320])
            for a in draft["arms"][:32]:
                print(a["id"],a["doc"],a["q"],{k:v[1] if isinstance(v,list) else v for k,v in a["v"].items()
                      if k not in ("data","object","conditions","conclusion","limitations","metric","raw_unit","raw_value")})
            print("Confirm only after checking",draft["confirm"][:15],"candidate pairs",len(draft["confirm"]))
            return
        if not plan_path.exists():
            write(plan_path,dict(reviewed=False, summary="", arms=[], align=[], confirm=[], claims=[],
                                 answers={}, uncertainty=[], changes=[]))
        print({k:cat[k] for k in ("case_id","documents","fields","budgets","issues","questions","tolerance")},len(cat["index"]),"paragraphs")
        return
    if not o or not plan_path.is_file():
        ap.error("Need work/plan.json and an output directory")
    plan=load(plan_path)
    if inline is not None:
        plan.update(inline)
    if args.review:
        review=load(args.review)
        if not isinstance(review,dict):
            ap.error("--review must be a JSON object")
        plan.update(review)
    if plan_path.name=="generated.json":
        write(w/"applied.json",plan)
    result,full,audit=compose(cat,plan)
    artifacts={"result.json":result}
    if args.evidence:
        artifacts["evidence.json"]=evidence_rows(full)
    if args.mode in ("build","finish"):
        write(w/"full.json",full)
        write(w/"audit.json",audit)
        for name,obj in artifacts.items():
            o.mkdir(parents=True,exist_ok=True)
            tmp=o/(name+".tmp")
            tmp.write_bytes((encoded(obj)+"\n").encode("utf-8"))
            tmp.replace(o/name)
        if args.artifacts:
            (o/"comparison.md").write_text(report(full),encoding="utf-8")
    for name,obj in artifacts.items():
        if load(o/name)!=obj:
            audit["errors"].append(f"Saved artifact differs from re-computation: {name}")
    if args.artifacts and (o/"comparison.md").read_text(encoding="utf-8")!=report(full):
        audit["errors"].append("Changed comparison.md")
    if args.mode=="verify" and load(w/"audit.json")!=audit:
        audit["errors"].append("Review drift in inputs, plan or artifacts")
    print(json.dumps({k:v for k,v in audit.items() if k not in ("fields","align") and not k.endswith("sha256")},ensure_ascii=False)[:1800])
    if args.mode=="finish":
        print(result.get("status"),str(result.get("summary",""))[:500],"| contrast",str(result.get("comparable_subsets",[]))[:350])
        if result.get("decision"):
            print(result["decision"].get("statement") or result["decision"].get("reason"))
        print("File keys",list(result),"| conflict",str(result.get("conflict_attributions",[]))[:350])
        print("Answers",str(result.get("workflow_responses",{}))[:750])
        for row in full["common_field_matrix"][:15]:
            print(row["source_document_id"],row["paragraph_id"],row.get("source_role"),row.get("evidence_quote","")[:70],
                  row.get("control"),row.get("within_study",{}).get("difference"),
                  row.get("paired_interval"),row.get("applicability",""),row.get("excluded_by",""))
    if audit["errors"]:
        raise SystemExit(2)


if __name__=="__main__":
    main()
