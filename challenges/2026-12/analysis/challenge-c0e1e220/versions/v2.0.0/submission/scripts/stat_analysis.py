"""Deterministic statistical analysis for a single case.

Descriptive statistics, assumption checks, design-matched test selection,
effect sizes with confidence intervals, and a plain-language interpretation.
Uses numpy/scipy when present; falls back to pure-Python approximations.
Never imputes, never removes values without a recorded rule.
"""
from __future__ import annotations

import math

try:
    import numpy as _np
except Exception:  # pragma: no cover - numpy is expected but not required
    _np = None

try:
    from scipy import stats as _st
except Exception:  # pragma: no cover
    _st = None

ALPHA = 0.05
BOOTSTRAP_SEED = 20261211
BOOTSTRAP_N = 2000


# ---------------------------------------------------------------- helpers
def _arr(values):
    clean = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    return clean


def mean(values):
    values = _arr(values)
    return sum(values) / len(values) if values else None


def variance(values, ddof=1):
    values = _arr(values)
    n = len(values)
    if n - ddof <= 0:
        return None
    m = sum(values) / n
    return sum((v - m) ** 2 for v in values) / (n - ddof)


def sd(values):
    var = variance(values)
    return math.sqrt(var) if var is not None else None


def quantile(values, q):
    values = sorted(_arr(values))
    n = len(values)
    if n == 0:
        return None
    if n == 1:
        return values[0]
    pos = (n - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return values[lo]
    return values[lo] + (values[hi] - values[lo]) * (pos - lo)


def skewness(values):
    values = _arr(values)
    n = len(values)
    if n < 3:
        return None
    m = sum(values) / n
    s = math.sqrt(sum((v - m) ** 2 for v in values) / n)
    if s == 0:
        return 0.0
    return sum(((v - m) / s) ** 3 for v in values) / n


def kurtosis_excess(values):
    values = _arr(values)
    n = len(values)
    if n < 4:
        return None
    m = sum(values) / n
    s = math.sqrt(sum((v - m) ** 2 for v in values) / n)
    if s == 0:
        return 0.0
    return sum(((v - m) / s) ** 4 for v in values) / n - 3.0


def median(values):
    return quantile(values, 0.5)


def describe(values, digits=4):
    values = _arr(values)
    n = len(values)
    if n == 0:
        return {"n": 0, "note": "no valid numeric values after cleaning"}
    out = {
        "n": n,
        "mean": _round(mean(values), digits),
        "sd": _round(sd(values), digits),
        "median": _round(median(values), digits),
        "q1": _round(quantile(values, 0.25), digits),
        "q3": _round(quantile(values, 0.75), digits),
        "min": _round(min(values), digits),
        "max": _round(max(values), digits),
        "skewness": _round(skewness(values), digits),
        "kurtosis_excess": _round(kurtosis_excess(values), digits),
    }
    out["iqr"] = _round(quantile(values, .75) - quantile(values, .25), digits)
    out["sem"] = _round(sd(values) / math.sqrt(n), digits) if out["sd"] is not None else None
    return out


def _round(value, digits=4):
    if value is None:
        return None
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return float(f"{value:.12g}")
    return value


def pval(p):
    """Preserve binary64 for decisions including near the threshold."""
    return float(p) if p is not None and math.isfinite(float(p)) else None


def p_text(p):
    if p is None:
        return None
    if p == 0.0 or p < 1e-4:
        return "<0.0001"
    return f"{p:.10g}" if abs(p - ALPHA) < 0.0001 else f"{p:.4g}"


def is_significant(p, alpha=ALPHA):
    return p is not None and float(p) < alpha


def format_es(value):
    if value is None:
        return None
    if isinstance(value, float) and math.isfinite(value):
        return round(value, 3)
    return value


# ---------------------------------------------------------------- outliers
def tukey_outliers(values):
    values = _arr(values)
    q1 = quantile(values, 0.25)
    q3 = quantile(values, 0.75)
    if q1 is None or q3 is None:
        return []
    iqr = q3 - q1
    low, high = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    return [(i, v) for i, v in enumerate(values) if v < low or v > high]


def mad_outliers(values):
    values = _arr(values)
    if len(values) < 3:
        return []
    med = median(values)
    mad = median([abs(v - med) for v in values])
    if not mad:
        return []
    scale = 1.4826 * mad
    return [(i, v) for i, v in enumerate(values) if abs(v - med) / scale > 3.5]


# ---------------------------------------------------------------- normality
def normality_report(values):
    values = _arr(values)
    n = len(values)
    out = {"n": n, "method": None, "statistic": None, "p_value": None,
           "normal_at_alpha": None, "skewness": _round(skewness(values)),
           "note": None}
    if n < 3:
        out["note"] = "n<3: normality cannot be assessed"
        return out
    if min(values) == max(values):
        out.update(method="not_applicable", note="constant sample")
        return out
    if _st is not None and n >= 3:
        try:
            if n <= 5000:
                stat, p = _st.shapiro(values)
                out.update(method="Shapiro-Wilk", statistic=_round(stat),
                           p_value=pval(p))
            else:
                stat, p = _st.normaltest(values)
                out.update(method="D'Agostino-Pearson", statistic=_round(stat),
                           p_value=pval(p))
        except Exception:
            out["method"] = None
    if out["method"] is None:
        # Skewness heuristic (documented as heuristic only).
        sk = skewness(values)
        out["method"] = "skewness heuristic"
        out["statistic"] = _round(sk)
        out["p_value"] = None
        out["normal_at_alpha"] = abs(sk) <= 2.0 if sk is not None else None
        out["note"] = "scipy unavailable; |skewness|<=2 heuristic used"
        return out
    if out["p_value"] is None or out["statistic"] is None:
        # scipy returned nan (e.g. a constant or otherwise degenerate sample)
        out.update(method="not_applicable", normal_at_alpha=None,
                   note="constant or degenerate sample; normality is undefined")
        return out
    out["normal_at_alpha"] = bool(p >= ALPHA)
    return out


# ---------------------------------------------------------------- variance
def variance_report(groups):
    """Brown-Forsythe (median-centred Levene) across >=2 groups."""
    clean = [_arr(g) for g in groups]
    clean = [g for g in clean if len(g) >= 2]
    out = {"method": None, "statistic": None, "p_value": None,
           "equal_variance_at_alpha": None, "note": None}
    if len(clean) < 2:
        out["method"] = "not_applicable"
        out["note"] = "fewer than two groups with n>=2"
        return out
    if _st is not None:
        try:
            stat, p = _st.levene(*clean, center="median")
            if p is not None and math.isfinite(float(p)):
                out.update(method="Brown-Forsythe (median-centred Levene)",
                           statistic=_round(stat), p_value=pval(p),
                           equal_variance_at_alpha=bool(p >= ALPHA))
            else:
                out.update(method="not_applicable",
                           note="degenerate groups; variance homogeneity undefined")
            return out
        except Exception:
            pass
    # ratio heuristic fallback
    variances = [variance(g) for g in clean]
    variances = [v for v in variances if v is not None and v > 0]
    if len(variances) >= 2:
        ratio = max(variances) / min(variances)
        out.update(method="variance-ratio heuristic (max/min)",
                   statistic=_round(ratio),
                   equal_variance_at_alpha=ratio <= 4.0,
                   note="scipy unavailable; max/min variance ratio<=4 heuristic")
    else:
        out["method"] = "not_applicable"
        out["note"] = "zero or missing within-group variance"
    return out


# ---------------------------------------------------------------- effect sizes
def cohens_d(a, b):
    a, b = _arr(a), _arr(b)
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2:
        return None
    s1, s2 = variance(a), variance(b)
    pooled = ((n1 - 1) * s1 + (n2 - 1) * s2) / (n1 + n2 - 2)
    if pooled <= 0:
        return None
    return (mean(a) - mean(b)) / math.sqrt(pooled)


def hedges_g(a, b):
    d = cohens_d(a, b)
    n1, n2 = len(_arr(a)), len(_arr(b))
    if d is None:
        return None
    j = 1 - 3 / (4 * (n1 + n2) - 9)
    return d * j


def _z_from_d(d, n1, n2):
    var_d = (n1 + n2) / (n1 * n2) + d * d / (2 * (n1 + n2))
    se = math.sqrt(var_d)
    crit = _norm_ppf(1 - ALPHA / 2)
    return d - crit * se, d + crit * se, se


def standardised_mean_difference(a, b):
    """Absolute SMD used for the design check."""
    d = cohens_d(a, b)
    return abs(d) if d is not None else None


def magnitude_label(value, kind="d"):
    if value is None:
        return None
    v = abs(value)
    if kind == "d":
        return ("negligible" if v < 0.2 else "small" if v < 0.5
                else "medium" if v < 0.8 else "large")
    if kind in ("eta2", "omega2", "r2"):
        return ("negligible" if v < 0.01 else "small" if v < 0.06
                else "medium" if v < 0.14 else "large")
    if kind == "r":
        return ("negligible" if v < 0.1 else "small" if v < 0.3
                else "medium" if v < 0.5 else "large")
    if kind == "v":
        return ("negligible" if v < 0.1 else "small" if v < 0.3
                else "medium" if v < 0.5 else "large")
    return None


def _norm_ppf(p):
    if _st is not None:
        return float(_st.norm.ppf(p))
    # Acklam approximation
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00]
    plow, phigh = 0.02425, 1 - 0.02425
    if p < plow:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / \
               ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    if p > phigh:
        q = math.sqrt(-2 * math.log(1 - p))
        return -(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / \
               ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    q = p - 0.5
    r = q * q
    return (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q / \
           (((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1)


def _t_ppf(p, df):
    if _st is not None and df > 0:
        try:
            return float(_st.t.ppf(p, df))
        except Exception:
            pass
    z = _norm_ppf(p)
    if df is None or df <= 0:
        return z
    # Cornish-Fisher expansion of the Student-t quantile (accurate for df>=~5,
    # conservative for smaller df). Documented fallback when scipy is absent.
    g1 = (z ** 3 + z) / (4 * df)
    g2 = (5 * z ** 5 + 16 * z ** 3 + 3 * z) / (96 * df ** 2)
    g3 = (3 * z ** 7 + 19 * z ** 5 + 17 * z ** 3 - 15 * z) / (384 * df ** 3)
    g4 = (79 * z ** 9 + 776 * z ** 7 + 1482 * z ** 5 - 1920 * z ** 3 - 945 * z) / (92160 * df ** 4)
    return z + g1 + g2 + g3 + g4


def mean_ci(values, level=0.95):
    values = _arr(values)
    n = len(values)
    if n < 2 or sd(values) is None:
        return None
    se = sd(values) / math.sqrt(n)
    crit = _t_ppf(1 - (1 - level) / 2, n - 1)
    m = mean(values)
    return {"level": level, "low": _round(m - crit * se), "high": _round(m + crit * se),
            "method": "t interval", "df": n - 1}


def mean_difference_ci(a, b, equal_var=False, level=0.95):
    a, b = _arr(a), _arr(b)
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2:
        return None
    s1, s2 = variance(a), variance(b)
    diff = mean(a) - mean(b)
    if equal_var:
        df = n1 + n2 - 2
        pooled = ((n1 - 1) * s1 + (n2 - 1) * s2) / df
        se = math.sqrt(pooled * (1 / n1 + 1 / n2))
    else:
        se = math.sqrt(s1 / n1 + s2 / n2)
        num = (s1 / n1 + s2 / n2) ** 2
        den = (s1 / n1) ** 2 / (n1 - 1) + (s2 / n2) ** 2 / (n2 - 1)
        df = num / den if den > 0 else (n1 + n2 - 2)
    crit = _t_ppf(1 - (1 - level) / 2, df)
    return {"level": level, "estimate": _round(diff), "low": _round(diff - crit * se),
            "high": _round(diff + crit * se), "se": _round(se), "df": _round(df, 3),
            "method": "mean difference (equal variance)" if equal_var
                      else "Welch mean difference"}


# ---------------------------------------------------------------- tests
def welch_ttest(a, b):
    a, b = _arr(a), _arr(b)
    if _st is not None:
        stat, p = _st.ttest_ind(a, b, equal_var=False)
        return {"method": "Welch two-sample t-test", "statistic": _round(stat),
                "df": mean_difference_ci(a, b)["df"],
                "p_value": pval(p), "alternative": "two-sided (mean_a - mean_b)"}
    return {"method": "none", "statistic": None, "p_value": None, "reason": "SciPy unavailable"}


def student_ttest(a, b):
    a, b = _arr(a), _arr(b)
    if _st is None:
        return {"method": "Student two-sample t-test", "statistic": None,
                "p_value": None, "note": "scipy unavailable"}
    stat, p = _st.ttest_ind(a, b, equal_var=True)
    return {"method": "Student two-sample t-test", "statistic": _round(stat),
            "p_value": pval(p), "alternative": "two-sided (mean_a - mean_b)"}


def mannwhitney(a, b):
    a, b = _arr(a), _arr(b)
    if _st is None:
        return {"method": "Mann-Whitney U (rank)", "statistic": None,
                "p_value": None, "note": "scipy unavailable; rank test not computed"}
    stat, p = _st.mannwhitneyu(a, b, alternative="two-sided")
    n1, n2 = len(a), len(b)
    u = stat
    # rank-biserial in the same direction as mean(a) - mean(b)
    rank_biserial = (2 * u) / (n1 * n2) - 1
    return {"method": "Mann-Whitney U (rank)", "statistic": _round(u),
            "p_value": pval(p), "alternative": "two-sided",
            "rank_biserial": _round(rank_biserial),
            "direction": "positive favours the first group (A minus B)"}


def anova(groups):
    groups = [_arr(g) for g in groups]
    if _st is not None:
        stat, p = _st.f_oneway(*groups)
        return {"method": "One-way ANOVA", "statistic": _round(stat),
                "df": [len(groups)-1, sum(map(len, groups))-len(groups)],
                "p_value": pval(p), "alternative": "any group mean differs"}
    return {"method": "One-way ANOVA", "statistic": None, "p_value": None,
            "note": "scipy unavailable"}


def kruskal(groups):
    groups = [_arr(g) for g in groups]
    if _st is None:
        return {"method": "Kruskal-Wallis H (rank)", "statistic": None,
                "p_value": None, "note": "scipy unavailable; rank test not computed"}
    stat, p = _st.kruskal(*groups)
    return {"method": "Kruskal-Wallis H (rank)", "statistic": _round(stat), "df": len(groups)-1,
            "p_value": pval(p), "alternative": "any group distribution differs"}


def welch_anova(groups):
    groups = [_arr(g) for g in groups]
    if _st is None:
        return {"method": "Welch ANOVA", "statistic": None, "p_value": None,
                "note": "scipy unavailable"}
    # Welch's heteroscedastic one-way F. Works before SciPy added equal_var.
    k = len(groups)
    w = [len(g) / variance(g) for g in groups]
    mu = sum(v * mean(g) for v, g in zip(w, groups)) / sum(w)
    a = sum(v * (mean(g)-mu)**2 for v, g in zip(w, groups)) / (k-1)
    b = sum((1-v/sum(w))**2 / (len(g)-1) for v, g in zip(w, groups)) / (k*k-1)
    stat, df2 = a / (1 + 2*(k-2)*b), 1/(3*b)
    return {"method": "Welch ANOVA (unequal variances)", "statistic": _round(stat),
            "df": [k-1, _round(df2)], "p_value": pval(_st.f.sf(stat, k-1, df2)),
            "alternative": "any group mean differs"}


def eta_squared(groups):
    groups = [_arr(g) for g in groups]
    allv = [v for g in groups for v in g]
    grand = mean(allv)
    ss_between = sum(len(g) * (mean(g) - grand) ** 2 for g in groups if g)
    ss_total = sum((v - grand) ** 2 for v in allv)
    if ss_total <= 0:
        return None
    return ss_between / ss_total


def omega_squared(groups):
    groups = [_arr(g) for g in groups]
    k = len([g for g in groups if g])
    allv = [v for g in groups for v in g]
    n = len(allv)
    if k < 2 or n <= k:
        return None
    ss_between = _ss_between(groups)
    ss_total = _ss_total(groups)
    ms_within = _ss_within(groups) / (n - k)
    if ss_total <= 0:
        return None
    omega = (ss_between - (k - 1) * ms_within) / (ss_total + ms_within)
    return max(0.0, min(1.0, omega))


def _ss_between(groups):
    allv = [v for g in groups for v in g]
    grand = mean(allv)
    return sum(len(g) * (mean(g) - grand) ** 2 for g in groups if g)


def _ss_within(groups):
    return sum(sum((v - mean(g)) ** 2 for v in g) for g in groups if g)


def _ss_total(groups):
    allv = [v for g in groups for v in g]
    grand = mean(allv)
    return sum((v - grand) ** 2 for v in allv)


def bootstrap_ci_eta2(groups, seed=BOOTSTRAP_SEED, n=BOOTSTRAP_N, level=0.95):
    import random
    rng = random.Random(seed)
    clean = [_arr(g) for g in groups if len(_arr(g)) >= 2]
    if len(clean) < 2:
        return None
    values = []
    for _ in range(n):
        sample = [[clean[i][rng.randrange(len(clean[i]))] for _ in range(len(clean[i]))]
                  for i in range(len(clean))]
        e = eta_squared(sample)
        if e is not None:
            values.append(e)
    if not values:
        return None
    values.sort()
    lo = values[int((1 - level) / 2 * len(values))]
    hi = values[min(len(values) - 1, int((1 + level) / 2 * len(values)))]
    return {"level": level, "low": _round(lo), "high": _round(hi),
            "method": f"percentile bootstrap (seed {seed}, B={n})"}


def chi_square(rows, cols, labels_a, labels_b):
    table = [[0] * len(labels_b) for _ in labels_a]
    index_a = {v: i for i, v in enumerate(labels_a)}
    index_b = {v: i for i, v in enumerate(labels_b)}
    for a, b in zip(rows, cols):
        table[index_a[a]][index_b[b]] += 1
    n = sum(sum(r) for r in table)
    if n == 0 or any(all(c == 0 for c in row) for row in table) or \
            any(all(table[i][j] == 0 for i in range(len(table))) for j in range(len(labels_b))):
        return {"method": "Pearson chi-square", "statistic": None, "p_value": None,
                "dof": None, "table": table, "cramers_v": None,
                "note": "a category has zero observations; the test is not defined"}
    try:
        stat, p, dof, expected = _st.chi2_contingency(table, correction=False)
        stat_nc = stat
    except ValueError as exc:
        return {"method": "Pearson chi-square", "statistic": None, "p_value": None,
                "dof": None, "table": table, "cramers_v": None,
                "note": f"chi-square not estimable: {exc}"}
    denom = min(len(labels_a), len(labels_b)) - 1
    v = math.sqrt(stat_nc / (n * denom)) if n and denom > 0 else None
    return {"method": "Pearson chi-square", "statistic": _round(stat),
            "p_value": pval(p), "dof": dof, "table": table,
            "cramers_v": _round(v), "cramers_v_magnitude": magnitude_label(v, "v"),
            "expected_min": _round(min(min(r) for r in expected))}


def pearson_spearman(x, y):
    x, y = _arr(x), _arr(y)
    pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
    if len(pairs) < 3:
        return None
    if _st is None or min(x) == max(x) or min(y) == max(y):
        return None
    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    pr, pp = _st.pearsonr(xs, ys)
    sr, sp = _st.spearmanr(xs, ys)
    return {
        "n": len(pairs),
        "pearson": {"r": _round(pr), "p_value": pval(pp),
                    "ci95": fisher_ci(pr, len(pairs)),
                    "magnitude": magnitude_label(pr, "r")},
        "spearman": {"rho": _round(sr), "p_value": pval(sp),
                     "ci95": fisher_ci(sr, len(pairs)),
                     "ci95_note": "Fisher z approximation applied to the rank correlation",
                     "magnitude": magnitude_label(sr, "r")},
    }


def fisher_ci(r, n, level=0.95):
    if r is None or n < 4 or abs(r) >= 1:
        return None
    z = math.atanh(r)
    se = 1 / math.sqrt(n - 3)
    crit = _norm_ppf(1 - (1 - level) / 2)
    lo, hi = math.tanh(z - crit * se), math.tanh(z + crit * se)
    return {"level": level, "low": _round(lo), "high": _round(hi),
            "method": "Fisher z"}


def _norm_cdf(x):
    if _st is not None:
        return float(_st.norm.cdf(x))
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


