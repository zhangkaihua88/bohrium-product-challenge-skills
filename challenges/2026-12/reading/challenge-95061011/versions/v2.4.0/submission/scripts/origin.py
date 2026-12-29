"""Separate provenance of a number from the paragraph printing it."""
from decimal import Decimal as D
import operator
import re
from itertools import combinations

ATTR=re.compile(r"(?:\b(?:quoted|cited|reprinted|reproduced|adapted|taken|copied|reused|transcribed|summarized)\s+(?:from|in)"
                r"|(?:转引自|引自|摘自|转载自|复述自|据文献|引用自))\s*[:：]?\s*"
                r"(?P<doc>[\w./-]+?)\s*(?:\[\s*|#|§)(?P<pid>[\w./:-]+?)(?:\]|\s|[,;。]|[.](?:\s|$)|$)",re.I)
DERIVED=re.compile(r"\b(?:no new (?:data|experiments?|measurements?|trials?)|previous (?:work|study) reported|"
                   r"as (?:previously )?reported by|literature value|data from the literature|"
                   r"(?:quoted|reprinted|reproduced|adapted|taken) from)\b|转引自|摘自|未另做实验|未开展新实验",re.I)
PRIMARY=re.compile(r"\b(?:our (?:own )?(?:test|measurement|experiment|data|results)|we (?:measured|observed)|"
                   r"(?:independent|new) (?:trial|measurement|experiment))\b|本研究实测|自行测得|独立测量",re.I)

def name(row):
    return f"{row['source_document_id']}[{row['paragraph_id']}]"

def mark(item,metadata):
    """Return only explicit indicators. A numerical match alone never identifies reuse."""
    text=item["text"]
    matches=list(ATTR.finditer(text))
    link=item.get("quoted_from")
    if matches or link:
        trace={}
        if matches:
            m=matches[0]
            trace={"source_document_id":m["doc"],"paragraph_id":m["pid"],
                   "attribution_quote":m[0],"start":m.start(),"end":m.end()}
        if isinstance(link,dict):
            trace.update({k:link[k] for k in ("source_document_id","paragraph_id") if k in link})
            trace["field"]=item["locator"]+".quoted_from"
        if len(matches)>1 or (PRIMARY.search(text) and matches and not re.search(r"no new",text,re.I)):
            return {"source_role":"uncertain","reported_from":trace,"attribution_note":"多来源共段，请逐项核对。"}
        return {"source_role":"secondary","reported_from":trace}
    cue=DERIVED.search(text)
    if cue:
        return {"source_role":"secondary","attribution_note":cue[0]}
    explicit=str(item.get("evidence_role","")).strip().lower()
    if explicit in ("secondary","quoted","review","citation","reused"):
        return {"source_role":"secondary","attribution_note":"evidence_role="+explicit}
    if explicit in ("primary","measured","original"):
        return {"source_role":"primary"}
    report_type=str(metadata.get("report_type","")).strip().lower()
    if report_type in {"review","summary","secondary","meta-analysis","综述"} and not PRIMARY.search(text):
        return {"source_role":"secondary","attribution_note":"report_type="+report_type}
    return {"source_role":"primary" if report_type in {"original","primary","research"} or
            PRIMARY.search(text) else "reported"}

def direct(row):
    return row.get("source_role") not in ("secondary","uncertain") and not any(
        row.get(k) for k in ("superseded","ambiguous_version","secondary_report_of"))

def reconcile(rows):
    """Trace every quoted observation to one original measurement of the same endpoint."""
    table={}
    for row in rows:
        table.setdefault((str(row["source_document_id"]),str(row["paragraph_id"])),[]).append(row)
    findings=[];cautions=[]
    def value(r):
        return str(r.get("raw_value"))+" "+str(r.get("raw_unit") or "")
    for row in rows:
        if row.get("source_role") not in ("secondary","uncertain"):
            continue
        start=row
        path=[];seen=set()
        reason=None
        while start.get("source_role") in ("secondary","uncertain"):
            if start.get("source_role")=="uncertain":
                reason="多来源共段，无法唯一归属"
                break
            link=start.get("reported_from",{})
            if link.get("source_document_id") is None or link.get("paragraph_id") is None:
                reason="无完整的原始文档与段落标识"
                break
            key=(str(link["source_document_id"]),str(link["paragraph_id"]))
            if key in seen:
                reason="互引形成循环"
                break
            seen.add(key)
            refs=[r for r in table.get(key,[]) if str(r.get("metric")).casefold()==str(row.get("metric")).casefold()]
            if len(refs)!=1:
                reason="原始段落缺失或同一终点对应多项测量"
                break
            start=refs[0]
            path.append(start["arm_id"])
        if reason or not direct(start):
            row["origin_check"]="unresolved"
            cautions.append(f"{name(row)} {reason or '所引版本已更新或有歧义'}，不计为独立测量。")
            continue
        row["origin_arm"]=start["arm_id"]
        row["origin_path"]=path
        a,b=row.get("normalized"),start.get("normalized")
        if not a or not b or a["unit"]!=b["unit"]:
            state="unresolved"
        elif D(a["value"])==D(b["value"]):
            state="same_value"
        else:
            state="different_value"
        row["origin_check"]=state
        statement={"same_value":"换算后相同，只计原测一次。","different_value":"数值不符，以原件为准，须核对转录和单位。",
                   "unresolved":"无法按同一量纲核实，不作独立实测。"}[state]
        findings.append(dict(arms=[row["arm_id"],*path],kind="citation_conflict" if state=="different_value" else "citation",
            text=f"{name(row)} 转述 {value(row)}，{name(start)} 原测 {value(start)}。"+statement))
    return findings,cautions

OPS={"ge":(operator.ge,"≥"),"gt":(operator.gt,">"),"le":(operator.le,"≤"),"lt":(operator.lt,"<")}

def repeat_test(rows,pairs,rule,errors):
    """Apply an explicit count rule only to mutually comparable observations."""
    from evidence import outcome,decimal,amount,NUMBER
    try:
        doc,pid,op,raw,unit,minimum=map(str,rule)
        minimum=int(minimum)
        if minimum<1 or op not in OPS:raise ValueError
    except (ValueError,TypeError):
        return dict(status="review",reason="核实参照文档、段落、比较符、数值、单位和独立次数")
    reference=[r for r in rows if str(r["source_document_id"])==doc and str(r["paragraph_id"])==pid and direct(r)
               and r.get("source_role")=="primary"]
    if len(reference)!=1:
        return dict(status="review",reason="参照位置须对应一项明确的原始实测")
    ref=reference[0]
    limit=outcome(raw,unit,ref.get("metric"))
    if not limit or not ref.get("normalized") or limit["unit"]!=ref["normalized"]["unit"]:
        return dict(status="review",reason="阈值与参照终点的量纲不一致或含界限")
    compare,symbol=OPS[op]
    pair_index={frozenset(p["arms"]):p for p in pairs}
    cohort=[];outside=[];comments=[];passing=[];below=[]
    for row in rows:
        key=row["arm_id"]
        norm=row.get("normalized")
        if norm:
            row["converted_value"]=norm["value"]
            row["converted_unit"]=norm["unit"]
        canon={}
        for k,v in row.get("budget",{}).items():
            m=re.fullmatch(fr"({NUMBER})\s*(\S.*)",str(v))
            if m:
                data=amount(m[1],m[2])
                if data:
                    canon[k]=data["value"]+" "+data["unit"]
        if canon:
            row["converted_conditions"]=canon
        link=pair_index.get(frozenset([ref["arm_id"],key]))
        if row is ref:
            reasons=[]
        elif not direct(row):
            reasons=[row.get("source_role") if row.get("source_role") in ("secondary","uncertain") else "duplicate_or_revised"]
        elif row.get("source_role")!="primary":
            reasons=["unverified_origin"]
        else:
            reasons=link["blockers"] if link else ["same_document"]
        if reasons:
            outside.append(dict(arm=key,reasons=reasons))
            row["counted"]=False
            if row.get("source_role")=="secondary":
                row["reason"]="转引，不增加独立实测次数。"
            elif "unverified_origin" in reasons:
                row["reason"]="缺少原测归属证据。"
            elif not direct(row):
                row["reason"]="版本、研究身份或归属待核，不重复计数。"
            if direct(row):
                reasons=[k for k in reasons if k!="budget" or len(reasons)==1]
                details=[f"{k}={row.get(k) if row.get(k) is not None else '未报告'}" if k in row["cells"] else k for k in reasons]
                comments.append(name(row)+"（"+"、".join(details)+"）")
                row.setdefault("reason","条件不匹配或未核实："+"、".join(details))
            continue
        cohort.append(row)
        passed=compare(D(row["normalized"]["value"]),D(limit["value"]))
        row["meets_threshold"]=passed
        row["counted"]=True
        row["reason"]="匹配原测，达到阈值。" if passed else "匹配原测，未达到阈值。"
        (passing if passed else below).append(key)
    if len({r["study_id"] for r in cohort})<len(cohort) or any(
            pair_index.get(frozenset([a["arm_id"],b["arm_id"]]),{"blockers":[1]})["blockers"]
            for a,b in combinations(cohort,2)):
        return dict(status="review",reason="候选研究之间未全部通过两两可比性核验，不能传递合并")
    qualifies=len(passing)>=minimum
    status="review" if errors else ("met" if qualifies else "not_met")
    lead={"review":"有待核实","met":"满足指定重复条件","not_met":"不能宣称已满足重复条件"}[status]
    def measure(r):
        return f"{name(r)} {r['normalized']['value']}{r['normalized']['unit']}"
    cohort.sort(key=lambda r:r is not ref)
    readings="、".join(measure(r) for r in cohort)
    context=[ref.get(k) for k in ("material","pollutant","dataset")]
    context.extend(ref.get("budget",{}).values())
    context="、".join(dict.fromkeys(str(x) for x in context if x))
    outcome_text=f"{lead}。"+(f"限定在{context}，" if context else "")+f"{readings}，{len(passing)} 项{symbol}{raw}{unit}，需要 {minimum} 项。"
    if len(cohort)==2:
        diff=D(cohort[0]["normalized"]["value"])-D(cohort[1]["normalized"]["value"])
        outcome_text+=f"前者减后者为 {decimal(diff)}"+(" 个百分点。" if limit["unit"]=="%" else " "+limit["unit"]+"。")
    notes=[]
    if comments:notes.append("另列 "+"、".join(comments)+"，不合并。")
    if any(r.get("source_role") in ("secondary","uncertain") for r in rows):
        notes.append("转引不增加独立实测次数，逐条与原始段落核对。")
    if not qualifies:
        notes.append(f"还差 {minimum-len(passing)} 项独立达标实测，建议按相同条件复测并保留未达标值。")
    notes.append("按原始批次核实独立性。点值结论只适用于指定条件，无法替代误差分析。")
    return dict(status=status,reference=name(ref),matched=[r["arm_id"] for r in cohort],support=passing,
                against=below,excluded=outside,required=minimum,threshold=symbol+raw+unit,
                statement=outcome_text,follow_up="".join(notes))
