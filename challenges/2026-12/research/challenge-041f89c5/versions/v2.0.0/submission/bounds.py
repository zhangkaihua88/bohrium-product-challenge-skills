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


def window(units, duration, slots, remaining):
    """Equal serial jobs in disjoint authorized windows, after other work is reserved."""
    if type(units) is not int or units < 1:
        raise ValueError("units must be a positive integer")
    d = decimal(duration)
    if not d:
        raise ValueError("positive duration required")
    if remaining is None or slots is None:
        return {"status": "unknown"}
    times = list(slots)
    if None in times:
        return {"status": "unknown"}
    quota = int(decimal(remaining) // d)
    whole = [int(decimal(t) // d) for t in times]
    maximum = min(quota, sum(whole))
    done, first = 0, None
    for i, available in enumerate(whole, 1):
        done = min(quota, done + available)
        if done >= units:
            first = i
            break
    return {"status": "fits" if first else "blocked", "whole_slots": whole,
            "max_jobs": maximum, "missing": max(0, units-maximum), "first_complete_slot": first}
