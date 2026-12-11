#!/usr/bin/env python3
"""Independent gold-standard cross-check with scipy/pandas.

For each trial output, recompute the primary statistic straight from
cleaned.csv with scipy (no project code) and compare with result.json.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd
from scipy import stats

HERE = Path(__file__).resolve().parent
TRIALS = HERE / "trials"
TOL = 1e-3


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def close(a, b, tol=TOL):
    if a is None or b is None:
        return a == b
    return abs(float(a) - float(b)) <= tol + tol * abs(float(b))


def check_case(name):
    out = TRIALS / name / "output"
    result = load(out / "result.json")
    canonical = result.get("canonical", {})
    plan = canonical.get("plan", {})
    desc = canonical.get("descriptive", {})
    tests = canonical.get("tests", {})
    kind = plan.get("kind")
    df = pd.read_csv(out / "cleaned.csv")
    problems = []

    if kind == "compare" and plan.get("group") in df.columns and plan.get("value") in df.columns:
        groups = {}
        for label, sub in df.groupby(plan["group"])[plan["value"]]:
            vals = pd.to_numeric(sub, errors="coerce").dropna().tolist()
            if vals:
                groups[str(label)] = vals
        for label, vals in groups.items():
            ref_mean = float(pd.Series(vals).mean())
            reported = desc.get("groups", {}).get(label, {}).get("mean")
            if not close(ref_mean, reported):
                problems.append(f"{label} mean ref={ref_mean} report={reported}")
        labels = list(groups)
        method = tests.get("method", "")
        if "Welch" in method and len(labels) == 2:
            t, p = stats.ttest_ind(groups[labels[0]], groups[labels[1]], equal_var=False)
        elif "Student" in method and len(labels) == 2:
            t, p = stats.ttest_ind(groups[labels[0]], groups[labels[1]], equal_var=True)
        elif "Mann-Whitney" in method and len(labels) == 2:
            t, p = stats.mannwhitneyu(groups[labels[0]], groups[labels[1]], alternative="two-sided")
        elif "Welch ANOVA" in method:
            f, p = stats.f_oneway(*[groups[l] for l in labels], equal_var=False)
            t = f
        elif "ANOVA" in method:
            f, p = stats.f_oneway(*[groups[l] for l in labels])
            t = f
        elif "Kruskal" in method:
            t, p = stats.kruskal(*[groups[l] for l in labels])
        else:
            t = p = None
        if t is not None:
            if not close(abs(float(t)), abs(float(tests.get("statistic") or 0)), 1e-2):
                problems.append(f"statistic ref={float(t)} report={tests.get('statistic')}")
            if not close(float(p), tests.get("p_value"), 1e-4):
                problems.append(f"p ref={float(p)} report={tests.get('p_value')}")
        # effect sizes: recompute eta^2 / omega^2 from the groups and check the
        # invariant omega^2 <= eta^2 (independent of the pipeline)
        es = canonical.get("effect_sizes") or result.get("effect_sizes") or {}
        allv = [v for g in groups.values() for v in g]
        n = len(allv)
        k = len(groups)
        if n > k >= 2:
            grand = sum(allv) / n
            ssb = sum(len(g) * (sum(g) / len(g) - grand) ** 2 for g in groups.values())
            sst = sum((v - grand) ** 2 for v in allv)
            ssw = sst - ssb
            msw = ssw / (n - k)
            if sst > 0:
                ref_eta = ssb / sst
                ref_omega = max(0.0, min(1.0, (ssb - (k - 1) * msw) / (sst + msw)))
                if es.get("eta_squared") is not None and not close(ref_eta, es["eta_squared"], 5e-3):
                    problems.append(f"eta2 ref={round(ref_eta,4)} report={es.get('eta_squared')}")
                if es.get("omega_squared") is not None and not close(ref_omega, es["omega_squared"], 5e-3):
                    problems.append(f"omega2 ref={round(ref_omega,4)} report={es.get('omega_squared')}")
                if es.get("omega_squared") is not None and es.get("eta_squared") is not None \
                        and es["omega_squared"] > es["eta_squared"] + 1e-9:
                    problems.append("invariant violated: omega2 > eta2")
    return problems


def main():
    names = [d.name for d in TRIALS.iterdir() if (d / "output" / "result.json").exists()]
    total = 0
    for name in sorted(names):
        problems = check_case(name)
        total += len(problems)
        status = "OK" if not problems else "MISMATCH"
        print(f"{name:10s} {status}" + ("" if not problems else " :: " + "; ".join(problems)))
    print(f"total mismatches: {total}")
    return 0 if total == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
