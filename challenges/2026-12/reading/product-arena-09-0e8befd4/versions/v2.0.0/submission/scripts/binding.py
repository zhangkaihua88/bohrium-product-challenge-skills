"""Conservative checks for printed measurements. Never infer a missing value or a cause."""

import re
from decimal import Decimal

NUM = r"[+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[Ee][+-]?\d+)?"
READING = re.compile(rf"(?<![\d.+−-])(?P<mean>{NUM})(?:\s*(?:±|\+/-)\s*(?P<spread>{NUM}))?(?!\d|\.\d)")
UNITS = re.compile(r"(?:°\s*[CF]|℃|℉|%|‰|K|[kMμµmunG]?(?:Pa|Hz|g|mol|J|V|W|A|N|L|m|s)|h|min|rpm)(?![A-Za-zμµ/⁻²³])")
CLAUSE = re.compile(r"(?<=[。；;!?！？])\s*|(?<=\.)\s+(?=[A-Z\u3400-\u9fff])|"
                    r"\s*(?:，|,\s+)?(?:whereas|while|相比之下|而(?=[\u3400-\u9fff]))\s*", re.I)


def decimal(s):
    return Decimal(s.replace("−", "-"))


def printed_unit(text):
    return re.sub(r"\s+", "", text).replace("℃", "°C").replace("℉", "°F").replace("μ", "µ")


def measurements(text, expected_unit=None):
    for match in READING.finditer(text):
        tail = text[match.end():].lstrip()
        unit = None
        if expected_unit and expected_unit != "1":
            unit = re.match(re.escape(expected_unit) + r"(?![A-Za-zμµ/⁻²³])", tail)
        unit = unit or UNITS.match(tail)
        yield (decimal(match["mean"]), decimal(match["spread"]) if match["spread"] else None,
               printed_unit(unit[0]) if unit else None)


def conditions(scope):
    if isinstance(scope, dict):
        for v in scope.values():
            yield from conditions(v)
    if isinstance(scope, list):
        for v in scope:
            yield from conditions(v)
    if isinstance(scope, str):
        for number, _, unit in measurements(scope):
            if unit:
                yield number, unit


def matches_label(subject, clause):
    return bool(re.search(r"(?<![a-z0-9])" + re.escape(subject) + r"(?![a-z0-9])", clause, re.I))


def aligned_cells(rows):
    # The same row must supply the selected mean and its spread, when taken from one table.
    groups = {}
    for item in rows:
        if "cell" not in item:
            continue
        cell = item["cell"]
        table = item["source"], cell.get("page"), cell.get("table", cell.get("header_line"))
        row = cell.get("row_index", cell.get("row_line"))
        for role in item.get("covers", []):
            groups.setdefault(table, {}).setdefault(role, set()).add(row)
    for table, roles in groups.items():
        if roles.get("value") and roles.get("uncertainty") and roles["value"].isdisjoint(roles["uncertainty"]):
            yield "spread_from_other_row", f"{table[0]}: check the data row for the estimate and uncertainty."


def binding_issues(claim, direct, support):
    """Only block a crossed binding when the source gives a competing, explicit reading."""
    q = claim.get("quantity") or {}
    texts = [r["quote"] for r in support if "cell" not in r]
    all_pairs = {(v, u) for t in texts for v, _, u in measurements(t) if u}
    scoped = set(conditions(claim.get("scope")))
    if not any("cell" in item for item in support):
        for value, unit in sorted(scoped):
            alternatives = {u for v, u in all_pairs if v == value}
            if alternatives and unit not in alternatives:
                yield "scope_unit_mismatch", f"Check {value} {unit}. Cited units at this value: {sorted(alternatives)}."
    if not q:
        return
    yield from aligned_cells(support)
    if any("cell" in r for r in direct) or not re.fullmatch(NUM, q["value"]):
        return
    expected = decimal(q["value"])
    unit = printed_unit(q.get("unit") or "")
    scope_refs = [r["quote"] for r in support if r["role"] == "qualifies"]
    scope_pairs = {(v, u) for t in scope_refs for v, _, u in measurements(t) if u}
    measured = [r["quote"] for r in direct if not r.get("covers") or "value" in r["covers"]]
    if not measured:
        measured = [r["quote"] for r in direct]
    readings = [(s.strip(), list(measurements(s, unit))) for t in measured for s in CLAUSE.split(t) if s.strip()]
    anchors = [(s, items) for s, items in readings if any(v == expected for v, _, _ in items)]
    if not anchors:
        # A quantity taken from a qualifier, or even the SD attached to a different mean.
        if any(d == expected for _, items in readings for _, d, _ in items):
            yield "spread_used_as_estimate", "The selected number follows ±. Verify the reported estimate."
        elif any("value" in r.get("covers", []) for r in direct):
            yield "value_outside_designated_quote", "Check the fragment explicitly assigned to the measurement."
        return
    if unit and UNITS.fullmatch(unit):
        alternatives = {u for _, items in anchors for v, _, u in items if v == expected and u}
        if alternatives and unit not in alternatives:
            yield "value_unit_mismatch", f"Check {q['value']} {unit}. That value has {sorted(alternatives)} in the source."
            return
        if alternatives:
            anchors = [(s, items) for s, items in anchors if any(v == expected and u == unit for v, _, u in items)]
    spread = re.search(rf"(?:±|\+/-)\s*({NUM})", q.get("uncertainty") or "")
    if spread:
        printed = {d for _, items in anchors for v, d, _ in items if v == expected and d is not None}
        if printed and decimal(spread[1]) not in printed:
            yield "spread_not_paired", f"Check the ± term actually printed next to {q['value']}."
    # Competing clauses contain comparable measurements. Preserve common methods separately.
    candidates = [(s, items) for s, items in readings if unit and any(u == unit for _, _, u in items)]
    if len(candidates) < 2:
        return
    subject = claim["subject"]
    labeled = [s for s, _ in candidates if matches_label(subject, s)]
    if labeled:
        anchors = [(s, items) for s, items in anchors if s in labeled]
        if not anchors:
            yield "value_in_other_clause", f"Check {subject} against the clause with {q['value']} {unit}."
            return
    for value, u in sorted(scoped - scope_pairs):
        options = {v for _, items in candidates for v, _, reported in items if reported == u}
        if len(options) > 1 and value in options and not any(
            v == value and reported == u for _, items in anchors for v, _, reported in items
        ):
            yield "condition_in_other_clause", f"{value} {u} is outside the clause with {q['value']} {unit}."
