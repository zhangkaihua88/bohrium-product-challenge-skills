"""Evidence on paired differences. Never infer intervals from marginal measurements."""
import re
from decimal import Decimal as D
from evidence import NUMBER,decimal,outcome

N=NUMBER.replace("[-+]","[−+\\-]")
PAIRED=re.compile(
    rf"(?P<kind>paired\s+(?:delta|difference|change|contrast)|配对差(?:值)?|(?:outcome|method)\s*[-−]\s*control)"
    rf"[\s,:：]*(?:\()?(?P<level>\d{{1,2}}(?:\.\d+)?)\s*[%％]\s*(?:CI|confidence interval|置信区间)"
    rf"[\s:=：]*[\[(（]\s*(?P<lo>{N})\s*(?:,|，|to|至)\s*(?P<hi>{N})\s*[\])）]"
    rf"\s*(?P<unit>percentage points?|个百分点|pp\b|[μµA-Za-z][\w/·⁻¹²³^−-]*|[%％])",re.I)
LABEL={"above":"区间全为正","below":"区间全为负","unclear":"区间含零","invalid":"区间口径待核"}
def interval(row):
    within=row.get("within_study")
    if not within or not row.get("paired_interval"):
        return
    cell=row["cells"]["paired_interval"]
    raw=cell["value"]
    evidence={k:cell[k] for k in ("source_document_id","paragraph_id","quote","start","end")}
    info=within["interval"]=dict(state="invalid",evidence=evidence)
    m=PAIRED.fullmatch(raw.strip())
    if not m:
        info["reason"]="未确认区间针对配对差值、置信水平或单位"
        return
    unit=m["unit"]
    pp=unit.lower() in ("pp","percentage point","percentage points","个百分点")
    endpoints=[]
    for value in [m["lo"],m["hi"]]:
        value=value.replace("−","-")
        if within["unit"]=="percentage points":
            if not pp:
                info["reason"]="差值百分点和相对百分比不能互换"
                return
            endpoints.append(D(value))
        else:
            c=outcome(value,unit,row["metric"])
            if c is None or c["unit"]!=within["unit"]:
                info["reason"]="区间量纲与同篇差值不同"
                return
            endpoints.append(D(c["value"]))
    lo,hi=endpoints
    info.update(level=m["level"],lower=decimal(lo),upper=decimal(hi),unit=within["unit"])
    if lo>hi or not lo<=D(within["difference"])<=hi:
        info["reason"]="端点次序或区间与点估计需复查"
        return
    info["state"]="above" if lo>0 else "below" if hi<0 else "unclear"


def cite(row):
    return f"{row['source_document_id']}[{row['paragraph_id']}]"


def pair_result(a,b):
    left,right=[row.get("within_study",{}) for row in [a,b]]
    if not left or not right or left["unit"]!=right["unit"]:
        return None
    def part(row,record):
        ci=record.get("interval",{})
        suffix=""
        if "lower" in ci:
            suffix=f"（{ci['level']}% CI [{ci['lower']}, {ci['upper']}]）"
        label="个百分点" if record["unit"]=="percentage points" else " "+record["unit"]
        return f"{cite(row)} {record['difference']}{label}"+suffix
    x=left.get("interval",{});y=right.get("interval",{})
    states={x.get("state"),y.get("state")}
    flip={left["direction"],right["direction"]}=={"higher","lower"}
    if x or y:
        if ("invalid" in states or None in states or x.get("level")!=y.get("level")):
            kind="uncertain"
            note="缺少可共同解释的配对差区间，保留点估计，不判定效应矛盾。"
        elif "unclear" in states:
            kind="uncertain"
            note="至少一个区间含零，点值不能证明优势或等效。"
        elif states=={"above","below"}:
            kind="conflict"
            note="区间支持相反方向。应核查对照、样本构成及实验协议，不作共同效果承诺。"
        else:
            kind="consistent"
            note="配对差区间支持同一方向，适用范围仅限两项已核对条件。"
    else:
        kind="conflict" if flip else "control"
        note=("点估计方向相反。" if flip else "")+"需核实对照与误差，不能外推总体效应。"
    return dict(arms=[a["arm_id"],b["arm_id"]],kind=kind,text="主值减各自对照，"+part(a,left)+"，"+part(b,right)+"。"+note)


def scope(rows,pairs,rule):
    """Apply a reader-confirmed rule to a named population. No inferred weights or voting."""
    if not isinstance(rule,dict) or not rule:
        return None
    target=rule.get("target",{})
    if not isinstance(target,dict) or not target or rule.get("better") not in ("higher","lower"):
        return {"status":"review","reason":"需要工作单指定的目标条件和指标改善方向"}
    level=str(rule.get("level","")).rstrip("%")
    minimum=rule.get("minimum")
    if not isinstance(minimum,int) or minimum<1 or not level or not isinstance(rule.get("veto"),bool):
        return {"status":"review","reason":"未核实采用阈值、区间水平和否决条件"}
    matched=[]; excluded=[]
    def same_dimension(k,raw,want):
        if raw==want:
            return True
        # 'split fixed' and 'fixed' denote the same literal split in key/value text.
        if k=="split" and isinstance(raw,str) and isinstance(want,str):
            return re.sub(r"(?i)^split\s*[:=]?\s+","",raw)==want
        return False
    for r in rows:
        failures=[k for k,v in target.items() if not same_dimension(k,r.get(k),v)]
        if r.get("source_role") in ("secondary","uncertain"):
            failures.append("reported_by_other_source")
        failures += [k for k in ["superseded","secondary_report_of","ambiguous_version"] if r.get(k)]
        if failures:
            excluded.append({"arm":r["arm_id"],"reasons":failures})
        else:
            matched.append(r)
    idset={r["arm_id"] for r in matched}
    blocked=[p for p in pairs if set(p["arms"])<=idset and p["blockers"]]
    if (blocked or not matched or len({r["study_id"] for r in matched})!=len(matched)
            or len({r["source_document_id"] for r in matched})!=len(matched)):
        return dict(status="review",reason="目标行缺失、并非完全可比或研究重叠，禁止累计。",
                    target=target,excluded=excluded)
    favorable="above" if rule["better"]=="higher" else "below"
    result=dict(support=[],against=[],inconclusive=[],unknown=[])
    for r in matched:
        ci=r.get("within_study",{}).get("interval",{})
        state=ci.get("state")
        if state not in ("above","below","unclear") or ci.get("level")!=level:
            group="unknown"
        elif state=="unclear":
            group="inconclusive"
        else:
            group="support" if state==favorable else "against"
        result[group].append(r["arm_id"])
    enough=len(result["support"])>=minimum
    veto=rule["veto"] and bool(result["against"])
    status="not_met" if not enough or veto else "review" if result["unknown"] and rule["veto"] else "met"
    def docs(group):
        return "、".join(str(r["source_document_id"]) for r in matched if r["arm_id"] in result[group])
    desc={"not_met":"暂不建议采用","met":"达到指定采用条件","review":"暂缓采用，需核实缺失区间"}[status]
    count=len(result["support"])
    needed=max(0,minimum-count)
    def unique(k):
        values={r.get(k) for r in matched}
        return str(next(iter(values))) if None not in values and len(values)==1 else ""
    method,control=unique("method"),unique("control_name")
    profile=" ".join(filter(None,(unique("dataset"),unique("averaging"),unique("metric"))))
    if status=="not_met" and method:
        desc=f"暂不建议使用 {method}"+(f" 替代 {control}" if control else "")
    statement=desc+"。"+(f"按 {profile} 的" if profile else "按")+f"{level}%配对差区间，独立支持{count}项，要求至少{minimum}项。"
    statement+="，".join(docs(g)+label for g,label in (("support","支持"),("against","反向"),
        ("inconclusive","区间含零"),("unknown","区间待核")) if result[g])+"。"
    followup=[]
    if veto:
        statement+=f"{docs('against')}触发否决。"
        followup.append(f"复核{docs('against')}的原始配对数据、版本与对照设置。有效反证须保留，不能用新增支持抵消。")
    if needed:
        followup.append(f"在已有证据不变时，支持项数还差{needed}项。需同口径的独立验证。")
    if result["unknown"]:
        followup.append(f"补查{docs('unknown')}对应的配对区间。")
    if result["inconclusive"]:
        followup.append(f"{docs('inconclusive')}的区间包含零，未能确定方向。")
    if status=="met":
        followup.append("结论仅适用于工单指定条件，换用其他数据、口径或资源预算需重新验证。")
    revisions=[str(r["source_document_id"])+"→"+str(r["superseded"]["by"]) for r in rows if r.get("superseded")]
    if revisions:
        statement+="按勘误"+"、".join(revisions)+"，旧稿不计。"
    out_of_scope=[str(r["source_document_id"]) for r in rows if r["arm_id"] not in idset and not r.get("superseded")]
    if out_of_scope:
        followup.append("另列"+"、".join(out_of_scope)+"，不用于补足本条件的证据。")
    return dict(status=status,rule=rule,matched=[r["arm_id"] for r in matched],excluded=excluded,
                **result,minimum_met=enough,additional_support_needed=needed,veto_triggered=veto,
                statement=statement,follow_up="".join(followup))
