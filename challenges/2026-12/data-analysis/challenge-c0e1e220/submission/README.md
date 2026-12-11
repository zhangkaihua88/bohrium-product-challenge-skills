# statistical-analysis-and-interpretation

A reproducible statistical-analysis Skill for research data cases. Reads
`/input/case.json` (+ `task.md`, CSV/TSV/JSON/SQLite/inline data), runs
descriptive statistics, assumption checks, a design-matched hypothesis test,
effect sizes and confidence intervals, and writes a contract-complete
`/app/output/result.json` with a plain-language interpretation.

题号 `challenge-c0e1e220`（ARMI:2611.000144v1）。

## Install

Copied by the evaluator to `/skills/weekly-skill`. Requirements: Python ≥ 3.8.
`numpy`, `scipy`, `matplotlib` are optional but recommended (the official
runtime ships them). See `requirements.txt`.

## Run

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
# 1. inspect the plan (optional but recommended)
python3 "$SKILL_DIR/scripts/stat_case.py" --case /input/case.json --inspect
# 2. run
python3 "$SKILL_DIR/scripts/stat_case.py" --case /input/case.json --out /app/output --work /app/work
# 3. independent readback
python3 "$SKILL_DIR/scripts/check_result.py" --result /app/output/result.json --out /app/output
```

`--out` and `--output` are equivalent. Defaults: `/input/case.json` →
`/app/output/result.json`.

## Outputs

| File | Purpose |
|---|---|
| `result.json` | every `output_contract` field + `case_id`, plus a `canonical` block and `output_contract_echo` |
| `cleaned.csv` | the analysis table actually used |
| `figures/fig1.png|pdf|svg`, `fig1_caption.txt` | the chart and a caption generated from the drawn elements |
| `code/` | the exact scripts that ran + `plan.json` |
| `run-manifest.json` | input SHA-256, output hashes, versions, seed, α |
| `independent-check.json` | result of `check_result.py` |

## What it will not do

No imputation, no silent deletion, no causal inference from observational data,
no experimental design / sample-size planning / survival analysis / mixed models
/ paper writing. A test is withheld (status `partial`) rather than faked when a
group has n<3, zero variance, or fewer than two usable groups.

## Examples

`examples/demo_case.json` + `examples/demo_data.csv` (synthetic teaching data,
**not** a test case) with a generated `examples/demo_output/`. See
`examples/README.md`.

## Local validation

Run from the challenge folder (the `validation/` directory sits beside
`submission/`, and is published alongside it):

```bash
python validation/run_trials.py       # 5 cases: pipeline + independent readback
python validation/verify_stats.py     # gold-standard scipy/pandas cross-check (+ effect-size invariant)
python validation/robustness.py       # 6 malformed / edge inputs, must exit 0
python validation/regression_bugs.py  # regression tests for the cross-model review fixes
python validation/run_pairs.py        # baseline vs Skill paired coverage
```

## Maintenance

Version 1.0.0. The pipeline is stdlib-first; add a branch in
`scripts/stat_analysis.py` and a route in `scripts/stat_case.py` for a new
design. Field mappings live in `scripts/contract.py`.

## Licence and provenance

Skill code is original for this submission. Approaches (not code) were informed
by publicly visible Bohrium challenge submissions; source repositories and
licences are recorded in `validation/调研与验证.md`. No third-party code is
copied. Test inputs are public datasets (UCI Concrete, Iris, Wine) with SHA-256
recorded in `validation/public-input/`.
