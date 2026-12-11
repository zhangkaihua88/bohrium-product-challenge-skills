#!/usr/bin/env python3
"""Local validation harness for the statistics Skill.

Builds four case inputs from the public datasets the challenge reuses
(UCI Concrete, Iris, Wine, plus a repeated-measure TSV) and one synthetic
edge-case, then runs the Skill pipeline and the independent checker on each.
The real evaluator supplies its own cases; these inputs only exercise the
same data shapes and are fingerprinted for provenance.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASK = HERE.parent
SKILL = TASK / "submission"
SCRIPTS = SKILL / "scripts"
PUBLIC = HERE / "public-input"
TRIALS = HERE / "trials"

CONTRACT_FULL = {
    "schema": {
        "type": "object",
        "properties": {
            "case_id": {"type": "string"},
            "status": {"type": "string"},
            "descriptive_statistics": {"type": "object"},
            "test_results": {"type": "object"},
            "effect_sizes": {"type": "object"},
            "confidence_intervals": {"type": "object"},
            "assumptions": {"type": "object"},
            "interpretation": {"type": "string", "minLength": 40},
            "cleaned_table": {"type": "string", "format": "csv"},
            "code": {"type": "string", "format": "py"},
            "figures": {"type": "array"},
            "sources": {"type": "array", "minItems": 1},
            "uncertainty": {"type": "array", "minItems": 1},
            "anomalies": {"type": "array"},
            "change_log": {"type": "array", "minItems": 1},
            "quality_checks": {"type": "object"},
            "missing_values": {"type": "object"},
            "outliers": {"type": "object"},
            "duplicates": {"type": "object"},
        },
        "required": [
            "case_id", "status", "descriptive_statistics", "test_results",
            "effect_sizes", "confidence_intervals", "assumptions",
            "interpretation", "cleaned_table", "code", "figures", "sources",
            "uncertainty", "anomalies", "change_log", "quality_checks",
            "missing_values", "outliers", "duplicates",
        ],
    }
}


def iris_case():
    return {
        "case_id": "iris-compare",
        "data": {"path": "source.data", "header": False, "delimiter": ",",
                 "columns": ["sepal_length", "sepal_width", "petal_length",
                             "petal_width", "species"]},
        "data_dictionary": {"path": "fields.json"},
        "group_column": "species",
        "value_column": "petal_width",
        "output_contract": CONTRACT_FULL,
    }


def concrete_case():
    return {
        "case_id": "concrete-age",
        "data": {"path": "source.csv"},
        "data_dictionary": {
            "strength": {"label": "Compressive strength", "unit": "MPa", "type": "numeric"},
            "water": {"label": "Water content", "unit": "kg/m3", "type": "numeric"},
            "age": {"label": "Age", "unit": "days", "type": "integer", "role": "group"},
        },
        "group_column": "age",
        "value_column": "strength",
        "cleaning": {"where": [{"column": "age", "op": "in", "value": [7, 28]}]},
        "output_contract": {
            "schema": {
                "type": "object",
                "properties": {
                    **CONTRACT_FULL["schema"]["properties"],
                    "retained_n": {"type": "integer"},
                },
                "required": CONTRACT_FULL["schema"]["required"] + ["retained_n"],
            }
        },
    }


def wine_case():
    return {
        "case_id": "wine-cultivar",
        "source": {
            "path": "source.sqlite",
            "table": "wine_chemistry",
            "query": ("SELECT rowid AS record_id, cultivar, alcohol, malic_acid, "
                      "color_intensity, proline FROM wine_chemistry "
                      "WHERE malic_acid >= 1.0 ORDER BY rowid"),
        },
        "data_dictionary": {
            "record_id": {"role": "identifier"},
            "cultivar": {"role": "group"},
            "alcohol": {"label": "Alcohol", "type": "number"},
            "malic_acid": {"label": "Malic Acid", "type": "number"},
            "color_intensity": {"label": "Color Intensity", "type": "number"},
            "proline": {"label": "Proline", "type": "number"},
        },
        "group_column": "cultivar",
        "value_column": "proline",
        "output_contract": {
            "schema": {
                "type": "object",
                "properties": {
                    **CONTRACT_FULL["schema"]["properties"],
                    "sql_query": {"type": "string"},
                },
                "required": CONTRACT_FULL["schema"]["required"] + ["sql_query"],
            }
        },
    }


def readings_case():
    return {
        "case_id": "readings-arm",
        "data": {"path": "readings.tsv", "delimiter": "\t"},
        "data_dictionary": {
            "arm": {"label": "Treatment", "role": "group"},
            "vial": {"label": "Vial", "type": "string", "role": "experimental_unit"},
            "signal": {"label": "Signal change", "unit": "mV", "type": "numeric"},
        },
        "group_column": "arm",
        "value_column": "signal",
        "cleaning": {"missing_tokens": ["NA"]},
        "output_contract": CONTRACT_FULL,
    }


def edge_case():
    return {
        "case_id": "edge-synthetic",
        "data": {"path": "edge.csv"},
        "group_column": "group",
        "value_column": "value",
        "output_contract": CONTRACT_FULL,
    }


def write_edge_csv(path):
    rows = ["group,value"]
    # group A: normal-ish; group B: only one value; group C: zero variance
    for v in [12.0, 13.5, 11.2, 14.0, 12.8, 13.1]:
        rows.append(f"A,{v}")
    rows.append("B,99.0")
    for _ in range(5):
        rows.append("C,7.0")
    # duplicates + missing
    rows.append("A,12.0")
    rows.append("A,")
    rows.append("A,NA")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


def setup():
    TRIALS.mkdir(parents=True, exist_ok=True)
    cases = {
        "iris": (iris_case, [PUBLIC / "iris" / "source.data",
                             PUBLIC / "iris" / "fields.json"]),
        "concrete": (concrete_case, [PUBLIC / "concrete" / "source.csv"]),
        "wine": (wine_case, [PUBLIC / "wine" / "source.sqlite"]),
        "readings": (readings_case, [PUBLIC / "readings" / "readings.tsv"]),
        "edge": (edge_case, []),
    }
    for name, (factory, files) in cases.items():
        inp = TRIALS / name / "input"
        if inp.exists():
            shutil.rmtree(inp)
        inp.mkdir(parents=True)
        for f in files:
            shutil.copyfile(f, inp / f.name)
        if name == "edge":
            write_edge_csv(inp / "edge.csv")
        (inp / "case.json").write_text(
            json.dumps(factory(), ensure_ascii=False, indent=2), encoding="utf-8")
        (inp / "task.md").write_text(
            f"Analyze the case {name}: descriptive statistics, assumption checks, "
            "a design-matched test, effect size and 95% confidence interval, and a "
            "plain interpretation. Report missing values, outliers and duplicates.\n",
            encoding="utf-8")
    return list(cases)


def run_one(name):
    inp = TRIALS / name / "input"
    out = TRIALS / name / "output"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    cmd = [sys.executable, str(SCRIPTS / "stat_case.py"),
           "--case", str(inp / "case.json"), "--out", str(out), "--work", str(out)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    check = subprocess.run(
        [sys.executable, str(SCRIPTS / "check_result.py"),
         "--result", str(out / "result.json"), "--out", str(out)],
        capture_output=True, text=True)
    result = {}
    rp = out / "result.json"
    if rp.exists():
        result = json.loads(rp.read_text(encoding="utf-8-sig"))
    return {
        "name": name,
        "run_exit": proc.returncode,
        "run_stdout": proc.stdout.strip(),
        "check_exit": check.returncode,
        "check_stdout": check.stdout.strip(),
        "status": result.get("status"),
        "missing_required": result.get("output_contract_echo", {}).get("missing_required"),
        "tests_method": (result.get("test_results") or result.get("tests") or {}).get("method"),
        "p_value": (result.get("test_results") or result.get("tests") or {}).get("p_value"),
        "effect_sizes": result.get("effect_sizes"),
        "retained_n": result.get("retained_n"),
    }


def main():
    names = setup()
    summary = []
    for name in names:
        summary.append(run_one(name))
    report_path = HERE / "trials-summary.json"
    report_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    for row in summary:
        print(f"{row['name']:10s} run_exit={row['run_exit']} check={row['check_exit']} "
              f"status={row['status']} missing={row['missing_required']} "
              f"test={row['tests_method']} p={row['p_value']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
