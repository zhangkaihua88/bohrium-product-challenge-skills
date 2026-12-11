#!/usr/bin/env python3
"""Regression tests for issues found in cross-model review (r1).

1. An empty object value must still satisfy an object-typed contract field.
2. chi_square must not raise on a category with zero observations.
3. cleaning.where numeric comparisons must be False for non-numeric cells.
"""
from __future__ import annotations

import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "submission" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import contract          # noqa: E402
import stat_analysis as sa  # noqa: E402
import stat_case as sc   # noqa: E402
import stat_io as sio    # noqa: E402

fails = 0


def expect(name, ok, detail=""):
    global fails
    print(f"{'OK ' if ok else 'FAIL'}  {name}" + ("" if ok else f"  :: {detail}"))
    if not ok:
        fails += 1


# 1. empty object
empty = contract._typed({}, {"type": "object"})
expect("empty_object_is_valid", empty == {}, f"got {empty!r}")
expect("empty_object_field_resolves",
       contract._typed({}, {"type": "object", "properties": {"x": {"type": "number"}}}) is not None,
       "object with optional props should not be None")

# 2. chi-square with an empty category (zero marginal -> scipy would raise)
test = sa.chi_square(["a", "a", "b"], ["x", "y", "x"], ["a", "b", "c"], ["x", "y"])
expect("chi_square_zero_category_no_raise",
       isinstance(test, dict) and test.get("statistic") is None,
       f"got {test}")
# 2b. normal chi-square still works
ok = sa.chi_square(["a", "a", "b", "b"], ["x", "y", "x", "y"], ["a", "b"], ["x", "y"])
expect("chi_square_normal", ok.get("statistic") is not None, f"got {ok}")

# 3. non-numeric where comparison
expect("rel_na_ge_false", sc._rel("N/A", 30, lambda r: r >= 0) is False)
expect("rel_30_ge_true", sc._rel("30", 30, lambda r: r >= 0) is True)
expect("rel_7_lt_30_true", sc._rel("7", 30, lambda r: r < 0) is True)

# 4. missing group label must NOT become a testable "(missing)" group
table = sio.Table(["g", "v"], [["A", 1], ["A", 2], ["A", 3], ["", 10], ["", 11], ["", 12]])
groups, dropped = sc.group_data_clean(table.rows, table, "g", "v", {"na"})
expect("missing_group_label_excluded", "(missing)" not in groups and set(groups) == {"A"},
       f"groups={list(groups)}")
expect("missing_group_rows_counted_dropped", dropped == 3, f"dropped={dropped}")

# 5. association on a small numeric table is routed to correlation
table = sio.Table(["x", "y"], [[i, 2 * i + 0.5] for i in range(1, 11)])
plan = sc.detect_design(table, {}, {}, {"na"}, "Is there a correlation between x and y?")
expect("correlation_routing_small_table", plan["kind"] == "correlation", f"plan={plan}")

# 6. status enum: success maps into a contract that only allows complete/partial/failed
case = {"case_id": "c", "output_contract": {"type": "object", "properties": {
    "status": {"type": "string", "enum": ["complete", "partial", "failed"]}}}}
r = contract.resolve_result(case, {"case_id": "c", "status": "success"})
expect("status_maps_to_enum", r.get("status") == "complete", f"status={r.get('status')}")

# 7. alias field pvalue resolves from tests.p_value
case = {"case_id": "c", "output_contract": {"schema": {"type": "object", "properties": {
    "pvalue": {"type": "number"}}, "required": ["pvalue"]}}}
r = contract.resolve_result(case, {"case_id": "c", "status": "success",
                                   "tests": {"p_value": 0.0213, "statistic": 2.5}})
expect("alias_pvalue_resolves", r.get("pvalue") == 0.0213,
       f"pvalue={r.get('pvalue')} missing={r.get('output_contract_echo', {}).get('missing_required')}")

print(f"\nregression failures: {fails}")
sys.exit(0 if fails == 0 else 1)
