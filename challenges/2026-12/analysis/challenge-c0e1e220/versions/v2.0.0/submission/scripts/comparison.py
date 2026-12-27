"""Comparisons on a frozen sample, with explicit direction and analysis unit."""
from itertools import combinations
import math
import stat_analysis as sa


def fmt(x):
    return f"{x:.5g}" if x is not None else "不可估"


def pstr(x):
    txt = sa.p_text(x)
    return ("p" if txt.startswith("<") else "p=") + txt if txt else "无可用 p 值"


def interval(ci):
    if not ci:
        return "区间不可估"
    return f"[{fmt(ci['low'])}, {fmt(ci['high'])}]"


def paired_test(a, b):
    diff = [x-y for x, y in zip(a, b)]
    n = len(diff)
    se = sa.sd(diff) / math.sqrt(n)
    t = sa.mean(diff) / se
    return {"method": "Paired t-test", "statistic": sa._round(t), "df": n-1,
            "p_value": float(2*sa._st.t.sf(abs(t), n-1)), "alternative": "two-sided"}


def run(arrays, route):
    if route == "paired":
        return paired_test(*arrays)
    if route == "rank":
        return sa.mannwhitney(*arrays) if len(arrays) == 2 else sa.kruskal(arrays)
    if len(arrays) == 2:
        return sa.welch_ttest(*arrays)
    return sa.anova(arrays) if route == "anova" else sa.welch_anova(arrays)


def annotate(t):
    p = t.get("p_value")
    t.update(p_value_text=sa.p_text(p), significant_at_alpha=sa.is_significant(p) if p is not None else None)
    return t


def posthoc(labels, arrays, route):
    rank = route == "rank"
    pairs = []
    m = len(labels) * (len(labels)-1) // 2
    for i, j in combinations(range(len(labels)), 2):
        a, b = arrays[i], arrays[j]
        test = run([a,b], "rank" if rank else "welch")
        record = dict(first=labels[i], second=labels[j], **test)
        if not rank:
            record["difference_ci95"] = sa.mean_difference_ci(a, b)
            record["bonferroni_ci"] = sa.mean_difference_ci(a, b, level=1-.05/m)
            record["hedges_g"] = sa._round(sa.hedges_g(a,b))
        pairs.append(record)
    bound = 0.
    for j, pair in enumerate(sorted(pairs, key=lambda r: r["p_value"])):
        bound = min(1., max(bound, (m-j) * pair["p_value"]))
        pair.update(p_holm=bound, significant_holm=bound < .05)
    return {"family": "all pairs within this outcome", "method": "Holm", "alpha": .05,
            "m": m, "comparisons": pairs,
            "note": "判定用 Holm 调整 p。均值差的 95% 区间为单对，另附 Bonferroni 同时区间，二者都不用于复原 Holm 判定。" if not rank else
                    "逐对 Mann–Whitney 检验分布，不把秩差归因于中位数位移。"}


def rank_interval(arrays):
    # Use the same index resampling within each group for tied and untied data.
    np = sa._np
    if np is None:
        return None
    rng = np.random.default_rng(sa.BOOTSTRAP_SEED)
    b = sa.BOOTSTRAP_N
    draws = []
    if len(arrays) == 2:
        na, nb = map(len, arrays)
        for _ in range(b):
            x = rng.choice(arrays[0], na)
            y = np.sort(rng.choice(arrays[1], nb))
            draws.append(float((np.searchsorted(y, x, "left").sum() +
                                np.searchsorted(y, x, "right").sum()) / (na*nb)-1))
    else:
        n = sum(map(len, arrays))
        for _ in range(b):
            sample = [rng.choice(a, len(a)) for a in arrays]
            if any(np.any(s != sample[0][0]) for s in sample):
                draws.append(float(sa._st.kruskal(*sample).statistic)/(n-1))
    if not draws:
        return None
    lo, hi = np.quantile(draws, [.025,.975])
    return {"level": .95, "low": float(lo), "high": float(hi),
            "method": "within-group percentile bootstrap", "valid_draws": len(draws),
            "seed": sa.BOOTSTRAP_SEED}


def compare(sample, plan, dictionary, canon):
    unit = plan.get("experimental_unit")
    group, value = plan["group"], plan["value"]
    spec = dictionary.get(value, {})
    measure = spec.get("unit")
    suffix = f" {measure}" if measure else "（单位待核）"
    unc = canon["uncertainty"]
    paired = bool(plan["paired"])
    gi, vi = sample.index_of(group), sample.index_of(value)
    ui = sample.index_of(unit) if unit else None
    groups = {g: {} for g in plan["group_order"]}
    for i, row in enumerate(sample.rows):
        u = row[ui] if unit else i
        groups[row[gi]][u] = (row[vi], i)
    labels = [k for k, members in groups.items() if members]
    groups = {k: groups[k] for k in labels}
    if paired and len(labels) == 2 and not plan.get("withhold"):
        keys = list(groups[labels[0]])
        groups = {k: {u: data[u] for u in keys} for k, data in groups.items()}
    arrays = [[x for x, _ in cells.values()] for cells in groups.values()]
    n = sum(map(len, arrays))
    summary, flagged = {}, set()
    outliers = {"method": "1.5 IQR within analysis group", "by_group": {}}
    for k, arr in zip(labels, arrays):
        summary[k] = dict(sa.describe(arr), mean_ci95=sa.mean_ci(arr))
        cells = list(groups[k].values())
        bad = [cells[j][1] for j, _ in sa.tukey_outliers(arr)]
        flagged.update(bad)
        outliers["by_group"][k] = {"flagged": len(bad), "analysis_rows": [i+1 for i in bad],
                                   "values": [sample.rows[i][vi] for i in bad]}
    outliers["total_flagged"] = len(flagged)
    canon["outliers"] = outliers
    descriptive = {"value": value, "label": spec.get("label") or value, "unit": measure,
                   "groups": summary, "dropped_missing_rows": sum(v for k,v in
                   canon["cleaning"]["action_counts"].items() if k.startswith("missing:"))}
    if not measure:
        unc.append(f"{value} 的单位未提供，按原始数值报告，核实后再作实际判断。")
    if any(len(x)<8 for x in arrays):
        unc.append("组内样本较少，分布检验把握度有限，区间与极端值的影响需复核。")
    tests = {"method": "none", "p_value": None, "statistic": None}
    ci = {"group_mean_ci95": {k: v["mean_ci95"] for k,v in summary.items()}}
    effects, sensitivity = {}, {}
    reject = plan.get("withhold")
    if len(labels)<2:
        reject = reject or "不足两个有效组。"
    elif min(map(len,arrays))<3:
        reject = reject or "至少一组有效样本不足 3。"
    if not sa._st:
        reject = reject or "缺少 SciPy，仅报告描述统计。"
    diff = None
    if paired:
        normality, variance = {}, {"method": "not_applicable", "reason": "配对差值无需两组方差齐性。"}
        if len(arrays)==2 and not plan.get("withhold"):
            diff = [x-y for x,y in zip(*arrays)]
            normality["difference"] = sa.normality_report(diff)
            descriptive.update(n_pairs=len(diff), differences=sa.describe(diff))
            outliers["difference_analysis_rows"] = [
                [list(v.values())[i][1]+1 for v in groups.values()] for i,_ in sa.tukey_outliers(diff)]
            flagged.update(r-1 for pair in outliers["difference_analysis_rows"] for r in pair)
            if min(diff) == max(diff):
                reject = reject or "配对差值方差为零，标准误和标准化效应不可用于推断。"
            if normality["difference"]["normal_at_alpha"] is False and len(diff)<30:
                unc.append("差值分布的正态性被拒绝，小样本均值推断可能不稳。")
                if plan["estimand"] != "mean":
                    reject = reject or "请确认差值对称性、目标统计量及是否适用配对秩检验。"
                else:
                    plan["review"] = "按预定目标报告配对均值，需核实偏态影响。"
        route, reason = "paired", "按标识对齐两个条件，分析每个单元的差值，各单元等权。"
    else:
        normality = {k: sa.normality_report(a) for k,a in zip(labels, arrays)}
        variance = sa.variance_report(arrays)
        if any(min(x)==max(x) for x in arrays):
            reject = reject or "存在组内常量，保留描述，暂停自动推断。"
        small_skew = any(v["normal_at_alpha"] is False and v["n"]<30 for v in normality.values())
        equal = variance.get("equal_variance_at_alpha") is True
        if plan["estimand"] == "rank" or (small_skew and plan["estimand"] != "mean"):
            route = "rank"
            reason = ("指定秩比较。" if plan["estimand"]=="rank" else "小样本正态性检验拒绝，采用秩比较。")
            reason += "检验分布差异，组间形状不同时不能解释为中位数差。"
        elif len(arrays) == 2 or not equal:
            route = "welch"
            reason = "比较独立样本均值，Welch 允许方差不同。"
        else:
            route = "anova"
            reason = "比较独立多组均值，Brown–Forsythe 未拒绝方差齐性。"
        if any(v["normal_at_alpha"] is False for v in normality.values()) and route != "rank":
            unc.append("至少一组拒绝正态性。均值检验依赖抽样近似，另查秩比较，不根据显著性切换目标。")
            if small_skew:
                plan["review"] = "小样本偏态，均值检验仅作探索。"
    if paired and plan["estimand"] == "rank":
        reject = reject or "配对秩分析须另核差值并选用相应方法。"
    assumptions = {"normality": normality, "variance": variance, "alpha": .05,
                   "independence": "不同分析单元独立，须由抽样设计确认。", "decision": reject or reason}
    if reject:
        tests["reason"] = reject
        unc.append(reject)
    else:
        tests = run(arrays, route)
        tests.update(reason=reason, group_order=labels)
        if len(labels)==2:
            a, b = arrays
            direction = f"{labels[0]} − {labels[1]}"
            effects["direction"] = direction
            tests["contrast"] = direction
            if paired:
                estimate = sa.mean(diff)
                ci["difference_ci95"] = dict(sa.mean_ci(diff), estimate=sa._round(estimate),
                    se=sa._round(sa.sd(diff)/math.sqrt(len(diff))), method="paired difference t")
                effects.update(cohens_dz=sa._round(estimate / sa.sd(diff)), denominator="SD of paired differences")
            elif route == "rank":
                effects["rank_biserial"] = tests["rank_biserial"]
                ci["rank_biserial_ci95"] = rank_interval(arrays)
                ci["descriptive_mean_difference_ci95"] = sa.mean_difference_ci(a,b)
            else:
                d = sa.cohens_d(a,b)
                lo,hi,_ = sa._z_from_d(d,len(a),len(b))
                effects.update(cohens_d=sa._round(d), hedges_g=sa._round(sa.hedges_g(a,b)),
                               cohens_d_ci95={"level": .95, "low": sa._round(lo), "high": sa._round(hi),
                                              "method": "pooled SD, normal approximation"},
                               magnitude=sa.magnitude_label(d))
                ci["difference_ci95"] = sa.mean_difference_ci(a,b)
            if ci.get("difference_ci95"):
                ci["difference_ci95"].update(contrast=direction, unit=measure)
        else:
            if route == "rank":
                effects.update(epsilon_squared=sa._round(tests["statistic"]/(n-1)), definition="H/(N-1)")
                ci["epsilon_squared_ci95"] = rank_interval(arrays)
            else:
                eta = sa.eta_squared(arrays)
                effects.update(eta_squared=sa._round(eta), omega_squared=sa._round(sa.omega_squared(arrays)),
                               magnitude=sa.magnitude_label(eta,"eta2"),
                               note="按原样本平方和计算的描述性解释比例，未由 Welch F 反推。")
                effects["eta_squared_ci95"] = ci["eta_squared_ci95"] = sa.bootstrap_ci_eta2(arrays)
            if plan["pairwise"] and len(labels)<=12:
                canon["posthoc"] = posthoc(labels, arrays, route)
            elif plan["pairwise"]:
                unc.append("组数超过 12，未自动穷举两两比较，请预先指定比较族。")
                plan["review"] = unc[-1]
        if not paired and route != "rank" and any(v["normal_at_alpha"] is False for v in normality.values()):
            sensitivity["rank_test"] = run(arrays, "rank")
        def rerun(mask):
            if paired:
                excluded = {u for data in groups.values() for u, (_,i) in data.items() if i in mask}
            else:
                excluded = set()
            alt = [[x for u,(x,i) in d.items() if i not in mask and u not in excluded] for d in groups.values()]
            r = {"n": dict(zip(labels,map(len,alt))),
                 "means": {k: sa._round(sa.mean(a)) for k,a in zip(labels,alt)}}
            if min(map(len,alt))<3 or any(min(x)==max(x) for x in alt):
                return dict(r, reason="删减后样本不足或退化。")
            if paired and not sa.sd([x-y for x,y in zip(*alt)]):
                return dict(r, reason="删减后差值方差为零。")
            t = run(alt, route)
            r.update(method=t["method"], p_value=t["p_value"], statistic=t["statistic"],
                     significance_changed=sa.is_significant(t["p_value"]) != sa.is_significant(tests["p_value"]))
            if len(alt) == 2:
                r["mean_difference"] = sa._round(sa.mean(alt[0])-sa.mean(alt[1]))
            return r
        if flagged:
            sensitivity["without_IQR_flags"] = rerun(flagged)
        if sample.duplicates and not plan["keys"] and not unit:
            mask = {i for i, ids in enumerate(sample.lineage) if ids[0] in sample.duplicates}
            if mask:
                alt = rerun(mask)
                sensitivity["exact_unique"] = alt
                canon["duplicates"]["sensitivity"] = dict(alt,duplicates_removed=len(mask),
                    means_with_duplicates={k:v["mean"] for k,v in summary.items()},
                    means_without_duplicates=alt["means"])
    annotate(tests)
    if sensitivity:
        canon["sensitivity"] = sensitivity
    conclusion, practical = [], "未给出最小有意义差值，需结合测量误差与用途判断。"
    if not reject:
        if "difference_ci95" in ci:
            d = ci["difference_ci95"]
            conclusion.append(f"{d['contrast']} 的平均差为 {fmt(d['estimate'])}{suffix}，95% CI {interval(d)}{suffix}。")
            effect = "cohens_dz" if paired else "hedges_g"
            conclusion.append(f"{'配对 d_z' if paired else 'Hedges g'} = {fmt(effects[effect])}。")
            target = plan.get("threshold")
            if target is not None and measure:
                lo,hi = d["low"],d["high"]
                estimate = sa.mean(diff) if paired else sa.mean(arrays[0])-sa.mean(arrays[1])
                t_ref = (estimate-target)/d["se"]
                canon["threshold_comparison"] = {"contrast":d["contrast"],"unit":measure,
                    "threshold":target,"statistic":t_ref,"df":d["df"],"alternative":"greater",
                    "p_greater":float(sa._st.t.sf(t_ref,d["df"])),
                    "lower_one_sided_95":float(estimate-sa._st.t.ppf(.95,d["df"])*d["se"]),
                    "role":"supplementary, not multiplicity adjusted"}
                position = ("下限已超过" if lo>target else "上限仍低于" if hi<target else "仍涵盖")
                practical = f"平均差的区间{position}指定阈值 {fmt(target)}{suffix}。"
                q = canon["threshold_comparison"]["p_greater"]
                practical += f"另以该阈值作单侧探索，{pstr(q)}，未作跨问题校正。"
                if q>=.05:
                    practical += "现有数据不足以支持平均增幅超过该阈值。"
        elif "rank_biserial" in effects:
            conclusion.append(f"{effects['direction']} 的秩二列相关为 {fmt(effects['rank_biserial'])}，95% CI {interval(ci['rank_biserial_ci95'])}。")
        else:
            if route == "rank":
                conclusion.append(f"秩效应 ε² = {fmt(effects['epsilon_squared'])}，95% CI {interval(ci['epsilon_squared_ci95'])}。")
            else:
                conclusion.append(f"分组对应样本总变异的 {effects['eta_squared']:.1%}，η² 的 95% CI {interval(ci['eta_squared_ci95'])}。")
        df = tests.get("df")
        dfstr = "" if df is None else "，df=" + (", ".join(map(fmt,df)) if isinstance(df,list) else fmt(df))
        conclusion.append(f"{tests['method']} 统计量 {fmt(tests['statistic'])}{dfstr}，{pstr(tests['p_value'])}。")
        conclusion.append(("有统计证据支持" + ("至少一组" if len(labels)>2 else "两组") +
                           ("分布存在差异。" if route=="rank" else "均值存在差异。"))
                          if tests["significant_at_alpha"] else "未检出统计差异，尚不能断言相同。")
        if canon.get("posthoc"):
            post = canon["posthoc"]
            sig = [f"{p['first']} 与 {p['second']}" for p in post["comparisons"] if p["significant_holm"]]
            conclusion.append(f"同一结局 {post['m']} 对经 Holm 校正，{len(sig)} 对达到 α=0.05" +
                              (f"（{'、'.join(sig)}）。" if 0<len(sig)<=4 else "。"))
        elif len(labels)>2:
            conclusion.append("总体检验不能单独确定哪两组不同。")
        if any(s.get("significance_changed") for s in sensitivity.values()):
            conclusion.append("排除可疑记录后显著性判定发生改变，需优先核实来源。")
    else:
        conclusion.append(f"未给出推断。{reject}")
    if flagged:
        unc.append("IQR 标记仅提示核查，主分析保留这些值。")
    if plan.get("review"):
        unc.append(plan["review"])
    means = "，".join(f"{k} n={s['n']}，均值 {fmt(s['mean'])}{suffix}" for k,s in summary.items())
    prefix = f"按 {len(diff)} 个完整配对分析。" if diff is not None else ""
    text = prefix + "".join(conclusion) + ((means+"。") if means else "") + practical + "组别差异本身不能证明因果关系。"
    paired_chart = paired and diff is not None and bool(diff)
    return {"status": "partial" if reject or plan.get("review") else "success", "tests": tests,
            "effect_sizes": effects, "descriptive": descriptive, "confidence_intervals": ci,
            "assumptions": assumptions, "interpretation": {"text": text, "practical_significance": practical,
                "statistical_significance": "not assessed" if reject else
                "significant at alpha=0.05" if tests["significant_at_alpha"] else "not significant at alpha=0.05",
                "caveats": ["95% 置信区间描述估计精度，不能用于预测单个观测。", assumptions["independence"]]},
            "chart":{"choice":"paired lines and means" if paired_chart else "box plot with observations and means",
                     "rationale":"连线标识同一单元。" if paired_chart else "呈现分散程度、偏态、异常与均值。"}}

