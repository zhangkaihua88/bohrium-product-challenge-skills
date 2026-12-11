# Statistical pitfalls this Skill guards against

The challenge statement lists the failures that make raw numbers unusable. Each
one is checked explicitly; the evidence is a field in `result.json`, not a claim.

| # | Pitfall | What the Skill does | Evidence field |
|---|---|---|---|
| 1 | Missing values treated as 0 or whole rows deleted silently | Missing is detected by tokens, excluded row-wise from the analysed variable only, and counted; a real 0 is never confused with missing | `missing_values`, `cleaning.missing_by_column` |
| 2 | Outliers enter the mean untouched | Tukey 1.5×IQR outliers are flagged **per group** and reported; they are not auto-removed | `outliers` |
| 3 | Duplicate records inflate n | Exact duplicates are counted and kept (they may be genuine repeats); a sensitivity recompute without them is attached | `duplicates`, `duplicates.sensitivity` |
| 4 | Three groups pushed into a two-sample t-test | ≥3 groups use ANOVA (near-normal) or Kruskal-Wallis (non-normal), never a t-test | `tests.method` |
| 5 | Normality / variance homogeneity never checked | Shapiro-Wilk per group and Brown-Forsythe across groups run before the test; both are reported | `assumptions.normality`, `assumptions.variance` |
| 6 | Only a p-value, no effect size or interval | Effect size with magnitude and a 95% interval are produced whenever estimable | `effect_sizes`, `confidence_intervals` |
| 7 | `p=0.04` written as "proves effective" | The interpretation separates statistical from practical significance and forbids causal language | `interpretation.text`, `interpretation.caveats` |
| 8 | Multiple comparisons uncorrected | The caveats state when several outcomes were tested without correction; the family is named | `interpretation.caveats`, `uncertainty` |
| 9 | Wrong unit system (μg vs mg, string vs numeric) | Numeric columns are typed from the data dictionary; the unit is copied to every statistic; unclear units become an explicit LIMIT | `descriptive.unit`, `interpretation.caveats` |
| 10 | Code runs on one machine only | Versions and input SHA-256 are recorded; no time/host in the output; a fixed seed makes reruns byte-identical | `run-manifest.json`, `quality_checks` |
| 11 | Zero variance or a group with n=1 | No t/F is computed; the reason is written and status is `partial` | `tests.reason`, `uncertainty` |
| 12 | Pseudo-replication (repeated readings) | Repeated readings on one experimental unit are averaged; the unit is the sample | `change_log`, `uncertainty` |
| 13 | A categorical variable fed to a numeric test | Categorical pairs route to chi-square with Cramér's V and an expected-count warning | `tests.method`, `uncertainty` |
| 14 | Database export fields misread | SQLite values are read read-only through the given query; column kinds are inferred and stored with the actual SQL | `sources`, `data_profile` |

## What the Skill deliberately does not do

- No imputation, no winsorising, no automatic deletion of data.
- No causal inference from observational data.
- No experimental design, sample-size planning, survival analysis or mixed models.
- No significance hunting: a test is only reported when its assumptions and the
  design allow it; otherwise it is withheld and the reason recorded.
