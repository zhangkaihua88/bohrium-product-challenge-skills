"""Propose source-backed observations. The reader checks scope and supplies scientific judgment."""
import re
from collections import defaultdict
from evidence import NUMBER,build_rows,compare
from corpus import first
from effects import PAIRED,pair_result

ENDPOINTS=r"""removal[_ ](?:efficiency|rate)|degradation[_ ](?:efficiency|rate)|conversion|yield|residue|capacity|
adsorption_capacity_qe|rate_constant_k|rate constant|accuracy|F1(?:[- ]score)?|macro[- ]F1|AUC|AUROC|
precision|recall|MSE|RMSE|MAE|throughput|latency|elapsed|runtime|time|duration|speedup|efficiency|
conductivity|resistivity|density|strength|power|energy|error|score|purity|selectivity|loss|voltage|
去除率|降解率|转化率|吸附量|准确率|时延|延迟|耗时|吞吐量|电导率|强度|产率"""
NUMBER_UNIT=rf"(?P<value>(?:[<>≤≥≈]=?\s*)?{NUMBER})\s*(?P<unit>[%％]|[A-Za-zμµΩ°][\w/·°.%⁻¹²³^−-]*[\w%⁻¹²³]|[A-Za-z])"
SEPARATOR=r"(?:\s*(?:[:=：]|was|is|of|为|达到)\s*|\s+)"
CONTEXT={
 "task":r"(?:^|[.。;]\s+)(?P<v>[\w-]+(?:\s+(?:routing|classification|detection|prediction|segmentation|extraction|processing|regression))?)\s+(?:on|of|using)\b",
 "dataset":r"(?:dataset[\s:=]+|\bon\s+)(?P<v>[\w./-]+(?:\s+(?:v(?:ersion)?\s*)?\d+(?:\.\d+)*)?)",
 "split":r"(?P<v>(?:fixed |random |held[- ]out )?(?:test |training )?split\b(?:\s*[:=]?\s+[\w-]+)?)",
 "statistic":r"\b(?P<v>median|mean|average|maximum|minimum|p\d{2,3})\b",
 "method":r"\b(?:method|using|algorithm)\b\s*[:=]?\s*(?P<v>[\w+-]+)",
 "control_name":r"\b(?:control|baseline)\s+(?:is|was|named)\s+(?P<v>[\w+-]+(?:\s+(?:v?\d+(?:\.\d+)*))?)",
 "material":r"(?:material|catalyst|with|over)\s*[:=]?\s*(?P<v>[\w/+-]+)(?=\s*[.,;]|\s+for\b)",
 "pollutant":r"(?:pollutant|dye|of)\s*[:=]?\s*(?P<v>[\w-]+(?:\s+[\w-]+){0,2})(?=\s+(?:with|over|using)\b|\s*[,;])",
 "conclusion":r"(?P<v>[^.;。\n]*(?:than (?:the |an )?[^.;。\n]*(?:control|baseline)|direction vs [^.;。\n]+|相比[^.;。\n]+))",
 "limitations":r"(?P<v>[^.;。\n]*(?:limitation|uncertain|not significant|未报告|未显著)[^.;。\n]*)",
 "replicates":r"(?P<v>\d+\s*(?:runs|replicates|trials|次))",
 "sample_size":r"(?P<v>\d+\s*(?:samples|个样本))"
}
EXCLUDE={"raw_unit","raw_value","metric","control","units","unit","budget","version"}
DIRECTIONS=("control","baseline","reference","对照","基线")
def citation(item,raw,quote=None):
    return [item["n"],raw,quote or raw]


def context(cat,records):
    """Use a value across sections only if unambiguous within the same source."""
    out={};ambiguous=[]
    labels=set(cat["fields"]+cat["budgets"]+cat["dimensions"]+list(CONTEXT))
    labels.update(["dose","C0","pH","temperature","light","CPU","GPU","baseline","mode","scenario",
                   "regime","subgroup","workload","substrate","exposure","matrix"])
    explicit={}
    for k in sorted(labels-EXCLUDE):
        tag=re.escape(k).replace("_",r"[_ ]")
        explicit[k]=r"(?<!\w)"+tag+r"\s*[:=：]\s*(?P<v>[^;，,。\n|]+?)(?=\.(?:\s|$)|[;，,。\n|]|$)"
    for k,pat in explicit.items():
        alternatives=[pat]
        if k in CONTEXT:
            alternatives.append(CONTEXT[k])
        if k in cat["budgets"] or k in ("dose","pH","temperature","C0","memory"):
            alternatives.append(rf"(?<!\w){re.escape(k)}(?:\s+budget)?\s*(?:[=:]\s*)?(?P<v>{NUMBER}\s*(?:[a-zA-Zμµ°][\w/·°^-]*)?)")
            alternatives.append(rf"(?P<v>(?:[a-z]\s*=\s*)?{NUMBER}\s+{re.escape(k)}\b)")
        if k in ("CPU","GPU","hardware","device","resolution","baseline","platform"):
            alternatives.append(rf"(?<!\w){re.escape(k)}\s+(?P<v>[\w-]+)")
        candidates={}
        for regex in alternatives:
            for rec in records:
                for m in re.finditer(regex,rec["text"],re.I):
                    raw=m["v"].strip().rstrip(".,")
                    if not raw or len(raw)>180:
                        continue
                    if k=="task" and raw.lower() in ("with","for","based","of","and","on"):
                        continue
                    candidates.setdefault(raw,citation(rec,raw,m[0].strip().rstrip(".,") or raw))
            if candidates:
                break
        if len(candidates)==1:
            out[k]=next(iter(candidates.values()))
        elif candidates:
            ambiguous.append(k)
    if "dataset" in out:
        out.setdefault("data",out["dataset"])
        out.setdefault("object",out["dataset"])
    elif "pollutant" in out:
        out.setdefault("object",out["pollutant"])
    return out,ambiguous


def proposals(cat):
    by_doc=defaultdict(list)
    for item in cat["index"]:
        if not item.get("reference_section"):
            by_doc[item["source_document_id"]].append(item)
    extras="|".join(map(re.escape,cat["metrics"]))
    metrics="|".join(s for s in (extras,ENDPOINTS.replace("\n","")) if s)
    point=re.compile(rf"(?<![A-Za-z_])(?P<metric>{metrics}){SEPARATOR}{NUMBER_UNIT}",re.I)
    arms=[]; alerts=[]; notes=[];seen=set()
    for doc,records in by_doc.items():
        # Conditions repeated next to the endpoint must be cited at that location.
        # An isolated missing budget cannot borrow a different group's exposure.
        locations=[rec for rec in records if point.search(rec["text"])]
        defaults,amb=context(cat,records if len(locations)<2 else
                             [rec for rec in records if rec not in locations])
        if amb:
            alerts.append(f"{doc} 多个候选，按组核对 {','.join(amb)}")
        before=len(arms)
        for r in records:
            text=r["text"]
            matches=[x for x in point.finditer(text) if not (
                x["unit"] in ("%","％") and re.match(
                r"\s*(?:CI\b|confidence interval|置信区间)",text[x.end():],re.I))]
            paired=list(PAIRED.finditer(text))
            main_matches=[x for x in matches if not any(
                          text[max(0,x.start()-28):x.start()].strip().lower().endswith(t) for t in DIRECTIONS)]
            for m in matches:
                metric=m["metric"]
                prev=text[max(0,m.start()-28):m.start()].strip().lower()
                if any(prev.endswith(tag) for tag in DIRECTIONS):
                    continue
                if metric.lower() in {"time","duration"} and metric.lower() in [s.lower() for s in cat["budgets"]]:
                    continue
                raw,unit=m["value"],m["unit"].rstrip(".")
                if not unit or unit.casefold() in {"at","and","was","or","for","from","on","to","of","in","with","times"}:
                    continue
                q=m[0].rstrip(".")
                local,unclear=context(cat,[r])
                if unclear:
                    alerts.append(f"{doc}/{r['paragraph_id']} 条件需核实 {','.join(unclear)}")
                identity=(doc,metric,raw,unit,q,tuple((k,v[1]) for k,v in sorted(local.items())))
                if identity in seen:
                    notes.append(f"{doc}/{r['paragraph_id']} 与前文相同的结果子句，请核实是否重复。")
                    continue
                seen.add(identity)
                vals={k:v for k,v in {**defaults,**local}.items() if k not in unclear}
                if local.get("dataset"):
                    vals["data"]=local["dataset"]
                vals.update(metric=metric,raw_unit=unit,raw_value=raw)
                controls=list(re.finditer(rf"(?:control|baseline|对照|基线)(?:\s+{re.escape(metric)})?{SEPARATOR}{NUMBER_UNIT}",text,re.I))
                same_endpoint=sum(x["metric"].lower()==metric.lower() for x in main_matches)
                if len(controls)==1 and same_endpoint==1:
                    ctrl=controls[0]
                    vals["control"]=citation(r,ctrl[0][ctrl.start("value")-ctrl.start():].rstrip("."),ctrl[0].rstrip("."))
                    if paired and len(paired)==len(main_matches)==1:
                        vals["paired_interval"]=citation(r,paired[0][0])
                    elif paired:
                        alerts.append(f"{doc}/{r['paragraph_id']} 需逐终点绑定配对差区间。")
                elif controls:
                    alerts.append(f"{doc}/{r['paragraph_id']} 多组结果或对照，需回到原文明确绑定。")
                if "conditions" not in vals:
                    for label in cat["budgets"]+["temperature","pH","split"]:
                        if label in vals:
                            vals["conditions"]=vals[label];break
                arms.append(dict(id=f"R{len(arms)+1}",n=r["n"],doc=doc,q=q,v=vals))
        if len(arms)==before:
            alerts.append(f"{doc} 无可靠自动候选，直接核对表格、主终点和原单位。")
    plan=dict(reviewed=False,arms=arms,confirm=[],claims=[],summary="",answers={},changes=notes,
              uncertainty=[],synthesize=True)
    compute=bool(arms) and all(("dataset" in a["v"] and
          any(k in a["v"] for k in ("split","CPU","GPU","hardware","device"))) for a in arms)
    if compute and not any("material" in a["v"] or "pollutant" in a["v"] for a in arms):
        plan["na"]={"material":"Computational benchmark, no physical substrate.",
                    "pollutant":"Computational benchmark, no chemical analyte."}
    rows,budget,align,_,err=build_rows(cat,{**plan,"reviewed":True})
    alerts.extend(err)
    preview=compare(rows,{"reviewed":True},budget,align,[],cat.get("tolerance"))
    by_id={r["arm_id"]:r for r in rows}
    for p in preview:
        if p["blockers"]==["needs_semantic_review"]:
            a,b=[by_id[n] for n in p["arms"]]
            ma,mb=(cat["metadata"].get(str(x["source_document_id"]),{}) for x in (a,b))
            if ma.get("title") and ma["title"]==mb.get("title") and not all(
                  first(m,("study_id","doi","DOI")) for m in (ma,mb)):
                alerts.append(f"{p['arms']} 同名但身份线索不足，先核对版本和数据是否重复。")
                continue
            plan["confirm"].append([*p["arms"],"同终点、同任务，核对条件 "+", ".join(dict.fromkeys(budget+align))])
    return plan,alerts,preview


def synthesize(rows,pairs):
    by={r["arm_id"]:r for r in rows}
    facts=[]
    def cite(row):
        return f"{row['source_document_id']}[{row['paragraph_id']}]"
    for row in rows:
        if row.get("superseded"):
            record=row["superseded"]
            refs=[x for x in rows if str(x["source_document_id"])==record["by"] and x.get("metric")==row.get("metric")]
            if record.get("replacement_arm"):
                refs=[r for r in refs if r["arm_id"]==record["replacement_arm"]]
            if len(refs)==1:
                b=refs[0]
                facts.append(dict(arms=[row["arm_id"],b["arm_id"]],kind="revision",
                    text=f"{cite(b)} 替代 {cite(row)} 的 {row['metric']} 读数，保留旧值但不计作独立重复。",
                    relation_source=record["source"]))
    for p in pairs:
        a,b=[by[k] for k in p["arms"]]
        if (p["blockers"] and "same_study" not in p["blockers"] and "superseded" not in p["blockers"]
                and a["metric"] and a["metric"]==b["metric"]):
            def direction(r):
                m=re.search(r"(?:direction vs [^:]+:\s*)(increase|decrease)\b",r.get("conclusion") or "",re.I)
                return m[1].lower() if m else None
            da,db=direction(a),direction(b)
            if {da,db}=={"increase","decrease"}:
                conditions=[k for k,v in p["dimensions"].items() if v in ("different","unknown")]
                caveat="、".join(conditions) or "内部对照及重复测量"
                facts.append(dict(arms=p["arms"],kind="context_difference",text=f"{cite(a)} 和 {cite(b)} 分别报告 {da} 与 {db}。需核实 {caveat}，方向差异不可直接归因或作数值合并。"))
        if p["blockers"]:
            continue
        diff=p["contrast"]
        label=f"{cite(a)} 与 {cite(b)} 的 {a['metric']}"
        detail=f"{label} 分别为 {diff['left']} 与 {diff['right']} {diff['value_unit']}，前者减后者为 {diff['difference']} {diff['unit']}。"
        facts.append(dict(arms=p["arms"],kind="contrast",text=detail))
        effect=pair_result(a,b)
        if effect:
            facts.append(effect)
    # Explain why other studies cannot extend a matched finding. Preserve all
    # individual exclusions in the matrix even when narrative examples are limited.
    matched={key for p in pairs if not p["blockers"] for key in p["arms"]}
    references=matched or {next((r["arm_id"] for r in rows if not r.get("superseded")),None)}
    nearest={}
    for p in pairs:
        candidate=references.intersection(p["arms"])
        if not p["blockers"] or len(candidate)!=1:
            continue
        anchor=next(iter(candidate))
        other=next(x for x in p["arms"] if x!=anchor)
        if other in matched or by[other].get("superseded") or "same_study" in p["blockers"]:
            continue
        diff={k for k,d in p["checks"].items() if d["state"] in ("unknown","different")}
        score=(len(diff & {"metric","task","units"}),len(diff),str(by[anchor]["source_document_id"]),str(by[anchor]["paragraph_id"]))
        if diff and (other not in nearest or score<nearest[other][0]):
            nearest[other]=(score,p)
    excluded=set()
    for _,p in sorted(nearest.values(),key=lambda e:e[0]):
        if len(excluded)>=5:
            break
        a,b=[by[x] for x in p["arms"]]
        details=[]
        for k,d in p["checks"].items():
            if d["state"] in ("unknown","different"):
                raw=["未核实" if v is None else v for v in d["values"]]
                labels=[f"{v} @{row['cells'][k]['paragraph_id']}" if k in row["cells"]
                        and row["cells"][k].get("paragraph_id") not in (None,row["paragraph_id"]) else v
                        for v,row in zip(raw,(a,b))]
                details.append(k+"（"+" / ".join(labels)+"）")
        reason=tuple(sorted(p["blockers"]))
        if not details or reason in excluded:
            continue
        excluded.add(reason)
        left,right=[row.get("within_study",{}) for row in (a,b)]
        apparent=({left.get("direction"),right.get("direction")}=={"higher","lower"}
                  and a["metric"]==b["metric"] and left.get("unit")==right.get("unit"))
        note="方向相反但条件不同，不能认定为同条件冲突。" if apparent else "仅作条件性对照。"
        facts.append(dict(kind="context_difference" if apparent else "scope",arms=p["arms"],
            text=f"{cite(a)} 与 {cite(b)} 的可比性受 {', '.join(details[:3])} 限制。"+note))
    return facts
