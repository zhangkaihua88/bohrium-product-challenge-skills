"""Run from the original case. CLI overrides select the estimand without changing the inputs."""
import argparse
from collections import Counter, defaultdict
import csv
from pathlib import Path
import json
import math
import re
import shutil
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import stat_io as io
from contract import resolve_result,contract_from_case,fields_of


def write_table(path,header,rows):
    with path.open("w",encoding="utf-8",newline="") as stream:
        writer=csv.writer(stream)
        writer.writerow(header)
        writer.writerows(rows)


def save(path,obj):
    path.write_text(json.dumps(io.json_safe(obj),ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf8")


def relative(case,root):
    dictionary,doc=io.data_dictionary(case,root)
    tables,sources,notes=io.load_tables(case,root,doc,dictionary)
    if doc:
        sources.append(dict(path=doc.name,kind="dictionary",**(
            {"sha256":io.sha256_file(doc)} if doc.is_file() and dictionary else {"error":"unreadable dictionary"})))
    addressed=[t for t in tables if dictionary and set(dictionary)<=set(t.columns) and len(t)]
    first=io.choose_primary(addressed or tables)
    if case.get("primary_source"):
        first=next((t for t in tables if t.source and t.source.name==case['primary_source']),None)
    return first,tables,sources,notes,dictionary


def select(case,table,dictionary,task,tokens):
    def role(c):
        return str(dictionary.get(c,{}).get("role","")).lower()
    def match(*names):
        for name in names:
            text=case.get(name)
            if isinstance(text,str):
                i=table.index_of(text)
                if i is not None:
                    return table.columns[i]
                if name.endswith("_column") or name in ("experimental_unit","pair_id"):
                    raise ValueError(f"{name}={text} 不在数据表内。")
    def mentioned(c):
        return bool(re.search(r'(?<![a-z0-9_])'+re.escape(c.lower())+r'(?![a-z0-9_])',task.lower()))
    def by_role(roles):
        return next((c for c in table.columns if role(c) in roles),None)
    uid=match("experimental_unit","pair_id","unit_column","subject","id_column") or by_role({"experimental_unit","subject","unit","sample"})
    group=match("group_column","group_col","group","factor")
    value=match("value_column","response","outcome","value","measure_column")
    count=match("count_column") or by_role({"count","sample_size","n"})
    spread=match("sd_column") or by_role({"sample_sd","sd","std","standard_deviation"})
    sem=match("sem_column") or by_role({"sem","standard_error"})
    avg=match("mean_column") or by_role({"mean","average"})
    lc={k.strip().lower():k for k in table.columns}
    if case.get("kind") not in ("correlation","categorical","describe","compare") and not avg:
        if ("mean" in lc and ("n" in lc or "count" in lc) and (not value or value==lc["mean"])):
            avg=lc["mean"]
    if avg and not count:
        count=next((k for k in table.columns if k.lower() in ("n","count","nobs")),None)
    if avg and count and not spread and not sem:
        spread=next((k for k in table.columns if k.lower() in ("sd","std","stdev")),None)
    if avg and count and not spread and not sem:
        sem=next((k for k in table.columns if k.lower() in ("sem","standard_error")),None)
    if not avg and count and (spread or sem):
        avg=value or next((k for k in table.columns if k.lower() in ("mean","average")),None)
    is_summary=bool(avg and count) or case.get("kind")=="summary"
    if is_summary and not group and not by_role(io.GROUP_ROLES):
        group=next((k for k in io.group_columns(table,dictionary,tokens) if k not in (avg,count,spread,sem,uid)),None)
    if is_summary and (not avg or not count or not group and not by_role(io.GROUP_ROLES) or not(spread or sem)):
        raise ValueError("请明确汇总表的分组、有效 n、均值和样本 SD/SEM。")
    if is_summary:
        value=avg
        if spread and sem:
            raise ValueError("SD 和 SEM 同时出现，请仅指定一种离散量。")
        if uid or case.get("paired") or case.get("design") in ("paired","within","matched"):
            raise ValueError("只有边际汇总量，无法恢复配对差或单元内协方差。需要原始配对或差值汇总。")
        if case.get("stratum_column") or case.get("target_mix"):
            raise ValueError("汇总样本合并不等于固定权重标准化，须按目标另算。")
        units={dictionary.get(k,{}).get("unit") for k in (avg,spread or sem)}-{None,""}
        if len(units)>1:
            raise ValueError("均值与离散量单位不一致，需要先换算。")
    second=match("value2_column","y_column")
    by=match("stratum_column","by_column")
    if case.get("target_mix"):
        by=by or by_role({"stratum","strata"})
        if not by:
            raise ValueError("请指定目标比例对应的 stratum_column。")
    candidates=[c for c in io.numeric_columns(table,dictionary,tokens) if c not in (uid,by,group)]
    named=[c for c in candidates if mentioned(c)]
    declared=by_role({"response","outcome","dependent","target","measure","value"})
    groups=[c for c in io.group_columns(table,dictionary,tokens) if c not in (uid,by,value,declared)]
    groups.sort(key=lambda c:(role(c) not in io.GROUP_ROLES,not mentioned(c)))
    kind="compare" if is_summary else case.get("kind")
    if not kind and not group and re.search(r"pearson|spearman|correlat|相关性|相关系数",task,re.I):
        kind="correlation"
    if kind in ("describe","correlation"):
        group=None
    else:
        group=group or next(iter(groups),None)
    best=[declared] if declared else named or candidates
    ambiguity=not value and len(best)>(2 if kind=="correlation" or (not group and len(best)==2 and not kind) else 1)
    value=value or next(iter(best),None)
    if group and not value:
        value=next((c for c in groups if c!=group),None)
    if not group and kind!="describe":
        second=second or next((c for c in named+candidates if c!=value),None)
    if kind and kind not in ("describe","compare","categorical","correlation"):
        raise ValueError(f"Unknown kind {kind}")
    if not value or (kind in ("compare","categorical") and not group) or (kind=="correlation" and not second):
        raise ValueError("请按实际列名指定分析列或分组列。")
    if not kind:
        if group:
            kind="categorical" if io.column_kind(value,table,dictionary,tokens)=="category" else "compare"
        else:
            kind="correlation" if second else "describe"
    design=case.get("design")
    paired=case.get("paired",design in ("paired","matched","within") or
        not design and bool(re.search(r"\bpaired (?:t|sample|comparison)|配对[样本 ]*t|成对比较",task,re.I)))
    keys=case.get("key_columns") or case.get("unique_key") or case.get("id_columns") or []
    estimand=case.get("estimand","auto")
    if estimand=="auto" and re.search(r"均值差|平均差|mean difference|difference in means|welch|average (change|difference)",task,re.I):
        estimand="mean"
    plan=dict(kind=kind,group=group,value=value,value2=second if kind=='correlation' else None,
              unit=dictionary.get(value,{}).get("unit") or case.get("unit"),uid=uid,by=by,paired=paired,design=design,
              keys=[keys] if isinstance(keys,str) else keys,order=[str(k) for k in case.get("group_order",[])],
              mix={str(k):float(v) for k,v in (case.get("target_mix") or {}).items()},
              estimand=estimand,threshold=case.get("threshold"),pairwise=case.get("pairwise",True),
              source=table.source.name if table.source else "inline")
    plan.update(summary=is_summary,count=count,spread=spread or sem,sem=bool(sem),
                reference=str(case["reference"]) if case.get("reference") is not None else None,
                margin=case.get("margin"),better=case.get("better"))
    if plan["margin"] is not None:
        plan["margin"]=float(plan["margin"])
        if plan["reference"] is None:
            raise ValueError("改善门槛需要明确对照。")
        if not plan["unit"]:
            raise ValueError("先核实测量和门槛的单位。")
    if plan["reference"] is not None and (plan["by"] or plan["paired"] or kind!="compare"):
        raise ValueError("指定对照的独立组比较不适用于相关、配对或分层设计。")
    if ambiguity:
        plan["review"]="可能有多个结局列。请确认所选字段及是否要逐个分析。"
    if design and design not in ("paired","matched","within","independent","compare","describe","categorical","correlation"):
        plan["block"]="指定设计需确认独立性和适用模型。"
    if plan["estimand"] not in ("mean","rank","auto"):
        plan["block"]="估计目标需要专门处理，不能通过自动选检验替代。"
    if paired and (not uid or kind!='compare'):
        plan["block"]="配对需要明确的单元 ID、条件列及响应。"
    if by and kind!='compare':
        plan["block"]="本脚本的目标构成估计只适用于两组均值。"
    if case.get("weight_column") or case.get("weights") or case.get("alpha",.05)!=.05:
        plan["block"]="指定的观测权重或显著性水平需要专用计算。"
    return plan


def selected(row, table, clauses):
    for rule in clauses:
        idx = table.index_of(rule["column"])
        if idx is None:
            raise ValueError("Unknown filter column " + rule["column"])
        x, target = str(row[idx]).strip(), rule["value"]
        op = rule.get("op", "in" if isinstance(target, list) else "=")
        if op in ("=", "==", "!=", "in", "not in"):
            values = target if isinstance(target, list) else [target]
            # Preserve textual codes such as 01. Numeric targets request numeric comparison.
            match = any((io.to_number(x, set()) == t if isinstance(t, (int, float))
                         else x == str(t).strip()) for t in values)
            keep = match != (op in ("!=", "not in"))
        elif op == "contains":
            keep = str(target) in x
        elif op in (">=", ">", "<=", "<"):
            v, t = io.to_number(x, set()), io.to_number(target, set())
            keep = v is not None and t is not None and {
                ">=": v >= t, ">": v > t, "<=": v <= t, "<": v < t}[op]
        else:
            raise ValueError("Unknown filter operator " + op)
        if not keep:
            return False
    return True




def summary_table(t,p,c,tokens,o,directory):
    """Pool disjoint sets only. A summary record is never one raw observation."""
    from stat_analysis import combine,compare_means
    g,k,v,s=[p[x] for x in ('group','count','value','spread')]
    cols=t.columns
    keys=p["keys"]
    if len({g,k,v,s})!=4 or not set(keys)<=set(cols):
        raise ValueError("组、计数、均值及离散量列须互异，批次键须能定位。")
    where=c.get("cleaning",{}).get("where",[])
    write_table(directory/"source_snapshot.csv",cols,t.rows)
    log=[["filtered",""] for _ in t.rows]
    group_key=defaultdict(list)
    exact={}
    copies=[]
    levels=[]
    def read(i,col):
        x=t.rows[i][cols.index(col)]
        return "" if x is None else str(x).strip()
    included=[]
    for i,r in enumerate(t.rows):
        if not selected(r,t,where):
            continue
        included.append(i)
        log[i][0]=""
        name=read(i,g)
        if name not in levels and name.lower() not in tokens:
            levels.append(name)
        raw=tuple(str(x).strip() for x in r)
        if raw in exact:
            copies.append(i+1)
            log[i][1]=exact[raw]+1
        else:
            exact[raw]=i
        if keys:
            key=tuple(read(i,col) for col in keys)
            if any(z.lower() in tokens for z in key):
                log[i][0]="missing_key"
            else:
                group_key[key].append(i)
    for ids in group_key.values():
        if any(t.rows[i]!=t.rows[ids[0]] for i in ids):
            for i in ids:
                log[i][0]="conflicting_key"
        else:
            for i in ids[1:]:
                log[i][0]="repeat_export"
    kept=[i for i in included if not log[i][0]]
    miss={col:sum(read(i,col).lower() in tokens for i in kept) for col in [g,k,v,s]}
    pieces=defaultdict(list)
    clean=[]
    for i in kept:
        name=read(i,g)
        n,m,z=[io.to_number(read(i,col),tokens) for col in (k,v,s)]
        if name.lower() in tokens or n is None or n<=0 or not n.is_integer() or m is None:
            log[i][0]="invalid_group_n_mean"
            continue
        if z is None and read(i,s).lower() not in tokens or z is not None and z<0:
            log[i][0]="invalid_spread"
            continue
        n=int(n)
        if n==1:
            if z not in (None,0):
                log[i][0]="inconsistent_singleton"
                continue
            z=0.
        if z is not None and p["sem"]:
            z*=math.sqrt(n)
        log[i][0]="included" if z is not None else "mean_only"
        pieces[name].append((n,m,z))
        clean.append([i+1,name,n,m,z])
    write_table(directory/"row_audit.csv",["source_row","action","copy_of"],[[i+1,*r] for i,r in enumerate(log)])
    write_table(directory/"cleaned.csv",["source_row","group","n","mean","sample_sd"],clean)
    order=p["order"] or levels
    p["order"]=order
    counts=dict(Counter(e[0] for e in log))
    table={name:combine(pieces[name]) for name in levels if pieces[name]}
    n=sum(x['n'] for x in table.values())
    rule="同一主键整行重复去重，键冲突隔离" if keys else "未指明主键，同值行保留"
    o.update(descriptive=dict(groups=table,value=v,unit=p["unit"],observations=n),
        groups=table,sample_size=n,retained_n=len(kept),cleaned_table="cleaned.csv",
        source_snapshot="source_snapshot.csv",duplicates=dict(exact_duplicate_rows=len(copies),
        removed=counts.get('repeat_export',0),rule=rule),missing_values=miss,
        cleaning=dict(rows_in=len(t),after_filter=len(included),rows_kept=len(kept),analysis_rows=len(clean),
         action_counts=counts,duplicate_rows_exact=len(copies),duplicate_rule=rule,missing_by_column=miss,
         aggregation="以有效 n 加权均值，合并组内与组间平方和还原样本 SD",row_audit="row_audit.csv",where=where),
        outliers=dict(method="unavailable",reason="分批摘要不能还原个体异常值。"),
        assumptions=dict(normality="unavailable",variance="individual residuals unavailable",
         design="不重叠批次中的独立观测。Welch 允许不同组方差。"))
    o["change_records"].append(dict(field="summary",value=counts,note=rule+"，已按有效样本数合并。"))
    if p['sem']:
        o["change_records"].append(dict(field=s,note="样本 SD = SEM × sqrt(n)。"))
    o["uncertainty"].append("仅有分批汇总。无法核实个体缺测、离群点、中位数或做 Shapiro/Levene 检验。均值推断要求批次不重叠、观测独立，且均值抽样分布可近似为正态。批次内相关或汇总值舍入可能改变区间。")
    if set(counts)-{"included","repeat_export","filtered"} or (not keys and copies):
        p["block"]="批次身份、有效 n、均值或离散量存在缺口。保留可算描述，核实异常后再推断。"
    if len(order)!=len(set(order)) or set(order)!=set(table):
        p["block"]="指定组别与有效批次不对应，未缩小比较族。"
    if (c.get("paired") or c.get("overlap") or c.get("independent") is False or p["estimand"]=="rank"):
        p["block"]="汇总值不足以恢复配对、重叠样本或秩分布。"
    if not keys and len(clean)>len(levels):
        o["uncertainty"].append("合并假定同组各批无交叠，没有唯一批次键，不能自动排除重导。")
    if p.get("block"):
        o["status"]="partial"
        o['interpretation']['text']=p["block"]
        o["uncertainty"].append(p["block"])
    else:
        compare_means({k:table[k] for k in order},p,o)
    return clean



def prepare(t,p,c,tokens,o,directory):
    columns=t.columns
    source=t.rows
    uid,g,v,v2,by=[p[k] for k in ("uid","group","value","value2","by")]
    needed=[c for c in (uid,g,by,v,v2) if c]
    keys=p['keys']
    if len(set(needed))<len(needed) or any(k not in columns for k in keys):
        raise ValueError("主键不存在或同一列被指定为多种分析角色。")
    def text(i,col):
        x=source[i][columns.index(col)]
        return "" if x is None else str(x).strip()
    def null(i,col):
        return text(i,col).lower() in tokens
    conditions=c.get("cleaning",{}).get("where") or []
    write_table(directory/'source_snapshot.csv',columns,source)
    logs=[["filtered","",""] for _ in source]
    grouped=defaultdict(list)
    exact={}
    repeats=[]
    active=[]
    for i,row in enumerate(source):
        if not selected(row,t,conditions):
            continue
        active.append(i)
        logs[i][0]=""
        sig=tuple(str(x).strip() for x in row)
        if sig in exact:
            repeats.append(i)
            logs[i][1]=exact[sig]+1
        else:
            exact[sig]=i
        if keys:
            if any(null(i,k) for k in keys):
                logs[i][0]="missing_key"
            else:
                grouped[tuple(text(i,k) for k in keys)].append(i)
    for ids in grouped.values():
        if any(source[i]!=source[ids[0]] for i in ids):
            for i in ids:
                logs[i][0]="key_conflict"
        else:
            for i in ids[1:]:
                logs[i][0]="repeat_export"
    retained=[i for i in active if not logs[i][0]]
    numeric=[] if p["kind"]=="categorical" else [x for x in (v,v2) if x]
    miss={x:sum(null(i,x) for i in retained) for x in needed}
    levels=list(dict.fromkeys(text(i,g) for i in retained if g and not null(i,g)))
    if len(set(p['order']))!=len(p['order']) or (p['order'] and set(levels)!=set(p["order"])):
        raise ValueError("group_order 需与筛选后的分组一一对应。选子集用 cleaning.where。")
    p["order"]=p["order"] or levels
    cells=defaultdict(list)
    member=defaultdict(set)
    values={}
    for i in retained:
        bad=[k for k in needed if null(i,k)]
        if bad:
            logs[i][0]="missing:"+",".join(bad)
            continue
        z=[io.to_number(text(i,k),tokens) for k in numeric]
        if None in z:
            logs[i][0]="invalid_number"
            continue
        u=text(i,uid) if uid else i+1
        label=text(i,g) if g else ""
        s=text(i,by) if by else ""
        member[u].add((label,s))
        values[i]=z
        cells[u,label,s].append(i)
    if not p['paired'] and uid and any(len(gs)>1 for gs in member.values()):
        if any(len({x[1] for x in gs})>1 for gs in member.values()) or p['design']!='independent':
            p['block']="同一 ID 跨组或跨层出现。请先核实组内编号、独立性和配对关系。"
    if uid and not numeric and any(len(ids)>1 for ids in cells.values()):
        p["block"]="分类读数存在重复测量，需确定单元汇总规则。"
    can_match=p["paired"] and uid and len(levels)==2 and not by
    header=needed if uid else columns
    rows=[]
    origins=[]
    data=[]
    for (u,group,s),ids in cells.items():
        if can_match and len(member[u])!=2:
            for i in ids:
                logs[i][0]="incomplete_pair"
            continue
        row=[text(ids[0],k) for k in header]
        for j,k in enumerate(numeric):
            row[header.index(k)]=math.fsum(values[i][j] for i in ids)/len(ids)
        rows.append(row)
        origins.append(ids)
        for i in ids:
            logs[i][0]="included"
            logs[i][2]=len(rows)
        data.append((len(rows),u,group,s,row[header.index(v)]))
    write_table(directory/'cleaned.csv',header,rows)
    write_table(directory/'row_audit.csv',['source_row','action','copy_of','clean_row'],[[i+1,*z] for i,z in enumerate(logs)])
    outcomes=Counter(x[0] for x in logs)
    reasons=dict(outcomes)
    warn=o['uncertainty']
    if any(outcomes[k] for k in ("key_conflict","invalid_number","missing_key")):
        warn.append("隔离了冲突键、无键或非法数值，请逐条核实。")
        o["status"]="partial"
    if any(miss.values()) or outcomes["incomplete_pair"]:
        warn.append("所需字段缺测不插补。非随机缺失可能改变结论。")
    if any(n>len(retained)/2 for n in miss.values()):
        o["status"]="partial"
        warn.append("至少一项分析字段缺测超过一半。")
    rule="主键相同且同值只取首次，冲突键全部隔离" if keys else "无主键，保留同值行并标记"
    if repeats and not keys:
        warn.append("完全相同的记录可能是重复导出，也可能是不同对象。无键时保留。")
    if not uid:
        warn.append("假定每行代表一个独立单元，需由抽样信息确认。")
    cleanup=dict(rows_in=len(source),after_filter=len(active),rows_kept=len(retained),analysis_rows=len(rows),
        action_counts=reasons,required=needed,missing_by_column=miss,duplicate_rows_exact=len(repeats),
        duplicate_rule=rule,where=conditions,missing_tokens=sorted(tokens),row_audit="row_audit.csv",
        aggregation="按单元、条件与指定分层取有效均值，每个单元等权" if uid else "每行一个观测")
    o.update(cleaned_table='cleaned.csv',source_snapshot='source_snapshot.csv',retained_n=len(retained),sample_size=len(rows),
        cleaning=cleanup,missing_values=miss,duplicates=dict(rule=rule,exact_duplicate_rows=len(repeats),
        removed=outcomes["repeat_export"],conflicting_rows=outcomes["key_conflict"]),
        cleaning_rules=dict(where=conditions,duplicate_rule=rule,aggregation=cleanup['aggregation']))
    o['change_records'].append(dict(field="sample",value=reasons,note=rule+"。"+cleanup["aggregation"]+"。"))
    buckets=defaultdict(list)
    if numeric:
        for i,u,label,s,y in data:
            buckets[label,s].append((i,y))
    flagged=[]
    for arr in buckets.values():
        if len(arr)<4:
            continue
        import numpy as np
        q1,q3=np.quantile([y for i,y in arr],[.25,.75])
        pad=1.5*(q3-q1)
        flagged.extend(i for i,y in arr if y<q1-pad or y>q3+pad)
    o["outliers"]=dict(method="1.5 IQR within group/stratum, n≥4" if numeric else "not applicable",
                       total_flagged=len(flagged),analysis_rows=flagged,retained=True)
    if flagged:
        warn.append("IQR 标记用于核查，主分析保留，不能仅凭极端程度删除。")
    if g and numeric and not by and not p["paired"] and not uid:
        for name,omitted in [('excluding_IQR',set(flagged)),('one_copy',{j+1 for j,x in enumerate(origins) if x[0] in repeats})]:
            if not omitted:
                continue
            avgs={}
            for label in levels:
                arr=[y for i,_,k,_,y in data if k==label and i not in omitted]
                avgs[label]=dict(n=len(arr),mean=math.fsum(arr)/len(arr) if arr else None)
            check=dict(omitted=len(omitted),groups=avgs)
            if len(p['order'])==2:
                a,b=[avgs[k]['mean'] for k in p['order']]
                if None not in (a,b):
                    check['difference']=a-b
            o.setdefault("sensitivity",{})[name]=check
    return data,header,rows



def nongroup(plan,header,rows,o):
    from stat_analysis import describe,diagnostics,interval,limits,num,prob,st,np
    def column(k):
        return [r[header.index(plan[k])] for r in rows]
    x=column('value')
    unit=plan['unit'] or '单位待核'
    t,e,ci=o['tests'],o['effect_sizes'],o['confidence_intervals']
    if plan['kind']=='describe':
        s=describe(x)
        o['descriptive']=dict(value=plan['value'],summary=s,unit=plan['unit'])
        o['assumptions']=diagnostics({plan["value"]:x})
        ci['mean_ci95']=s['mean_ci95']
        t.update(method='none',reason='仅描述')
        text=f"{plan['value']}，n={len(x)}，均值 {num(s['mean'])} {unit}，95% CI {interval(s['mean_ci95'])}，中位数 {num(s['median'])}。"
    elif plan['kind']=='correlation':
        y=column('value2')
        o['descriptive']=dict(x=plan['value'],y=plan['value2'],x_summary=describe(x),y_summary=describe(y),n_pairs=len(x))
        o['assumptions']=diagnostics({plan["value"]:x,plan["value2"]:y},True)
        if len(x)<3 or min(np.ptp(x),np.ptp(y))==0:
            raise ValueError("完整数对不足 3 或有常量列。")
        pr,pp=st.pearsonr(x,y)
        sr,sp=st.spearmanr(x,y)
        o['association']=dict(pearson=dict(r=pr,p_value=pp),spearman=dict(rho=sr,p_value=sp))
        use_rank=plan['estimand']=="rank" or (plan['estimand']=='auto' and max(abs(st.skew(x)),abs(st.skew(y)))>1.)
        method,r,p=("Spearman",sr,sp) if use_rank else ("Pearson",pr,pp)
        t.update(method=method,statistic=r,p_value=p,df=len(x)-2 if not use_rank else None)
        e["r"]=r
        bound=None
        if len(x)>3 and abs(r)<1:
            radius=st.norm.ppf(.975)/math.sqrt(len(x)-3)
            z=math.atanh(r)
            bound=limits(math.tanh(z-radius),math.tanh(z+radius),"Fisher z approximation")
        ci["correlation_ci95"]=bound
        text=f"{len(x)} 个完整数对，{method} 相关系数 {num(r)}，{prob(p)}，95% CI {interval(bound)}。相关不能证明因果关系。"
        o['uncertainty'].append("需核查单调性或线性、异常点与混杂。秩相关的 p 和 Fisher 区间是近似值。")
    else:
        y=column('group')
        a,b=sorted(set(y)),sorted(set(x))
        if min(len(a),len(b))<2:
            raise ValueError("分类变量只剩单一水平。")
        counts=Counter(zip(y,x))
        grid=[[counts[u,v] for v in b] for u in a]
        o['descriptive']=dict(row_labels=a,col_labels=b,contingency_table=grid)
        chi,p,df,expected=st.chi2_contingency(grid,correction=False)
        o['assumptions']=dict(minimum_expected=expected.min(),expected=expected.tolist())
        v=math.sqrt(chi/(len(x)*(min(len(a),len(b))-1)))
        e['cramers_v']=v
        if expected.min()<5 and len(a)==len(b)==2:
            odds,p=st.fisher_exact(grid)
            t.update(method='Fisher exact',p_value=p,statistic=odds)
        else:
            t.update(method='Pearson chi-square',statistic=chi,df=df,p_value=p)
            if expected.min()<5:
                o['status']='partial'
                o['uncertainty'].append("存在小期望频数，χ² 渐近近似仅供探索。")
        text=f"n={len(x)}，{t['method']}，{prob(p)}，Cramér V={num(v)}。未估计 V 区间，不能据此作因果推断。"
    o['interpretation']['text']=text


def plot(p,data,cols,rows,o,out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    import numpy as np
    names={f.name for f in font_manager.fontManager.ttflist}
    font=next((f for f in ["Noto Sans CJK SC","Microsoft YaHei","WenQuanYi Micro Hei","SimHei"] if f in names),None)
    if font:
        matplotlib.rcParams['font.family']=['DejaVu Sans',font]
    matplotlib.rcParams.update({"svg.hashsalt":"estimates","axes.spines.right":False,"axes.spines.top":False})
    blue,orange='#176a8e','#bd5121'
    labels=p["order"]
    ylabel=p["value"]+(" ("+str(p['unit'])+")" if p["unit"] else "")
    fig,ax=plt.subplots(figsize=(6.6,4.1),constrained_layout=True)
    ax.grid(axis="y",color="#d8e4e7",lw=.6)
    ax.set_axisbelow(True)
    if o.get('comparisons') and any(r.get('simultaneous_ci95') for r in o['comparisons']):
        records=[r for r in o['comparisons'] if r.get('simultaneous_ci95')]
        fig.set_size_inches(8.4, max(3.4,1.8+.7*len(records)))
        ax.axvline(0,color="#5b6774",ls="--",lw=1.25,label="No difference")
        if p["margin"] is not None:
            bound=p["margin"]*(-1 if p["better"]=="lower" else 1)
            ax.axvline(bound,color=orange,lw=1.6,label=f"Required boundary ({bound:+g})")
        for i,r in enumerate(records):
            ci=r['simultaneous_ci95']
            color="#087b61" if r.get("clears_margin") else blue
            ax.plot([ci["low"],ci["high"]],[i,i],color=color,lw=2.3,marker="|",ms=10)
            ax.scatter(r["estimate"],i,color=color,edgecolors="white",s=70,zorder=3)
            ax.annotate(f"{r['estimate']:+.3g}  [{ci['low']:.3g}, {ci['high']:.3g}]",
                        (r['estimate'],i),xytext=(0,10),textcoords="offset points",ha="center",fontsize=9)
        ax.set_yticks(range(len(records)))
        ax.set_yticklabels([f"{r['first']} − {r['second']}" for r in records])
        ax.set_ylim(len(records)-.55,-.65)
        ax.margins(x=.18)
        ax.set_xlabel("Mean difference"+(" ("+str(p['unit'])+")" if p["unit"] else ""))
        ax.set_title("Prespecified contrasts  |  95% simultaneous intervals",loc="left",fontsize=13)
        ax.legend(ncol=2,loc="upper center",bbox_to_anchor=(.5,-.2),frameon=False,fontsize=9)
        caption=f"Bonferroni intervals for {len(o['comparisons'])} planned differences. Each point represents a mean contrast."
    elif p.get("summary"):
        groups=o["descriptive"]["groups"]
        ax.scatter(range(len(groups)),[r["mean"] for r in groups.values()],color=blue)
        ax.set_xticks(range(len(groups)))
        ax.set_xticklabels(list(groups))
        ax.set_ylabel(ylabel)
        caption="Descriptive means only. No individual observations supplied."
    elif o.get("strata") and o['confidence_intervals'].get('difference_ci95'):
        fig.set_size_inches(8,4.2)
        c=o['confidence_intervals']['difference_ci95']
        es=o["effect_sizes"]
        marks=[es['observed_difference'],*es['stratum_differences'].values()]
        order=["Observed mix",*[f"{k}  ({v['weight']:.0%})" for k,v in o['strata'].items()],"Target mix"]
        ax.axvline(0,color="#798790",ls="--",lw=1)
        ax.scatter(marks,range(len(marks)),s=50,c=['#65818f']+[blue]*(len(marks)-1),zorder=3)
        ax.errorbar([c["estimate"]],[len(marks)],xerr=[[c["estimate"]-c['low']],[c['high']-c['estimate']]],
                    fmt='D',color=orange,lw=2,capsize=5)
        ax.set_yticks(range(len(order)))
        ax.set_yticklabels(order)
        ax.invert_yaxis()
        ax.set_xlabel(c["contrast"]+" / "+ylabel)
        ax.set_title("Mean differences by sample composition",loc="left")
        caption=f"Only the target contrast has a 95% Welch–Satterthwaite interval. Other points are descriptive. n={len(data)}."
    elif p['kind']=='compare':
        if p['paired'] and len(labels)==2 and o['descriptive'].get('n_pairs'):
            units=defaultdict(dict)
            for i,u,g,s,v in data:
                units[u][g]=v
            for obs in units.values():
                ax.plot([1,2],[obs[g] for g in labels],'-o',color=blue,alpha=.52,lw=1,ms=4)
            caption=f"Same-unit means linked across conditions, n={len(units)} complete pairs."
        else:
            arrays=[[x for i,u,k,s,x in data if k==g] for g in labels]
            ax.boxplot(arrays,showfliers=False,medianprops={'color':orange})
            for j,arr in enumerate(arrays,1):
                ax.scatter([j+((i%11)-5)*.022 for i in range(len(arr))],arr,color=blue,s=12,alpha=.45)
                if arr:
                    ax.scatter([j],[np.mean(arr)],color=orange,s=38,marker="D",zorder=4)
            caption="Unit observations, median, IQR, 1.5 IQR whiskers and mean diamonds. "+", ".join(f"{g} n={len(x)}" for g,x in zip(labels,arrays))
        ax.set_xticks(range(1,len(labels)+1))
        ax.set_xticklabels(labels,rotation=25 if len(labels)>5 or max(map(len,labels))>15 else 0)
        ax.set_ylabel(ylabel)
        ax.set_xlabel(p['group'])
    elif p["kind"]=="describe":
        ax.hist([r[4] for r in data],color=blue,bins='auto',edgecolor='white')
        ax.set_xlabel(ylabel)
        ax.set_ylabel("Count")
        caption=f"Distribution of {len(data)} observations."
    elif p['kind']=='correlation':
        ax.scatter([r[4] for r in data],[r[cols.index(p['value2'])] for r in rows],color=blue,s=15)
        ax.set_xlabel(ylabel)
        ax.set_ylabel(p["value2"])
        caption=f"Association on {len(rows)} complete pairs."
    else:
        d=o["descriptive"]
        grid=np.array(d["contingency_table"])
        ax.imshow(grid,cmap="Blues")
        ax.set_xticks(range(grid.shape[1]))
        ax.set_yticks(range(grid.shape[0]))
        ax.set_xticklabels(d['col_labels'])
        ax.set_yticklabels(d['row_labels'])
        for (i,j),n in np.ndenumerate(grid):
            ax.text(j,i,str(n),ha="center",va="center",color="white" if n>grid.max()*.65 else "black")
        caption=f"{p['group']} by {p['value']}, observed counts."
    target=out/"figures"
    target.mkdir(exist_ok=True)
    chart={'caption':caption,'caption_path':'figures/fig1_caption.txt'}
    (out/chart['caption_path']).write_text(caption+"\n",encoding="utf8")
    for fmt,meta in [('png',{'Software':None}),('svg',{'Date':None}),('pdf',{'CreationDate':None,'ModDate':None})]:
        chart[fmt]=f"figures/fig1.{fmt}"
        fig.savefig(out/chart[fmt],dpi=220,metadata=meta)
    plt.close(fig)
    o["figures"]=[chart]
    o["chart"]={"choice":caption,"rationale":"对照零差异与要求的改善幅度，仅展示可识别的均值和区间。" if o.get("comparisons") or p.get("summary") else "根据实际分析单位展示估计、分布、对应关系或频数。"}


def report(o):
    from stat_analysis import num,interval,prob
    p=o["plan"]
    h=o["cleaning"]
    d=o["descriptive"]
    lines=[f"# {o['case_id']} · {p['value']}", "",o["summary"],"",
           "## 样本与方法","",
           f"来源 {p['source']}，原始 {h['rows_in']} 行，筛选后 {h['after_filter']} 行，键核查后 {h['rows_kept']} 行。"
           f"分析表 {h['analysis_rows']} 行，统计样本量 {o['sample_size']}。{h['aggregation']}。{h['duplicate_rule']}。",
           f"来源中筛选后有 {h['duplicate_rows_exact']} 条整行重复。键核查后缺失 {h['missing_by_column']}。"
           +("未提供个体值，不能核验个体离群点。" if p["summary"] else
             f"标记异常 {o['outliers']['total_flagged']} 行，保留在主分析。"),
           o['tests'].get('reason',''),""]
    if o.get("query"):
        lines+=["### 实际查询","","```sql",o["query"],"```",""]
    if p["summary"]:
        lines+=["## 合并后的组统计（"+str(p["unit"] or "单位待核")+"）","",
                "| 组 | 批次 | n | 均值 | 样本 SD | 均值 95% CI |","|---|---:|---:|---:|---:|---:|"]
        for name,z in d["groups"].items():
            lines.append(f"| {name} | {z['blocks']} | {z['n']} | {num(z['mean'])} | {num(z['sd'])} | {interval(z.get('mean_ci95'))} |")
        lines+=["","按各批有效 n 合并。总离差平方和包含批内平方和与批次均值相对总均值的加权离差平方和。"]
    elif d.get("groups"):
        lines+=["## 描述统计（"+str(p["unit"] or "单位待核")+"）","","| 样本 | n | 均值 | SD | 中位数 | Q1 | Q3 | 均值 95% CI |",
                "|---|---:|---:|---:|---:|---:|---:|---|"]
        groups=list(d["groups"].items())
        for k,r in o.get("strata",{}).items():
            groups.extend((f"{g} / {k}",x) for g,x in r['groups'].items())
        if d.get("difference"):
            groups.append(("配对差值",d["difference"]))
        for label,r in groups:
            lines.append("| "+" | ".join([label]+[num(r.get(k)) for k in ("n","mean","sd","median","q1","q3")]+[interval(r.get("mean_ci95"))])+" |")
        lines+=["","### 假设核查",""]
        a=o['assumptions']
        for name,r in a.get('normality',{}).items():
            lines.append(f"- {name}，{r.get('method',r.get('reason'))}，{prob(r.get('p_value'))}。")
        v=a.get("variance",{})
        if v:
            lines.append("- "+(v.get("reason") or f"{v['method']}，{prob(v.get('p_value'))}。"))
    if o.get("comparisons") and o.get("posthoc",{}).get("family_size"):
        lines+=["","## 预定均值比较","",
            "下表为双侧 Welch 检验。Holm p 针对零差异，Bonferroni 同时区间用来判断实际门槛。",
            "","| 方向 | 差值 | SE | t | df | 原始 p | Holm p | 同时 95% CI | Hedges g |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for r in o["comparisons"]:
            vals=[num(r.get(k)) for k in ("estimate","se","statistic","df","p_value","p_holm")]
            lines.append("| "+" | ".join([r['first']+" − "+r['second'],*vals,interval(r.get("simultaneous_ci95")),num(r.get("hedges_g"))])+" |")
    elif o.get('posthoc'):
        lines += ["","### 同一结局内的组对","","以 Holm 调整 p 值判定。均值差区间针对单对，未作同时覆盖校正。","",
                  "| 方向 | 估计 | 单对 95% CI | 原始 p | Holm p |","|---|---:|---:|---:|---:|"]
        for r in o["posthoc"]["comparisons"]:
            lines.append(f"| {r['first']} − {r['second']} | {num(r.get('estimate',r.get('rank_biserial')))} | "
                         f"{interval(r) if 'low' in r else '秩效应'} | {num(r['p_value'])} | {num(r['p_holm'])} |")
    if o.get("sensitivity"):
        lines+=["","### 敏感性核查",""]
        for k,r in o["sensitivity"].items():
            means="，".join(f"{j} 均值 {num(item['mean'])}" for j,item in r["groups"].items())
            lines.append(f"- {k} 去除 {r['omitted']} 行后，{means}。")
    if o["figures"]:
        lines+=["","![观测或估计](figures/fig1.png)","",o["figures"][0]["caption"]]
    lines+=["","## 解释边界",""]+["- "+w for w in o["uncertainty"]]
    lines+=["","来源快照与分析表按数据行从 1 编号。row_audit.csv 对应每次去留，计算和版本见 code/ 与 run-manifest.json。"]
    return "\n".join(lines)+"\n"



def run(case,root,out,o,inspect):
    t,tables,sources,notes,dictionary=relative(case,root)
    o["sources"]+=sources
    o["anomalies"].extend([s for s in sources if s.get('error')])
    o["uncertainty"]+=notes
    if t is None or not len(t):
        o["status"]="insufficient_input"
        o["interpretation"]["text"]="主表或查询无可用行，检查路径、表名、SQL、字段与过滤条件。"
        if inspect:
            print(json.dumps(io.json_safe(dict(status=o["status"],sources=sources)),ensure_ascii=False))
        return
    tokens=io.missing_tokens(case)
    task=io.read_text(root/"task.md") if (root/"task.md").is_file() else str(case.get("task",""))
    profile={}
    for j,col in enumerate(t.columns):
        vals=[str(r[j]).strip() for r in t.rows if str(r[j]).strip().lower() not in tokens]
        profile[col]=dict(kind=io.column_kind(col,t,dictionary,tokens),unit=dictionary.get(col,{}).get('unit'),
                          missing=len(t)-len(vals),distinct=len(set(vals)),
                          numeric=sum(io.to_number(x,tokens) is not None for x in vals))
    o.update(data_profile=dict(n_rows=len(t),columns=profile),data_dictionary=dictionary)
    if inspect:
        print(json.dumps(io.json_safe(dict(sources=sources,columns=profile,head=t.rows[:2],
              requested=list(fields_of(contract_from_case(case))))),ensure_ascii=False)[:5000])
        return
    import work_order
    case,meta=work_order.resolve(case,t,dictionary,task,tokens)
    p=select(case,t,dictionary,task,tokens)
    if meta["outcomes"]:
        p["outcomes"]=meta["outcomes"]
    p["field_missing"]=meta["missing"]
    p["limits"]=meta["limits"]
    o['plan']=p
    issues=o['uncertainty']
    if len(tables)>1 and not case.get("primary_source") and any(alt is not t and alt.role not in ("mirror","snapshot","metadata") for alt in tables):
        issues.append(f"本次主表为 {p['source']}，其他来源未拼接，须核对主表和抽样范围。")
    if p.get("review"):
        issues.append(p["review"])
        o["status"]="partial"
    if not p.get('unit') and p["kind"]!="categorical":
        issues.append(f"{p['value']} 单位未给，未作量纲换算。")
    for tab in tables:
        if tab.query:
            o["query"]=tab.query
            o['database_fields']=dict(schema=tab.schema,returned=tab.columns)
            o['query_result']=dict(rows=len(tab),columns=tab.columns)
            if t is tab:
                o['query_result']['path']='source_snapshot.csv'
                break
    if len(tables)>1:
        checks=[]
        for alt in tables:
            if alt is t:
                continue
            names=[k for k in (*p["keys"],p["uid"],p["group"],p["by"],p["value"],p["value2"],p["count"],p["spread"]) if k]
            names=list(dict.fromkeys(names+meta["outcomes"]))
            def projection(tab):
                def normalize(col,x):
                    text=str(x).strip()
                    if text.lower() in tokens:
                        return None
                    if col in (p["value"],p["value2"],p["count"],p["spread"],*meta["outcomes"]) and p["kind"]!="categorical":
                        num=io.to_number(x,tokens)
                        if num is not None:
                            return num
                    return text
                return Counter(tuple(normalize(k,r[tab.index_of(k)]) for k in names) for r in tab.rows)
            record={"other":alt.source.name if alt.source else 'inline',"fields":names}
            if all(alt.index_of(k) is not None for k in names):
                a,b=projection(t),projection(alt)
                record.update(match=a==b,main_only=sum((a-b).values()),other_only=sum((b-a).values()))
            else:
                record.update(match=None,reason="投影列不同")
            if not record["match"]:
                issues.append(f"{record['other']} 与主表样本或字段不同。核实查询范围，未拼接。")
                if alt.role in ("mirror","snapshot"):
                    o["status"]="partial"
            checks.append(record)
        o["source_check"]=checks
    if o["anomalies"]:
        issues.append("有来源读取失败，仅基于可读表计算。")
        o["status"]="partial"
    if not p["summary"] and p["kind"]=="compare" and (len(meta["outcomes"])>1 or meta["limits"]):
        work_order.compute(t,p,case,tokens,o,out,prepare,write_table)
        return
    tokens=work_order.missing_for(tokens,p["value"],meta["missing"])
    if p["summary"]:
        data=summary_table(t,p,case,tokens,o,out)
        cols,rows=[],[]
    else:
        data,cols,rows=prepare(t,p,case,tokens,o,out)
    if not data:
        o["status"]="insufficient_input"
        o["interpretation"]["text"]="所选条件没有完整有效的分析单元，请核对缺失码、配对和筛选条件。"
        return
    import stat_analysis
    if p["summary"]:
        pass
    elif p["kind"]=="compare":
        stat_analysis.decisions(data,p,o)
    elif p.get('block'):
        o["status"]="partial"
        o["interpretation"]["text"]=p["block"]
        return
    else:
        nongroup(p,cols,rows,o)
    if p['paired'] and o["descriptive"].get("n_pairs"):
        a,b=p["order"]
        by=defaultdict(dict)
        for i,u,g,s,v in data:
            by[u][g]=(i,v)
        write_table(out/"pairs.csv",[p['uid'],"first_row","second_row","first","second","difference"],
            [[u,x[a][0],x[b][0],x[a][1],x[b][1],x[a][1]-x[b][1]] for u,x in by.items()])
        o['pairs']="pairs.csv"
    if o.get("comparisons"):
        if "comparisons" not in fields_of(contract_from_case(case)):
            o["tests"]["comparisons"]=o["comparisons"]
        header=["first","second","estimate","unit","se","statistic","df","p_value","p_holm","hedges_g","clears_margin"]
        write_table(out/"pairwise.csv",header+["low","high"],
            [[r.get(k) for k in header]+[r.get("simultaneous_ci95",{}).get(k) for k in ("low","high")] for r in o["comparisons"]])
        o["posthoc"]["path"]="pairwise.csv"
    elif o.get("posthoc"):
        items=o["comparisons"]=o["posthoc"]["comparisons"]
        header=list(items[0])
        write_table(out/"pairwise.csv",header,[[r[k] for k in header] for r in items])
        o["posthoc"]["path"]="pairwise.csv"
    if o.get("strata"):
        a,b=p["order"]
        write_table(out/"strata.csv",["stratum","weight","first","second","n_first","n_second","mean_first","mean_second","difference","contribution"],
          [[s,x["weight"],a,b,x["groups"][a]["n"],x["groups"][b]["n"],x["groups"][a]["mean"],x["groups"][b]["mean"],
            x["difference"],x["contribution"]] for s,x in o["strata"].items()])
        o["strata_path"]="strata.csv"
    if p["uid"]:
        issues.append("推断以不同分析单元独立、样本能代表目标对象为条件。")
    issues.append("区间描述估计的不确定性，不能作为个体范围。未控制的混杂和选择偏差仍可能存在。")
    o.update(summary=o['interpretation']['text'],method=o["tests"].get("method"))
    if o.get("sensitivity") and len(p["order"])==2:
        for scenario,row in o["sensitivity"].items():
            raw=o["effect_sizes"].get("observed_difference")
            if raw is not None and row.get("difference") is not None and raw*row["difference"]<0:
                row["reverses_direction"]=True
                issues.append(f"{scenario} 改变均值差方向，先核实来源与删减依据，暂缓方向性解释。")
                o["status"]="partial"
    try:
        plot(p,data,cols,rows,o,out)
    except Exception as exc:
        o["status"]="partial"
        o["anomalies"].append(dict(type="figure",reason=str(exc)))
    o.update(report=report(o),report_path="report.md")
    (out/"report.md").write_text(o["report"],encoding="utf8")
    h=o["cleaning"]
    o['quality_checks']=dict(row_balance=sum(h["action_counts"].values())==h["rows_in"],analysis_rows=len(data),
        p_in_range=o["tests"].get('p_value') is None or 0<=o["tests"]["p_value"]<=1)


def deliver(case,o,out,opts):
    code=out/"code"
    code.mkdir(exist_ok=True)
    for name in ("stat_case.py","stat_analysis.py","stat_io.py","contract.py","check_result.py","work_order.py"):
        p=Path(__file__).resolve().parent/name
        if p!= (code/name).resolve():
            shutil.copyfile(p,code/name)
    save(code/"options.json",opts)
    env={"python":sys.version.split()[0]}
    from importlib.metadata import version, PackageNotFoundError
    for mod in ("numpy","scipy","matplotlib"):
        try:
            env[mod]=version(mod)
        except PackageNotFoundError:
            env[mod]=None
    o["code_path"]="code/stat_case.py"
    o["analysis_results"]={"statistics":"analysis.json","report":o.get("report_path"),
                            "cleaned_table":o.get("cleaned_table"),"figure":"figures/fig1.png" if o["figures"] else None}
    if not contract_from_case(case) or not {"interpretation","conclusion","summary","answer"} & set(fields_of(contract_from_case(case))):
        o["analysis_results"]["summary"]=o["interpretation"].get("text")
    o["reproducibility"]=dict(manifest="run-manifest.json",code=o["code_path"],environment=env,seed=7801,
        replay="python -B code/stat_case.py --case <original case.json> --plan code/options.json --out <empty folder> --check")
    o["anomaly_notes"]={"issues":o["anomalies"],"uncertainty":o["uncertainty"],"actions":o.get("cleaning",{}).get("action_counts",{})}
    o["input_manifest"]=o["sources"]
    if o.get("anomalies") and not o.get("uncertainty"):
        o["uncertainty"].append("请先核对来源与错误记录。")
    if not o.get("results") and o.get("descriptive"):
        o["results"]={k:o.get(k) for k in ("descriptive","assumptions","tests","effect_sizes","confidence_intervals","interpretation")}
    result=resolve_result(case,io.json_safe(o),case.get("field_map"))
    canonical=result.pop("canonical")
    echo=result.pop("output_contract_echo")
    spec=contract_from_case(case) or {}
    schema=spec.get("schema",spec) if isinstance(spec,dict) else {}
    strict=isinstance(schema,dict) and schema.get("additionalProperties") is False
    if strict:
        names=set(fields_of(spec))|{"case_id"}
        result={k:v for k,v in result.items() if k in names}
    else:
        for k in ("sources","uncertainty","change_records","anomalies","analysis_results","reproducibility"):
            if k in canonical:
                result.setdefault(k,canonical[k])
        if echo["missing_required"] or echo["best_effort"]:
            result["output_contract_echo"]=echo
        for key in ("decision","comparisons"):
            if key in canonical:
                result.setdefault(key,canonical[key])
        if not echo['fields']:
            for k in ("descriptive","tests","assumptions","effect_sizes","confidence_intervals","interpretation","cleaning","figures"):
                result[k]=canonical.get(k)
    if not strict and canonical.get("plan",{}).get("multi"):
        result.setdefault("results",canonical["results"])
    canonical["output_contract_echo"]=echo
    if "report_path" in canonical:
        canonical.pop("report",None)
    save(out/"analysis.json",canonical)
    save(out/"result.json",result)
    artifacts={p.relative_to(out).as_posix():io.sha256_file(p) for p in sorted(out.rglob("*"))
               if p.is_file() and p.name not in ("run-manifest.json","independent-check.json") and "__pycache__" not in p.parts}
    save(out/"run-manifest.json",dict(case_id=o['case_id'],version="2.3.0",inputs=o["sources"],
         outputs=artifacts,plan=o.get("plan"),**o["reproducibility"]))
    print(json.dumps(io.json_safe(dict(case_id=o['case_id'],status=canonical.get("status"),source=o.get("plan",{}).get("source"),
         n=o.get("sample_size"),value=o.get("plan",{}).get("outcomes") or o.get("plan",{}).get("value"),missing=echo["missing_required"],
         shape_review=echo["best_effort"],conclusion=o["interpretation"].get("text"),
         concerns=o["anomalies"][:2],outputs=sorted(set(artifacts)&{"result.json","analysis.json","report.md","pairs.csv","pairwise.csv","cleaned.csv","code/stat_case.py","figures/fig1.png"}))),ensure_ascii=False)[:1700])


def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__)
    local=not Path("/input/case.json").exists() and Path("input/case.json").exists()
    a.add_argument("--case",default="input/case.json" if local else "/input/case.json",type=Path)
    a.add_argument("--out","--output",default="output" if local else "/app/output",type=Path)
    a.add_argument("--work",default="/app/work")
    for k in ("inspect","check","paired","no-header"):
        a.add_argument("--"+k,action="store_true")
    for k in ("data","table","query","value","group","uid","by","unit","second","plan","kind","estimand"):
        a.add_argument("--"+k)
    for k in ("order","mix","key","columns","missing"):
        a.add_argument("--"+k,nargs="+")
    a.add_argument("--outcomes",nargs="+")
    a.add_argument("--threshold",type=float)
    a.add_argument("--summary",nargs=3,metavar=("COUNT","MEAN","SD"))
    a.add_argument("--sem",action="store_true",help="third summary column is SEM instead of sample SD")
    a.add_argument("--reference","--ref")
    a.add_argument("--better",choices=["lower","higher"])
    a.add_argument("--margin",type=float)
    args=a.parse_args(argv)
    out=args.out
    if not args.inspect:
        out.mkdir(exist_ok=True,parents=True)
    case,opts={},{}
    o=dict(case_id="unknown",status="success",sources=[],anomalies=[],uncertainty=[],change_records=[],figures=[],
           tests={},effect_sizes={},confidence_intervals={},assumptions={},interpretation={})
    try:
        if not args.case.exists():
            raise FileNotFoundError(args.case.name)
        case=io.load_case(args.case)
        if not isinstance(case,dict):
            raise ValueError("case.json 必须为对象。")
        o["case_id"]=case.get("case_id",case.get("id","unknown"))
        root=args.case.parent
        for f in (args.case,root/"task.md"):
            if f.is_file():
                o["sources"].append(dict(path=f.name,sha256=io.sha256_file(f),kind="instructions"))
        opts=io.read_json(Path(args.plan)) if args.plan else {}
        if not isinstance(opts,dict) or any(k in opts for k in ("case_id","id","output_contract","output_schema","contract")):
            raise ValueError("计划只应提供分析参数。")
        for k,key in dict(value="value_column",group="group_column",second="value2_column",uid="experimental_unit",
                          unit="unit",order="group_order",key="key_columns",by="stratum_column",kind="kind",
                          estimand="estimand",threshold="threshold").items():
            if getattr(args,k) is not None:
                opts[key]=getattr(args,k)
        if args.outcomes:
            opts["value_columns"]=args.outcomes
        if args.summary:
            opts.update(kind="summary",count_column=args.summary[0],mean_column=args.summary[1])
            opts["sem_column" if args.sem else "sd_column"]=args.summary[2]
        if args.sem and not args.summary:
            raise ValueError("--sem 需配合 --summary")
        for name in ("reference","better","margin"):
            if getattr(args,name) is not None:
                opts[name]=getattr(args,name)
        if args.paired:
            opts['paired']=True
        if args.mix:
            opts["target_mix"]={x.rsplit("=",1)[0]:float(x.rsplit("=",1)[1]) for x in args.mix}
        if args.missing:
            opts['cleaning']={**case.get("cleaning",{}),**opts.get("cleaning",{}),"missing_tokens":args.missing}
        if args.data:
            desc=dict(path=args.data)
            if args.table:
                desc["table"]=args.table
            if args.query:
                desc["query"]=args.query
            if args.columns:
                desc["columns"]=args.columns
            if args.no_header:
                desc["header"]=False
            opts.update(data=desc,primary_source=Path(args.data).name)
        case.update(opts)
        run(case,root,out,o,args.inspect)
    except Exception as exc:
        if args.inspect:
            print(type(exc).__name__,str(exc))
            return 1
        o["status"]="partial" if o.get('cleaned_table') else "failed"
        o["anomalies"].append(dict(type=type(exc).__name__,detail=str(exc)))
        o["uncertainty"].append("执行未完成，需核对参数、数据与依赖。")
        o["interpretation"]["text"]="未完成统计推断。"+str(exc)
    if not args.inspect:
        deliver(case if isinstance(case,dict) else {},o,out,opts)
        if args.check:
            import check_result
            return check_result.main(["--out",str(out),"--result",str(out/"result.json")])
    return 0


if __name__=="__main__":
    sys.exit(main())

