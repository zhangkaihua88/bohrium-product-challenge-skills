"""Low-risk software comparisons. Half-open integer slots. Measurements must be supplied."""
from decimal import Decimal
from fractions import Fraction
from statistics import median
from plan import Trial, study, intersect, free, num


def sequence(t, stages, start=None, earliest=0, latest=None):
    """Find simultaneous feasible starts for an uninterrupted chain of fixed-duration jobs."""
    stages=list(stages)
    allowed=None
    missing=[]
    offset=0
    for label,length,resources in stages:
        if type(length) is not int or length<=0:
            raise ValueError("positive integer stage lengths required")
        resources={resources:1} if isinstance(resources,str) else resources
        if not resources:
            raise ValueError("stage is missing a resource")
        for k,demand in resources.items():
            if t.windows.get(k) is None or t.busy.get(k,[]) is None:
                missing.append(k)
                continue
            gaps=free(t.windows[k],t.busy.get(k,()),t.capacity.get(k,1),demand)
            # Last legal start is inclusive, hence +1 when storing a half-open integer range.
            spans=[(max(earliest,a-offset),b-offset-length+1) for a,b in gaps
                   if max(earliest,a-offset)<=b-offset-length]
            allowed=spans if allowed is None else intersect(allowed,spans)
        offset+=length
    if not offset:
        raise ValueError("empty chain")
    if latest is not None:
        bound=latest-offset+1
        window=[(earliest,bound)] if bound>earliest else []
        allowed=window if allowed is None else intersect(allowed,window)
    detail=dict(duration=offset,missing=missing,starts=None if missing else allowed)
    name="chain:"+stages[0][0]
    t.meta[name]=detail
    if start is None:
        if not allowed or missing:
            t.check(name,False if allowed==[] else None,detail)
            return None
        start=allowed[0][0]
    tick=start
    previous=None
    for label,length,resources in stages:
        t.slot(label,length,resources,start=tick,earliest=earliest,latest=latest)
        if previous is not None:
            t.tasks[label]["after"]=[previous]
            t.tasks[label]["immediate"]=True
        previous=label
        tick+=length
    return tick


def _scalar(value):
    if type(value) not in (int,float,Decimal):
        raise ValueError("expected finite numbers")
    return Fraction(num(value))


def evaluate(row, n, r, band, threshold, *, lower=True, expected_ids=None, config=None):
    """Compare medians per paired unit, then take the median of % changes. No rounding at the gate."""
    ans={"id":row.get("id"),"status":"invalid","effect_pct":None}
    if row.get("timeouts") or row.get("failed") or row.get("exit_code",0)!=0 or row.get("correct") is False:
        return dict(ans,reason="存在失败记录或输出不等价，整批不判读")
    if expected_ids is not None and row.get("ids")!=list(expected_ids):
        return dict(ans,reason="配对清单或顺序不符")
    for key,pair in (config or {}).items():
        if row.get(key)!=list(pair):
            return dict(ans,reason="缺失或偏离锁定配置 "+key)
    try:
        if band is not None:
            lo,hi=map(_scalar,band)
            if not lo<=_scalar(row.get("ref"))<=hi:
                return dict(ans,reason="基准超出范围，整批无效")
        def medians(v):
            if not isinstance(v,list) or len(v)!=n:
                raise ValueError("independent units")
            for unit in v:
                values=unit if isinstance(unit,list) else [unit]
                if len(values)!=r:
                    raise ValueError("technical repeats")
                yield median(list(map(_scalar,values)))
        if "ids" in row and (len(row["ids"])!=n or len(set(row["ids"]))!=n):
            return dict(ans,reason="配对 ID 重复或不完整")
        A=list(medians(row["A"]))
        B=list(medians(row["B"]))
        if any(a<=0 for a in A):
            return dict(ans,reason="基线非正，相对量无定义")
        effects=[(1 if lower else -1)*100*(a-b)/a for a,b in zip(A,B)]
        mid=median(effects)
        ans.update(effect_pct=float(mid),status="met" if mid>=_scalar(threshold) else "below")
        if n<=20:
            ans["by_unit_pct"]=[float(x) for x in effects]
        return ans
    except (ArithmeticError,TypeError,ValueError,KeyError):
        return dict(ans,reason="缺失、非数值或配对维度不符，暂停判读")


def timetable(n,r,start,setup,each,has_ref,names=("A","B")):
    """Expand a balanced, reproducible order. Do not generate any response values."""
    tick=start
    if setup:
        yield ("setup",None,None,tick,tick+setup)
        tick+=setup
    if has_ref:
        yield ("ref",None,None,tick,tick+each)
        tick+=each
    for i in range(n):
        for j in range(r):
            for arm in names if (i+j)%2==0 else names[::-1]:
                yield (arm,i+1,j+1,tick,tick+each)
                tick+=each


def paired(case, *, machine, window, busy, extra, setup, each, cap, fixed, rate,
           band, threshold, pack=None, meter=None, lower=True, sources=None,
           names=("A","B"), metric="耗时", scope="独立输入", origin=None, log=None,
           constraints=None, priority=None, parent_id=None, groups=None, tuning=None, config=None, currency="元"):
    """One uninterrupted two-arm software test, optional one billed reference, same calendar units."""
    levels=case["domains"]
    if not set(levels)<=set(("n","r","start","d")) or not {"n","r"}<=set(levels):
        raise ValueError("use study for other parameters")
    if len(names)!=2 or len(set(names))!=2 or any(x in ("setup","ref") for x in names):
        raise ValueError("choose two distinct arm names")
    if band is not None and (len(band)!=2 or _scalar(band[0])>_scalar(band[1])):
        raise ValueError("invalid control interval")
    if not (type(setup) is int and setup>=0):
        raise ValueError("setup must be a nonnegative integer")
    def calendar(updated):
        blocked=None if busy is None or (updated and extra is None) else list(busy)+(list(extra) if updated else [])
        return dict(windows={machine:window},busy={machine:blocked})
    def calc(x,updated):
        n,r=x["n"],x["r"]
        d=x.get("d",each)
        if any(type(z) is not int or z<=0 for z in (n,r,d)):
            raise ValueError("n, r and duration must be positive integers")
        t=Trial(cap,**calendar(updated))
        if groups is not None:
            ids=list(groups)[:n]
            labels=[groups[i] for i in ids]
            if tuning is None or None in labels:
                t.check("holdout",None,"缺少分组或已调参清单")
            else:
                t.check("holdout",len(set(labels))==n and set(labels).isdisjoint(tuning),
                        {"count":len(set(labels)),"overlap":sorted(set(labels)&set(tuning),key=str)})
        for k,v in levels.items():
            if k not in x or x[k] not in v:
                t.check("domain:"+k,False,x.get(k))
        if "d" not in levels and d!=each:
            t.check("fixed duration",False,d)
        count=2*n*r+int(band is not None)
        duration=setup+count*d
        t.meta.update(independent=n,repeats_per_arm=r,reference=int(band is not None),billed=count)
        t.fee("batch",1,fixed)
        t.fee("runs",count,rate)
        if pack:
            t.fee("packs",count,pack[1],pack[0])
        if meter:
            t.fee("clock",duration,meter[1],meter[0])
        t.slot("batch",duration,machine,start=x.get("start"))
        if constraints:
            constraints(t,x,updated)
        return t
    def rank(x,record):
        return (-x["n"],-x["r"],record["schedule"]["batch"]["start"],record["total"])
    data=study(case["candidates"],levels,calc,priority or rank,calendar(True),parent_id=parent_id,log=log)
    data.update(case_id=case["case_id"],sources=sources or [],uncertainty=[
        "仅按输入作前瞻测算。负责人须确认资源授权、数据使用与保存权限、实际报价和可用时段。无批准不开工。",
        "独立单位按输入指定，重复只估计单位内波动。未作功效论证，不推及其他负载。"])
    if not sources:
        data["uncertainty"].append("须补充规则出处和原文定位。")
        if data["status"]=="conditional":
            data["status"]="partial"
    for row in data["audit"]:
        for phase in ("before","after"):
            detail={**row["common"],**row[phase]}
            task=detail["windows"]["batch"]
            row[phase]=dict(status=detail["status"],fail=detail["violations"],missing=detail["missing"],
                            conflicts=task.get("conflicts",[]),slot=[task["start"],task["end"]])
            if detail.get("reasons"):
                row[phase]["why"]=detail["reasons"]
        common=row.pop("common")
        row["shared"]={k:common[k] for k in ("total","margin","facts") if k in common}
        row["shared"]["fees"]={k:v["cost"] for k,v in common.get("charges",{}).items()}
        if "total" not in common or "charges" not in common:
            raise ValueError("use study if costs change by phase")
    rev=data["revision"]
    best=rev["best"]
    rev["version"]=data.pop("changes")
    rev["priority"]="独立数降序，重复降序，开工升序，费用升序" if not priority else "按自定义排序，需注明依据"
    rev["arithmetic"]=dict(cap=cap,fixed=fixed,per_run=rate,pack=pack,meter=meter,
                           setup=setup,per_test=each if "d" not in levels else "d",
                           billed="2*n*r + "+str(int(band is not None)),duration="准备 + 计费次数 × 单次耗时")
    if not best:
        data["protocol"]=["暂停。逐项查排期、计价和参数冲突。未获批准不得放宽方案。"]
        return data
    params=best["params"]
    record=best["audit"]
    t=record["windows"]["batch"]
    n,r,d=params["n"],params["r"],params.get("d",each)
    a,b=t["start"],t["end"]
    order=timetable(n,r,a,setup,d,band is not None,names)
    sample=[]
    count=int(setup>0)+record["facts"]["billed"]
    for entry in order:
        if len(sample)>=28:
            break
        sample.append(entry)
    assert a+setup+record["facts"]["billed"]*d==b
    assert count>28 or (len(sample)==count and sample[-1][-1]==b)
    rev["start_end"]=[a,b]
    if origin is not None:
        def wall(tick):
            day,m=divmod(tick+origin,1440)
            return (f"+{day}d " if day else "")+f"{m//60:02d}:{m%60:02d}"
        rev["clock"]=[wall(a),wall(b)]
    rev["on_time_slack"]=t["slack"]
    rev["cost"]=record["total"]
    rev["left"]=record["margin"]
    rev["version"]["trigger"]="复核更新后的可用时段、费用与目标优先级"
    rev["interpretation"]=f"比较 {n} 个{scope}。同一输入每臂 {r} 次技术重复不增加独立单位数。"
    if r==1:
        rev["interpretation"]+="单次读数不能估计单位内波动。"
    if not priority and not rev["truncated"] and not rev["unknown"]:
        rev["selection"]=f"仅按可行组合排序。最大独立数 {n}，此时最大重复数 {r}，对应最早开工 {a}。"
    if not rev["truncated"] and not priority and band is not None and cap is not None:
        # Examine the next larger design on the same time and tariff basis.
        bigger=sorted(v for v in levels["n"] if v>n)
        if bigger and "d" not in levels and all(v is not None for v in (fixed,rate)):
            row=calc(dict(params,n=bigger[0],r=min(levels["r"])),True).result()
            if row["total"] is not None:
                rev["next_size_at_same_start"]=dict(n=bigger[0],r=min(levels["r"]),total=row["total"],
                    margin=row["margin"],end=row["schedule"]["batch"]["end"],violations=row["violations"])
    best.pop("audit")
    rev["charges"]=record["charges"]
    rev["facts"]=record["facts"]
    if "start" in levels and not rev["truncated"]:
        alternatives=[]
        for candidate_start in sorted(set(levels["start"])):
            if candidate_start<=a:
                continue
            moved=calc(dict(params,start=candidate_start),True).result()
            if moved["status"]=="fits":
                alternatives.append([candidate_start,moved["schedule"]["batch"]["end"],moved["total"]])
                if len(alternatives)>=3:
                    break
        rev["later_options"]=alternatives
        rev["later_rule"]="最多列 3 个同参数更晚开工选项，依次为起点、终点、费用。只能选已复算且获准的时段。"
    data["protocol"]=dict(
        hypothesis=case.get("goal"),machine=machine,unit=scope,arms=list(names),metric=metric,
        freeze="锁定软硬件、版本、数据指纹与负载。每对使用同一输入及相同初始状态，预先编号并固定执行顺序。",
        record="记录单位 ID、重复次序、版本、时钟起止、原始响应和异常。拟用相同计时边界，事前确认预热与重置是否已计入时长。",
        order="先准备，再按约定跑基准。单位 i 从 1 到 n，重复 j 从 1 到 r，i+j 偶数按给定顺序，奇数反向。保持原始配对。",
        columns=["阶段或版本","独立单位","技术重复","开始","结束"],rows=sample,entries=count,
        omitted=count-len(sample),
        control=("无额外基准，需核对可比性" if band is None else f"基准必须在 [{band[0]}, {band[1]}] 内以检查环境漂移。失败则整批无效。"),
        rule=f"每单位每版本取重复中位数。配对百分数 100×{'(A−B)' if lower else '(B−A)'}/A，A、B依次指给定两版本。跨单位中位数 ≥ {threshold}% 达标，否则未达。不提前舍入。",
        stop="缺测、基线非正或基准失败均不判定。保留输入、顺序、时间戳和读数，由负责人复核。延误超余量则停止并重新排期。无额外授权不重试。")
    selected=list(groups)[:n] if groups is not None else None
    if selected:
        data["protocol"]["input_order"]=selected
    if config:
        data["protocol"]["config"]=config
    data["validation"]["dry_runs"]=[evaluate(x,n,r,band,threshold,lower=lower,expected_ids=selected,config=config)
                                     for x in case.get("dry_runs",[])]
    from billing import recommendation
    rev["currency"]=currency
    rev["recommendation"]=recommendation(data,currency)
    data["validation"]["use"]="仅对输入干跑记录核验规则。实际效果待实验。"
    data["validation"]["operation_check"]=dict(entries=count,finish=b,interval_ok=True)
    data["uncertainty"].append("仅解释本批。实验员先确认方案中的测量定义、基准容差和切换时间。涉及敏感数据须先核准权限及伦理要求。")
    return data


def run(**kwargs):
    """Shortcut for a compatible, single JSON order. No remote calls."""
    from plan import defaults, read, finish
    src,work,out=defaults()
    c=read(src/"case.json")
    data=paired(c,log=work/"calculation.json",**kwargs)
    problems=finish(data,out,c)
    if problems:
        print("Map the computed data to your contract before delivery.")
        return data
    saved=read(out/"result.json")
    assert saved["case_id"]==c["case_id"]
    print("best",saved["revision"].get("best"),"validation",saved["validation"])
    return data
