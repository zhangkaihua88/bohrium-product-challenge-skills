#!/usr/bin/env python3
"""Robustness tests: the pipeline must always exit 0 and write a parseable
result.json whose status is one of the contract enum values, never crash.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "submission" / "scripts"
FIX = HERE / "robustness"
STATUS_ENUM = {"success", "partial", "insufficient_input", "failed",
               "complete", "answered", "input_error"}


def make_fixtures():
    if FIX.exists():
        shutil.rmtree(FIX)
    FIX.mkdir(parents=True)
    contract = {"schema": {"type": "object", "properties": {
        "case_id": {"type": "string"}, "status": {"type": "string"},
        "descriptive_statistics": {"type": "object"}, "test_results": {"type": "object"},
        "interpretation": {"type": "string"}}, "required": ["case_id", "status"]}}

    # 1 bad JSON
    d = FIX / "bad_json"; d.mkdir()
    (d / "case.json").write_text("{not valid json", encoding="utf-8")

    # 2 missing data file
    d = FIX / "missing_data"; d.mkdir()
    (d / "case.json").write_text(json.dumps({"case_id": "m", "data": {"path": "nope.csv"},
                                             "output_contract": contract}), encoding="utf-8")

    # 3 header only
    d = FIX / "header_only"; d.mkdir()
    (d / "data.csv").write_text("group,value\n", encoding="utf-8")
    (d / "case.json").write_text(json.dumps({"case_id": "h", "data": {"path": "data.csv"},
                                             "group_column": "group", "value_column": "value",
                                             "output_contract": contract}), encoding="utf-8")

    # 4 gb18030 encoded data
    d = FIX / "gbk"; d.mkdir()
    rows = "组别,数值\n甲,1.2\n甲,1.4\n乙,2.1\n乙,2.3\n乙,2.0\n"
    (d / "data.csv").write_bytes(rows.encode("gb18030"))
    (d / "case.json").write_text(json.dumps({"case_id": "g", "data": {"path": "data.csv"},
                                             "group_column": "组别", "value_column": "数值",
                                             "output_contract": contract}), encoding="utf-8")

    # 5 no data at all (config only)
    d = FIX / "no_data"; d.mkdir()
    (d / "case.json").write_text(json.dumps({"case_id": "n", "output_contract": contract}),
                                 encoding="utf-8")

    # 6 zero-variance single group
    d = FIX / "zero_var"; d.mkdir()
    (d / "data.csv").write_text("g,v\na,5\na,5\na,5\nb,5\nb,5\nb,5\n", encoding="utf-8")
    (d / "case.json").write_text(json.dumps({"case_id": "z", "data": {"path": "data.csv"},
                                             "group_column": "g", "value_column": "v",
                                             "output_contract": contract}), encoding="utf-8")
    return [p.name for p in sorted(FIX.iterdir())]


def main():
    names = make_fixtures()
    failures = 0
    for name in names:
        out = FIX / name / "output"
        out.mkdir(exist_ok=True)
        proc = subprocess.run([sys.executable, str(SCRIPTS / "stat_case.py"),
                               "--case", str(FIX / name / "case.json"),
                               "--out", str(out), "--work", str(out)],
                              capture_output=True, text=True)
        ok = proc.returncode == 0
        status = None
        try:
            status = json.loads((out / "result.json").read_text(encoding="utf-8-sig")).get("status")
            parseable = True
        except Exception:
            parseable = False
        status_ok = status in STATUS_ENUM
        verdict = ok and parseable and status_ok
        failures += 0 if verdict else 1
        print(f"{name:14s} exit={proc.returncode} parseable={parseable} "
              f"status={status} {'OK' if verdict else 'FAIL'}")
    print(f"robustness failures: {failures}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
