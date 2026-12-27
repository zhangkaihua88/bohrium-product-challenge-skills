#!/usr/bin/env python3
"""Independent readback of a statistics result.json.

Deliberately imports NONE of the pipeline modules: it re-parses cleaned.csv,
recomputes group statistics with the standard library, and checks the numbers
written in result.json plus contract completeness and artefact existence.

Usage:
  python check_result.py --result /app/output/result.json --out /app/output
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import sys
from pathlib import Path


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def read_cleaned(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.reader(stream))
    return (rows[0], rows[1:]) if rows else ([], [])


def to_number(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(float(value)) else None
    text = str(value).strip().replace(",", "")
    if text == "" or text.lower() in ("na", "n/a", "nan", "null", "none", "."):
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def close(a, b, tol=1e-4):
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    return abs(float(a) - float(b)) <= tol + tol * abs(float(b))


def verify_groups(check, c, out, columns, rows, recomputed):
    """Re-read actual analysis rows; do not call the calculation pipeline."""
    plan = c["plan"]
    t = c.get("tests",{})
    paired = bool(plan.get("paired") and c["descriptive"].get("n_pairs"))
    labels = list(c["descriptive"]["groups"])
    xs = [recomputed[label] for label in labels]
    vi, gi = columns.index(plan["value"]), columns.index(plan["group"])
    ui = columns.index(plan["experimental_unit"]) if plan.get("experimental_unit") else None
    check("sample_size", c["sample_size"] == (len(xs[0]) if paired else len(rows)))
    check("only_reported_groups", set(recomputed)==set(labels))
    if paired:
        by = {}
        for r in rows:
            by.setdefault(r[ui],{})[r[gi]] = float(r[vi])
        check("one_per_condition", len(by)*2==len(rows) and all(set(v)==set(labels) for v in by.values()))
        xs = [[v[g] for v in by.values()] for g in labels]
        _, pairs = read_cleaned(out/"pairs.csv")
        expected = {u: v[labels[0]]-v[labels[1]] for u,v in by.items()}
        check("paired_table",len(pairs)==len(by) and {r[0]:float(r[3]) for r in pairs}==expected)
    src_head, src = read_cleaned(out/"source_snapshot.csv")
    _, ledger = read_cleaned(out/"row_audit.csv")
    check("ledger_length",len(ledger)==len(src)==c["cleaning"]["rows_in"])
    check("ledger_order",[int(r[0]) for r in ledger]==list(range(1,len(src)+1)))
    sources = {}
    for row in ledger:
        if row[1]=="used":
            sources.setdefault(int(row[3]),[]).append(src[int(row[0])-1])
        if row[1]=="duplicate_key":
            check("duplicate_equal",src[int(row[0])-1]==src[int(row[2])-1])
    check("traceability",set(sources)==set(range(1,len(rows)+1)))
    def raw_number(x):
        if "," in x and "." not in x and len(x.rsplit(",",1)[-1])!=3:
            return float(x.replace(",","."))
        return float(x.replace(",",""))
    def recovered(i,r):
        data = sources[i]
        aligned = all(raw[src_head.index(columns[idx])].strip()==r[idx] for raw in data
                      for idx in (gi,ui) if idx is not None)
        nums = [raw_number(raw[src_head.index(plan["value"])]) for raw in data]
        return aligned and close(statistics.fmean(nums),float(r[vi]),1e-10)
    check("raw_means_and_keys", all(recovered(i,r) for i,r in enumerate(rows,1)))
    if t.get("p_value") is None:
        return
    from scipy import stats
    method = t["method"]
    stat, p = None, None
    if paired:
        stat,p = stats.ttest_rel(*xs)
        delta = [a-b for a,b in zip(*xs)]
        dz = statistics.fmean(delta)/statistics.stdev(delta)
        check("effect_dz",close(c["effect_sizes"]["cohens_dz"],dz,1e-9))
        check("paired_df",t["df"]==len(delta)-1)
    elif method.startswith("Welch two"):
        stat,p = stats.ttest_ind(*xs,equal_var=False)
    elif method.startswith("Mann"):
        stat,p = stats.mannwhitneyu(*xs,alternative="two-sided")
    elif method.startswith("Kruskal"):
        stat,p = stats.kruskal(*xs)
    elif method.startswith("One-way"):
        stat,p = stats.f_oneway(*xs)
    elif method.startswith("Welch ANOVA"):
        try:
            stat,p = stats.f_oneway(*xs,equal_var=False)
        except TypeError:
            # Check probability using supplied df on SciPy releases predating 1.16.
            p = stats.f.sf(t["statistic"], *t["df"])
    if stat is not None:
        check("signed_statistic",close(stat,t["statistic"],1e-8))
    if p is not None:
        check("primary_p",math.isclose(float(p),t["p_value"],rel_tol=1e-7,abs_tol=1e-300))
    ci = c["confidence_intervals"].get("difference_ci95")
    if ci:
        diff = statistics.fmean(xs[0])-statistics.fmean(xs[1])
        if paired:
            df, se = len(delta)-1,statistics.stdev(delta)/math.sqrt(len(delta))
        else:
            w = [statistics.variance(x)/len(x) for x in xs]
            df = sum(w)**2/sum(v*v/(len(x)-1) for v,x in zip(w,xs))
            se = math.sqrt(sum(w))
        low,high = stats.t.interval(.95, df, loc=diff,scale=se)
        check("signed_difference_and_ci",all(close(a,b,1e-8) for a,b in zip(
            [diff,low,high,df],[ci["estimate"],ci["low"],ci["high"],ci["df"]])))
    if c.get("posthoc"):
        pairs = c["posthoc"]["comparisons"]
        raw = {}
        for r in pairs:
            a,b = [recomputed[r[g]] for g in ("first","second")]
            raw[r["first"],r["second"]] = (stats.mannwhitneyu(a,b,alternative="two-sided").pvalue if
                method.startswith("Kruskal") else stats.ttest_ind(a,b,equal_var=False).pvalue)
        check("complete_family",len(raw)==len(pairs)==len(xs)*(len(xs)-1)//2)
        values = sorted(raw.values())
        def correct(r):
            observed = raw[r["first"],r["second"]]
            adj = min(1,max(x*(len(values)-j) for j,x in enumerate(values) if x<=observed))
            return (math.isclose(observed,r["p_value"],rel_tol=1e-8) and
                    math.isclose(adj,r["p_holm"],rel_tol=1e-8) and r["significant_holm"]==bool(adj<.05))
        check("pairwise_and_Holm",all(correct(r) for r in pairs))



def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--result", default="/app/output/result.json")
    parser.add_argument("--out", default="/app/output")
    parser.add_argument("--tol", type=float, default=1e-4)
    args = parser.parse_args(argv)

    out_dir = Path(args.out)
    checks, failures = [], 0

    def check(name, ok, detail=""):
        nonlocal failures
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        if not ok:
            failures += 1

    result_path = Path(args.result)
    if not result_path.exists():
        print(f"[check] FAIL: result.json not found at {result_path}")
        return 1
    result = load_json(result_path)

    check("result_has_case_id", "case_id" in result and result.get("case_id") is not None,
          f"case_id={result.get('case_id')}")
    echo = result.get("output_contract_echo", {})
    check("no_missing_required", not echo.get("missing_required"),
          f"missing={echo.get('missing_required')}")
    check("echo_present", isinstance(echo, dict) and "fields" in echo)

    canonical = result.get("canonical", {})
    check("schema_constraints",not echo.get("best_effort") and echo.get("schema_recognized") is not False)
    for key,path in echo.get("resolved",{}).items():
        if isinstance(path,str) and path in ("tests","descriptive","effect_sizes","confidence_intervals","posthoc") and isinstance(result.get(key),dict):
            check("contract_"+key,all(canonical[path].get(k)==v for k,v in result[key].items()))
        if path in ("sample_size","p_value","statistic"):
            expected=canonical.get(path) if path=="sample_size" else canonical.get("tests",{}).get(path)
            check("contract_"+key,result.get(key)==expected)
    import hashlib
    manifest=out_dir/"run-manifest.json"
    if manifest.is_file():
        check("artifact_digests",all((out_dir/r["path"]).is_file() and
              hashlib.sha256((out_dir/r["path"]).read_bytes()).hexdigest()==r["sha256"]
              for r in load_json(manifest)["outputs"]))
    else:
        check("manifest",False)
    descriptors = canonical.get("descriptive") or result.get("descriptive_statistics") or {}
    groups = descriptors.get("groups")

    cleaned_path = out_dir / "cleaned.csv"
    if cleaned_path.exists() and groups:
        columns, rows = read_cleaned(cleaned_path)
        value_col = descriptors.get("value")
        group_col = canonical.get("plan", {}).get("group")
        value_idx = columns.index(value_col) if value_col in columns else None
        group_idx = columns.index(group_col) if group_col in columns else None
        if value_idx is None:
            check("recompute_columns", False, f"value column {value_col} not in cleaned.csv")
        else:
            recomputed = {}
            for row in rows:
                number = to_number(row[value_idx])
                if number is None:
                    continue
                label = row[group_idx] if group_idx is not None else "__all__"
                recomputed.setdefault(label, []).append(number)
            for label, stats_ in groups.items():
                arr = recomputed.get(label, [])
                check(f"n_matches_{label}", stats_.get("n") == len(arr),
                      f"report={stats_.get('n')} recomputed={len(arr)}")
                if arr:
                    check(f"mean_matches_{label}", close(stats_.get("mean"), statistics.fmean(arr), args.tol),
                          f"report={stats_.get('mean')} recomputed={round(statistics.fmean(arr), 4)}")
                    check(f"sd_matches_{label}",
                          close(stats_.get("sd"), statistics.stdev(arr) if len(arr) > 1 else None, args.tol),
                          f"report={stats_.get('sd')}")
                    check(f"median_matches_{label}", close(stats_.get("median"), statistics.median(arr), args.tol),
                          f"report={stats_.get('median')} recomputed={round(statistics.median(arr), 4)}")
            try:
                verify_groups(check,canonical,out_dir,columns,rows,recomputed)
            except Exception as exc:
                check("statistics_readback",False,str(exc))
    elif cleaned_path.exists() and descriptors.get("contingency_table"):
        cols,rows=read_cleaned(cleaned_path)
        plan = canonical["plan"]
        i,j=cols.index(plan["group"]),cols.index(plan["value"])
        observed=[[sum(r[i]==a and r[j]==b for r in rows) for b in descriptors["col_labels"]]
                  for a in descriptors["row_labels"]]
        check("contingency_table", observed==descriptors["contingency_table"])
    elif cleaned_path.exists() and isinstance(descriptors.get("summary"), dict):
        columns, rows = read_cleaned(cleaned_path)
        value_col = descriptors.get("value")
        idx = columns.index(value_col) if value_col in columns else None
        arr = [n for n in (to_number(r[idx]) for r in rows) if n is not None] if idx is not None else []
        s = descriptors["summary"]
        check("n_matches_summary", s.get("n") == len(arr), f"report={s.get('n')} recomputed={len(arr)}")
        if arr:
            check("mean_matches_summary", close(s.get("mean"), statistics.fmean(arr), args.tol),
                  f"report={s.get('mean')} recomputed={round(statistics.fmean(arr), 4)}")
            check("sd_matches_summary",
                  close(s.get("sd"), statistics.stdev(arr) if len(arr) > 1 else None, args.tol),
                  f"report={s.get('sd')}")
    elif cleaned_path.exists() and isinstance(descriptors.get("n_pairs"), int):
        columns, rows = read_cleaned(cleaned_path)
        plan = canonical.get("plan", {})
        xi = columns.index(plan.get("value")) if plan.get("value") in columns else None
        yi = columns.index(plan.get("value2")) if plan.get("value2") in columns else None
        pairs = [(to_number(r[xi]), to_number(r[yi])) for r in rows] if xi is not None and yi is not None else []
        pairs = [(a, b) for a, b in pairs if a is not None and b is not None]
        check("n_pairs_matches", descriptors.get("n_pairs") == len(pairs),
              f"report={descriptors.get('n_pairs')} recomputed={len(pairs)}")
    else:
        check("recompute_available", False, "no cleaned.csv or nothing recomputable")

    tests = canonical.get("tests") or result.get("test_results") or result.get("tests") or {}
    p = tests.get("p_value")
    check("p_value_in_range", p is None or (0 <= float(p) <= 1), f"p={p}")
    stat = tests.get("statistic")
    check("statistic_finite", stat is None or math.isfinite(float(stat)), f"statistic={stat}")
    if p is not None:
        sig = tests.get("significant_at_alpha")
        check("significance_consistent_with_p",
              sig is None or sig == (float(p) < 0.05), f"p={p} significant={sig}")
        check("effect_size_present_when_tested",
              bool(canonical.get("effect_sizes")), "effect size missing for a reported test")

    for fig in canonical.get("figures",[]):
        for key in ("png", "pdf", "svg"):
            if fig.get(key):
                check(f"figure_exists_{key}", (out_dir / fig[key]).exists(), fig[key])

    payload = {"failures": failures, "total_checks": len(checks), "checks": checks}
    (out_dir / "independent-check.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    verdict = "PASS" if failures == 0 else "FAIL"
    print(f"[check] {verdict}: {len(checks) - failures}/{len(checks)} checks passed")
    for item in checks:
        if not item["ok"]:
            print(f"  - {item['check']}: {item['detail']}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
