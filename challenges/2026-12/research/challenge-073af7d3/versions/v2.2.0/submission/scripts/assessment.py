"""Decision checks on observed work IDs. No keyword-to-claim inference."""

from collections import defaultdict
from decimal import Decimal, InvalidOperation
from math import isfinite


def resource_check(proposal, issues):
    """Separate resource units. Quantities and costs must come from the actual constraint scenario."""
    reports = []
    if not isinstance(proposal, dict) or "resource_limits" not in proposal:
        return reports
    limits = proposal["resource_limits"]
    if not isinstance(limits, list) or not limits:
        issues.append("proposal.resource_limits requires a nonempty list")
        return reports
    seen = set()
    for i, item in enumerate(limits):
        try:
            name, unit = item["resource"].strip(), item["unit"].strip()
            cap = Decimal(str(item["cap"]))
            if (
                not name
                or not unit
                or not cap.is_finite()
                or cap < 0
                or not item["items"]
                or (name, unit) in seen
            ):
                raise ValueError()
            total = Decimal(0)
            for label, count, cost in item["items"]:
                amount, each = Decimal(str(count)), Decimal(str(cost))
                if (
                    not str(label).strip()
                    or not amount.is_finite()
                    or not each.is_finite()
                    or amount < 0
                    or each < 0
                ):
                    raise ValueError()
                total += amount * each
            seen.add((name, unit))
            reports.append(
                dict(
                    resource=name,
                    unit=unit,
                    total=str(total),
                    cap=str(cap),
                    remaining=str(cap - total),
                    within_limit=total <= cap,
                )
            )
            if total > cap:
                issues.append(
                    f"proposal: {name} over budget by {total-cap} {unit}; revise or label infeasible"
                )
        except (AttributeError, KeyError, TypeError, ValueError, InvalidOperation):
            issues.append(
                f"proposal.resource_limits[{i}] needs a unique resource, unit, cap, and [label,count,per_unit] items"
            )
    return reports


def matched_evidence(rows, aliases, issues):
    """Report comparable measurements and sign disagreements. Never pool arms."""
    strata = defaultdict(list)
    for r in rows:
        obs = r.get("contrast")
        if obs is None:
            continue
        if (
            not isinstance(obs, dict)
            or not all(
                isinstance(obs.get(k), str) and obs[k].strip() for k in ("setting", "method", "unit")
            )
            or type(obs.get("delta")) not in (int, float)
            or not isfinite(obs["delta"])
        ):
            issues.append(
                r["id"] + " contrast needs setting, method, unit and numeric delta vs comparator"
            )
            continue
        method = aliases.get(obs["method"], obs["method"])
        strata[obs["setting"].strip(), obs["unit"].strip()].append(
            {"id": r["id"], "method": method, "delta": obs["delta"]}
        )
    results = []
    for (setting, unit), observations in strata.items():
        methods = sorted({o["method"] for o in observations})
        opposite = {}
        for m in methods:
            a = [o["id"] for o in observations if o["method"] == m and o["delta"] < 0]
            b = [o["id"] for o in observations if o["method"] == m and o["delta"] > 0]
            if a and b:
                opposite[m] = {"below": a, "above": b}
        results.append(
            dict(
                setting=setting,
                unit=unit,
                observations=observations,
                cross_method=len(methods) > 1,
                opposite=opposite,
            )
        )
    return results


def topic_map(rows, stages, topics, aliases):
    """Track aliases and co-use without asserting a lineage."""
    result = []
    for topic in topics:
        members = [r for r in rows if topic in r["topics"]]
        names = defaultdict(list)
        for r in members:
            for term in r["raw_topics"]:
                if aliases.get(term, term) == topic and r["id"] not in names[term]:
                    names[term].append(r["id"])
        by_year = defaultdict(list)
        for r in members:
            if any(r["id"] in s["ids"] for s in stages):
                by_year[r["year"]].append(r["id"])
        years = sorted(by_year)
        entry = {
            "topic": topic,
            "terms": dict(names),
            "observed_years": years,
            "first_in_period": by_year[years[0]] if years else [],
            "last_in_period": by_year[years[-1]] if years else [],
            "also_tagged": {
                r["id"]: [t for t in r["topics"] if t != topic] for r in members if len(r["topics"]) > 1
            },
        }
        result.append(entry)
    return result


def sign(x, n, y, m):
    delta = y * n - x * m
    return (delta > 0) - (delta < 0) if n and m else None


def pair(left, right, topic):
    x, n = left["counts"][topic], left["n"]
    y, m = right["counts"][topic], right["n"]
    return [x, n, y, m, sign(x, n, y, m)]


def assess_trends(rows, stages, alternatives, trajectories):
    """Use integer numerators for signs. Test nearby boundaries separately from re-dating."""
    unknown = [r for r in rows if not r["year"]]
    all_results = []
    for pos, (left, right) in enumerate(zip(stages, stages[1:])):
        lo, split = left["years"]
        hi = right["years"][1]
        changed = {}
        for offset in (-1, 1):
            cut = split + offset
            if lo <= cut < hi:
                donor = left if offset < 0 else right
                ids = {r["id"] for r in rows if r["year"] == max(split, cut)}
                changed[cut] = [i for i in donor["ids"] if i in ids]
        checks = []
        for entry in trajectories:
            topic = entry["topic"]
            x, n, y, m, base = pair(left, right, topic)
            dated = {
                k: pair(a["stages"][pos], a["stages"][pos + 1], topic) for k, a in alternatives.items()
            }
            cuts = {}
            for cut, moved in changed.items():
                count = (cut - split) * len(moved)
                hit = (cut - split) * sum(topic in r["topics"] for r in rows if r["id"] in moved)
                cuts[str(cut)] = [
                    x + hit,
                    n + count,
                    y - hit,
                    m - count,
                    sign(x + hit, n + count, y - hit, m - count),
                ]
            # Unknown years may fall in either window or neither. For populated
            # windows the extrema are attained by separating hits from non-hits.
            bounds = None
            if unknown and n and m:
                yes = sum(topic in r["topics"] for r in unknown)
                no = len(unknown) - yes
                low = y / (m + no) - (x + yes) / (n + yes)
                high = (y + yes) / (m + yes) - x / (n + no)
                bounds = dict(
                    delta_share=[round(low, 6), round(high, 6)],
                    signs=[sign(x + yes, n + yes, y, m + no), sign(x, n + no, y + yes, m + yes)],
                )
            warnings = []
            if not n or not m:
                warnings.append("empty_window")
            if entry["comparisons"][pos]["influential"]:
                warnings.append("one_work")
            if any(v[-1] != base for v in dated.values()):
                warnings.append("date_basis")
            if any(v[-1] != base for v in cuts.values()):
                warnings.append("boundary")
            if bounds and any(s != base for s in bounds["signs"]):
                warnings.append("undated")
            if (x == 0) != (y == 0) and n and m:
                period = right if y else left
                years_seen = {
                    r["year"] for r in rows if topic in r["topics"] and r["id"] in period["ids"]
                }
                if len(years_seen) < 2:
                    warnings.append("single_year_only")
            checks.append(
                dict(
                    topic=topic,
                    observed=[x, n, y, m, base],
                    by_date=dated,
                    by_cut=cuts,
                    undated_bounds=bounds,
                    cautions=warnings,
                )
            )
        all_results.append(
            dict(
                windows=[left["years"], right["years"]],
                moved_by_cut={str(k): v for k, v in changed.items()},
                checks=checks,
            )
        )
    return all_results


def screen_gaps(gaps, rows, issues):
    """Test a proposed absence against all records, including undated work and exclusions."""
    row_ids = {r["id"] for r in rows}
    out = []
    for j, g in enumerate(gaps):
        if not isinstance(g, dict):
            continue
        keys = g.get("criteria")
        codes = g.get("checks")
        if keys is None and codes is None:
            continue
        if not (
            isinstance(keys, list)
            and keys
            and all(isinstance(k, str) and k.strip() for k in keys)
            and len(set(keys)) == len(keys)
            and isinstance(codes, dict)
        ):
            issues.append(f"gaps[{j}] needs distinct criteria and a record-to-code checks object")
            continue
        if set(codes) - row_ids:
            issues.append(f"gaps[{j}] unknown IDs in checks")
        matches, unknown, rejected, duplicates = [], [], {}, {}
        for r in rows:
            i = r["id"]
            if r["decision"] == "duplicate":
                duplicates[i] = r.get("of")
                continue
            code = codes.get(i)
            if code is not None and (
                not isinstance(code, str) or len(code) != len(keys) or any(c not in "+-?" for c in code)
            ):
                issues.append(f"gaps[{j}] invalid condition code for {i}")
                code = None
            if not code or not r["evidence"] or r["decision"] in ("review", "missing"):
                unknown.append(i)
            elif "-" in code:
                rejected[i] = [k for k, c in zip(keys, code) if c == "-"]
            elif "?" in code:
                unknown.append(i)
            else:
                matches.append(i)
        state = (
            "counterexample"
            if matches
            else "unresolved" if unknown or not rejected else "none_match_in_scope"
        )
        if matches and g.get("assert_absence"):
            issues.append(f"gaps[{j}] withdraw absence; counterexamples {matches}")
        if state == "unresolved" and g.get("assert_absence"):
            issues.append(f"gaps[{j}] incomplete coverage; inspect {unknown}")
        out.append(
            dict(
                gap_index=j,
                verdict=state,
                counterexamples=matches,
                unresolved=unknown,
                failed_conditions=rejected,
                duplicates=duplicates,
                anchors={
                    r["id"]: [q["locator"] for q in r["evidence"]] for r in rows if r["id"] in matches
                },
            )
        )
    return out
