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
import hashlib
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

REPORT_KEYWORDS = {
    "correlation": ("correlat", "associat", "relationship", "linear", "r value",
                    "pearson", "spearman", "dose-response", "dose response"),
    "compare": ("compare", "differ", "between-group", "between group", "group difference",
                "t-test", "t test", "anova", "effect of", "higher", "lower", "versus", " vs "),
}


def kw(text):
    return bool(text) and any(k in text.lower() for k in ())  # placeholder


def read_task_text(root: Path, case: dict) -> str:
    for name in ("task.md", "instruction.md", "prompt.md", "task.txt"):
        path = root / name
        if path.exists():
            return sio.read_text(path)
    for key in ("task", "instruction", "question", "prompt", "description"):
        if isinstance(case.get(key), str):
            return case[key]
    return ""


def detect_design(table, case, dictionary, tokens, task_text):
    """Return plan: {kind, group, value, value2, keys, reason}."""
    groups = sio.group_columns(table, dictionary, tokens)
    values = sio.numeric_columns(table, dictionary, tokens)
    declared_group = None
    for candidate in ("group_column", "group", "group_col", "factor"):
        if isinstance(case.get(candidate), str) and table.index_of(case[candidate]) is not None:
            declared_group = case[candidate]
            break
    declared_value = None
    for candidate in ("value_column", "value", "measure_column", "response", "outcome"):
        if isinstance(case.get(candidate), str) and table.index_of(case[candidate]) is not None:
            declared_value = case[candidate]
            break

    text = (task_text or "").lower()
    wants_corr = any(k in text for k in REPORT_KEYWORDS["correlation"])
    wants_cmp = any(k in text for k in REPORT_KEYWORDS["compare"])

    group = declared_group or (groups[0] if groups else None)
    value = declared_value or (values[0] if values else None)
    value2 = next((v for v in values if v != value), None)

    if wants_corr and not declared_group and len(values) >= 2:
        return {"kind": "correlation", "group": None, "value": values[0], "value2": values[1],
                "reason": "task asks about an association between two numeric variables"}
    if group and value:
        # categorical outcome vs categorical predictor -> association test
        cat_outcome = None
        for col in table.columns:
            if col != group and sio.column_kind(col, table, dictionary, tokens) == "category":
                cat_outcome = col
                break
        if cat_outcome and not values:
            return {"kind": "categorical", "group": group, "value": cat_outcome, "value2": None,
                    "reason": "two categorical variables"}
        return {"kind": "compare", "group": group, "value": value, "value2": None,
                "reason": f"grouping variable '{group}' with numeric response '{value}'"}
    if value and value2:
        return {"kind": "correlation", "group": group, "value": value, "value2": value2,
                "reason": "two numeric variables with no grouping variable"}
    if value:
        return {"kind": "describe", "group": None, "value": value, "value2": None,
                "reason": "single numeric variable; descriptive analysis only"}
    return {"kind": "empty", "group": None, "value": None, "value2": None,
            "reason": "no usable numeric column detected"}


def analyse(case, root, out_dir, work_dir):
    tokens = sio.missing_tokens(case)
    dictionary, dict_path = sio.data_dictionary(case, root)
    tables, sources, notes = sio.load_tables(case, root)
    task_text = read_task_text(root, case)
    anomalies, uncertainty, change_records = [], [], []

    primary = sio.choose_primary(tables)
    canonical = {
        "case_id": case.get("case_id") or case.get("id") or "case",
        "status": "partial",
        "data_dictionary": dictionary,
        "sources": sources,
        "anomalies": anomalies,
        "uncertainty": uncertainty,
        "change_records": change_records,
        "quality_checks": {},
        "figures": [],
        "notes": notes,
    }

    if primary is None or not primary.columns or len(primary) == 0:
        canonical["status"] = "insufficient_input"
        anomalies.append({"type": "no_data", "detail": "no readable data table was found in the case"})
        canonical["interpretation"] = {
            "text": "No data table could be loaded from the case, so no statistics were computed.",
            "statistical_significance": "not assessed (no data)",
            "caveats": ["input missing or unreadable"],
        }
        return canonical, {}, None

    plan = detect_design(primary, case, dictionary, tokens, task_text)
    canonical["plan"] = plan
    canonical["data_profile"] = profile_table(primary, dictionary, tokens)

    # ---- case-declared row filter (e.g. cleaning.where age in [7,28])
    primary, where_rule = apply_where(primary, case)
    if where_rule:
        change_records.append(where_rule)
    src_table = primary

    # ---- cleaning runs on the source rows BEFORE any unit aggregation, so the
    #      missing / duplicate counts reflect the actual input file
    dedup_keys = [k for k in (case.get("key_columns") or case.get("unique_key")
                              or case.get("id_columns") or [])
                  if isinstance(k, str) and src_table.index_of(k) is not None]
    columns_used = [c for c in (plan.get("group"), plan.get("value"), plan.get("value2")) if c]
    src_rows, cleaning = sa_clean(src_table, tokens, dedup_keys, columns_used or src_table.columns)
    cleaning["rows_after_unit_aggregation"] = None

    # ---- experimental unit: collapse repeated readings to one value per unit
    unit_col = detect_experimental_unit(case, dictionary, src_table)
    unit_record = None
    if unit_col and plan.get("value"):
        agg_table, unit_record = aggregate_units(src_table, unit_col, plan.get("group"),
                                                 plan["value"], tokens)
        if unit_record:
            change_records.append(unit_record)
            cleaning["rows_after_unit_aggregation"] = len(agg_table)
            uncertainty.append(
                f"repeated readings averaged within experimental unit '{unit_col}'; "
                f"{unit_record['units']} independent units contribute to the test. "
                "The missing-value counts above are from the source rows before averaging.")
            primary = agg_table

    canonical["cleaning"] = cleaning
    canonical["missing_values"] = cleaning["missing_by_column"]
    canonical["duplicates"] = {"exact_duplicate_rows": cleaning["duplicate_rows_exact"],
                               "rule": cleaning["duplicate_rule"]}
    canonical["outliers"] = outlier_report(src_rows, src_table, plan, tokens)
    if cleaning.get("duplicate_rows_exact"):
        uncertainty.append(
            f"{cleaning['duplicate_rows_exact']} exact duplicate row(s) present; "
            "retained in the analysis unit and reported, not silently dropped.")
        if plan.get("value") and plan.get("group"):
            canonical["duplicates"]["sensitivity"] = sa.dedup_sensitivity(
                src_rows, src_table, plan["value"], plan.get("group"), tokens)
    canonical["retained_n"] = cleaning["rows_kept"]

    rows = primary.rows if unit_record else src_rows

    # cleaned.csv = the analysis table actually used (so a reviewer can
    # recompute the reported numbers); the pre-aggregation source rows are kept
    # separately when a unit aggregation happened.
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        _write_csv(out_dir / "cleaned.csv", primary.columns, rows)
        canonical["cleaned_table"] = "cleaned.csv"
        if unit_record:
            _write_csv(out_dir / "source_snapshot.csv", src_table.columns, src_rows)
            canonical["source_snapshot"] = "source_snapshot.csv"
    except Exception as exc:
        anomalies.append({"type": "cleaned_table_error", "detail": str(exc)})

    # ---- route
    if plan["kind"] == "compare":
        groups, dropped = group_data_clean(rows, primary, plan["group"], plan["value"], tokens)
        result = analyse_compare(groups, plan, dictionary, dropped, anomalies, uncertainty, change_records)
    elif plan["kind"] == "correlation":
        result = analyse_correlation(rows, primary, plan, tokens, anomalies, uncertainty, change_records)
    elif plan["kind"] == "categorical":
        result = analyse_categorical(rows, primary, plan, tokens, anomalies, uncertainty, change_records)
    elif plan["kind"] == "describe":
        result = analyse_describe(rows, primary, plan, dictionary, tokens, anomalies, uncertainty)
    else:
        result = {"status": "insufficient_input"}

    canonical.update(result)
    canonical.setdefault("status", "partial")

    # high missingness on the analysed variable is reported and downgrades status
    value = plan.get("value")
    ratio = cleaning["missing_ratio_by_column"].get(value) if value else None
    if ratio and ratio > 0.5:
        uncertainty.append(f"more than 50% of '{value}' values are missing; estimates are unstable")
        if canonical.get("status") == "success":
            canonical["status"] = "partial"

    canonical["report"] = build_report(canonical, plan)
    canonical["sample_size"] = _analysed_n(canonical)
    canonical["method"] = (canonical.get("tests") or {}).get("method")
    interp = canonical.get("interpretation")
    canonical["summary"] = interp.get("text") if isinstance(interp, dict) else interp
    return canonical, plan, primary


def _analysed_n(canonical):
    desc = canonical.get("descriptive") or {}
    if isinstance(desc.get("groups"), dict) and desc["groups"]:
        return sum(s.get("n", 0) for s in desc["groups"].values())
    if desc.get("n_pairs") is not None:
        return desc["n_pairs"]
    if isinstance(desc.get("summary"), dict):
        return desc["summary"].get("n")
    return None


def sa_clean(table, tokens, dedup_keys, columns_used):
    return sa.clean_table(table, tokens, dedup_keys=dedup_keys, profile_columns=columns_used)


def group_data_clean(rows, table, group_col, value_col, tokens):
    gi = table.index_of(group_col)
    vi = table.index_of(value_col)
    groups, dropped = {}, 0
    for row in rows:
        raw_group = str(row[gi]).strip() if gi is not None else "__all__"
        number = sio.to_number(row[vi], tokens) if vi is not None else None
        if number is None:
            dropped += 1
            continue
        if raw_group == "" or raw_group.lower() in tokens:
            # a row without a group label cannot enter a group comparison; it is
            # counted as dropped, never treated as a testable "(missing)" group
            dropped += 1
            continue
        groups.setdefault(raw_group, []).append(number)
    return groups, dropped


def apply_where(table, case):
    """Filter rows using case['cleaning']['where'] (list of {column,op,value})."""
    cleaning = case.get("cleaning") if isinstance(case, dict) else None
    clauses = cleaning.get("where") if isinstance(cleaning, dict) else None
    if not isinstance(clauses, list) or not clauses:
        return table, None
    ops = {
        "in": lambda v, target: v in target,
        "=": lambda v, target: v == target,
        "==": lambda v, target: v == target,
        "!=": lambda v, target: v != target,
        ">=": lambda v, target: _rel(v, target, lambda r: r >= 0),
        ">": lambda v, target: _rel(v, target, lambda r: r > 0),
        "<=": lambda v, target: _rel(v, target, lambda r: r <= 0),
        "<": lambda v, target: _rel(v, target, lambda r: r < 0),
        "contains": lambda v, target: str(target) in v,
    }
    kept = []
    for row in table.rows:
        ok = True
        for clause in clauses:
            col = clause.get("column")
            idx = table.index_of(col)
            if idx is None:
                continue
            raw = str(row[idx]).strip()
            target = clause.get("value")
            if isinstance(target, list):
                candidates = {str(t).strip() for t in target}
                match = raw in candidates or _num_in(raw, target)
            else:
                match = ops.get(str(clause.get("op", "in")), ops["in"])(raw, target)
            if not match:
                ok = False
                break
        if ok:
            kept.append(row)
    rule = {"field": "cleaning.where", "value": clauses,
            "note": f"applied case row filter; kept {len(kept)} of {len(table.rows)} rows"}
    return sio.Table(table.columns, kept, source=table.source, query=table.query,
                    table=table.table, role=table.role), rule


def _rel(value, target, predicate):
    """Ordered comparison that is False when either side is not numeric."""
    a = sio.to_number(value, set())
    b = sio.to_number(target, set())
    if a is None or b is None:
        return False
    return predicate((a > b) - (a < b))


def _num_in(raw, targets):
    number = sio.to_number(raw, set())
    if number is None:
        return False
    for t in targets:
        tnum = sio.to_number(t, set())
        if tnum is not None and abs(number - tnum) < 1e-9:
            return True
    return False


def detect_experimental_unit(case, dictionary, table):
    for key in ("experimental_unit", "unit_column", "subject", "id_column"):
        if isinstance(case.get(key), str) and table.index_of(case[key]) is not None:
            return case[key]
    for column, spec in (dictionary or {}).items():
        if isinstance(spec, dict) and str(spec.get("role", "")).lower() in (
                "experimental_unit", "unit", "subject", "sample"):
            if table.index_of(column) is not None:
                idx = table.index_of(column)
                values = [str(r[idx]).strip() for r in table.rows]
                if len(set(values)) < len(values):
                    return column
    return None


def aggregate_units(table, unit_col, group_col, value_col, tokens):
    ui, vi = table.index_of(unit_col), table.index_of(value_col)
    gi = table.index_of(group_col) if group_col else None
    if ui is None or vi is None:
        return table, None
    buckets = {}
    unit_groups = {}
    for row in table.rows:
        unit = str(row[ui]).strip()
        group = str(row[gi]).strip() if gi is not None else ""
        number = sio.to_number(row[vi], tokens)
        unit_groups.setdefault(unit, set()).add(group)
        buckets.setdefault((unit, group), [])
        if number is not None:
            buckets[(unit, group)].append(number)
    multi = [u for u, gs in unit_groups.items() if len(gs) > 1]
    columns = [unit_col] + ([group_col] if group_col else []) + [value_col]
    out_rows = []
    for (unit, group), values in buckets.items():
        if not values:
            continue
        row = [unit]
        if group_col:
            row.append(group)
        row.append(sum(values) / len(values))
        out_rows.append(row)
    note = (f"averaged {len(table.rows) - len(out_rows)} within-unit repeats; "
            f"{len(out_rows)} unit-condition cells")
    if multi:
        note += (f"; {len(multi)} unit id(s) appeared in more than one group and were "
                 "kept separate per group (a unit id is not globally unique)")
    record = {"field": "experimental_unit", "value": unit_col, "note": note,
              "units": len(out_rows), "units_in_multiple_groups": len(multi)}
    return sio.Table(columns, out_rows, source=table.source, query=table.query,
                    table=table.table, role=table.role), record


def outlier_report(rows, table, plan, tokens):
    report = {"method": "Tukey 1.5xIQR", "by_group": {}, "total_flagged": 0}
    value_col = plan.get("value")
    group_col = plan.get("group")
    vi = table.index_of(value_col) if value_col else None
    gi = table.index_of(group_col) if group_col else None
    if vi is None:
        return report
    buckets = {}
    for row in rows:
        number = sio.to_number(row[vi], tokens)
        if number is None:
            continue
        label = str(row[gi]).strip() if gi is not None else "__all__"
        buckets.setdefault(label, []).append(number)
    for label, values in buckets.items():
        flagged = sa.tukey_outliers(values)
        report["by_group"][label] = {"n": len(values), "flagged": len(flagged),
                                     "values": [sa._round(v) for _, v in flagged]}
        report["total_flagged"] += len(flagged)
    return report


def profile_table(table, dictionary, tokens):
    profile = {"n_rows": len(table.rows), "columns": {}}
    for column in table.columns:
        kind = sio.column_kind(column, table, dictionary, tokens)
        idx = table.index_of(column)
        values = [str(row[idx]).strip() for row in table.rows] if idx is not None else []
        non_missing = [v for v in values if v != "" and v.lower() not in tokens]
        distinct = sorted({v for v in non_missing})
        entry = {"kind": kind, "missing": len(values) - len(non_missing),
                 "distinct": len(distinct)}
        if len(distinct) <= 12 and kind in ("category", "numeric_or_category"):
            entry["values"] = distinct
        spec = dictionary.get(column) if isinstance(dictionary, dict) else None
        if isinstance(spec, dict):
            if "unit" in spec:
                entry["unit"] = spec["unit"]
            if "label" in spec:
                entry["label"] = spec["label"]
        profile["columns"][column] = entry
    return profile


# ---------------------------------------------------------------- analyses
def analyse_compare(groups, plan, dictionary, dropped_missing, anomalies, uncertainty, change_records):
    labels = [g for g in groups if groups[g]]
    value = plan["value"]
    spec = dictionary.get(value) if isinstance(dictionary, dict) else None
    unit = spec.get("unit") if isinstance(spec, dict) else None
    label = spec.get("label") if isinstance(spec, dict) else value

    descriptive = {"value": value, "label": label, "unit": unit,
                   "groups": {g: sa.describe(groups[g]) for g in labels},
                   "dropped_missing_rows": dropped_missing}
    for g in labels:
        descriptive["groups"][g]["mean_ci95"] = sa.mean_ci(groups[g])

    small = [g for g in labels if len(groups[g]) < 3]
    normality = {g: sa.normality_report(groups[g]) for g in labels}
    variance = sa.variance_report([groups[g] for g in labels])

    assumptions = {"normality": normality, "variance": variance,
                   "alpha": sa.ALPHA, "normality_note":
                   "normality is a guide, not a gate; with n>=30 the CLT is invoked"}

    tests = {"method": "none", "reason": None, "statistic": None, "p_value": None}
    effect_sizes, ci = {}, {}
    interpretation = {}

    if len(labels) < 2:
        tests["reason"] = "fewer than two groups with valid values; no between-group test"
        if labels:
            ci["group_mean_ci95"] = {labels[0]: descriptive["groups"][labels[0]]["mean_ci95"]}
        uncertainty.append("only one usable group; descriptive statistics only")
        status = "partial"
    elif small:
        tests["reason"] = ("at least one group has n<3; no inference performed "
                           "(too few observations for a stable test)")
        uncertainty.append("group(s) with n<3: " + ", ".join(small))
        status = "partial"
    else:
        status = "success"
        variances = [sa.variance(groups[g]) for g in labels]
        zero_var = any(v == 0 for v in variances)
        normal_ok = all((normality[g]["normal_at_alpha"] is not False) or len(groups[g]) >= 30
                        for g in labels)
        equal_var = variance.get("equal_variance_at_alpha")
        if len(labels) == 2:
            a, b = groups[labels[0]], groups[labels[1]]
            if zero_var:
                tests["method"] = "none"
                tests["reason"] = "a group has zero variance; t statistic undefined"
                status = "partial"
            elif normal_ok:
                tests = sa.welch_ttest(a, b)
                ci["difference_ci95"] = sa.mean_difference_ci(a, b, equal_var=False)
                d = sa.cohens_d(a, b)
                g_ = sa.hedges_g(a, b)
                if d is not None:
                    lo, hi, se = sa._z_from_d(d, len(a), len(b))
                    effect_sizes = {"cohens_d": sa._round(d),
                                    "cohens_d_ci95": {"level": 0.95, "low": sa._round(lo),
                                                      "high": sa._round(hi),
                                                      "method": "Hedges & Olkin normal approx."},
                                    "hedges_g": sa._round(g_),
                                    "magnitude": sa.magnitude_label(d, "d"),
                                    "direction": f"{labels[0]} minus {labels[1]}"}
            else:
                tests = sa.mannwhitney(a, b)
                rb = tests.get("rank_biserial")
                effect_sizes = {"rank_biserial": rb,
                                "magnitude": sa.magnitude_label(rb, "r") if rb is not None else None,
                                "direction": f"{labels[0]} vs {labels[1]}"}
                ci["difference_ci95"] = sa.mean_difference_ci(a, b, equal_var=False)
        else:
            var_ok = variance.get("equal_variance_at_alpha") is not False
            if normal_ok and not zero_var and var_ok:
                tests = sa.anova([groups[g] for g in labels])
                eta2 = sa.eta_squared([groups[g] for g in labels])
                omega2 = sa.omega_squared([groups[g] for g in labels])
                effect_sizes = {"eta_squared": sa._round(eta2),
                                "omega_squared": sa._round(omega2),
                                "magnitude": sa.magnitude_label(eta2, "eta2") if eta2 is not None else None,
                                "eta_squared_ci95": sa.bootstrap_ci_eta2([groups[g] for g in labels])}
            elif normal_ok and not zero_var and not var_ok:
                tests = sa.welch_anova([groups[g] for g in labels])
                if tests.get("statistic") is None:
                    tests = sa.anova([groups[g] for g in labels])
                    uncertainty.append("variances differ but Welch ANOVA unavailable; "
                                       "plain ANOVA reported with this caveat")
                else:
                    uncertainty.append("variances differ (Brown-Forsythe rejected); "
                                       "Welch ANOVA used instead of the equal-variance ANOVA")
                eta2 = sa.eta_squared([groups[g] for g in labels])
                omega2 = sa.omega_squared([groups[g] for g in labels])
                effect_sizes = {"eta_squared": sa._round(eta2),
                                "omega_squared": sa._round(omega2),
                                "magnitude": sa.magnitude_label(eta2, "eta2") if eta2 is not None else None,
                                "eta_squared_ci95": sa.bootstrap_ci_eta2([groups[g] for g in labels])}
            else:
                tests = sa.kruskal([groups[g] for g in labels])
                eta2 = sa.eta_squared([groups[g] for g in labels])
                effect_sizes = {"eta_squared": sa._round(eta2),
                                "magnitude": sa.magnitude_label(eta2, "eta2") if eta2 is not None else None,
                                "note": "rank-based omnibus; eta^2 reported as an exploratory effect size"}
        if zero_var and tests.get("method") not in ("none", None):
            status = "partial"
            uncertainty.append("a group has zero variance; the omnibus test is degenerate "
                               "and reported as partial")
        if sa.is_significant(tests.get("p_value")):
            change_records.append({"field": "tests.p_value", "value": tests["p_value"],
                                   "note": "significant at alpha=0.05"})
        ci["group_mean_ci95"] = {g: descriptive["groups"][g]["mean_ci95"] for g in labels}

    decorate_test(tests)
    interpretation = interpret_compare(labels, descriptive, tests, effect_sizes, ci,
                                       normality, variance, unit, label)
    return {"status": status, "descriptive": descriptive, "assumptions": assumptions,
            "tests": tests, "effect_sizes": effect_sizes,
            "confidence_intervals": ci, "interpretation": interpretation,
            "chart": {"choice": "box plot with individual points by group",
                      "rationale": "grouped continuous outcome: show location, spread and every observation"}}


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
        uncertainty.append("fewer than 3 complete pairs; association not estimated")
        tests = {"method": "none", "reason": "insufficient complete pairs", "p_value": None}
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
    decorate_test(tests)
    interpretation = {
        "text": (f"Association between {x_col} and {y_col}: "
                 + (f"{tests.get('method')} statistic={tests.get('statistic')}, "
                    f"p={tests.get('p_value')}."
                    if tests.get("p_value") is not None
                    else "not estimable (too few pairs).")
                 + " An association is not causation; observational pairs carry unmeasured confounding."),
        "statistical_significance": ("significant at alpha=0.05"
                                     if (tests.get("p_value") or 1) < sa.ALPHA else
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
    test = sa.chi_square(a_vals, b_vals, labels_a, labels_b)
    min_expected = test.get("expected_min") or 0
    if min_expected < 5:
        uncertainty.append(f"smallest expected cell count={min_expected} (<5); chi-square may be unreliable")
    decorate_test(test)
    interpretation = {
        "text": (f"Association between {plan['group']} and {plan['value']}: "
                 f"chi-square={test['statistic']}, df={test['dof']}, p={test['p_value']}; "
                 f"Cramer's V={test['cramers_v']} ({test['cramers_v_magnitude']})."),
        "statistical_significance": ("significant at alpha=0.05" if sa.is_significant(test.get("p_value"))
                                     else "not significant at alpha=0.05"),
        "caveats": ["a small expected count weakens the chi-square approximation"] if min_expected < 5 else [],
    }
    return {"status": "success", "tests": test,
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


def interpret_compare(labels, descriptive, tests, effect_sizes, ci, normality, variance, unit, label):
    unit_txt = f" {unit}" if unit else ""
    parts = []
    parts.append(f"Groups compared: " + ", ".join(f"{g} (n={descriptive['groups'][g]['n']})" for g in labels) + ".")
    means = ", ".join(f"{g}={descriptive['groups'][g]['mean']}{unit_txt}" for g in labels)
    parts.append(f"Group means: {means}.")
    if tests.get("method") and tests["method"] != "none":
        stat = tests.get("statistic")
        p = tests.get("p_value")
        parts.append(f"Test: {tests['method']} (statistic={stat}, p={p}); "
                     f"variance check: {variance.get('method')} p={variance.get('p_value')}.")
        if p is not None:
            parts.append(("The difference is statistically significant at alpha=0.05."
                          if p < sa.ALPHA else
                          "The difference is not statistically significant at alpha=0.05; "
                          "this does not prove the groups are identical."))
    else:
        parts.append(f"No inferential test: {tests.get('reason')}.")
    if effect_sizes:
        parts.append("Effect size: " + _describe_effect(effect_sizes) + ".")
    parts.append("Statistical significance is not the same as practical importance; "
                 "the confidence interval gives the precision of the estimated difference.")
    caveats = []
    if tests.get("method") == "Welch two-sample t-test":
        caveats.append("Welch t-test does not assume equal variances")
    if any(v.get("normal_at_alpha") is False for v in normality.values()):
        caveats.append("normality was rejected in at least one group; a rank-based test is the safer default")
    if unit is None:
        caveats.append("the measurement unit was not supplied in the data dictionary")
    caveats.append("multiple outcomes were not corrected for multiplicity")
    return {"text": " ".join(parts), "statistical_significance":
            ("significant at alpha=0.05" if sa.is_significant(tests.get("p_value"))
             else "not significant at alpha=0.05" if tests.get("p_value") is not None else "not assessed"),
            "practical_significance": "compare the effect size and interval with the measurement resolution",
            "caveats": caveats}


def _describe_effect(effect_sizes):
    """Render an effect-size dict as a compact, readable string."""
    labels = {"cohens_d": "Cohen's d", "hedges_g": "Hedges g", "eta_squared": "eta^2",
              "omega_squared": "omega^2", "rank_biserial": "rank-biserial r",
              "cramers_v": "Cramer's V", "r_or_rho": "r"}
    bits = []
    for key in ("cohens_d", "hedges_g", "eta_squared", "omega_squared",
                "rank_biserial", "cramers_v", "r_or_rho"):
        if effect_sizes.get(key) is None:
            continue
        text = f"{labels[key]}={effect_sizes[key]}"
        ci_key = {"cohens_d": "cohens_d_ci95", "eta_squared": "eta_squared_ci95"}.get(key)
        ci = effect_sizes.get(ci_key) if ci_key else None
        if isinstance(ci, dict):
            text += f" (95% CI {ci.get('low')} to {ci.get('high')})"
        bits.append(text)
    if effect_sizes.get("magnitude"):
        bits.append(f"magnitude={effect_sizes['magnitude']}")
    if effect_sizes.get("direction"):
        bits.append(f"direction={effect_sizes['direction']}")
    if effect_sizes.get("note"):
        bits.append(effect_sizes["note"])
    return "; ".join(bits) if bits else "not estimable"


def decorate_test(tests):
    """Add an honest, non-collapsing p-value text and a significance flag."""
    if not isinstance(tests, dict):
        return tests
    p = tests.get("p_value")
    tests["p_value_text"] = sa.p_text(p)
    tests["significant_at_alpha"] = sa.is_significant(p)
    return tests


def build_report(canonical, plan):
    lines = [f"# Statistical analysis report - {canonical.get('case_id')}", ""]
    lines.append(f"**Design:** {plan.get('reason')}")
    lines.append("")
    d = canonical.get("descriptive")
    if isinstance(d, dict) and "groups" in d:
        lines.append("## Descriptive statistics")
        lines.append("")
        lines.append("| group | n | mean | SD | median | Q1 | Q3 | 95% CI |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for g, s in d["groups"].items():
            ci = s.get("mean_ci95") or {}
            ci_txt = f"[{ci.get('low')}, {ci.get('high')}]" if ci else "-"
            lines.append(f"| {g} | {s['n']} | {s['mean']} | {s['sd']} | {s['median']} | "
                         f"{s['q1']} | {s['q3']} | {ci_txt} |")
        lines.append("")
    t = canonical.get("tests")
    if t:
        lines.append("## Test result")
        lines.append("")
        lines.append(f"- Method: {t.get('method')}")
        lines.append(f"- Statistic: {t.get('statistic')}, p-value: {t.get('p_value')}")
        if t.get("reason"):
            lines.append(f"- Reason for no test: {t['reason']}")
        lines.append("")
    es = canonical.get("effect_sizes")
    if es:
        lines.append("## Effect size")
        lines.append("")
        lines.append(_describe_effect(es))
        lines.append("")
    interp = canonical.get("interpretation")
    if isinstance(interp, dict):
        lines.append("## Interpretation")
        lines.append("")
        lines.append(interp.get("text", ""))
        lines.append("")
        if interp.get("caveats"):
            lines.append("Caveats: " + "; ".join(interp["caveats"]))
    return "\n".join(lines)


# ---------------------------------------------------------------- figures
def render_figure(canonical, primary, plan, out_dir, tokens=None):
    if os.environ.get("STATS_SKIP_FIG"):
        return []
    tokens = tokens if tokens is not None else set()
    if not plan or plan.get("kind") not in ("compare", "correlation", "categorical", "describe"):
        return []
    try:
        import matplotlib
        matplotlib.use("Agg")
        matplotlib.rcParams["svg.hashsalt"] = "stats-skill"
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
            fig, ax = plt.subplots(figsize=(6.0, 4.0))
            groups = canonical["descriptive"]["groups"]
            labels = list(groups)
            arrays = [[v for v in _values(primary, plan, g, tokens)] for g in labels]
            ax.boxplot(arrays, tick_labels=labels, showfliers=False)
            for i, arr in enumerate(arrays, start=1):
                jitter = [((j % 5) - 2) * 0.03 for j in range(len(arr))]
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
                       f"chi-square={canonical['tests'].get('statistic')}, "
                       f"p={canonical['tests'].get('p_value')}.")
        else:
            vals = [v for v in _values(primary, plan, None, tokens)]
            fig, ax = plt.subplots(figsize=(5.0, 4.0))
            ax.hist(vals, bins=min(20, max(5, len(vals) // 3)), color="#56B4E9", edgecolor="white")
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
    for name in ("stat_case.py", "stat_io.py", "stat_analysis.py", "contract.py"):
        src = script_dir / name
        if src.exists():
            shutil.copyfile(src, code_dir / name)
    (code_dir / "plan.json").write_text(
        json.dumps(sio.json_safe(canonical.get("plan", {})), ensure_ascii=False, indent=2),
        encoding="utf-8")
    canonical["code_path"] = "code/stat_case.py"
    # figures
    canonical["figures"] = render_figure(canonical, primary, plan, out_dir, tokens=tokens)
    # manifest
    manifest = {
        "case_id": canonical.get("case_id"),
        "script_version": "1.0.0",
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


def _write_csv(path, columns, rows):
    import csv as _csv
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = _csv.writer(stream)
        writer.writerow(columns)
        writer.writerows(rows)


def _output_list(out_dir):
    items = []
    for path in sorted(out_dir.rglob("*")):
        if path.is_file() and path.name != "result.json":
            items.append({"path": str(path.relative_to(out_dir)).replace("\\", "/"),
                          "sha256": sio.sha256_file(path), "bytes": path.stat().st_size})
    return items


def _environment():
    env = {"python": sys.version.split()[0]}
    if sa._np is not None:
        env["numpy"] = sa._np.__version__
    if sa._st is not None:
        env["scipy"] = getattr(sa._st, "__version__", "unknown")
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
    expected_dups = cleaning.get("duplicate_rows_exact") or 0
    if isinstance(rows_in, int) and isinstance(rows_kept, int):
        removed = rows_in - rows_kept
        checks["rows_removed"] = removed
        checks["no_silent_deletion"] = (removed == 0) or (removed == expected_dups)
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
    args = parser.parse_args(argv)
    out_dir = Path(args.out_alias or args.out)
    work_dir = Path(args.work)
    case_path = Path(args.case)
    script_dir = Path(__file__).resolve().parent

    if not case_path.exists():
        _emit_failure(out_dir, "case.json not found", str(case_path))
        return 0
    try:
        case = sio.load_case(case_path)
    except Exception as exc:
        _emit_failure(out_dir, "case.json is not valid JSON", str(exc))
        return 0

    root = case_path.parent
    try:
        canonical, plan, primary = analyse(case, root, out_dir, work_dir)
    except Exception as exc:
        _emit_failure(out_dir, f"analysis failed: {exc}", "", case=case)
        return 0

    if args.inspect:
        probe = {"case_id": canonical.get("case_id"), "plan": plan,
                 "data_profile": canonical.get("data_profile"),
                 "sources": canonical.get("sources"), "notes": canonical.get("notes")}
        print(json.dumps(sio.json_safe(probe), ensure_ascii=False, indent=2))
        return 0

    try:
        canonical = finalize_outputs(case, canonical, primary, plan, out_dir, work_dir, script_dir)
        field_map = case.get("field_map") if isinstance(case.get("field_map"), dict) else None
        result = resolve_result(case, sio.json_safe(canonical), field_map=field_map)
    except Exception as exc:
        _emit_failure(out_dir, f"output finalisation failed: {exc}", "", case=case)
        return 0
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    echo = result.get("output_contract_echo", {})
    print(f"[stats] status={result.get('status')} "
          f"fields_resolved={len(echo.get('resolved', {}))} "
          f"missing_required={echo.get('missing_required', [])}")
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
