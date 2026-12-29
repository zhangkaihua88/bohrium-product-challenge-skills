"""Transparent set comparisons and resource checks for a bounded proposal.
All coding is supplied by the researcher. No aggregation across separate studies.
"""
from decimal import Decimal


def compare(axes, rows, claims, require=()):
    """rows maps evidence IDs to masks in axis order. + same, - different, ? unknown.
    claims maps independent claim names to nonempty subsets of axes.
    """
    if not axes or len(set(axes)) != len(axes):
        raise ValueError("axes must be nonempty and unique")
    if any(len(code) != len(axes) or set(code) - set("+-?") for code in rows.values()):
        raise ValueError("one + - ? per axis required")
    if not set(require).issubset(axes):
        raise ValueError("unknown eligibility axis")
    held = {r: code for r, code in rows.items()
            if any(dict(zip(axes, code))[k] != "+" for k in require)}
    rows = {r: code for r, code in rows.items() if r not in held}
    decisions = {}
    for claim, fields in claims.items():
        if not fields or not set(fields).issubset(axes):
            raise ValueError("claim must use a nonempty set of declared axes")
        matched, unknown, distinct = {}, {}, {}
        for record, code in rows.items():
            codes = dict(zip(axes, code))
            matched[record] = {k for k in fields if codes[k] == "+"}
            unknown[record] = [k for k in fields if codes[k] == "?"]
            distinct[record] = [k for k in fields if codes[k] == "-"]
        exact = [r for r in rows if matched[r] == set(fields)]
        open_ = [r for r in rows if unknown[r] and not distinct[r]]
        frontier = [r for r in rows if matched[r] and not any(
            matched[r] < more for more in matched.values())]
        decisions[claim] = {
            "outside_or_unverified": held,
            "same_record": exact, "possible_after_verification": open_,
            "one_change": {k: [r for r in rows if distinct[r] == [k] and not unknown[r]]
                           for k in fields if k not in require},
            "maximal_shared_axes": frontier,
            "different": distinct, "unknown": unknown,
            "never_matched": [k for k in fields if not any(k in m for m in matched.values())],
            "components_only": bool(rows) and not exact and set().union(*matched.values()) == set(fields)
        }
    return decisions


def decimal(x):
    d = Decimal(str(x))
    if not d.is_finite() or d < 0:
        raise ValueError("require finite nonnegative values")
    return d


def plan(units, resources):
    """A fixed charge per project plus one per identical unit. Shortfall capped at 0."""
    if type(units) is not int or units < 1:
        raise ValueError("units must be a positive integer")
    out = {}
    for name, values in resources.items():
        if values is None:
            out[name] = {"status": "unknown"}
            continue
        cap, fixed, each = map(decimal, values)
        need = fixed + units * each
        out[name] = {"required": str(need), "cap": str(cap), "shortfall": str(max(need-cap, 0)),
                     "status": "over" if need > cap else "within"}
    return out


def shared(capacity, costs):
    """Pool non-overlapping charges to ONE shared resource. Do not count setup twice."""
    costs = list(costs)
    cap = decimal(capacity)
    known = sum((decimal(c) for c in costs if c is not None), Decimal(0))
    status = "over" if known > cap else "unknown" if None in costs else "within"
    return {"status": status, "known_required": str(known),
            "minimum_shortfall": str(max(known-cap, 0))}


def contrasts(axes, rows, values, factors, *, lower=True):
    """Two binary changes. Other axes must all match. One comparable estimate per cell.
    Use only rows that belong to a single controlled setting, in original measurement units.
    """
    if len(factors) != 2 or len(set(factors)) != 2 or not set(factors) <= set(axes):
        raise ValueError("choose two different factors from axes, in A,B order")
    if type(lower) is not bool:
        raise ValueError("lower must be True or False")
    gates = [k for k in axes if k not in factors]
    check = compare(axes, rows, {"target": axes}, require=gates)["target"]
    cells = {"base": [], "A": [], "B": [], "AB": []}
    skipped = []
    for rid, code in rows.items():
        if rid in check["outside_or_unverified"] or "?" in code or values.get(rid) is None:
            skipped.append(rid)
            continue
        state = dict(zip(axes, code))
        group = "".join(letter for letter, k in zip("AB", factors) if state[k] == "+")
        cells[group or "base"].append(rid)
    y = {k: decimal(values[v[0]]) for k, v in cells.items() if len(v) == 1}
    sign = 1 if lower else -1

    def delta(old, new):
        if old not in y or new not in y:
            return None
        d = (y[old] - y[new]) * sign
        return {"gain": str(d), "pct": str(d * 100 / y[old]) if y[old] else None}

    interaction = boundary = None
    if {"base", "A", "AB"} <= set(y):
        threshold = y["base"] + y["AB"] - y["A"]
        boundary = {"operator": ">" if lower else "<", "threshold": str(threshold)}
        if "B" in y:
            interaction = str((y["B"] - threshold) * sign)
    return {"arms": cells, "skipped": skipped, "missing": [k for k in cells if not cells[k]],
            "ambiguous": [k for k in cells if len(cells[k]) > 1],
            "combined": delta("base", "AB"), "B_given_A": delta("A", "AB"),
            "A_given_B": delta("B", "AB"), "interaction": interaction,
            "positive_if_B": boundary}


def main():
    """One matched setting, no coding step. Pass ? for unobserved outcomes."""
    import argparse
    import json
    from decimal import InvalidOperation
    cli = argparse.ArgumentParser(description="Check incremental and additive gains in one comparable block.")
    cli.add_argument("better", choices=("min", "max"))
    cli.add_argument("observations", nargs=4, metavar="VALUE",
                     help="baseline A B AB, in this order. ? means missing.")
    args = cli.parse_args()
    config = {"base": "--", "A": "+-", "B": "-+", "AB": "++"}
    values = {key: None if token == "?" else token
              for key, token in zip(config, args.observations)}
    lower = args.better == "min"
    try:
        ans = contrasts(["A", "B"], config, values, ["A", "B"], lower=lower)
    except (ValueError, InvalidOperation):
        cli.error("use finite nonnegative numbers or ?")
    info = ans.get("positive_if_B")
    if info:
        limit = decimal(values["base"]) - decimal(values["A"]) + decimal(values["AB"])
        info["scope"] = "Only while baseline, A and AB stay fixed. Recompute all arms for another setting."
        info["check"] = []
        for y in (limit - 1, limit, limit + 1):
            if y < 0:
                continue
            combined = decimal(values["base"]) - decimal(values["AB"])
            separate = (decimal(values["base"]) - decimal(values["A"])) + (decimal(values["base"]) - y)
            info["check"].append({"hypothetical_B": str(y),
                                  "interaction": str((combined - separate) * (1 if lower else -1))})
    print(json.dumps(ans, ensure_ascii=False))


if __name__ == "__main__":
    main()
