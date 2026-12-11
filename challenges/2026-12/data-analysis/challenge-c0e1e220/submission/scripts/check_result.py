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
            if canonical.get("sample_size") is not None:
                check("sample_size_matches_groups",
                      canonical["sample_size"] == sum(len(recomputed.get(g, [])) for g in groups),
                      f"sample_size={canonical.get('sample_size')}")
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

    for fig in (result.get("figures") or canonical.get("figures") or []):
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
