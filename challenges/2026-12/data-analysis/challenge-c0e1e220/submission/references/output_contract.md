# Output contract mapping

The evaluator supplies a different `output_contract` for each fixed case. The
Skill reads it from `case.json` and writes `result.json` so that **every field
the contract declares appears, with the exact field name**, plus `case_id`.
Nothing is hard-coded to one case.

## How a field is resolved

1. The declared field name is normalised (camelCase → snake_case) and looked up
   in an alias table (see `scripts/contract.py`). Example: the contract key
   `test_results` maps to the canonical `tests` object; `confidence_interval`
   maps to `confidence_intervals`.
2. A nested `field_map` (optional, in `case.json`) can override the guess, e.g.
   `{"retained_n": "cleaning.rows_kept"}`.
3. The value is type-checked against the declared JSON-schema type
   (`string|number|integer|object|array|boolean`, `format: py|csv|png|pdf|svg`,
   `minLength`, `minItems`). A value that fails the type is treated as missing.
4. Anything still missing is listed in
   `output_contract_echo.missing_required` with the field name, and the run
   status reflects it. A field kept only as a lossless fallback (an object/array
   whose sub-shape could not be mapped) is listed in
   `output_contract_echo.best_effort`, so `resolved` is never over-claimed.

## Canonical result object

`result.json` also carries a `canonical` block with the full computation, so a
reviewer can trace any declared field back to its source.

| Canonical key | Contents |
|---|---|
| `case_id`, `status` | identity and `success`/`partial`/`insufficient_input`/`failed` |
| `descriptive` | per-group n, mean, SD, median, Q1/Q3, 95% CI, unit, label |
| `assumptions` | `normality` per group, `variance` (Brown-Forsythe) |
| `tests` | chosen `method`, `statistic`, `p_value`, `alternative`, or `reason` if withheld |
| `effect_sizes` | d / g / η² / ω² / rank-biserial / Cramér's V with interval and magnitude |
| `confidence_intervals` | `group_mean_ci95`, `difference_ci95`, `correlation_ci95` |
| `association` | Pearson and Spearman with intervals |
| `cleaning` | row flow, duplicate count and rule, missing by column |
| `missing_values`, `outliers`, `duplicates` | the three cleaning reports, as objects |
| `interpretation` | plain-language `text`, significance, caveats |
| `figures` | list of `{png, pdf, svg, caption, caption_path}` |
| `sources` | input path, role, SHA-256, rows, columns, SQL query |
| `quality_checks`, `uncertainty`, `anomalies`, `change_records` | self-checks and honest limits |
| `report` | a Markdown write-up of the same numbers |
| `code_path`, `cleaned_table` | relative paths to the code bundle and cleaned table |
| `retained_n` | rows kept after the case filter |

## Common field names and their canonical source

| Contract field | Canonical |
|---|---|
| `descriptive_statistics` / `summary_statistics` | `descriptive` |
| `test_results` / `inferential` | `tests` |
| `effect_size` / `effect_sizes` | `effect_sizes` |
| `confidence_interval(s)` | `confidence_intervals` |
| `assumptions` | `assumptions` |
| `interpretation` / `conclusion` | `interpretation.text` |
| `missing_values` / `outliers` / `duplicates` | cleaning reports |
| `cleaned_table` / `cleaned_data` | the analysis table actually used (`cleaned.csv`) |
| `source_snapshot` / `raw_snapshot` | pre-aggregation source rows when a unit aggregation happened (`source_snapshot.csv`) |
| `code` / `code_path` | `code/stat_case.py` |
| `sources` / `evidence` / `provenance` | `sources` |
| `sql_query` / `query` | the read-only SQL actually executed |
| `retained_n` / `n_retained` | rows kept |

## Files written under `/app/output`

```
result.json          contract-complete result (+ canonical block)
cleaned.csv          the analysis table actually used
figures/fig1.png|pdf|svg, fig1_caption.txt
code/                stat_case.py, stat_io.py, stat_analysis.py, contract.py, plan.json
run-manifest.json    input SHA-256, output hashes, versions
```

If a case gives no figure requirement, a figure is still produced because it
helps a reviewer, but the numeric fields do not depend on it. A missing
`matplotlib` only removes the figure; every statistic is still written.
