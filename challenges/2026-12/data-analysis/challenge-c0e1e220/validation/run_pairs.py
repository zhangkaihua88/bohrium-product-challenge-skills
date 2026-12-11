#!/usr/bin/env python3
"""Paired baseline vs Skill comparison on the same inputs.

The baseline mimics what a plain agent/script typically does: read the table,
treat missing as 0, ignore duplicates and outliers, report means and a Student
t-test p-value only. The Skill output is read from the trial runs. Both are
scored on the elements the challenge rewards.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np
from scipy import stats

HERE = Path(__file__).resolve().parent
TRIALS = HERE / "trials"
OUT = HERE / "paired-metrics.json"

ELEMENTS = [
    "descriptive_stats", "assumption_normality", "assumption_variance",
    "effect_size", "confidence_interval", "missing_report", "duplicate_report",
    "outlier_report", "interpretation", "cleaned_table", "sources",
    "contract_complete",
]


def read_csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.reader(stream))


def baseline(case_file):
    case = json.loads(Path(case_file).read_text(encoding="utf-8-sig"))
    root = Path(case_file).parent
    plan = {"kind": "compare", "group": case.get("group_column"),
            "value": case.get("value_column")}
    data = case.get("data") or {}
    path = root / data.get("path", "")
    result = {"elements": {}}
    try:
        rows = read_csv(path)
        columns = data.get("columns") or rows[0]
        body = rows if data.get("header") is False else rows[1:]
        gi = columns.index(plan["group"])
        vi = columns.index(plan["value"])
        groups = {}
        for r in body:
            try:
                number = float(str(r[vi]).strip())  # missing -> error -> 0
            except ValueError:
                number = 0.0  # the classic mistake: treat missing as zero
            groups.setdefault(str(r[gi]).strip(), []).append(number)
        labels = list(groups)
        means = {g: float(np.mean(groups[g])) for g in labels}
        result["elements"]["descriptive_stats"] = bool(means)
        if len(labels) == 2:
            t, p = stats.ttest_ind(groups[labels[0]], groups[labels[1]])
            result["elements"]["test"] = {"method": "Student t-test", "p_value": round(float(p), 4)}
        # baseline omits: assumption checks, effect size, CI, cleaning reports,
        # sources, contract mapping
    except Exception as exc:
        result["error"] = str(exc)
    for element in ELEMENTS:
        result["elements"].setdefault(element, False)
    return result


def skill_elements(result):
    canonical = result.get("canonical", {})
    echo = result.get("output_contract_echo", {})
    return {
        "descriptive_stats": bool(canonical.get("descriptive")),
        "assumption_normality": bool(canonical.get("assumptions", {}).get("normality")),
        "assumption_variance": bool(canonical.get("assumptions", {}).get("variance")),
        "effect_size": bool(canonical.get("effect_sizes")),
        "confidence_interval": bool(canonical.get("confidence_intervals")),
        "missing_report": bool(canonical.get("missing_values")),
        "duplicate_report": bool(canonical.get("duplicates")),
        "outlier_report": bool(canonical.get("outliers")),
        "interpretation": bool(canonical.get("interpretation")),
        "cleaned_table": bool(canonical.get("cleaned_table")),
        "sources": bool(canonical.get("sources")),
        "contract_complete": not echo.get("missing_required"),
    }


def main():
    summary = []
    for trial in sorted(TRIALS.iterdir()):
        case_file = trial / "input" / "case.json"
        result_file = trial / "output" / "result.json"
        if not case_file.exists() or not result_file.exists():
            continue
        base = baseline(str(case_file))
        skill = json.loads(result_file.read_text(encoding="utf-8-sig"))
        skill_elems = skill_elements(skill)
        base_score = sum(1 for e in ELEMENTS if base["elements"].get(e))
        skill_score = sum(1 for e in ELEMENTS if skill_elems.get(e))
        summary.append({
            "trial": trial.name,
            "baseline_covered": base_score,
            "skill_covered": skill_score,
            "total_elements": len(ELEMENTS),
            "baseline_missing": [e for e in ELEMENTS if not base["elements"].get(e)],
            "skill_missing": [e for e in ELEMENTS if not skill_elems.get(e)],
            "baseline_test": base["elements"].get("test"),
            "skill_status": skill.get("status"),
        })
    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    for row in summary:
        print(f"{row['trial']:10s} baseline {row['baseline_covered']}/12  "
              f"skill {row['skill_covered']}/12  skill_missing={row['skill_missing']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
