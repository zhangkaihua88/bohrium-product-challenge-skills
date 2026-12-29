"""Low-risk software comparisons. Half-open integer slots. Measurements must be supplied."""
from decimal import Decimal
from fractions import Fraction
from statistics import median
from plan import Trial, study, intersect, free, num, native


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


def evaluate(row, n, r, band, threshold, *, lower=True, max_loss=None, require_equal=False):
    """Check comparability, then the effect and the worst paired change before rounding."""
    if max_loss is not None and _scalar(max_loss)<0:
        raise ValueError("max_loss is a nonnegative allowable loss in percent")
    if type(require_equal) is not bool or type(lower) is not bool:
        raise ValueError("expected boolean flags")
    if not isinstance(row,dict):
        return dict(id=None,status="invalid",reason="干跑记录须为对象",effect_pct=None)
    ans={"id":row.get("id"),"status":"invalid","effect_pct":None}
    try:
        if any(k in row and (type(row[k]) is not int or row[k]!=v) for k,v in (("n",n),("r",r))):
            return dict(ans,reason="独立数或重复数与修订方案不符")
        if any(k in row and row[k] is not False for k in ("timeout","failed")):
            return dict(ans,reason="超时、运行失败或状态不明，停止比较并保存原始记录")
        if band is not None:
            lo,hi=map(_scalar,band)
            ans["ref"]=row.get("ref")
            if ans["ref"] is None:
                return dict(ans,reason="缺基准读数")
            ans["ref_met"]=lo<=_scalar(ans["ref"])<=hi
            if not ans["ref_met"]:
                return dict(ans,reason="基准超出范围，整批无效")
        veto=None
        if require_equal or "equal" in row:
            ans["equal"]=row.get("equal")
            if ans["equal"] is not True:
                veto="输出不一致，整批无效" if ans["equal"] is False else "未确认输出一致，暂停判读"
        def medians(v):
            if not isinstance(v,list) or len(v)!=n:
                raise ValueError("independent units")
            for unit in v:
                values=unit if isinstance(unit,list) else [unit]
                if len(values)!=r:
                    raise ValueError("technical repeats")
                raw=list(map(_scalar,values))
                if min(raw)<0:
                    raise ValueError("negative timing or throughput")
                yield median(raw)
        if "ids" in row and (not isinstance(row["ids"],list) or len(row["ids"])!=n or
                             any(v in (None,"") for v in row["ids"]) or len(set(row["ids"]))!=n):
            return dict(ans,reason="配对 ID 重复或不完整")
        ids=row.get("ids",range(1,n+1))
        A=list(medians(row["A"]))
        B=list(medians(row["B"]))
        if any(a<=0 for a in A):
            return dict(ans,reason="基线非正，相对量无定义")
        effects=[(1 if lower else -1)*100*(a-b)/a for a,b in zip(A,B)]
        mid=median(effects)
        if n<=20:
            ans["by_unit_pct"]=[float(x) for x in effects]
            if "ids" in row:
                ans["ids"]=ids
        if veto:
            return dict(ans,reason=veto+"。保留算术复核值，不作性能结论",diagnostic_median_pct=float(mid))
        ok=mid>=_scalar(threshold)
        ans.update(effect_pct=float(mid),median_met=ok)
        reasons=[] if ok else ["整体中位数未达门槛"]
        if max_loss is not None:
            bound=-_scalar(max_loss)
            failed=[ids[i] for i,v in enumerate(effects) if v<bound]
            ans.update(min_effect_pct=float(min(effects)),worst_id=ids[effects.index(min(effects))],
                       violating_ids=failed[:20],violations=len(failed),per_unit_met=not failed)
            if failed:
                reasons.append(f"{len(failed)} 个独立单位损失超过 {max_loss}%，见 violating_ids（首 20 个）")
        ans["status"]="below" if reasons else "met"
        if reasons:
            ans["reason"]="。".join(reasons)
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
           constraints=None, priority=None, parent_id=None, max_loss=None, require_equal=False,
           measure=None, currency="元", ref_unit=None):
    """One uninterrupted two-arm software test, optional one billed reference, same calendar units."""
    levels=case["domains"]
    if not set(levels)<=set(("n","r","start","d")) or not {"n","r"}<=set(levels):
        raise ValueError("use study for other parameters")
    if len(names)!=2 or len(set(names))!=2 or any(x in ("setup","ref") for x in names):
        raise ValueError("choose two distinct arm names")
    if band is not None and (len(band)!=2 or _scalar(band[0])>_scalar(band[1])):
        raise ValueError("invalid control interval")
    if max_loss is not None and _scalar(max_loss)<0:
        raise ValueError("negative loss allowance")
    if type(lower) is not bool or type(require_equal) is not bool:
        raise ValueError("expected boolean flags")
    _scalar(threshold)
    if any(isinstance(row,dict) and "equal" in row for row in case.get("dry_runs",[])):
        require_equal=True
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
    rev["calendar"]={"unit":"min","origin":origin,"machine":machine,"window":window,"busy":busy,"extra":extra}
    for phase,updated in (("before",False),("after",True)):
        blocks=calendar(updated)["busy"][machine]
        rev["calendar"][phase]=None if blocks is None or window is None else free(window,blocks)
    rev["currency"]=currency
    rev["domain"]=levels
    if not best:
        data["protocol"]=["暂停。逐项查排期、计价和参数冲突。未获批准不得放宽方案。"]
        reason="约束无解" if data["status"]=="no_fit" else "证据或核验尚未完备"
        data["validation"]["use"]=reason+"，无已核验配置可匹配干跑，暂不判读。"
        return native(data)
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
    parent=next(s for s in data["audit"] if s["original"]["id"]==rev["version"]["parent"])
    rev["version"]["trigger"]=dict(before=parent["before"]["status"],after=parent["after"]["status"],
        conflicts=parent["after"]["conflicts"],fail=parent["after"]["fail"])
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
    def headroom(end,free_time,left):
        # Additional occupancy only, fixed measurement count. Does not authorize any reruns.
        if not meter or num(meter[1])==0:
            return free_time
        step,cost=map(lambda v: Fraction(num(v)),meter)
        blocks=-(-end//step)
        affordable=(blocks+Fraction(left)//cost)*step-end
        return min(free_time,int(affordable))
    extension=headroom(b-a,t["slack"],record["margin"])
    rev["spare_min"]=extension
    rev["spare_rule"]="保持开工和计次不变，按连续空档及进位计费可多占的整分钟。未包含额外测量或重试。"
    time=f"[{a},{b}) 分钟" if origin is None else "–".join(rev["clock"])
    move=rev["version"]["time_changes"].get("start",{})
    change="" if not move else f"开工{move['direction']} {abs(move['delta'])} 分钟。"
    room=f"可延长占用 {extension} 分钟。" if extension else "没有超时余量。"
    rev["recommendation"]=(f"按给定条件拟从 {rev['version']['parent']} 修订。{change}{machine} {time} 占用 {b-a} 分钟，"
        f"{n} 个{scope}，每个每版 {r} 次。共计费 {record['facts']['billed']} 次，每次 {rate} {currency}。"
        f"整批合计 {record['total']} {currency}，余 {record['margin']} {currency}。{room}")
    if meter:
        item=record["charges"]["clock"]
        rev["recommendation"]+=(f"其中机时按每 {meter[0]} 分钟 {meter[1]} {currency} 进位，"
            f"{item['paid_units']} 段共 {item['cost']} {currency}。")
    if rev.get("next"):
        alt=rev["next"]["params"]
        ar=calc(alt,True).result()
        u=ar["schedule"]["batch"]
        if ar["status"]=="fits":
            rev["alternative"]=dict(params=alt,start_end=[u["start"],u["end"]],cost=ar["total"],
               left=ar["margin"],cost_minus_selected=ar["total"]-record["total"],
               n_minus_selected=alt["n"]-n,r_minus_selected=alt["r"]-r,
               spare_min=headroom(u["duration"],u["slack"],ar["margin"]),
               when="次选仅供开工前重定方案。更改独立数或重复数需重审解释范围、干跑维度与授权，不按结果删改输入。")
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
    direction="降低" if lower else "提高"
    hypothesis=f"在本批配对输入上，{names[1]} 相对 {names[0]} 的{metric}按指定方向（{direction}）改善，单位间中位幅度至少 {threshold}%。"
    if max_loss is not None:
        hypothesis+=f"每个单位的反向变化均不超过 {max_loss}%。"
    data["protocol"]=dict(
        question=case.get("goal"),hypothesis=hypothesis,machine=machine,unit=scope,arms=list(names),metric=metric,
        freeze="只换软件版本。先冻结输入清单、顺序、构建号、数据指纹与负载。A 是同输入基线，控制输入难度。每臂前恢复同一状态，交错次序减轻顺序偏差。",
        measure=measure or "拟在复位后用单调时钟记录每次调用起止与完成状态。由负责人先确认指标计算口径、预热、切换与复位均适配时段。",
        record="按单位 ID、重复序号、版本记录起止、原始响应、输出核验和异常。保留失败记录，不删慢值。",
        order=("准备后先跑一次基准。" if band is not None else "准备后直接配对。")+"单位 i 从 1 到 n，重复 j 从 1 到 r，i+j 偶数按给定顺序，奇数反向。时间列为相对分钟。",
        columns=["阶段或版本","独立单位","技术重复","开始","结束"],rows=sample,entries=count,
        omitted=count-len(sample),
        control=("无额外基准，需核对可比性" if band is None else
                 f"基准须在 [{band[0]}, {band[1]}] {ref_unit or ''} 内检查起始状态。越界停止整批，查环境和计时器。单次基准不能排除中途漂移。"),
        rule=f"每单位每版本取重复中位数。配对百分数 100×{'(A−B)' if lower else '(B−A)'}/A，A、B依次指给定两版本。"
             f"跨单位中位数须 ≥ {threshold}%"+(f"，且最小值须 ≥ −{max_loss}%" if max_loss is not None else "")+"。不提前舍入。",
        stop="超时、缺测、配对不全或基线非正均暂停判读，保留记录查原因。预计超出可用余量立即停排，不拆对。未获新增时段、费用和批准不重试。有效但未达则保留原版并定位退化输入，不事后改门槛。")
    if require_equal:
        data["protocol"]["control"]+="每对核对输出，避免将少算误判为提速。任一不一致则立即止测，整批无效，隔离差异并复核版本与输入。缺证据时暂停。"
        data["protocol"]["hypothesis"]="在输出完全一致的前提下，"+hypothesis
    validation=data["validation"]
    dry=[evaluate(x,n,r,band,threshold,lower=lower,max_loss=max_loss,require_equal=require_equal)
         for x in case.get("dry_runs",[])]
    validation["dry_runs"]=dry
    validation["use"]="仅验证判据。met 为干跑通过，below 为有效但未达，invalid 为无效或不可判定。未提供读数时不推算。均无正式性能结论。"
    if dry:
        groups={"met":"通过","below":"未达","invalid":"无效或待核"}
        validation["decision"]="。".join(f"{row.get('id') if row.get('id') is not None else i} {groups[row['status']]}" for i,row in enumerate(dry[:20],1))
    data["validation"]["operation_check"]=dict(entries=count,finish=b,interval_ok=True)
    data["uncertainty"].append("仅解释本批。实验员先确认方案中的测量定义、基准容差和切换时间。涉及敏感数据须先核准权限及伦理要求。")
    return native(data)


def run(*, refs="", **kwargs):
    """Shortcut for a compatible, single JSON order. No remote calls."""
    from plan import defaults, read, finish
    src,work,out=defaults()
    c=read(src/"case.json")
    if refs:
        sources=list(kwargs.get("sources") or [])
        for key in dict.fromkeys(["goal","candidates","domains"]+(["dry_runs"] if "dry_runs" in c else [])+refs.split()):
            if key not in c:
                raise ValueError("unknown case.json key: "+key)
            sources.append("case.json#/"+key.replace("~","~0").replace("/","~1"))
        kwargs["sources"]=sources
    data=paired(c,log=work/"calculation.json",**kwargs)
    problems=finish(data,out,c)
    if problems:
        print("Map the computed data to your contract before delivery.")
        return data
    saved=read(out/"result.json")
    assert saved["case_id"]==c["case_id"]
    assert saved==data
    print(saved["case_id"],saved["status"],saved["revision"].get("recommendation","暂停"))
    print("审计",[(s["original"]["id"],s["before"]["status"],s["after"]["status"],s["shared"].get("total")) for s in saved["audit"]])
    print("复算",saved["validation"].get("replay_ok"),saved["validation"].get("decision","无干跑判读"))
    return data
