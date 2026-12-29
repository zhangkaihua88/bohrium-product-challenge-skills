"""Numerical kernel. All inputs are analysis units, never individual instrument scans."""
import math
import itertools
import numpy as np
from scipy import stats as st


def num(x):
    return f"{x:.5g}" if x is not None and math.isfinite(x) else "不可估"


def prob(p):
    return ("p<1e-300" if p == 0 else f"p={p:.8g}") if p is not None else "无可用 p 值"


def limits(lo, hi, method, level=.95, **extra):
    return dict(level=level, low=float(lo), high=float(hi), method=method, **extra)


def interval(c):
    return f"[{num(c['low'])}, {num(c['high'])}]" if c else "不可估"


def describe(x):
    x = np.asarray(x,float)
    n = len(x)
    if not n:
        return {"n":0}
    q1,med,q3 = np.quantile(x,[.25,.50,.75])
    m,sd = x.mean(),x.std(ddof=1) if n>1 else None
    se = sd/math.sqrt(n) if n>1 else None
    valid = n>=3 and np.ptp(x)>0
    return dict(n=n,mean=m,sd=sd,sem=se,median=med,q1=q1,q3=q3,iqr=q3-q1,min=x.min(),max=x.max(),
                skewness=st.skew(x) if valid else None,kurtosis_excess=st.kurtosis(x) if valid and n>=4 else None,
                mean_ci95=limits(*st.t.interval(.95,n-1,loc=m,scale=se),"t",df=n-1) if se else None)


def diagnostics(cells,paired=False):
    result={}
    for name,x in cells.items():
        if len(x)<3 or np.ptp(x)==0:
            result[name]=dict(n=len(x),p_value=None,reason="n<3 或常量")
        else:
            fun=st.shapiro if len(x)<=5000 else st.normaltest
            w,p=fun(x)
            result[name]=dict(n=len(x),method=fun.__name__,statistic=w,p_value=p)
    v=dict(method="not applicable",reason="单一分布或配对差值，无需比较两组方差。")
    if not paired and len(cells)>=2 and all(len(x)>1 for x in cells.values()):
        with np.errstate(all='ignore'):
            w,p=st.levene(*cells.values(),center="median")
        v=dict(method="Brown-Forsythe (median Levene)",statistic=w,p_value=p,
               df=[len(cells)-1,sum(map(len,cells.values()))-len(cells)])
    return dict(normality=result,variance=v,alpha=.05,independence="按抽样设计确认，分布检验无法验证独立性。")


def contrast(terms):
    """Independent means, signed coefficients fixed by the question, Satterthwaite df."""
    d=math.fsum(w*float(np.mean(x)) for w,x in terms)
    out={"estimate":d,"method":"fixed linear contrast","level":.95}
    if any(len(x)<3 or np.ptp(x)==0 for w,x in terms if w):
        return dict(out,low=None,high=None)
    contributions=[(w*w*np.var(x,ddof=1)/len(x),len(x)-1) for w,x in terms if w]
    v=math.fsum(u for u,_ in contributions)
    df=v*v/math.fsum(u*u/f for u,f in contributions)
    se=math.sqrt(v)
    lo,hi=st.t.interval(.95,df,loc=d,scale=se)
    return dict(out,low=lo,high=hi,se=se,df=df,statistic=d/se,p_value=2*st.t.sf(abs(d/se),df))


def anova(arrays,welch):
    k=len(arrays)
    n=np.array(list(map(len,arrays)))
    means=np.array([np.mean(x) for x in arrays])
    variances=np.array([np.var(x,ddof=1) for x in arrays])
    if welch:
        weights=n/variances
        center=np.average(means,weights=weights)
        r=np.sum((1-weights/weights.sum())**2/(n-1))/(k**2-1)
        f=np.sum(weights*(means-center)**2)/((k-1)*(1+2*(k-2)*r))
        df=[k-1,1/(3*r)]
        p=st.f.sf(f,*df)
    else:
        f,p=st.f_oneway(*arrays)
        df=[k-1,int(n.sum()-k)]
    return dict(statistic=f,p_value=p,df=df,method="Welch ANOVA" if welch else "One-way ANOVA")


def pairwise(labels,arrays,rank):
    records=[]
    for i,j in itertools.combinations(range(len(arrays)),2):
        x,y=arrays[i],arrays[j]
        e=dict(first=labels[i],second=labels[j])
        if rank:
            u,p=st.mannwhitneyu(x,y,alternative="two-sided")
            e.update(method="Mann-Whitney U",statistic=u,p_value=p,rank_biserial=2*u/(len(x)*len(y))-1)
        else:
            e.update(contrast([(1,x),(-1,y)]))
            e['method']='Welch t'
        records.append(e)
    bound=0
    for j,item in enumerate(sorted(records,key=lambda a:a['p_value'])):
        bound=max(bound,min(1.,item["p_value"]*(len(records)-j)))
        item.update(p_holm=bound,significant_holm=bound<.05)
    return records


def bootstrap(arrays,rank):
    rng=np.random.default_rng(7801)
    k,n=len(arrays),sum(map(len,arrays))
    draws=[]
    for _ in range(2000):
        a=[rng.choice(x,len(x)) for x in arrays]
        allx=np.concatenate(a)
        if np.ptp(allx)==0:
            continue
        if rank:
            if k==2:
                x,y=a[0],np.sort(a[1])
                r=np.searchsorted(y,x,'left')+np.searchsorted(y,x,'right')
                draws.append(r.mean()/len(y)-1)
            else:
                draws.append(st.kruskal(*a).statistic/(n-1))
        else:
            draws.append(1-sum(len(x)*np.var(x) for x in a)/(n*np.var(allx)))
    if not draws:
        return None
    return limits(*np.quantile(draws,[.025,.975]),"within-group percentile bootstrap",draws=len(draws),seed=7801)


def decisions(data,plan,output):
    """Make grouped comparisons. Each row is (source-row ID, unit, level, stratum, number)."""
    order=plan["order"]
    paired=plan["paired"]
    mode=plan["estimand"]
    unit=plan["unit"]
    suffix=f" {unit}" if unit else "（原始单位待核）"
    warn=output["uncertainty"]
    groups={k:{u:v for _,u,g,s,v in data if g==k} for k in order}
    arrays=[np.array(list(d.values()),float) for d in groups.values()]
    desc={k:describe(a) for k,a in zip(order,arrays)}
    output["descriptive"]=dict(groups=desc,unit=unit,value=plan['value'])
    output["groups"]=desc
    intervals=output["confidence_intervals"]
    effects=output["effect_sizes"]
    intervals["group_mean_ci95"]={k:v.get("mean_ci95") for k,v in desc.items()}
    stats=output["tests"]
    meta=output["interpretation"]
    def stop(reason):
        stats.update(method="none",p_value=None,reason=reason)
        output["status"]="partial"
        warn.append(reason)
        meta["text"]="仅作描述。"+reason
    if plan.get("block"):
        return stop(plan["block"])
    if len(order)<2 or any(not len(x) for x in arrays):
        return stop("至少一组没有可用观测，不能按指定对象推断。")
    if (paired or plan["by"]) and len(order)!=2:
        return stop("配对或固定构成比较需要两个明确组别。")
    if any(len(a)<10 for a in arrays):
        warn.append("小样本分布诊断灵敏度有限。")
    summary=[]
    cells=dict(zip(order,arrays))
    if len(order)==2:
        first,second=order
        direction=f"{first} − {second}"
        effects["direction"]=direction
        observed=float(np.mean(arrays[0])-np.mean(arrays[1]))
        effects["observed_difference"]=observed
        effects["group_means"]={k:desc[k]["mean"] for k in order}
    if paired:
        if set(groups[first])!=set(groups[second]):
            return stop("配对 ID 不一致，无法对齐。")
        diff=np.array([x-groups[second][u] for u,x in groups[first].items()])
        output["descriptive"].update(n_pairs=len(diff),difference=describe(diff))
        output["sample_size"]=len(diff)
        cells={"difference":diff}
        terms=[(1.,diff)]
        if mode=='rank':
            return stop("配对秩估计需另行确定对称性、零值和并列秩处理规则。")
    if plan["by"]:
        if paired:
            return stop("同一单元跨层或配对，独立单元分层公式不适用。")
        mix=plan.get("mix")
        if not mix:
            return stop("已指定分层。若要推断共同构成的均值，请提供两组共用的目标比例。")
        if (set(mix)!={s for _,_,_,s,_ in data} or any(not math.isfinite(w) or w<=0 for w in mix.values())
                or not math.isclose(sum(mix.values()),1,abs_tol=1e-9)):
            return stop("层标签需与样本对应，固定权重须为正且和为 1。未自动补层或改权重。")
        cells,terms,breakdown={},[],{}
        for level,w in mix.items():
            parts=[]
            for g,sign in zip(order,[1,-1]):
                a=np.array([v for _,u,k,s,v in data if s==level and k==g])
                if len(a)==0:
                    return stop(f"{level} 层缺 {g} 组，不可按指定构成外推。")
                cells[f"{g} / {level}"]=a
                terms.append((w*sign,a))
                parts.append(a)
            delta=float(parts[0].mean()-parts[1].mean())
            breakdown[level]=dict(weight=w,groups={g:describe(a) for g,a in zip(order,parts)},
                difference=delta,contribution=w*delta)
        output["strata"]=breakdown
        effects.update(stratum_differences={k:r["difference"] for k,r in breakdown.items()},
                       target_means={g:math.fsum(d["weight"]*d["groups"][g]["mean"] for d in breakdown.values()) for g in order})
        summary.append(f"按各自观测构成，{direction} 的粗均值差为 {num(observed)}{suffix}。")
        summary.append("各层描述差值为 "+"、".join(f"{k} {num(r['difference'])}{suffix}（目标占比 {r['weight']:.1%}）"
                         for k,r in breakdown.items())+"。")
        if min(map(len,cells.values()))<10:
            warn.append("至少一个组层单元不足 10 个，区间依赖小样本近似。")
        warn.append("各层内的两组单元须相互独立且具有可比性。若还存在配置、时间或批次差异，调整构成仍无法消除这些混杂。")
        warn.append("目标比例按给定常数处理，未计权重估计误差。结论限于有数据支持的层及与样本可比的对象。")
        if mode=="rank":
            return stop("秩差不能替代目标均值差。请确认目标统计量。")
    output["assumptions"]=a=diagnostics(cells,paired)
    small_skew=any(d["n"]<30 and d.get("p_value") is not None and d["p_value"]<.05 for d in a['normality'].values())
    if min(map(len,cells.values()))<3 or any(np.ptp(x)==0 for x in cells.values()):
        return stop("存在 n<3 或零方差的分析组、分层单元或配对差值。请核查采样与记录。")
    rank=not (paired or plan['by']) and (mode=="rank" or (mode=="auto" and small_skew))
    if any((d.get('p_value') is not None and d['p_value']<.05) for d in a['normality'].values()) and not rank:
        warn.append("正态性诊断有偏离。均值是目标量，推断依赖均值抽样近似，需检查偏态与极值。")
    if plan.get("reference") is not None:
        if mode=="rank":
            return stop("指定秩目标时不能使用均值比较族。")
        return compare_means(desc,plan,output)
    if rank:
        k=len(arrays)
        if k==2:
            u,p=st.mannwhitneyu(*arrays,alternative='two-sided')
            key="rank_biserial"
            stats.update(method="Mann-Whitney U",statistic=u,p_value=p)
            effects[key]=2*u/math.prod(map(len,arrays))-1
        else:
            h,p=st.kruskal(*arrays)
            key="epsilon_squared"
            stats.update(method="Kruskal-Wallis",statistic=h,p_value=p,df=k-1)
            effects[key]=h/(len(data)-1)
        intervals[key+"_ci95"]=bootstrap(arrays,True)
        summary.append(f"秩效应 {key}={num(effects[key])}，95% CI {interval(intervals[key+'_ci95'])}。")
        stats["reason"]="按指定秩目标比较分布。" if mode=="rank" else "小样本正态性检验拒绝，未指定均值目标，比较分布。"
        warn.append("检验针对分布，组间形状不一致时不能简化为中位数差。")
    elif len(order)==2:
        x,y=arrays
        if paired:
            method,reason="paired t","按单元对齐，以差值为独立样本。"
            effects["cohens_dz"]=diff.mean()/diff.std(ddof=1)
            summary.append(f"{len(diff)} 个完整配对，d_z={num(effects['cohens_dz'])}。")
        elif plan["by"]:
            method,reason="fixed-mix Welch-Satterthwaite t","各层均值按共同目标比例合成，允许组层方差不同。"
        else:
            terms=[(1,x),(-1,y)]
            method,reason="Welch t","比较独立组均值，允许方差不齐。"
            nx,ny=len(x),len(y)
            pool=math.sqrt((x.var()*nx+y.var()*ny)/(nx+ny-2))
            d=observed/pool
            radius=st.norm.ppf(.975)*math.sqrt(1/nx+1/ny+d*d/(2*(nx+ny)))
            effects.update(cohens_d=d,hedges_g=d*(1-3/(4*(nx+ny)-9)),cohens_d_ci95=limits(d-radius,d+radius,"normal approximation"))
            summary.append(f"按合并标准差标准化，Hedges g={num(effects['hedges_g'])}。")
        c=contrast(terms)
        stats.update(method=method,reason=reason,**{k:c[k] for k in ("statistic","p_value","df","se")})
        effects.update(mean_difference=c["estimate"],unit=unit)
        intervals["difference_ci95"]=dict(c,method=method,unit=unit,contrast=direction)
        label="目标构成下" if plan["by"] else ("配对" if paired else "")
        summary.insert(0,f"{label} {direction} 均值差 {num(c['estimate'])}{suffix}，95% CI {interval(c)}{suffix}。")
        if not plan["by"] and not paired:
            summary.insert(1,"观测均值为 "+"、".join(f"{g} {num(desc[g]['mean'])}{suffix} (n={desc[g]['n']})" for g in order)+"。")
        if plan["by"]:
            effects["mix_shift"]=c["estimate"]-observed
            effects["sign_reversal"]=bool(observed*c["estimate"]<0)
            sign="发生方向反转。" if effects['sign_reversal'] else "方向未反转。"
            effects["target_mix"]=plan["mix"]
            summary.insert(1,"两组目标均值分别为 "+"、".join(
                f"{g} {num(m)}{suffix}" for g,m in effects["target_means"].items())+"。")
            composition={k:{g:r["groups"][g]["n"]/desc[g]["n"] for g in order}
                         for k,r in breakdown.items()}
            effects["sample_mix"]=composition
            pivot=max(composition,key=lambda k:abs(composition[k][first]-composition[k][second]))
            if abs(composition[pivot][first]-composition[pivot][second])>1e-10:
                evidence="，".join(f"{g} 中占 {breakdown[pivot]['groups'][g]['n']}/{desc[g]['n']}" for g in order)
                summary.append(f"例如 {pivot} 层在 {evidence}。粗差同时反映样本构成与层内差异，统一构成后"+sign)
            else:
                summary.append("组间样本比例相同，目标比例仍可能改变层内差异的相对贡献。")
            if len(breakdown)==2:
                (s1,d1),(s2,d2)=effects["stratum_differences"].items()
                if d1*d2<0:
                    crossing=d2/(d2-d1)
                    effects["zero_crossing"]={"stratum":s1,"share":crossing}
                    summary.append(f"两层点估计方向相反，固定层内样本均值时，{s1} 占比约 {crossing:.1%} 处合成差为零。该示意交点未计抽样误差。")
                elif d1*d2>0:
                    summary.append("两层点估计同向，若只改变这两层的比例，合成点估计不会反向。这不保证其他构成下仍显著。")
        if plan["threshold"] is not None:
            threshold=plan["threshold"]
            assessment=("下限已超过" if c["low"]>threshold else "上限仍低于" if c["high"]<threshold else "涵盖")
            summary.append(f"均值差的双侧区间{assessment}指定阈值 {num(threshold)}{suffix}。")
            if c["low"]<=threshold<=c["high"]:
                summary.append("现有区间无法确定平均差是否超过该阈值。")
    else:
        pvar=a["variance"].get("p_value")
        welch=not(pvar is not None and pvar>=.05)
        stats.update(anova(arrays,welch))
        stats["reason"]="方差不齐或无法判断方差齐性。" if welch else "Brown-Forsythe 未拒绝方差齐性。"
        n,k=len(data),len(order)
        total=n*np.var(np.concatenate(arrays))
        within=sum(len(x)*np.var(x) for x in arrays)
        ms=within/(n-k)
        eta=1-within/total
        ci=bootstrap(arrays,False)
        effects.update(eta_squared=eta,omega_squared=max(0,(total-within-(k-1)*ms)/(total+ms)),eta_squared_ci95=ci)
        intervals["eta_squared_ci95"]=ci
        summary.append(f"按原始样本平方和，组间变异占 {eta:.1%}（η² 的 95% CI {interval(ci)}）。")
    p=stats["p_value"]
    stats.update(significant_at_alpha=bool(p<.05),p_value_text=prob(p),alpha=.05)
    df=stats.get('df')
    dfs="" if df is None else "，df="+(", ".join(map(num,df)) if isinstance(df,list) else num(df))
    summary.append(f"{stats['method']} 统计量 {num(stats['statistic'])}{dfs}，{prob(p)}。")
    if p>=.05:
        conclusion="未检出统计差异，不能据此断言等效。"
    elif rank:
        conclusion="有组间分布差异的证据。"
    elif len(order)==2:
        word="高于" if effects['mean_difference']>0 else "低于"
        conclusion=f"{order[0]} 的{'目标' if plan['by'] else ''}均值{word} {order[1]}。"
    else:
        conclusion="至少一组的均值有差异。"
    if len(order)>2:
        centers=[f"{g} {num(desc[g]['mean']) if not rank else num(desc[g]['median'])}{suffix} (n={desc[g]['n']})" for g in order]
        if len(order)<=6:
            summary.insert(0,("各组中位数为 " if rank else "各组均值为 ")+"、".join(centers)+"。")
        if plan["pairwise"] and len(order)<=12:
            pairs=pairwise(order,arrays,rank)
            output["posthoc"]={"family":"all pairs of one outcome","adjustment":"Holm","comparisons":pairs}
            sig=[f"{r['first']} 与 {r['second']}" for r in pairs if r['significant_holm']]
            conclusion+=f"同一结局 {len(pairs)} 对经 Holm 校正，{len(sig)} 对有差异" + (
                f"（{'、'.join(sig)}）。" if 0<len(sig)<=4 else "。")
        else:
            conclusion+="总体检验无法指定哪些组对不同。"
    if plan["by"]:
        conclusion+="层内差仅作描述，不能据此判定每层都存在统计差异。"
    meta.update(text=("".join(summary)+conclusion+"统计差异不能单独确立实际价值或因果关系。").strip(),
                conclusion=conclusion,statistical_significance=bool(p<.05))



def combine(rows):
    """Input is (n, mean, sample SD) from disjoint sets of independent observations."""
    n=sum(k for k,_,_ in rows)
    mean=math.fsum(k*m for k,m,_ in rows)/n
    result={"n":n,"mean":mean,"blocks":len(rows)}
    if n<=1 or any(k>1 and s is None for k,m,s in rows):
        return dict(result,sd=None,sem=None,mean_ci95=None)
    within=math.fsum((k-1)*s*s for k,m,s in rows if k>1)
    between=math.fsum(k*(m-mean)**2 for k,m,s in rows)
    sd=math.sqrt((within+between)/(n-1))
    se=sd/math.sqrt(n)
    ci=limits(*st.t.interval(.95,n-1,loc=mean,scale=se),"t",df=n-1) if se else None
    return dict(result,within_ss=within,between_ss=between,sd=sd,sem=se,mean_ci95=ci)


def compare_means(summary,plan,out):
    """Use the *requested* reference family, with raw and simultaneous intervals distinguished."""
    names=list(summary)
    unit=plan.get("unit")
    suffix=" "+str(unit or "（单位待核）")
    ref=plan.get("reference")
    margin=plan.get("margin")
    better=plan.get("better")
    if ref is not None and ref not in names:
        raise ValueError("未找到指定的对照组，未替换基准。")
    if margin is not None and (better not in ("lower","higher") or margin<0 or not math.isfinite(margin)):
        raise ValueError("请确认改善方向和非负、同单位的实际门槛。")
    pairs=[(a,ref) for a in names if a!=ref] if ref is not None else list(itertools.combinations(names,2))
    m=len(pairs)
    if m==0:
        raise ValueError("少于两组可比较的样本。")
    records=[]
    for a,b in pairs:
        x,y=summary[a],summary[b]
        delta=x['mean']-y['mean']
        r=dict(first=a,second=b,estimate=delta,unit=unit,method="Welch t",n=[x["n"],y["n"]])
        records.append(r)
        if min(r['n'])<3 or any(v.get("sd") in (0,None) for v in (x,y)):
            r["reason"]="样本过少、方差为零或方差未知。"
            continue
        u,v=x["sd"]**2/x["n"],y["sd"]**2/y["n"]
        se=math.sqrt(u+v)
        df=(u+v)**2/(u*u/(x['n']-1)+v*v/(y['n']-1))
        stat=delta/se
        radius=se*st.t.isf(.025/m,df)
        low,high=delta-radius,delta+radius
        pooled=math.sqrt(((x["n"]-1)*x["sd"]**2+(y["n"]-1)*y["sd"]**2)/(x["n"]+y["n"]-2))
        d=delta/pooled
        r.update(se=se,df=df,statistic=stat,p_value=float(2*st.t.sf(abs(stat),df)),
                 simultaneous_ci95=limits(low,high,"Bonferroni–Welch",individual_level=1-.05/m),
                 cohens_d=d,hedges_g=d*(1-3/(4*(x['n']+y['n'])-9)))
        if margin is not None:
            r.update(margin=margin,better=better,clears_margin=bool(high < -margin if better=="lower" else low > margin))
    valid=[r for r in records if 'p_value' in r]
    bound=0.
    for i,r in enumerate(sorted(valid,key=lambda x:x['p_value'])):
        bound=min(1.,max(bound,(m-i)*r["p_value"]))
        r.update(p_holm=bound,significant_holm=bound<.05)
    out["comparisons"]=records
    out["posthoc"]=dict(family_size=m,reference=ref,adjustment="Holm",interval="Bonferroni family 95%")
    out["tests"]={"method":"Welch t","alternative":"two-sided","family_size":m,"alpha":.05}
    if m==1 and valid:
        r=valid[0]
        out["tests"].update({k:r[k] for k in ("statistic","df","p_value","se")})
        out["confidence_intervals"]["difference_ci95"]=dict(r["simultaneous_ci95"],estimate=r["estimate"])
        out["effect_sizes"].update(mean_difference=r["estimate"],cohens_d=r["cohens_d"],hedges_g=r["hedges_g"],
                                    direction=f"{r['first']} − {r['second']}")
    else:
        out["effect_sizes"]["estimates"]=[dict(first=r["first"],second=r["second"],difference=r["estimate"],
                                              hedges_g=r.get("hedges_g")) for r in records]
        out["confidence_intervals"]["simultaneous"]= [r.get("simultaneous_ci95") for r in records]
    rec=[r['first'] for r in valid if r.get('clears_margin')]
    if len(valid)<m:
        out["status"]="partial"
        out["uncertainty"].append("存在无法估计的组对，未缩小预定检验族。")
    lines=[]
    if margin is not None:
        word="降低" if better=="lower" else "增加"
        eligible=out["status"]=="success"
        conclusion=(("建议选择 "+"、".join(rec)+f"。相对于 {ref}，其平均{word}幅度的同时区间下限超过 {num(margin)}{suffix}。")
                    if rec else f"没有候选能据此确认比 {ref} 平均{word}超过 {num(margin)}{suffix}。")
        if not eligible:
            conclusion="仍有数据或分组问题，暂不作采用建议。"
        elif not rec:
            conclusion+="暂不推荐替换，不能据此断定等效。"
        out['decision']={"recommended":rec if eligible else [],"reference":ref,"margin":margin,"better":better,
                         "rule":"要求整个同时区间越过门槛","text":conclusion}
        lines.append(conclusion)
    for r in records[:6]:
        label=f"{r['first']} − {r['second']}"
        if not r.get("simultaneous_ci95"):
            lines.append(label+" 仅作描述。"+r["reason"])
            continue
        lines.append(f"{label} 均值差 {num(r['estimate'])}{suffix}，同时 95% CI {interval(r['simultaneous_ci95'])}，"
                     f"Holm {prob(r['p_holm'])}。")
        if r.get('significant_holm') and r.get('clears_margin') is False:
            ci=r['simultaneous_ci95']
            gain=-ci['high'] if better=='lower' else ci['low']
            lines.append(f"虽检出与零的差异，改善量下限为 {num(gain)}{suffix}，未超过 {num(margin)}{suffix}。")
    out["interpretation"]={"text":"".join(lines),"scope":"p 值检验零差异，实际门槛单独据同时区间判断。"}
    out['uncertainty'].append("各组独立，均值区间描述估计精度。Holm 校正零差异检验，Bonferroni 区间按预定比较数构造，两种判据可能不同。")

