#!/usr/bin/env python3
"""Statistical analysis case runner.

Usage:
  python stat_case.py --case /input/case.json --out /app/output --work /app/work
  python stat_case.py --case /input/case.json --inspect

Reads a case (case.json + task.md + data) and writes a contract-complete
result.json plus cleaned table, figure(s), code bundle and a run manifest.
Deterministic: no timestamps, fixed bootstrap seed.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import stat_analysis as sa           # noqa: E402
import stat_io as sio                # noqa: E402
from contract import resolve_result  # noqa: E402

from sample import prepare, experiment_id, save
from comparison import compare, annotate, fmt, interval, pstr


def read_task_text(root, case):
    for name in ("task.md", "instruction.md", "prompt.md", "task.txt"):
        if (root/name).is_file():
            return sio.read_text(root/name)
    return " ".join(case[k] for k in ("task", "instruction", "question", "description")
                    if isinstance(case.get(k), str))


def detect_design(table, case, dictionary, tokens, task):
    """Use declared roles before column position. Ambiguous measures need a human choice."""
    def explicit(names):
        for key in names:
            name = case.get(key)
            if isinstance(name,str):
                i = table.index_of(name)
                if i is None:
                    if key.endswith("_column"):
                        raise ValueError(f"{key} field not found: {name}")
                    continue
                return table.columns[i]
    group = explicit(("group_column", "group", "group_col", "factor"))
    value = explicit(("value_column", "value", "measure_column", "response", "outcome"))
    second = explicit(("value2_column", "value2", "y_column"))
    unit = experiment_id(case,dictionary,table)
    groups = [c for c in sio.group_columns(table,dictionary,tokens) if c != unit]
    values = [c for c in sio.numeric_columns(table,dictionary,tokens) if c not in (unit,group)]
    def mentions(c):
        return bool(re.search(r"(?<![a-z0-9_])"+re.escape(c.lower())+r"(?![a-z0-9_])", task.lower()))
    def role(c):
        return str(dictionary.get(c,{}).get("role","")).lower()
    marked = [c for c in table.columns if role(c) in ("response","outcome","measure","target","dependent","value")]
    named = [c for c in values if mentions(c)]
    groups.sort(key=lambda c: (role(c) not in sio.GROUP_ROLES, not mentions(c)))
    design = str(case.get("design","")).lower()
    kind = case.get("kind")
    corr = (kind=="correlation" or design=="correlation" or
            (not group and not kind and bool(re.search(r"pearson|spearman|correlat|相关性|相关系数",task,re.I))))
    if not value:
        value = next(iter(marked or named or values),None)
    if not corr and kind!="describe":
        group = group or next((c for c in groups if c!=value),None)
        if not value and group:
            value = next((c for c in groups if c!=group),None)
    else:
        group = None
    if not group and not second and kind!="describe":
        second = next((c for c in named+values if c!=value),None)
    if not kind:
        kind = ("empty" if not value else
                "categorical" if group and sio.column_kind(value,table,dictionary,tokens)=="category" else
                "compare" if group else "correlation" if second else "describe")
    if kind in ("categorical","compare") and not group or kind=="correlation" and not second:
        raise ValueError("Supply the grouping or second column required by the selected design.")
    paired = case.get("paired", design in ("paired","matched","within") or (
        not design and bool(re.search(r"\bpaired\s+(t|sample|design)|配对[样本 ]*t|成对比较",task,re.I))))
    estimand = case.get("estimand","mean" if paired else "auto")
    plan = {"kind":kind, "group":group,"value":value,"value2":second if kind=="correlation" else None,
            "reason":f"{kind} / outcome {value} / " + (f"factor {group}" if group else f"second {second}"),
            "paired":bool(paired), "estimand":estimand, "threshold":case.get("threshold"),
            "pairwise":case.get("pairwise",True), "experimental_unit":unit}
    if value and plan["threshold"] is None and dictionary.get(value,{}).get("unit"):
        # Require an explicit direction, number and the exact measurement unit.
        measure = dictionary[value]["unit"]
        hits = re.findall(r"(?:平均增幅超过|平均增加超过|平均差超过|mean increase (?:over|exceeding))\s*"
                          r"([-+]?\d+(?:\.\d+)?)\s*"+re.escape(measure)+r"(?![A-Za-z0-9/])",task)
        if len(hits)==1 and case.get("group_order") and len(case["group_order"])==2:
            plan.update(threshold=float(hits[0]), threshold_source="task (confirm direction and unit)")
    if not case.get("value_column") and len(marked or named or values) > (2 if kind=="correlation" else 1):
        plan["review"] = "有多个可能的结局列，请按任务核准 value_column。"
    if design not in ("","independent","paired","matched","within","correlation","compare","describe","categorical"):
        plan["withhold"] = "设计类型需明确，本脚本不能自动建立该模型。"
    if case.get("weight_column") or case.get("weights"):
        plan["withhold"] = "存在指定权重，不能把等权估计当作加权结论。"
    if estimand not in ("mean","auto","rank") or case.get("alpha",.05) != .05:
        plan["withhold"] = "当前程序仅支持双侧 α=0.05 的均值或秩比较。"
    return plan


def profile_table(table, dictionary, tokens):
    fields = {}
    for i,col in enumerate(table.columns):
        meta = dictionary.get(col,{})
        vals = [str(r[i]).strip() for r in table.rows if str(r[i]).strip().lower() not in tokens]
        distinct = sorted(set(vals))
        fields[col] = dict(kind=sio.column_kind(col, table, dictionary, tokens),
                           missing=len(table)-len(vals),distinct=len(distinct),
                           numeric_parseable=sum(sio.to_number(v,tokens) is not None for v in vals),
                           **{k:meta[k] for k in ("label","unit","role","type") if k in meta})
        if len(distinct)<=12:
            fields[col]["values"] = distinct
    return {"n_rows":len(table),"columns":fields}


def analyse(case, root, out, inspect=False):
    tokens = sio.missing_tokens(case)
    dictionary, dict_path = sio.data_dictionary(case, root)
    tables, sources, notes = sio.load_tables(case, root)
    task = read_task_text(root,case)
    if dict_path:
        sources.append({"kind":"dictionary","path":dict_path.name,
                        **({"sha256":sio.sha256_file(dict_path)} if dict_path.is_file() and dictionary
                           else {"error":"dictionary unavailable or invalid"})})
    if case.get("primary_source"):
        name = case["primary_source"]
        primary = next((t for t in tables if t.source and t.source.name == name),None)
    else:
        primary = sio.choose_primary(tables)
    problems = [s for s in sources if s.get("error")]
    canon = {"case_id":case.get("case_id",case.get("id","case")), "status":"partial",
             "data_dictionary":dictionary,"sources":sources,"anomalies":problems.copy(),"notes":notes,
             "uncertainty":[],"change_records":[],"figures":[]}
    if primary is None or len(primary)==0 or not primary.columns:
        canon.update(status="insufficient_input", interpretation={"text":"没有可用主表，请核对文件、表名和只读查询。"})
        canon["anomalies"].append({"type":"no_data","detail":canon["interpretation"]["text"]})
        return canon, {}, None
    plan = detect_design(primary,case,dictionary,tokens,task)
    plan["source"] = primary.source.name if primary.source else "inline"
    profile = profile_table(primary,dictionary,tokens)
    canon.update(plan=plan,data_profile=profile)
    if case.get("primary_source") is None and len(tables)>1 and any(
            tab is not primary and tab.role in ("primary","data","source") for tab in tables):
        plan["review"]="多个数据源均未标明优先级，请核实 primary_source。"
    if problems:
        plan["review"] = "存在来源或查询失败，请核实成功读取的主表能否回答问题。"
    if inspect:
        return canon,plan,primary
    out.mkdir(parents=True,exist_ok=True)
    if plan["kind"]=="empty":
        canon.update(status="insufficient_input", interpretation={"text":"无法识别数值列或有效分类列。"})
        return canon, plan, None
    sql = [s for s in sources if s.get("query")]
    if sql:
        selected = next((s for s in sql if s["path"]==plan["source"]),sql[0])
        canon["query"]=selected["query"]
        canon["database_fields"]={"schema":selected["sqlite_schema"],"returned":selected["columns"],
                                  "data_dictionary":dictionary}
        canon["query_result"]={"source":selected["path"],"rows":selected["rows"],"columns":selected["columns"]}
        if primary.query:
            canon["query_result"]["path"]="source_snapshot.csv"
    sample = prepare(case,plan,primary,tables,dictionary,tokens,out,canon)
    kind = plan["kind"]
    unc,anom,changes = canon["uncertainty"],canon["anomalies"],canon["change_records"]
    if kind=="compare":
        result = compare(sample,plan,dictionary,canon)
        if canon.get("source_check") and plan.get("review","").startswith("多个数据源") and all(
                e["status"]=="match" for e in canon["source_check"]):
            canon["notes"].append("各表在所选分析字段上逐值计数一致。")
    elif plan.get("withhold") or len(sample)==0:
        why = plan.get("withhold","无可用观测。")
        unc.append(why)
        result = {"status":"partial", "interpretation":{"text":why}}
    elif kind=="correlation":
        result = analyse_correlation(sample.rows,sample,plan,tokens,anom,unc,changes)
    elif kind=="categorical":
        result = analyse_categorical(sample.rows,sample,plan,tokens,anom,unc,changes)
    else:
        result = analyse_describe(sample.rows,sample,plan,dictionary,tokens,anom,unc)
    canon.update(result)
    if plan.get("review"):
        if plan["review"] not in unc:
            unc.append(plan["review"])
        canon["status"]="partial"
    if kind!="compare":
        val = plan["value"]
        flags = [] if kind=="categorical" else sa.tukey_outliers([r[sample.index_of(val)] for r in sample.rows])
        canon["outliers"]={"field":val, "method":"not applicable" if kind=="categorical" else "Tukey 1.5 IQR",
                           "analysis_rows":[i+1 for i,v in flags],"total_flagged":len(flags)}
    if not unc:
        unc.append("样本是否代表目标总体、观测间是否独立需由抽样设计确认。")
    d = canon.get("descriptive") or {}
    if d.get("n_pairs") and plan.get("paired") and plan.get("experimental_unit"):
        unit = plan.get("experimental_unit")
        ui,gi,vi = [sample.index_of(plan[k]) for k in ("experimental_unit","group","value")]
        by = {}
        for i,row in enumerate(sample.rows):
            by.setdefault(row[ui],{})[row[gi]] = (row[vi],sample.lineage[i])
        a,b = plan["group_order"]
        save(out/"pairs.csv", [unit,"first","second","difference","source_first","source_second"],
             [[u,cells[a][0],cells[b][0],cells[a][0]-cells[b][0],
               " ".join(map(str,cells[a][1]))," ".join(map(str,cells[b][1]))] for u,cells in by.items()])
        canon["pairs"]={"path":"pairs.csv","first":a,"second":b}
    canon["sample_size"] = d.get("n_pairs",len(sample))
    canon["groups"] = d.get("groups")
    canon["method"] = (canon.get("tests") or {}).get("method")
    canon["summary"] = canon["interpretation"]["text"]
    canon["cleaning_rules"]={"where":canon["cleaning"]["where"],"duplicates":canon["cleaning"]["duplicate_rule"],
                             "missing":"required complete fields, no imputation",
                             "outliers":canon["outliers"].get("method"),"unit":plan.get("experimental_unit")}
    if "posthoc" in canon:
        tests=canon["posthoc"]["comparisons"]
        save(out/"pairwise.csv",["first","second","method","statistic","df","p_raw","p_holm","significant_holm",
                                 "difference","ci95_low","ci95_high","rank_biserial"],
            [[r[k] for k in ("first","second","method","statistic")]+[r.get("df"),r["p_value"],r["p_holm"],r["significant_holm"]]+
             [r.get("difference_ci95",{}).get(k) for k in ("estimate","low","high")]+[r.get("rank_biserial")] for r in tests])
        canon["posthoc"]["path"]="pairwise.csv"
    return canon,plan,sample



def analyse_correlation(rows, table, plan, tokens, anomalies, uncertainty, change_records):
    x_col, y_col = plan["value"], plan["value2"]
    xi, yi = table.index_of(x_col), table.index_of(y_col)
    xs, ys = [], []
    dropped = 0
    for row in rows:
        a = sio.to_number(row[xi], tokens) if xi is not None else None
        b = sio.to_number(row[yi], tokens) if yi is not None else None
        if a is None or b is None:
            dropped += 1
            continue
        xs.append(a)
        ys.append(b)
    result = sa.pearson_spearman(xs, ys)
    descriptive = {"x": x_col, "y": y_col, "n_pairs": len(xs),
                   "x_summary": sa.describe(xs), "y_summary": sa.describe(ys),
                   "dropped_missing_rows": dropped}
    if result is None:
        uncertainty.append("fewer than 3 pairs, constant variable or missing SciPy")
        tests = {"method": "none", "reason": "insufficient pairs, constant variable or missing SciPy", "p_value": None}
        effect_sizes, ci = {}, {}
    else:
        primary = result["pearson"] if not _skewed(xs, ys) else result["spearman"]
        method = "Pearson" if primary is result["pearson"] else "Spearman"
        tests = {"method": f"{method} correlation",
                 "statistic": primary.get("r", primary.get("rho")),
                 "p_value": primary.get("p_value"),
                 "alternative": "two-sided (association != 0)"}
        effect_sizes = {"r_or_rho": primary.get("r", primary.get("rho")),
                        "magnitude": primary.get("magnitude")}
        ci = {"correlation_ci95": primary.get("ci95")}
        change_records.append({"field": "correlation.method", "value": method,
                               "note": "Spearman chosen because at least one variable is skewed"
                                       if method == "Spearman" else "Pearson chosen; variables near-symmetric"})
    annotate(tests)
    interpretation = {
        "text": (f"Association between {x_col} and {y_col}: "
                 + (f"{tests.get('method')} statistic={tests.get('statistic')}, "
                    f"p={tests.get('p_value')}."
                    if tests.get("p_value") is not None
                    else "not estimable. Check complete pairs, variance and SciPy.")
                 + " An association is not causation; observational pairs carry unmeasured confounding."),
        "statistical_significance": ("significant at alpha=0.05"
                                     if sa.is_significant(tests.get("p_value")) else
                                     "not significant at alpha=0.05"
                                     if tests.get("p_value") is not None else "not assessed"),
        "caveats": ["correlation does not imply causation",
                    "a confidence interval describes the estimate, not individual values"],
    }
    return {"status": "success" if tests.get("p_value") is not None else "partial",
            "descriptive": descriptive, "tests": tests, "effect_sizes": effect_sizes,
            "confidence_intervals": ci, "association": result,
            "interpretation": interpretation,
            "chart": {"choice": "scatter plot with fitted trend",
                      "rationale": "two continuous variables: show pairs and the monotone trend"}}


def _skewed(*arrays):
    for a in arrays:
        sk = sa.skewness(a)
        if sk is not None and abs(sk) > 1.0:
            return True
    return False


def analyse_categorical(rows, table, plan, tokens, anomalies, uncertainty, change_records):
    gi, vi = table.index_of(plan["group"]), table.index_of(plan["value"])
    a_vals, b_vals = [], []
    for row in rows:
        a = str(row[gi]).strip() if gi is not None else ""
        b = str(row[vi]).strip() if vi is not None else ""
        if a == "" or b == "" or a.lower() in tokens or b.lower() in tokens:
            continue
        a_vals.append(a)
        b_vals.append(b)
    labels_a = sorted(set(a_vals))
    labels_b = sorted(set(b_vals))
    if len(labels_a) < 2 or len(labels_b) < 2:
        uncertainty.append("fewer than two categories in one dimension; chi-square not computed")
        return {"status": "partial", "tests": {"method": "none", "p_value": None},
                "interpretation": {"text": "Categorical association not estimable."}}
    if sa._st is None:
        return {"status":"partial", "tests":{"method":"none","reason":"SciPy unavailable"},
                "interpretation":{"text":"缺少 SciPy，未执行分类推断。"}}
    test = sa.chi_square(a_vals, b_vals, labels_a, labels_b)
    min_expected = test.get("expected_min") or 0
    if min_expected < 5:
        uncertainty.append(f"smallest expected cell count={min_expected} (<5); chi-square may be unreliable")
    if min_expected < 5 and len(labels_a) == len(labels_b) == 2:
        odds, p = sa._st.fisher_exact(test["table"])
        test.update(method="Fisher exact", statistic=sa._round(odds), p_value=sa.pval(p), dof=None)
    annotate(test)
    interpretation = {
        "text": (f"Association between {plan['group']} and {plan['value']}: "
                 f"{test['method']} statistic={test['statistic']}, df={test['dof']}, {pstr(test['p_value'])}. "
                 f"Cramer's V={test['cramers_v']} ({test['cramers_v_magnitude']})."),
        "statistical_significance": ("significant at alpha=0.05" if sa.is_significant(test.get("p_value"))
                                     else "not significant at alpha=0.05"),
        "caveats": ["a small expected count weakens the chi-square approximation"] if min_expected < 5 else [],
    }
    return {"status": "partial" if min_expected<5 and test["method"]!="Fisher exact" else "success", "tests": test,
            "effect_sizes": {"cramers_v": test["cramers_v"],
                             "magnitude": test["cramers_v_magnitude"]},
            "descriptive": {"contingency_table": test["table"],
                            "row_labels": labels_a, "col_labels": labels_b},
            "interpretation": interpretation,
            "chart": {"choice": "grouped bar chart of category counts",
                      "rationale": "two categorical variables: show the contingency structure"}}


def analyse_describe(rows, table, plan, dictionary, tokens, anomalies, uncertainty):
    values = []
    vi = table.index_of(plan["value"])
    for row in rows:
        number = sio.to_number(row[vi], tokens) if vi is not None else None
        if number is not None:
            values.append(number)
    spec = dictionary.get(plan["value"]) if isinstance(dictionary, dict) else None
    unit = spec.get("unit") if isinstance(spec, dict) else None
    descriptive = {"value": plan["value"], "unit": unit, "summary": sa.describe(values),
                   "mean_ci95": sa.mean_ci(values)}
    outliers_tukey = sa.tukey_outliers(values)
    uncertainty.append("a single variable is described; no between-group inference is possible")
    interpretation = {
        "text": (f"Descriptive summary of {plan['value']}"
                 + (f" ({unit})" if unit else "") + f": n={descriptive['summary']['n']}, "
                 f"mean={descriptive['summary']['mean']}, SD={descriptive['summary']['sd']}, "
                 f"median={descriptive['summary']['median']} (Q1-Q3 "
                 f"{descriptive['summary']['q1']}-{descriptive['summary']['q3']}). "
                 f"{len(outliers_tukey)} value(s) flagged by the 1.5xIQR rule; "
                 "flagged values are reported, not removed."),
        "statistical_significance": "not applicable (descriptive analysis)",
        "caveats": ["no test is reported because no group or association was requested"],
    }
    return {"status": "success", "descriptive": descriptive,
            "assumptions": {"normality": sa.normality_report(values)},
            "confidence_intervals": {"group_mean_ci95": {"__all__": descriptive["mean_ci95"]}},
            "interpretation": interpretation,
            "chart": {"choice": "histogram with mean marker",
                      "rationale": "single continuous variable: show its distribution"}}


def build_report(c, plan):
    lines = [f"# {c['case_id']} · {c['status']}", "", c.get("summary",c["interpretation"]["text"]), ""]
    if not c.get("cleaning"):
        return "\n".join(lines)
    d = c.get("descriptive",{})
    a = c.get("assumptions",{})
    h = c["cleaning"]
    lines += ["## 分析依据","", f"来源 {plan['source']}，原始 {h['rows_in']} 行。筛选后 {h['rows_after_filter']} 行，"
              f"键核查后 {h['rows_kept']} 行，分析表 {h['analysis_rows']} 行。{h['duplicate_rule']}。"
              f"行去向见 row_audit.csv，对照 source_snapshot.csv 与 cleaned.csv 的数据行号（从 1 起）。",
              f"缺失 {h['missing_by_column']}。异常标记 {c['outliers']['total_flagged']}，保留参与分析。",
              f"统计单位 {plan.get('experimental_unit') or '记录'}。{a.get('decision',plan['reason'])}", ""]
    if c.get("source_check"):
        for item in c["source_check"]:
            lines.append(f"- {item['source']}，投影字段 {', '.join(item['fields'])}，核对结果 {item['status']}。")
    if c.get("query"):
        lines.extend(["","实际使用的只读查询","", "```sql", c["query"], "```",""])
    if "groups" in d:
        lines += [f"### {d['value']}（{d.get('unit') or '单位待核'}）", "",
                  "| 条件 | n | 均值 | SD | 中位数 | Q1 | Q3 | 均值 95% CI |",
                  "|---|---:|---:|---:|---:|---:|---:|---|"]
        for g,desc in d["groups"].items():
            values = [fmt(desc[k]) for k in ["n","mean","sd","median","q1","q3"]]
            lines.append("| "+" | ".join([g,*values,interval(desc["mean_ci95"])])+" |")
        lines += ["","### 假设与稳健性",""]
        for k,v in a.get("normality",{}).items():
            lines.append(f"- {k}，{v.get('method')}，统计量 {fmt(v['statistic'])}，{pstr(v['p_value'])}。")
        v = a.get("variance",{})
        lines.append(f"- {v.get('method')}，"+(v.get("reason") or pstr(v.get("p_value"))+"。"))
        for k,v in c.get("sensitivity",{}).items():
            lines.append(f"- {k}，{v.get('method',v.get('reason',''))}，{pstr(v.get('p_value'))}。只用于核查。")
    if c.get("posthoc"):
        post = c["posthoc"]
        lines += ["", "### 同一结局的两两比较", "", post["note"], "",
                  "| 方向 | 估计 | 单对 95% CI | 原始 p | Holm p |",
                  "|---|---:|---|---:|---:|"]
        for r in post["comparisons"]:
            ci = r.get("difference_ci95")
            val = fmt(ci["estimate"]) if ci else "秩相关 "+fmt(r.get("rank_biserial"))
            lines.append(f"| {r['first']} − {r['second']} | {val} | {interval(ci) if ci else '未估'} | "
                         f"{sa.p_text(r['p_value'])} | {sa.p_text(r['p_holm'])} |")
    lines += ["","## 解释限制",""] + ["- "+v for v in c["interpretation"].get("caveats",[])+c["uncertainty"]]
    if c.get("figures"):
        fig = c["figures"][0]
        lines += ["", "## 观测分布","","![分析图]("+fig.get("png",fig.get("svg",""))+")","",fig["caption"]]
    return "\n".join(lines) + "\n"



# ---------------------------------------------------------------- figures
def render_figure(canonical, primary, plan, out_dir, tokens=None):
    if os.environ.get("STATS_SKIP_FIG"):
        return []
    tokens = tokens if tokens is not None else set()
    if not primary or not canonical.get("descriptive") or not plan or plan.get("kind") not in ("compare", "correlation", "categorical", "describe"):
        return []
    try:
        import matplotlib
        matplotlib.use("Agg")
        matplotlib.rcParams["svg.hashsalt"] = "stats-skill"
        from matplotlib import font_manager
        names = {font.name for font in font_manager.fontManager.ttflist}
        cjk = next((n for n in ("Noto Sans CJK SC","Microsoft YaHei","SimHei","WenQuanYi Micro Hei","Source Han Sans SC") if n in names),None)
        if cjk:
            matplotlib.rcParams["font.family"] = ["DejaVu Sans",cjk]
        matplotlib.rcParams["figure.max_open_warning"] = 0
        import matplotlib.pyplot as plt
    except Exception:
        canonical["anomalies"].append({"type": "figure_skipped",
                                       "detail": "matplotlib unavailable; numeric results still delivered"})
        return []
    figs_dir = out_dir / "figures"
    figs_dir.mkdir(parents=True, exist_ok=True)
    try:
        if plan["kind"] == "compare" and canonical.get("descriptive", {}).get("groups"):
            groups = canonical["descriptive"]["groups"]
            labels = list(groups)
            arrays = [[v for v in _values(primary, plan, g, tokens)] for g in labels]
            paired = canonical["descriptive"].get("n_pairs") is not None
            if paired:
                fig, (ax,dax) = plt.subplots(1,2,figsize=(8,4.2),gridspec_kw={"width_ratios":[1.35,1]})
                ui, gi, vi = [primary.index_of(plan[k]) for k in ("experimental_unit","group","value")]
                members = {}
                for row in primary.rows:
                    members.setdefault(row[ui],{})[row[gi]] = row[vi]
                for pair in members.values():
                    ax.plot([1,2],[pair[g] for g in labels],color="#72869F",alpha=.65,lw=1.25,zorder=1)
                ax.set_xlim(.7,2.3)
                delta = [v[labels[0]]-v[labels[1]] for v in members.values()]
                dax.scatter([1+((j%7)-3)*.025 for j in range(len(delta))],delta, color="#0072B2",s=21)
                dax.axhline(0,color="#516077",lw=1,linestyle=":")
                if plan.get("threshold") is not None:
                    dax.axhline(plan["threshold"],color="#158067",lw=1.3,linestyle="--",label="Threshold")
                    dax.legend(frameon=False,loc="best")
                dc = canonical["confidence_intervals"].get("difference_ci95")
                if dc:
                    dax.errorbar([2],[dc["estimate"]],yerr=[[dc["estimate"]-dc["low"]],[dc["high"]-dc["estimate"]]],
                                 fmt="D", color="#D55E00",capsize=6, lw=1.7)
                dax.set_xlim(.6,2.4)
                dax.set_xticks([1,2] if dc else [1])
                dax.set_xticklabels(["Pairs","Mean (95% CI)"] if dc else ["Pairs"])
                measure = canonical["descriptive"].get("unit")
                dax.set_ylabel(f"{labels[0]} − {labels[1]}" + (f" ({measure})" if measure else ""))
                for axis in (ax,dax):
                    for side in ("top","right"):
                        axis.spines[side].set_visible(False)
                    axis.grid(axis="y", lw=.55, color="#CCD4DE",alpha=.6)
                    axis.set_axisbelow(True)
            else:
                fig, ax = plt.subplots(figsize=(6.0,4.0))
                ax.boxplot(arrays, showfliers=False)
            ax.set_xticks(range(1,len(labels)+1))
            ax.set_xticklabels(labels, rotation=20 if max(map(len,labels))>14 else 0)
            for i, arr in enumerate(arrays, start=1):
                jitter = [0 if paired else ((j % 5)-2)*.03 for j in range(len(arr))]
                ax.scatter([i + j for j in jitter], arr, s=12, alpha=0.6,
                           color="#0072B2", zorder=3)
                gm = canonical["descriptive"]["groups"][labels[i - 1]]["mean"]
                ax.scatter([i], [gm], marker="D", color="#D55E00", zorder=4)
            unit = canonical["descriptive"].get("unit")
            ax.set_ylabel(f"{canonical['descriptive'].get('label') or plan['value']}"
                          + (f" ({unit})" if unit else ""))
            ax.set_xlabel(plan["group"])
            caption = (f"Box plots of {plan['value']} by {plan['group']} (median, "
                       f"IQR, 1.5xIQR whiskers) with individual observations (blue dots) "
                       f"and group means (orange diamonds). "
                       + "; ".join(f"{g}: n={groups[g]['n']}, mean={groups[g]['mean']}"
                                   + (f" {unit}" if unit else "") for g in labels) + ".")
            if paired:
                caption = (f"Paired {plan['value']} ({unit or 'unit unknown'}). "
                           f"{len(members)} lines connect the same {plan['experimental_unit']} across "
                           f"{labels[0]} and {labels[1]}. Left: unit means in blue, group means in orange. "
                           f"Right: {labels[0]} minus {labels[1]} for each pair"
                           + (" and paired mean with 95% t interval" if dc else "")+".")
        elif plan["kind"] == "correlation":
            fig, ax = plt.subplots(figsize=(5.0, 4.0))
            x, y = _corr_pairs(primary, plan, tokens)
            ax.scatter(x, y, s=18, color="#0072B2")
            if len(x) >= 2:
                xx = sorted(x)
                m, b = _linfit(x, y)
                ax.plot(xx, [m * v + b for v in xx], color="#D55E00")
            ax.set_xlabel(plan["value"])
            ax.set_ylabel(plan["value2"])
            r = canonical.get("effect_sizes", {}).get("r_or_rho")
            caption = (f"Scatter plot of {plan['value2']} against {plan['value']} "
                       f"(n={len(x)}); fitted line shown. Statistic={r}.")
        elif plan["kind"] == "categorical":
            fig, ax = plt.subplots(figsize=(5.5, 4.0))
            d = canonical["descriptive"]
            table_ = d["contingency_table"]
            xs = range(len(d["row_labels"]))
            width = 0.8 / max(1, len(d["col_labels"]))
            for j, col in enumerate(d["col_labels"]):
                ax.bar([v + j * width for v in xs], [table_[i][j] for i in range(len(d["row_labels"]))],
                       width=width, label=str(col))
            ax.set_xticks([v + 0.4 - width / 2 for v in xs])
            ax.set_xticklabels(d["row_labels"])
            ax.legend(title=plan["value"])
            caption = (f"Grouped bar chart of counts for {plan['group']} by {plan['value']}; "
                       f"{canonical['tests']['method']} statistic={canonical['tests'].get('statistic')}, "
                       f"p={canonical['tests'].get('p_value')}.")
        else:
            vals = [v for v in _values(primary, plan, None, tokens)]
            fig, ax = plt.subplots(figsize=(5.0, 4.0))
            ax.hist(vals, bins=min(20, max(5, len(vals) // 3)), color="#56B4E9", edgecolor="white")
            if vals:
                ax.axvline(sa.mean(vals), color="#D55E00", lw=1.6)
            ax.set_xlabel(plan["value"])
            ax.set_ylabel("count")
            caption = (f"Histogram of {plan['value']} (n={len(vals)}); mean marked. "
                       f"mean={canonical['descriptive']['summary']['mean']}.")
        ax.set_title("")
        fig.tight_layout()
        saved = {}
        writers = [
            ("png", figs_dir / "fig1.png", {"dpi": 300, "metadata": {"Software": None}}),
            ("pdf", figs_dir / "fig1.pdf", {"metadata": {"CreationDate": None, "ModDate": None}}),
            ("svg", figs_dir / "fig1.svg", {"metadata": {"Date": None}}),
        ]
        for fmt, path, kwargs in writers:
            try:
                fig.savefig(path, **kwargs)
                saved[fmt] = path
            except Exception as exc:  # a single format must not kill the others
                canonical["anomalies"].append(
                    {"type": "figure_format_error", "format": fmt, "detail": str(exc)})
        plt.close(fig)
        if not saved:
            return []
        caption_path = figs_dir / "fig1_caption.txt"
        caption_path.write_text(caption + "\n", encoding="utf-8")
        entry = {"name": "fig1", "caption": caption, "caption_path": "figures/fig1_caption.txt"}
        for fmt, path in saved.items():
            entry[fmt] = f"figures/{path.name}"
        return [entry]
    except Exception as exc:  # never fail the run for a figure
        canonical["anomalies"].append({"type": "figure_error",
                                       "detail": f"figure rendering failed: {exc}"})
        return []


def _values(table, plan, group_label, tokens=None):
    tokens = tokens or set()
    gi = table.index_of(plan.get("group"))
    vi = table.index_of(plan.get("value"))
    out = []
    for row in table.rows:
        if vi is None:
            continue
        number = sio.to_number(row[vi], tokens)
        if number is None:
            continue
        if group_label is not None and gi is not None:
            if str(row[gi]).strip() != group_label:
                continue
        out.append(number)
    return out


def _corr_pairs(table, plan, tokens=None):
    tokens = tokens or set()
    xi, yi = table.index_of(plan["value"]), table.index_of(plan["value2"])
    xs, ys = [], []
    for row in table.rows:
        a = sio.to_number(row[xi], tokens) if xi is not None else None
        b = sio.to_number(row[yi], tokens) if yi is not None else None
        if a is not None and b is not None:
            xs.append(a)
            ys.append(b)
    return xs, ys


def _linfit(x, y):
    n = len(x)
    mx, my = sum(x) / n, sum(y) / n
    den = sum((v - mx) ** 2 for v in x)
    if den == 0:
        return 0.0, my
    m = sum((x[i] - mx) * (y[i] - my) for i in range(n)) / den
    return m, my - m * mx


# ---------------------------------------------------------------- output
def finalize_outputs(case, canonical, primary, plan, out_dir, work_dir, script_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    tokens = sio.missing_tokens(case)
    # code bundle
    code_dir = out_dir / "code"
    code_dir.mkdir(parents=True, exist_ok=True)
    for name in ("stat_case.py","stat_io.py","stat_analysis.py","sample.py","comparison.py","contract.py","check_result.py"):
        src = script_dir / name
        if src.exists() and src.resolve() != (code_dir / name).resolve():
            shutil.copyfile(src, code_dir / name)
    (code_dir / "plan.json").write_text(
        json.dumps(sio.json_safe(canonical.get("plan", {})), ensure_ascii=False, indent=2),
        encoding="utf-8")
    canonical["code_path"] = "code/stat_case.py"
    # figures
    canonical["figures"] = render_figure(canonical, primary, plan, out_dir, tokens=tokens)
    if not canonical.get("figures") and canonical.get("descriptive"):
        canonical["status"]="partial"
        canonical["uncertainty"].append("未生成图形，请核对绘图库、数据和错误记录。")
    canonical["report"] = build_report(canonical,plan)
    canonical["report_path"] = "report.md"
    (out_dir / "report.md").write_text(canonical["report"],encoding="utf8")
    # manifest
    manifest = {
        "case_id": canonical.get("case_id"),
        "script_version": "2.0.0",
        "reproduce": "python -B code/stat_case.py --case <original case.json> --plan code/options.json --out <new directory> --check",
        "bootstrap_draws": sa.BOOTSTRAP_N,
        "alpha": sa.ALPHA,
        "bootstrap_seed": sa.BOOTSTRAP_SEED,
        "inputs": canonical.get("sources", []),
        "outputs": _output_list(out_dir),
        "environment": _environment(),
    }
    (out_dir / "run-manifest.json").write_text(
        json.dumps(sio.json_safe(manifest), ensure_ascii=False, indent=2), encoding="utf-8")
    canonical["input_manifest"] = manifest["inputs"]
    canonical["quality_checks"] = _quality_checks(canonical, out_dir)
    return canonical


def _output_list(out_dir):
    items = []
    for path in sorted(out_dir.rglob("*")):
        if path.is_file() and path.name not in ("result.json", "run-manifest.json", "independent-check.json"):
            items.append({"path": str(path.relative_to(out_dir)).replace("\\", "/"),
                          "sha256": sio.sha256_file(path), "bytes": path.stat().st_size})
    return items


def _environment():
    env = {"python": sys.version.split()[0]}
    if sa._np is not None:
        env["numpy"] = sa._np.__version__
    if sa._st is not None:
        import scipy
        env["scipy"] = scipy.__version__
    try:
        import matplotlib
        env["matplotlib"] = matplotlib.__version__
    except Exception:
        env["matplotlib"] = None
    return env


def _has_ci(ci):
    if not isinstance(ci, dict):
        return False
    for value in ci.values():
        if value is None:
            continue
        if isinstance(value, dict):
            if any(v is not None for v in value.values()):
                return True
        else:
            return True
    return False


def _quality_checks(canonical, out_dir):
    checks = {}
    tests = canonical.get("tests") or {}
    p = tests.get("p_value")
    checks["p_value_in_range"] = (p is None) or (0 <= float(p) <= 1)
    checks["descriptive_present"] = bool(canonical.get("descriptive"))
    checks["effect_size_present"] = bool(canonical.get("effect_sizes"))
    checks["ci_present"] = _has_ci(canonical.get("confidence_intervals"))
    cleaning = canonical.get("cleaning") or {}
    rows_in = cleaning.get("rows_in")
    rows_kept = cleaning.get("rows_kept")
    if isinstance(rows_in, int) and isinstance(rows_kept, int):
        removed = rows_in - rows_kept
        checks["rows_removed"] = removed
        checks["no_silent_deletion"] = sum(cleaning["action_counts"].values()) == rows_in
    else:
        checks["no_silent_deletion"] = None
    checks["figures"] = [f.get("name") for f in canonical.get("figures", [])]
    return checks


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--out", default="/app/output")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--output", dest="out_alias", default=None,
                        help="alias for --out")
    parser.add_argument("--inspect", action="store_true")
    parser.add_argument("--check", action="store_true", help="independently re-read the delivered artifacts")
    parser.add_argument("--threshold",type=float,help="reference for the first minus second mean contrast, in outcome units")
    parser.add_argument("--plan", help="JSON settings overlaid on the case without editing source files")
    args = parser.parse_args(argv)
    out_dir = Path(args.out_alias or args.out)
    work_dir = Path(args.work)
    case_path = Path(args.case)
    script_dir = Path(__file__).resolve().parent

    if not case_path.exists():
        if args.inspect:
            print("case.json not found")
            return 1
        _emit_failure(out_dir, "case.json not found", str(case_path))
        return 0
    try:
        case = sio.load_case(case_path)
        options = sio.read_json(Path(args.plan)) if args.plan else {}
        if not isinstance(case,dict) or not isinstance(options,dict):
            raise ValueError("case and options must be objects")
        if any(key in options for key in ("case_id","id","output_contract","contract","output_schema","output")):
            raise ValueError("identity and output contract cannot be overridden")
        if args.threshold is not None:
            options["threshold"] = args.threshold
        case = {**case, **options}
    except Exception as exc:
        if args.inspect:
            print("Cannot inspect input",exc)
            return 1
        _emit_failure(out_dir, "cannot read case or plan", str(exc), case=locals().get("case"))
        return 0

    root = case_path.parent
    try:
        canonical, plan, primary = analyse(case, root, out_dir, args.inspect)
        for f in [case_path, root/"task.md"]:
            if f.is_file():
                canonical["sources"].append({"path":f.name,"kind":"instructions","sha256":sio.sha256_file(f)})
    except Exception as exc:
        if args.inspect:
            print(f"inspection failed: {exc}")
            return 1
        _emit_failure(out_dir, f"analysis failed: {exc}", "", case=case)
        return 0

    if args.inspect:
        probe = {"case_id": canonical.get("case_id"), "plan": plan,
                 "data_profile": canonical.get("data_profile"),
                 "sources": canonical.get("sources"), "notes": canonical.get("notes")}
        print(json.dumps(sio.json_safe(probe), ensure_ascii=False, indent=2))
        return 0

    try:
        (out_dir/"code").mkdir(parents=True,exist_ok=True)
        (out_dir/"code/options.json").write_text(json.dumps(options,ensure_ascii=False,indent=2),encoding="utf8")
        canonical = finalize_outputs(case, canonical, primary, plan, out_dir, work_dir, script_dir)
        field_map = case.get("field_map") if isinstance(case.get("field_map"), dict) else None
        result = resolve_result(case, sio.json_safe(canonical), field_map=field_map)
        if result["canonical"].get("status") != canonical.get("status"):
            canonical = result["canonical"]
            canonical["report"]=build_report(canonical,plan)
            (out_dir / "report.md").write_text(canonical["report"],encoding="utf8")
            manifest_path=out_dir/"run-manifest.json"
            manifest=sio.read_json(manifest_path)
            manifest["outputs"]=_output_list(out_dir)
            manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf8")
            result=resolve_result(case,canonical,field_map=field_map)
    except Exception as exc:
        _emit_failure(out_dir, f"output finalisation failed: {exc}", "", case=case)
        return 0
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    echo = result.get("output_contract_echo", {})
    print(f"[stats] status={result.get('status')} best_effort={echo.get('best_effort',[])} "
          f"fields_resolved={len(echo.get('resolved', {}))} "
          f"missing_required={echo.get('missing_required', [])}")
    print(f"[stats] plan={plan.get('kind')} {plan.get('value')} by {plan.get('group')} " +
          f"input={plan.get('source')} n={canonical.get('sample_size')}")
    print((canonical.get("summary") or "")[:760])
    if args.check:
        import check_result
        return check_result.main(["--result",str(out_dir/"result.json"),"--out",str(out_dir)])
    return 0


def _emit_failure(out_dir, reason, detail, case=None):
    """Fail honestly: keep the case_id and still resolve the contract (fields
    present as null) instead of discarding the contract entirely."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    canonical = {
        "case_id": (case.get("case_id") if isinstance(case, dict) else None) or "unknown",
        "status": "failed",
        "errors": [{"type": "run_error", "reason": reason, "detail": detail}],
        "interpretation": {
            "text": f"Could not run the analysis: {reason}." + (f" Detail: {detail}" if detail else ""),
            "statistical_significance": "not assessed",
            "caveats": ["no analysis was produced"],
        },
        "uncertainty": ["no analysis was produced"],
        "anomalies": [{"type": "run_error", "detail": reason}],
        "change_records": [],
        "sources": [],
        "figures": [],
    }
    if isinstance(case, dict) and (case.get("output_contract") or case.get("contract")):
        try:
            result = resolve_result(case, sio.json_safe(canonical))
        except Exception:
            result = canonical
    else:
        result = canonical
    (out_dir / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[stats] failed: {reason}")


if __name__ == "__main__":
    raise SystemExit(main())
