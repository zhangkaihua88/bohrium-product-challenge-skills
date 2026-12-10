"""One explicitly requested two-sided comparison, using actual statistical units."""
from __future__ import annotations

import math
from statistics import mean, variance

from case_io import CaseError
from intervals import critical_t95, two_sided_t_probability


PAIR_EVIDENCE = {
    "pair_values": ("panel-{panel}-pairs.csv",
                    ("id", "reference_source_row", "target_source_row", "reference_value", "target_value", "difference")),
    "unmatched_observations": ("panel-{panel}-unmatched.csv", ("id", "group", "value", "source_row")),
}


def comparison_spec(config):
    if not isinstance(config, dict) or config.get("method") not in {"paired_t", "welch_t"}:
        raise CaseError("comparison.method must be paired_t or welch_t")
    groups = config.get("groups")
    if not isinstance(groups, list) or len(groups) != 2 or any(
        not isinstance(label, (str, int, float)) for label in groups
    ) or str(groups[0]) == str(groups[1]):
        raise CaseError("comparison.groups must give two distinct labels, in reference then target order")
    pair = config.get("pair")
    if config["method"] == "paired_t" and (not isinstance(pair, str) or not pair):
        raise CaseError("paired_t requires a comparison.pair identifier column")
    if config["method"] == "welch_t" and pair is not None:
        raise CaseError("Use paired_t when a pair identifier defines the comparison")
    return config["method"], [str(label) for label in groups], pair


def pair_positions(records, groups):
    """Match exact IDs within the two requested levels while retaining row identities."""
    collected = {label: {} for label in groups}
    for row, group, pair in records:
        if group in collected:
            if pair in collected[group]:
                raise CaseError(f"Multiple measurements for pair {pair!r} in {group!r}; resolve replicates before pairing")
            collected[group][pair] = row
    a, b = (collected[group] for group in groups)
    ids = sorted(a.keys() & b.keys())
    retained = [[a[pair] for pair in ids], [b[pair] for pair in ids]]
    unmatched = sorted([a[pair] for pair in a.keys() - b.keys()] + [b[pair] for pair in b.keys() - a.keys()])
    return ids, retained, unmatched


def compare_means(method, group_a, group_b):
    """Return the signed change, uncertainty, and p using independent or matched values."""
    if method == "paired_t" and len(group_a) != len(group_b):
        raise CaseError("The paired comparison needs equally sized matched groups")
    n_a, n_b = len(group_a), len(group_b)
    paired = method == "paired_t"
    paired_values = [b - a for a, b in zip(group_a, group_b)] if paired else None
    difference = None
    if n_a and n_b:
        difference = mean(paired_values) if paired else mean(group_b) - mean(group_a)
    result = {"status": "not_estimable", "n_by_group": [n_a, n_b], "difference": difference,
              "standard_error": None, "df": None, "t": None, "p_value": None, "ci95": None,
              "p_value_definition": "Two-sided Student t tail area evaluated at the calculated statistic and degrees of freedom."}
    if paired:
        result["n_pairs"] = n_a
        result["assumptions"] = "Independent pairs and an approximately normal distribution of paired changes."
    else:
        result["assumptions"] = "Independent statistical units and approximately normal sampling distributions of the means."
    if min(n_a, n_b) < 2:
        result["reason"] = "At least two statistical units per group are needed"
        return result
    if paired:
        squared_se = variance(paired_values) / n_a
        degrees = n_a - 1
    else:
        a, b = variance(group_a) / n_a, variance(group_b) / n_b
        squared_se = a + b
        degrees = squared_se**2 / (a**2 / (n_a - 1) + b**2 / (n_b - 1)) if squared_se else None
    if not squared_se or not math.isfinite(squared_se):
        result["reason"] = "The comparison needs a finite nonzero standard error"
        return result
    se = math.sqrt(squared_se)
    statistic = difference / se
    radius = critical_t95(degrees) * se
    result.update(status="complete", standard_error=se, df=degrees, t=statistic,
                  p_value=two_sided_t_probability(statistic, degrees), ci95=[difference - radius, difference + radius])
    return result
