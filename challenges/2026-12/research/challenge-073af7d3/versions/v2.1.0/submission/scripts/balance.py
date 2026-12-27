"""Separate incomplete calendar years from changes in the mix of contributing sources."""

from collections import defaultdict
from datetime import date
from fractions import Fraction

from material import escape

LABEL = {1: "上升", 0: "持平", -1: "下降", None: "不可比较"}


def design(case, rows, locs):
    """Read declared dates and windows, never infer completeness from latest publication."""
    chosen = {}
    basis = case.get("basis")
    if isinstance(basis, str) and any(basis in r["dates"] for r in rows):
        chosen["basis"] = [basis]
    intervals = case.get("windows")
    if (
        isinstance(intervals, list)
        and intervals
        and all(
            isinstance(p, list) and len(p) == 2 and all(isinstance(v, int) for v in p)
            for p in intervals
        )
    ):
        chosen.update(windows=intervals, range=[intervals[0][0], intervals[-1][1]])
    coverage = case.get("coverage")
    if isinstance(coverage, dict) and set(coverage).intersection({"start", "end", "incomplete_years"}):
        chosen["coverage"] = {
            k: coverage[k] for k in ("start", "end", "incomplete_years") if k in coverage
        }
    if "stratum" in case and isinstance(case["stratum"], str):
        chosen["stratum"] = case["stratum"]
    else:
        for key in ("archive", "database", "source_group", "channel"):
            vals = [group(r, locs, key)[0] for r in rows]
            seen = [x for x in vals if x]
            if len(seen) > len(set(seen)) >= 2:
                chosen["stratum"] = key
                break
    return chosen


def group(row, locs, key):
    loc, rec, sloc, source = locs[row["id"]]
    for prefix, fields in ((loc, rec), (sloc, source)):
        x = fields.get(key)
        if type(x) in (str, int) and str(x).strip():
            return str(x).strip(), prefix + "/" + escape(key)
    return None, None


def omitted_years(years, coverage):
    def boundary(value, start):
        if value is None:
            return None
        if len(str(value)) == 4:
            return date(int(value), 1, 1) if start else date(int(value), 12, 31)
        return date.fromisoformat(str(value))

    start = boundary(coverage.get("start"), True)
    end = boundary(coverage.get("end"), False)
    if start and end and start > end:
        raise ValueError("coverage.start after coverage.end")
    omitted = {int(y) for y in coverage.get("incomplete_years", [])}
    return sorted(
        y
        for y in years
        if y in omitted or (start and date(y, 1, 1) < start) or (end and date(y, 12, 31) > end)
    )


def censor(annual, stages, omitted):
    for cell in annual:
        y = cell["year"]
        if y in omitted:
            cell["complete_year"] = False
        if y in omitted or y - 1 in omitted:
            cell["growth"] = None
            cell["delta"] = None
    for stage in stages:
        lo, hi = stage["years"]
        if any(lo <= y <= hi for y in omitted):
            stage["rate_per_year"] = None
            stage["incomplete_years"] = [y for y in omitted if lo <= y <= hi]


def sign(a, b):
    return None if a is None or b is None else (b > a) - (b < a)


def decimal(x):
    return round(float(x), 6) if x is not None else None


def cell(rows, topic):
    n = len(rows)
    count = sum(topic in r["topics"] for r in rows)
    return [count, n], Fraction(count, n) if n else None


def fmt(pair):
    return "→".join(f"{x}/{n}" if n else "空窗" for x, n in pair)


def ratio_change(counts):
    """Keep zero numerators. A zero denominator has no prevalence or direction."""
    values = [Fraction(a, b) if b else None for a, b in counts]
    delta = sign(*values)
    display = "→".join(f"{a}/{b}" if b else "未定义" for a, b in counts)
    return {
        "counts": counts,
        "share": [decimal(x) for x in values],
        "direction": delta,
        "text": f"{display}（{LABEL[delta]}）",
    }


def source_comparison(topic, strata, totals):
    """Two independent denominators: all included works vs works from this source."""
    details = {}
    for name, pair in strata.items():
        weight = ratio_change([[group[1], total[1]] for group, total in zip(pair, totals)])
        internal = ratio_change(pair)
        phrase = f"{name}的样本权重 {weight['text']}，库内{topic}份额 {internal['text']}。"
        details[name] = dict(sample_weight=weight, within_source=internal, statement=phrase)
    return details


def compare(pair, topic, source_key, unknown):
    """Use the same set of sources in both windows. Removal never silently changes the target."""
    full = [cell(g, topic) for g in pair]
    counts = [c for c, _ in full]
    values = [s for _, s in full]
    raw = sign(*values)
    result = {"work_counts": counts, "direction": raw}
    line = f"{topic} {fmt(counts)}，{LABEL[raw]}"
    changed = []
    effects = {}
    for i, rows in enumerate(pair):
        x, n = counts[i]
        for row in rows:
            new = list(values)
            new[i] = Fraction(x - int(topic in row["topics"]), n - 1) if n > 1 else None
            if sign(*new) != raw:
                changed.append(row["id"])
                effects.setdefault(LABEL[sign(*new)], []).append(row["id"])
    result["influential"] = changed
    if changed:
        line += "。合计占比逐篇复算，" + "，".join(
            "单独删除 " + "、".join(ids[:5]) + " 时" + state for state, ids in effects.items()
        )
    if unknown and raw is not None:
        (x, n), (y, m) = counts
        hit = sum(topic in r["topics"] for r in unknown)
        miss = len(unknown) - hit
        low = Fraction(y, m + miss) - Fraction(x + hit, n + hit)
        high = Fraction(y + hit, m + hit) - Fraction(x, n + miss)
        result["undated_bounds"] = [decimal(low), decimal(high)]
        outcome = "方向可能改变" if sign(0, low) != raw or sign(0, high) != raw else "方向不变"
        line += (
            f"。将未定年工作分配至任一窗或窗外，合计占比差范围为 "
            f"{float(100*low):+.2f} 至 {float(100*high):+.2f} 个百分点，{outcome}"
        )
    if not source_key:
        return result, line

    groups = [defaultdict(list), defaultdict(list)]
    for i, rows in enumerate(pair):
        for r in rows:
            if r.get("source_group"):
                groups[i][r["source_group"]].append(r)
    common = sorted(set(groups[0]) & set(groups[1]))
    levels = sorted(set(groups[0]) | set(groups[1]))
    strata = {s: [cell(g.get(s, []), topic)[0] for g in groups] for s in levels}
    breakdown = source_comparison(topic, strata, counts)
    result.update(by_source=strata, source_breakdown=breakdown, common=common, equal_weight=None)
    if levels:
        line += "。" + "".join(breakdown[s]["statement"] for s in levels[:5]).rstrip("。")
        if len(levels) > 5:
            line += "。其余来源见 source_breakdown"
    if not common:
        return result, line + "。两窗无共同来源，不能比较固定来源构成下的方向"
    common_counts = [cell([r for s in common for r in g[s]], topic) for g in groups]
    equal = [sum(Fraction(*strata[s][i]) for s in common) / len(common) for i in (0, 1)]
    balanced = sign(*equal)
    supported = sign(*[s for _, s in common_counts])
    lost = []
    changed = []
    for s in common:
        for i, g in enumerate(groups):
            hit, n = strata[s][i]
            if n == 1:
                lost.append(g[s][0]["id"])
                continue
            for r in g[s]:
                new = list(equal)
                new[i] += (Fraction(hit - int(topic in r["topics"]), n - 1) - Fraction(hit, n)) / len(
                    common
                )
                if sign(*new) != balanced:
                    changed.append(r["id"])
    result.update(
        common_counts=[c for c, _ in common_counts],
        common_direction=supported,
        equal_weight=[decimal(x) for x in equal],
        equal_direction=balanced,
        support_lost_if_removed=lost,
        equal_influential=changed,
    )
    # On common support, expand Δ(sum weight × share) exactly around the two midpoints.
    mix = within = Fraction(0)
    for s in common:
        p, q = (Fraction(*v) for v in strata[s])
        a, b = (Fraction(strata[s][i][1], common_counts[i][0][1]) for i in (0, 1))
        mix += (b - a) * (p + q) / 2
        within += (q - p) * (a + b) / 2
    result["common_delta_pp"] = {
        "mix": decimal(100 * mix),
        "within": decimal(100 * within),
        "total": decimal(100 * (mix + within)),
    }
    if len(common) != len(levels) or any(c != counts[i] for i, (c, _) in enumerate(common_counts)):
        line += f"。限两窗共同来源 {fmt(result['common_counts'])}"
    line += f"。共同来源等权 {float(equal[0]):.2%}→{float(equal[1]):.2%}，{LABEL[balanced]}"
    if len(common) > 1:
        line += f"。共同来源内合计份额变化 {float((mix+within)*100):+.2f} 个百分点，其中收录构成项 {float(100*mix):+.2f}，来源内变化项 {float(100*within):+.2f}"
    if balanced != raw:
        line += "。方向随取样构成而变，趋势不稳健"
    if lost or changed:
        line += "。等权逐篇复算，" + "，".join(
            x
            for x in (
                "单独删除 " + "、".join(lost[:5]) + " 会失去共同来源" if lost else "",
                "单独删除 " + "、".join(changed[:5]) + " 可改变等权方向" if changed else "",
            )
            if x
        )
    return result, line


def comparison(d, rows, locs, topics, annual, stages, alternatives, issues):
    coverage = d.get("coverage") or {}
    key = d.get("stratum")
    if not coverage and not key:
        return {}, []
    if key:
        for r in rows:
            r["source_group"], r["group_locator"] = group(r, locs, key)
        if rows and not any(r["source_group"] for r in rows):
            issues.append(f"no source field {key}; inspect stratum")
    excluded = omitted_years([c["year"] for c in annual], coverage)
    censor(annual, stages, excluded)
    for other in alternatives.values():
        censor(other["annual"], other["stages"], excluded)
    result = dict(
        coverage=coverage,
        omitted_years=excluded,
        stratum=key,
        windows=[],
        comparisons=[],
        source_summary=[],
    )
    restricted = []
    for s in stages:
        a, b = s["years"]
        years = [y for y in range(a, b + 1) if y not in excluded]
        cohort = [r for r in rows if r["year"] in years]
        restricted.append(cohort)
        item = dict(
            years=years,
            ids=[r["id"] for r in cohort],
            n=len(cohort),
            rate_per_year=decimal(Fraction(len(cohort), len(years))) if years else None,
        )
        if key:
            item["unassigned"] = [r["id"] for r in cohort if not r.get("source_group")]
        result["windows"].append(item)
    notes = []
    if excluded:
        notes.append(
            "、".join(map(str, excluded[:8]))
            + " 年覆盖不全，仅列观测数及样本占比，不作同比。以下比较限完整年度"
        )
    elif not coverage:
        notes.append("未声明收录起止，按给定窗口作样本内比较")
    if any(w.get("unassigned") for w in result["windows"]):
        notes.append("来源不明项保留在汇总分母，未加入来源等权比较")
    labels = sorted(topics, key=lambda t: t != d.get("focus"))
    undated = [r for r in rows if not r["year"]]
    for i in range(1, len(stages)):
        pair = restricted[i - 1 : i + 1]
        group_stats = {}
        lo1, hi1 = stages[i - 1]["years"]
        lo2, hi2 = stages[i]["years"]
        prefix = f"{lo1}–{hi1} 对 {lo2}–{hi2}" if len(stages) > 2 else ""
        for t in labels:
            record, note = compare(pair, t, key, undated)
            if excluded:
                ids = [set(s["ids"]) for s in stages[i - 1 : i + 1]]
                untrimmed = [[r for r in rows if r["id"] in keys] for keys in ids]
                original, _ = compare(untrimmed, t, key, [])
                record["including_partial"] = {
                    k: original[k]
                    for k in ("work_counts", "direction", "common", "equal_weight", "equal_direction")
                    if k in original
                }
                if original["work_counts"] != record["work_counts"]:
                    note += "。计入不完整年后为 " + fmt(original["work_counts"])
                    if original.get("equal_weight") and original["common"] == record["common"]:
                        note += "，等权 " + "→".join(f"{x:.2%}" for x in original["equal_weight"])
            group_stats[t] = record
            if key and (d.get("focus") not in labels or t == d["focus"]):
                report = "".join(v["statement"] for v in record["source_breakdown"].values())
                if report:
                    result["source_summary"].append((prefix + " " if prefix else "") + report)
            if len(notes) < 7 and (d.get("focus") not in labels or t == d["focus"]):
                notes.append((prefix + " " if prefix else "") + note)
        result["comparisons"].append(dict(from_index=i - 1, to_index=i, topics=group_stats))
    return result, notes
