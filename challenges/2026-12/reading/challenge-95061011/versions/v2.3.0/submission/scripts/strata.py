"""Summarize every requested operating condition under an explicit all-points rule."""
from decimal import Decimal as D
from itertools import combinations
from effects import cite

def key(value):
    return str(value).strip().casefold()

def literal(k,raw,wanted):
    if raw is None or wanted is None:
        return False
    if k in ("metric","statistic","task","averaging"):
        return key(raw)==key(wanted)
    return raw==wanted

def match(r,k,wanted):
    """Accept alternate representations only with compatible literal source evidence."""
    if literal(k,r.get(k),wanted):
        return True
    if k=="control" and r.get("control_name") is not None:
        return r["control_name"]==wanted
    if k in ("unit","units") and k not in r:
        return r.get("raw_unit")==wanted
    if k not in ("task","platform") or not isinstance(wanted,str):
        return False
    a=r["cells"].get("task",{})
    b=r["cells"].get("dataset",{})
    if not (a.get("quote") and b.get("quote") and a.get("paragraph_id")==b.get("paragraph_id")):
        return False
    # Join overlapping spans exactly as printed. Do not drop the dataset version
    # or guess that similarly named configurations are equivalent.
    overlap=a["end"]-b["start"]
    if not 0<overlap<=min(len(a["quote"]),len(b["quote"])) or a["quote"][-overlap:]!=b["quote"][:overlap]:
        return False
    combined=a["quote"]+b["quote"][overlap:]
    if k=="platform":
        return not r.get("platform") and combined.endswith(" on "+wanted) and b.get("value")==wanted
    return combined==wanted

def signed(row):
    within=row.get("within_study")
    if not within:
        return cite(row)+" 未核实对照差值"
    value=within["difference"]
    unit="个百分点" if within["unit"]=="percentage points" else within["unit"]
    return cite(row)+" "+("+" if D(value)>0 else "")+value+" "+unit

def assess(rows,pairs,rule):
    """Assess stated conditions separately. A missing stratum is not evidence of success."""
    field=rule.get("by")
    levels=rule.get("levels")
    minimum=rule.get("minimum")
    direction=rule.get("better")
    target=rule.get("target",{})
    if (not isinstance(field,str) or not isinstance(levels,list) or not levels or
        not all(isinstance(x,(str,int,float)) for x in levels) or
        not isinstance(minimum,int) or minimum<1 or direction not in ("higher","lower")
        or not isinstance(target,dict) or field in target or len(set(levels))!=len(levels)):
        return {"status":"review","reason":"请核实分层字段、全部目标层级、独立测量数和优劣方向。"}
    groups={v:[] for v in levels}
    selected=[]; excluded=[];side=[];revisions=[]
    for r in rows:
        reasons=[k for k,v in target.items() if not match(r,k,v)]
        reasons.extend(k for k in ("superseded","secondary_report_of","ambiguous_version") if r.get(k))
        v=r.get(field)
        if v not in levels:
            reasons.append(field)
        if reasons:
            excluded.append(dict(arm=r["arm_id"],reasons=reasons))
            if r.get("superseded"):
                info=r["superseded"]
                label=str(info["by"])
                if info.get("replacement_paragraph") is not None:
                    label+=f"[{info['replacement_paragraph']}]"
                revisions.append(cite(r)+"→"+label)
            elif not r.get("secondary_report_of"):
                why=[]
                for k in reasons:
                    if k=="control" and r.get("control_name"):
                        why.append("对照="+r["control_name"])
                    else:
                        why.append(k+"未报告" if r.get(k) is None else k+"="+str(r[k]))
                side.append(signed(r)+"（"+"、".join(why)+"）")
            continue
        groups[v].append(r)
        selected.append(r["arm_id"])
    allowed={frozenset(p["arms"]) for p in pairs if not p["blockers"]}
    findings=[]; allgood=[]; bad=[]; uncertain=[]; ties=[]
    for level,group in groups.items():
        ids=[r["arm_id"] for r in group]
        can_compare=all(frozenset([i,j]) in allowed for i,j in combinations(ids,2))
        independent=len({r["study_id"] for r in group})
        untrusted=not can_compare or independent!=len(group)
        good=[];against=[];zero=[];unknown=[]
        for r in group:
            within=r.get("within_study")
            if not within or untrusted:
                unknown.append(r["arm_id"])
            else:
                delta=D(within["difference"])*(1 if direction=="higher" else -1)
                (good if delta>0 else against if delta<0 else zero).append(r["arm_id"])
        if against or zero:
            status="not_met"
        elif untrusted or unknown or independent<minimum:
            status="review"
        else:
            status="met"
        allgood+=good;bad+=against;uncertain+=unknown;ties+=zero
        why={"met":"满足工单","not_met":"不满足","review":"证据不足"}[status]
        if untrusted:
            why+="，存在不可比或重叠的测量"
        elif independent<minimum:
            why+=f"，仅{independent}项独立结果，至少需{minimum}项"
        elif unknown:
            why+="，对照差值未核实"
        elif zero:
            why+="，包含与对照持平的结果"
        elif against:
            why+="，存在反向结果"
        details="、".join(signed(x) for x in group) or "未取得匹配测量"
        findings.append(dict(level=level,matched=ids,independent=independent,status=status,
                      support=good,against=against,ties=zero,unknown=unknown,
                      statement=f"{level} {why}（{details}）"))
    result="met" if all(g["status"]=="met" for g in findings) else (
           "not_met" if any(g["status"]=="not_met" for g in findings) else "review")
    statement={"met":"各工况均满足指定点值条件。","not_met":"不宜全面切换。","review":"暂缓全面切换。"}[result]
    statement+="；".join(g["statement"] for g in findings)+"。"
    followup=[]
    if revisions:
        followup.append("按勘误 "+"、".join(revisions)+" 更新，仅替换指定范围。")
    if side:
        followup.append("另列 "+"、".join(side)+"，不用于支持或否决目标工况。")
    if result!="met":
        followup.append("对未通过或证据不足的工况，在相同版本、预算和对照下独立复测，保留反向记录并核查原始日志。")
    if bad or ties:
        followup.append("只要任一有效测量仍未严格改善，新增正例也不能使该工况通过。")
    followup.append("以上为各次主值减同次对照。点值符合规则不代表统计显著或适用于其他工况。")
    return dict(status=result,rule=rule,matched=selected,excluded=excluded,strata=findings,
                support=allgood,against=bad,unknown=uncertain,inconclusive=ties,statement=statement,
                follow_up="".join(followup))
