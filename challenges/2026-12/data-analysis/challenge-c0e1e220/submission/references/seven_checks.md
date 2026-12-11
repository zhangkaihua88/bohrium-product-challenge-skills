# The seven required situations

The challenge statement requires the Skill to cover at least seven specific
situations. This table says where each is handled and what proves it ran.

| Situation | How it is handled | Evidence |
|---|---|---|
| **Missing values** | Token-aware detection (`NA`, `.`, empty, case-declared tokens); excluded row-wise from the analysed variable; counted and ratio reported; never imputed | `missing_values`, `cleaning.missing_ratio_by_column` |
| **Outliers** | Tukey 1.5×IQR per group, plus an MAD screen; flagged and reported, never removed by default | `outliers.by_group`, `outliers.total_flagged` |
| **Duplicate records** | Exact duplicates counted and retained; keyed dedup only if the case declares key columns; sensitivity recompute without duplicates | `duplicates`, `duplicates.sensitivity` |
| **Statistical assumptions** | Shapiro-Wilk normality per group; Brown-Forsythe variance homogeneity; a rejected assumption reroutes the test and is written out | `assumptions.normality`, `assumptions.variance` |
| **Chart choice** | Chart type is chosen from the design: box+points for group comparison, scatter+fit for association, grouped bars for categorical, histogram for a single variable; a caption is generated from the drawn elements | `chart.choice`, `chart.rationale`, `figures[].caption` |
| **Code execution** | The exact scripts that ran are copied to `code/` with a `plan.json`; logged with exit codes through the pipeline; the run manifest hashes inputs and outputs | `code/`, `run-manifest.json` |
| **Database fields** | SQLite is opened read-only; the given query (or table) is executed; column kinds are inferred and stored with the actual SQL and the source SHA-256 | `sources[].query`, `data_profile`, `sql_query` |

## Minimal self-check a reviewer can run

```bash
python3 code/stat_case.py --case <case.json> --out <dir>
python3 code/check_result.py --result <dir>/result.json --out <dir>
```

`check_result.py` recomputes group statistics from `cleaned.csv` with a
separate code path and reports PASS/FAIL. The bundled `validation/` scripts add
a scipy/pandas gold-standard cross-check and a robustness suite.
