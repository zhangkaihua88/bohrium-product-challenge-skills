# Statistical methods and conventions

This Skill uses fixed, documented conventions so every number can be recomputed
by someone else. No method is chosen quietly: the choice, its reason and its
assumptions are written into `result.json`.

## Constants

| Setting | Value |
|---|---|
| Significance level α | 0.05 (two-sided unless a paired/directional design is explicit) |
| Confidence level | 95% |
| Bootstrap seed | `20261211` (fixed in `stat_analysis.BOOTSTRAP_SEED`) |
| Bootstrap draws | 2000 (effect-size intervals) |

> Determinism note: the bootstrap seed is a fixed integer (`stat_analysis.BOOTSTRAP_SEED`).
> The pipeline never uses time, hostname or wall-clock, so two runs on the same
> input produce byte-identical `result.json`.

## Descriptive statistics

For every analysed group: `n`, mean, **sample standard deviation** (ddof=1),
median, Q1, Q3, IQR, min, max, skewness, excess kurtosis, standard error of the
mean, and the mean's 95% t-interval. Skewness and excess kurtosis are the
**population (biased) moment** estimates (`scipy.stats.skew(bias=True)`), stated
here so a reviewer using an unbiased convention knows the difference. Units and
the dictionary label are copied from the case's `data_dictionary`; if no unit is
given the LIMIT is stated.

## Cleaning (never silent)

| Situation | Policy | Recorded in |
|---|---|---|
| Missing value | Excluded row-wise from the analysed variable; **never imputed with 0 or the mean** | `cleaning.missing_by_column`, `missing_values` |
| Exact duplicate row | **Counted and retained** (identical measurements can be genuine repeats); a sensitivity recompute without them is attached | `duplicates`, `duplicates.sensitivity` |
| Declared key columns | Collapse to first occurrence of each key | `cleaning.duplicate_rule` |
| Outlier | Flagged with the Tukey 1.5×IQR rule; **reported, not removed** | `outliers` |
| Case row filter (`cleaning.where`) | Applied and logged | `change_log` |
| Repeated readings on one unit | Averaged within the experimental unit; the unit, not the reading, is the sample | `change_log`, `uncertainty` |

Missing and true-zero are different: `NA`, `NaN`, `null`, `.`, `n.d.`, empty
cells and any token in `cleaning.missing_tokens` are treated as missing; a real
`0` is kept.

## Assumption checks (before the test)

1. **Normality** — Shapiro-Wilk per group when `scipy` is present (n ≤ 5000),
   else D'Agostino-Pearson, else a documented skewness heuristic. A rejected
   normality test with n ≥ 30 does **not** by itself force a rank test (central
   limit theorem); both results are reported.
2. **Variance homogeneity** — Brown-Forsythe (median-centred Levene) across
   groups with n ≥ 2. When it is not estimable the field is `not_applicable`
   with the reason, never an empty object.

## Test selection (design-matched)

| Design | Primary test | Effect size |
|---|---|---|
| 2 groups, near-normal / n≥30 | Welch t-test (does not assume equal variances) | Cohen's d, Hedges g |
| 2 groups, non-normal small samples | Mann-Whitney U (rank) | rank-biserial (`2·U_A/(n1·n2) − 1`, positive = first group larger) |
| ≥3 groups, near-normal, equal variance | One-way ANOVA | η², ω² |
| ≥3 groups, near-normal, unequal variance | Welch ANOVA (equal-variance ANOVA only with a stated caveat) | η², ω² |
| ≥3 groups, non-normal | Kruskal-Wallis | η² (exploratory) |
| 2 categorical variables | Pearson chi-square | Cramér's V (from the **uncorrected** χ²) |
| 2 numeric variables | Pearson, or Spearman when skewed | r / ρ (Fisher-z interval) |

A test is **withheld** (never faked) when a group has n < 3, when a group has
zero variance, or when there are fewer than two usable groups. `status` becomes
`partial` and the reason is written out.

## Confidence intervals

- **Group mean**: t-interval, df = n − 1.
- **Mean difference**: Welch interval (unequal variances) by default.
- **Cohen's d**: Hedges & Olkin normal approximation (documented, not exact).
- **η²**: percentile bootstrap (fixed seed).
- **Correlation**: Fisher z transform.
- **Cramér's V**: no interval is claimed (bootstrap would be needed); the field
  is omitted rather than invented.

A confidence interval describes the **estimate** (e.g. a mean or mean
difference), not the range of individual observations. This is stated in the
interpretation.

## Interpretation

Every branch — including "no data", "column not parseable", "n<3" and "zero
variance" — produces text that names the compared groups, their n, the observed
difference, why the test was chosen (or withheld) and the limits. Statistical
significance is separated from practical importance, the interval is not read as
an individual range, and no causal language is used for observational data.
`p=0.04` is never written as "proves".

## Environment

`python ≥ 3.8`; `numpy`, `scipy`, `matplotlib` are optional but recommended (the
official runtime ships scientific-python). Without `scipy`, Shapiro-Wilk is
replaced by a skewness heuristic, Levene by a variance-ratio heuristic, and the
rank / chi-square / correlation tests return `statistic: null` with
`note: "scipy unavailable"` (never a crash); the t-interval uses a Cornish-Fisher
expansion of the t quantile instead of the normal quantile, and `assumptions`
records the downgrade. Pure-Python descriptive statistics and mean intervals
always work.

## Presentation of p-values and effect sizes

- A p-value is never collapsed to a misleading `0.0`: tiny values are stored in
  scientific notation and also written as `<0.0001` text; significance decisions
  use the unrounded value, so the structured `significant_at_alpha` flag can
  never contradict the text.
- ω² is computed as `(SS_between − (k−1)·MS_within) / (SS_total + MS_within)` and
  clamped to `[0, 1]`; by construction `ω² ≤ η²`.
- Effect sizes are reported to 3 decimals with their interval and a magnitude
  label; when an interval cannot be estimated the field is omitted with a reason
  rather than filled with a placeholder.
