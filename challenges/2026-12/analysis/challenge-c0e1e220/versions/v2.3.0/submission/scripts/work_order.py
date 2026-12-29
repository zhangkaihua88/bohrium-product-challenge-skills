"""Resolve instructions against actual fields, then compute a per-outcome analysis population."""
import csv
import math
import re
import tempfile
from pathlib import Path
import stat_io as io

NUMBER=r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"


def literal(text):
    return r"(?<![a-z0-9_])"+re.escape(text)+r"(?![a-z0-9_])"


def describe(spec):
    return " ".join(str(spec.get(k) or "") for k in ("description","label","notes","meaning","role"))


def missing_for(tokens,field,definitions):
    return tokens | set(definitions.get(field,[]))


def missing_codes(spec):
    values=[]
    for key in ("missing","missing_value","missing_values","missing_code","missing_codes","na_values"):
        value=spec.get(key)
        if value is not None and value!="":
            values.extend(value if isinstance(value,list) else [value])
    text=describe(spec)
    marker=r"(?:未采到|无读数|无效|缺测|缺失|未测|missing|invalid|not recorded)"
    for pattern in (rf"({NUMBER})\s*(?:表示|为|代表|=|means?|is)?\s*{marker}",
                    rf"{marker}\s*(?:码|值|编码|value|code)?\s*(?:是|为|=|:|：)\s*({NUMBER})"):
        values.extend(re.findall(pattern,text,re.I))
    normalized=set()
    for v in values:
        normalized.add(str(v).lower().strip())
        try:
            num=float(v)
            if num.is_integer():
                normalized.update((str(int(num)),str(num)))
        except (ValueError,TypeError,OverflowError):
            pass
    return sorted(normalized)


def bound(task,k,unit):
    # An upper bound supports a strict decrease, a lower bound supports a strict increase.
    # Do not infer a direction from the sign of the observed estimate.
    pattern=(literal(k)+r"[\s\W]{0,5}(?:的|the)?\s*(?:95\s*%\s*)?"
             r"(?:(?:置信)?区间的?)?\s*(上限|上界|下限|下界|upper|lower)"
             r"\s*(?:confidence\s*)?(?:limit|bound|endpoint)?\s*(?:must be|is|应|需|须)?\s*"
             r"(低于|小于|高于|大于|below|above|<|>)\s*("+NUMBER+r")\s*([A-Za-zµμΩ°/%]+)?")
    hits=re.findall(pattern,task,re.I)
    if len(hits)!=1:
        return None
    side,op,value,reported=hits[0]
    key="high" if side.lower() in ("上限","上界","upper") else "low"
    lt=op.lower() in ("低于","小于","below","<")
    if (key=="high")!=lt:
        return None
    if not unit or reported and reported!=unit:
        raise ValueError(f"请核实 {k} 门槛单位 {reported!r} 与字典单位 {unit!r}。")
    return dict(endpoint=key,operator="<" if lt else ">",value=float(value),unit=unit)


def resolve(case,t,dictionary,task,tokens):
    c=dict(case)
    task=task.replace("−","-").replace("\u00a0"," ")
    meta={"outcomes":[],"missing":{},"limits":{}}
    columns=t.columns
    for k in columns:
        v=missing_codes(dictionary.get(k,{}))
        if v:
            meta["missing"][k]=v
    def match_roles(regex):
        return [x for x in columns if re.search(regex,describe(dictionary.get(x,{})),re.I)]
    if not any(c.get(k) for k in ("key_columns","unique_key","id_columns")):
        keys=match_roles(r"唯一(?:采集|读数|记录|流水|行)(?:号|键|编号|标识)|unique\s+(?:record|reading|run|acquisition)\s+(?:id|key)|primary[_ ]key")
        if len(keys)==1:
            c["key_columns"]=keys
    is_paired=bool(c.get("paired") or c.get("design") in ("paired","within","matched") or
                   (not c.get("design") and re.search(r"配对|成对|\bpaired\b|matched pairs",task,re.I)
                    and not re.search(r"不配对|非配对|没有匹配|unpaired|independent groups|not paired",task,re.I)))
    if is_paired:
        c["paired"]=True
    if not c.get('experimental_unit') and not c.get('unit_column'):
        units=match_roles(r"experimental_unit|pair(?:ing)?[_ ](?:id|key)|subject[_ ]?id|配对(?:键|ID|标识)|独立(?:设备|单元|样本)(?:号|标识|编号)|同一[^，。,.;\s]{1,12}(?:标识|编号|ID)")
        if len(units)==1:
            c["experimental_unit"]=units[0]
    # Match direction to actual category names. Only use unique matches.
    candidates=[]
    for j,k in enumerate(columns):
        if k in (c.get("experimental_unit"),*(c.get("key_columns") or [])):
            continue
        if c.get("group_column") and c["group_column"]!=k:
            continue
        levels=list(dict.fromkeys(str(r[j]).strip() for r in t.rows if str(r[j]).strip().lower() not in tokens))
        if not 2<=len(levels)<=12:
            continue
        others=[v for v in levels if re.search(literal(v),task,re.I)]
        for x in others:
            for y in others:
                if x!=y and re.search(literal(x)+r"\s*(?:减去?|minus|[−-])\s*"+literal(y),task,re.I):
                    candidates.append((k,x,y,levels))
    if len(candidates)==1:
        k,x,y,levels=candidates[0]
        c.setdefault('group_column',k)
        if len(levels)==2 or c.get('cleaning',{}).get('where'):
            c.setdefault("group_order",[x,y])
    if c.get("kind") in ("summary","correlation","categorical","describe") or c.get('mean_column') or c.get('reference'):
        return c,meta
    if not c.get("group_column"):
        groups=match_roles(r"\bgroup\b|分组|试验组|experimental condition|处理条件|对照组")
        if len(groups)==1:
            c["group_column"]=groups[0]
    if c.get("value_columns"):
        outcomes=c["value_columns"]
    elif c.get("value_column"):
        outcomes=[c["value_column"]]
    elif c.get("group_column"):
        excluded={c.get("experimental_unit"),c["group_column"],*(c.get("key_columns") or [])}
        values=[f for f in io.numeric_columns(t,dictionary,tokens) if f not in excluded]
        outcomes=[f for f in values if re.search(literal(f),task,re.I)]
        outcomes.sort(key=lambda f:re.search(literal(f),task,re.I).start())
    else:
        outcomes=[]
    if any(x not in columns for x in outcomes) or len(set(outcomes))!=len(outcomes):
        raise ValueError("分析列与原表不对应或有重复。")
    if outcomes:
        c["value_column"]=outcomes[0]
        meta["outcomes"]=outcomes
        for k in outcomes:
            rule=bound(task,k,dictionary.get(k,{}).get('unit'))
            if rule:
                meta["limits"][k]=rule
    if meta["limits"] and re.search(r"(?:或|either|\bor\b)",task,re.I):
        meta["uncertain_logic"]=True
    if meta["limits"]:
        c.setdefault("estimand","mean")
    if meta.get('uncertain_logic') or len(meta["limits"])>0 and len(meta["limits"])<len(outcomes):
        c["review_limits"]=True
    return c,meta


def read_csv(file):
    with file.open(encoding='utf-8-sig',newline="") as f:
        return list(csv.DictReader(f))


def compute(t,p,case,tokens,o,out,prepare,write):
    """Compute each requested endpoint independently, retaining provenance and its own denominator."""
    from stat_analysis import decisions,interval,num,prob
    if p["by"] or p.get("reference"):
        raise ValueError("多结局分层或指定基准设计需按问题分别建模。")
    if p["paired"] and not p["uid"]:
        raise ValueError("缺少可靠的配对标识。请根据原始字典指定 --uid。")
    if p["paired"] and len(p["order"])!=2:
        raise ValueError("需明确两个条件差值方向，使用 --order 第一组 第二组。")
    if p.get("block"):
        raise ValueError(p["block"])
    p["multi"]=True
    results={}
    reports={}
    all_rows=[]
    ledger=[]
    pairs=[]
    all_ids=[]
    family=[]
    warnings=o["uncertainty"]
    write(out/"source_snapshot.csv",t.columns,t.rows)
    o["source_snapshot"]="source_snapshot.csv"
    o["analysis_table"]="cleaned.csv"
    for key in p["outcomes"]:
        unit=o["data_dictionary"].get(key,{}).get("unit") or (p["unit"] if key==p["value"] else None)
        plan=dict(p,value=key,unit=unit)
        z={"status":"success","uncertainty":[],"change_records":[],"tests":{},"assumptions":{},
           "descriptive":{},"confidence_intervals":{},"effect_sizes":{},"interpretation":{}}
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            root=Path(tmp)
            data,_,_=prepare(t,plan,case,missing_for(tokens,key,p["field_missing"]),z,root)
            for e in read_csv(root/"row_audit.csv"):
                ledger.append([key,e["source_row"],e["action"],e["copy_of"],e["clean_row"]])
        z["sample_size"]=len(data)
        decisions(data,plan,z)
        if z["status"]!="success":
            o["status"]="partial"
        by_id={}
        for i,u,g,s,v in data:
            all_rows.append([key,i,u,g,v,unit])
            by_id.setdefault(u,{})[g]=(i,v)
        if p["paired"] and z["descriptive"].get("n_pairs"):
            x,y=p["order"]
            for u,m in by_id.items():
                pairs.append([key,u,x,y,m[x][1],m[y][1],m[x][1]-m[y][1],unit,m[x][0],m[y][0]])
            all_ids.append(set(by_id))
        elif p["paired"]:
            all_ids.append(set())
        h=z["cleaning"]
        test=z["tests"]
        ci=z["confidence_intervals"].get("difference_ci95")
        r=dict(outcome=key,unit=unit,n=z["sample_size"],method=test.get("method"),
            estimate=ci.get("estimate") if ci else None,ci95=[ci["low"],ci["high"]] if ci else None,
            statistic=test.get("statistic"),df=test.get("df"),p_value=test.get("p_value"),
            effect_sizes=z["effect_sizes"],missing=h["missing_by_column"].get(key,0),
            excluded_unpaired_rows=h["action_counts"].get("incomplete_pair",0))
        if r["p_value"] is not None:
            family.append(r)
        if test.get("reason"):
            r["reason"]=test["reason"]
        if ci:
            r['contrast']=ci['contrast']
        elif not p["paired"]:
            r["group_means"]={g:a.get("mean") for g,a in z["descriptive"].get("groups",{}).items()}
        if key in p["limits"] and ci:
            rule=p["limits"][key]
            tip=ci[rule["endpoint"]]
            r["criterion"]=dict(rule,observed=tip,met=bool(tip<rule["value"] if rule["operator"]=="<" else tip>rule["value"]))
        if h["missing_by_column"].get(key):
            warnings.append(f"{key} 缺 {r['missing']} 次读数。缺测若与响应相关，完整样本可能有偏。")
        warnings.extend(w for w in z["uncertainty"] if w not in warnings)
        results[key]=r
        reports[key]=z
    bound_p=0.
    for i,r in enumerate(sorted(family,key=lambda x:x["p_value"])):
        bound_p=max(bound_p,min(1.,(len(results)-i)*r["p_value"]))
        r["p_holm"]=bound_p
    o.update(results=results,sample_size={k:r['n'] for k,r in results.items()},
             cleaned_table="cleaned.csv",endpoints=reports,
             method="Separate endpoint analyses with Holm adjustment",
             tests={k:v["tests"] for k,v in reports.items()},
             effect_sizes={k:v["effect_sizes"] for k,v in reports.items()},
             descriptive={k:v["descriptive"] for k,v in reports.items()},
             confidence_intervals={k:v["confidence_intervals"] for k,v in reports.items()},
             cleaning={k:v['cleaning'] for k,v in reports.items()},
             missing_values={k:v['missing'] for k,v in results.items()},
             duplicates=next(iter(reports.values()))["duplicates"],
             assumptions={k:v["assumptions"] for k,v in reports.items()})
    if pairs:
        write(out/"pairs.csv",["outcome","id","first","second","first_mean","second_mean","difference","unit","first_row","second_row"],pairs)
        o["pairs"]="pairs.csv"
    write(out/"cleaned.csv",["outcome","row","id","group","value","unit"],all_rows)
    write(out/"row_audit.csv",["outcome","source_row","action","copy_of","clean_row"],ledger)
    o["change_records"]=[dict(outcome=k,counts=z["cleaning"]["action_counts"]) for k,z in reports.items()]
    o["outliers"]={k:v["outliers"] for k,v in reports.items()}
    o["cleaning_rules"]={k:v["cleaning_rules"] for k,v in reports.items()}
    o["retained_n"]=next(iter(reports.values()))["retained_n"]
    intro=[]
    if all_ids and len(all_ids)>1:
        common=set.intersection(*all_ids)
        o["common_pairs"]=len(common)
        if any(x!=all_ids[0] for x in all_ids):
            warnings.append(f"各项配对成员不同，只有 {len(common)} 个单元在所有结局上均完整，分母不能互换。")
    warnings.append("Holm 调整同一工单各主检验的零差异 p 值。单项区间未作同时覆盖校正，反映均值差精度，不保证个体表现。")
    rules=[r.get("criterion",{}) for r in results.values()]
    if p['limits']:
        ready=not case.get("review_limits") and all(rules) and o["status"]=="success"
        decision=all(v.get("met",False) for v in rules) if ready else None
        if not ready:
            o["status"]="partial"
            intro.append("有条件未能确认，暂缓判断。")
        elif decision:
            intro.append("各项区间均满足指定条件，支持按约定范围试用。")
        else:
            failed="、".join(k for k,v in results.items() if not v["criterion"]["met"])
            intro.append(f"暂不建议试用。{failed} 的区间没有满足指定条件。")
        o["decision"]={"all_met":decision,"requirements":p["limits"]}
    for key,r in results.items():
        if r["ci95"]:
            suffix=" "+str(r["unit"] or "（单位待核）")
            text=(f"{key}（n={r['n']}）{r['contrast']} 均值差 {num(r['estimate'])}{suffix}，"
                  f"95% CI [{num(r['ci95'][0])}, {num(r['ci95'][1])}]{suffix}，"
                  f"t({num(r['df'])})={num(r['statistic'])}，{prob(r['p_value'])}，Holm {prob(r['p_holm'])}。")
            if r.get("criterion"):
                rule=r["criterion"]
                text+=("上限" if rule["endpoint"]=="high" else "下限")+f" {num(rule['observed'])}{suffix} "
                text+=("满足" if rule["met"] else "不满足")+f" {rule['operator']} {num(rule['value'])}{suffix}。"
                if not rule['met'] and r["ci95"][0]<=rule["value"]<=r["ci95"][1]:
                    text+="区间跨过门槛，尚不能确定真实均值差落在哪一侧。"
            intro.append(text)
        else:
            intro.append(key+" "+reports[key]["interpretation"]["text"])
    if p['paired'] and len(all_ids)>1 and any(x!=all_ids[0] for x in all_ids):
        intro.append(f"各指标使用各自的完整配对，共同完整单元只有 {o['common_pairs']} 个。若缺测与表现有关，结论可能偏倚。")
        common=set.intersection(*all_ids)
        if common:
            for key,r in results.items():
                common_delta=[a[6] for a in pairs if a[0]==key and a[1] in common]
                if common_delta:
                    r["common_subset"]={"n":len(common_delta),"mean_difference":math.fsum(common_delta)/len(common_delta)}
    diagnostic=[]
    for key,z in reports.items():
        test=z["assumptions"].get("normality",{}).get("difference") or {}
        if test.get("p_value") is not None and test["p_value"]<.05:
            diagnostic.append(key)
    if diagnostic:
        intro.append("、".join(diagnostic)+" 的配对差偏离正态，小样本 t 区间需谨慎解读。")
    o["summary"]="".join(intro)
    o["interpretation"]=dict(text=o["summary"],caveats=warnings)
    o["quality_checks"]=dict(audit_rows=len(ledger),outcome_count=len(results),family_count=len(family))
    rows=["# "+o["case_id"],"",intro[0],*["\n"+x for x in intro[1:]],"",
          "## 复算依据","",f"主表 {p['source']} 共 {len(t)} 行。重导剔除 {o['duplicates']['removed']} 行。"
          "每个指标单独处理缺测。源行从 1 开始，按指标和分析行号核对 row_audit.csv 与 cleaned.csv。","","| 指标 | 组别 | n | 均值 | 样本 SD | 中位数 | Q1 | Q3 |",
          "|---|---|---:|---:|---:|---:|---:|---:|"]
    for k,z in reports.items():
        for g,v in z["descriptive"].get("groups",{}).items():
            rows.append("| "+" | ".join([k,g]+[num(v.get(f)) for f in ("n","mean","sd","median","q1","q3")])+" |")
    for k,z in reports.items():
        rows+=["",f"### {k}","",z['tests'].get('reason','')]
        for label,v in z["assumptions"].get("normality",{}).items():
            rows.append(f"- {label}，{v.get('method') or '不可检验'}，{prob(v.get('p_value'))}。")
        a=z["assumptions"].get("variance",{})
        if a:
            rows.append("- "+(a.get("reason") or f"{a['method']}，{prob(a.get('p_value'))}。"))
        rows.append(f"- 缺失读数 {results[k]['missing']}，IQR 标记 {z['outliers']['total_flagged']} 行，未自动删除。")
    try:
        plot(results,p,out,o)
    except Exception as exc:
        o["status"]="partial"
        o["anomalies"].append({"type":"plot","reason":str(exc)})
    if o['figures']:
        rows+=["","![各项均值差](figures/fig1.png)"]
    rows+=["","## 限制",""]+["- "+w for w in warnings]
    o["report"]="\n".join(rows)+"\n"
    (out/"report.md").write_text(o["report"],encoding="utf8")
    o["report_path"]="report.md"


def plot(results,p,out,o):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    values=[r for r in results.values() if r.get("ci95")]
    if not values:
        return
    matplotlib.rcParams['svg.hashsalt']='estimates'
    fig,axes=plt.subplots(len(values),1,figsize=(7.4,2*len(values)+.6),squeeze=False,layout="constrained")
    fig.suptitle(values[0]["contrast"]+"  |  mean difference and individual 95% CI",fontsize=13)
    for (ax,),r in zip(axes,values):
        low,high=r["ci95"]
        rule=r.get('criterion')
        ax.axvline(0,color="#65808c",ls='--',lw=1.2)
        if rule:
            ax.axvline(rule['value'],color="#ba531c",lw=1.6)
        ax.plot([low,high],[0,0],marker='|',ms=12,color="#205978",lw=2.7)
        ax.scatter(r['estimate'],0,s=78,zorder=4,color="#0a7169",edgecolors="white")
        ax.set_title(r['outcome']+"  ("+str(r['unit'] or '?')+f")    n = {r['n']}",loc='left',fontsize=11)
        ax.set_title(f"{r['estimate']:+.4g}  [{low:.4g}, {high:.4g}]",loc='right',fontsize=10)
        ax.set_yticks([])
        ax.margins(x=.12)
        for side in ("left","right","top"):
            ax.spines[side].set_visible(False)
    fig.supxlabel("Dashed: zero   |   Orange: specified limit" if p['limits'] else "Dashed: zero",fontsize=10)
    (out/"figures").mkdir(exist_ok=True)
    item={"caption":"Separate scales for each outcome. Error bars represent unadjusted two-sided 95% intervals.",
          "caption_path":"figures/fig1_caption.txt"}
    (out/item["caption_path"]).write_text(item["caption"]+"\n","utf8")
    for ext,meta in [("png",{"Software":None}),("svg",{"Date":None}),("pdf",{"CreationDate":None,"ModDate":None})]:
        item[ext]="figures/fig1."+ext
        fig.savefig(out/item[ext],dpi=220,metadata=meta)
    plt.close(fig)
    o["figures"]=[item]

