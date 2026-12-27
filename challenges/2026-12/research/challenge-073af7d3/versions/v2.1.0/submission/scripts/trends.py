"""One work, one count per time basis. Full counting within each topic."""

import re
from collections import Counter
from material import year, compact, proof, passages, doi
from balance import comparison
from assessment import assess_trends, screen_gaps, topic_map, matched_evidence, resource_check


def table(rows, periods, topics):
    out = []
    previous = None
    for a, b in periods:
        group = [r for r in rows if r["year"] and a <= r["year"] <= b]
        ids = [r["id"] for r in group]
        n = len(group)
        counts = Counter(t for r in group for t in r["topics"])
        cell = dict(
            n=n,
            ids=ids,
            counts={k: counts[k] for k in topics},
            share={k: round(counts[k] / n, 6) if n else None for k in topics},
            delta=n - previous if previous is not None else None,
            growth=round(n / previous - 1, 6) if previous else None,
        )
        if a == b:
            cell["year"] = a
        else:
            cell["years"] = [a, b]
            cell["rate_per_year"] = round(n / (b - a + 1), 6)
        out.append(cell)
        previous = n
    return out


def representative(group):
    # Cover new topics first, then documented roles. Ties: earliest dated work and stable ID.
    chosen = []
    remaining = set(t for r in group for t in r["topics"])
    while remaining:
        pick = min(
            group,
            key=lambda r: (
                -len(remaining.intersection(r["topics"])),
                not r.get("role"),
                r["year"],
                r["id"],
            ),
        )
        gain = sorted(remaining.intersection(pick["topics"]))
        chosen.append(
            dict(
                id=pick["id"],
                author=pick.get("author"),
                title=pick.get("title"),
                year=pick["year"],
                covers=gain,
                reason=pick.get("role") or pick["fact"],
                evidence=pick["evidence"],
            )
        )
        remaining.difference_update(gain)
    for r in group:
        if r.get("pin") and r["id"] not in {s["id"] for s in chosen}:
            chosen.append(
                dict(
                    id=r["id"],
                    author=r.get("author"),
                    title=r.get("title"),
                    year=r["year"],
                    covers=r["topics"],
                    reason=r.get("role") or r["fact"],
                    evidence=r["evidence"],
                )
            )
    return chosen


def evidence(d, docs, locs, initial, issues):
    index = {x["id"]: x for x in initial}
    seen = {}
    rows = []
    basis = d["basis"]
    if not isinstance(basis, list) or not basis:
        raise ValueError("basis must be a nonempty ordered list of date fields")
    edits = {str(u["id"]): u for u in d["rows"]}
    for u in d["rows"]:
        rid = str(u["id"])
        if rid in seen or rid not in index:
            raise ValueError("unknown/repeated id " + rid)
        r = seen[rid] = {**index[rid], **u, "id": rid}
        rows.append(r)
        original = index[rid]
        if original["file"] != r["file"] and not r.get("source_note"):
            issues.append(rid + " explain changed file with source_note")
        if r.get("doi") != original["doi"] and original["doi"]:
            issues.append(rid + " changed identifier, inspect")
        dates = r["dates"] = dict(r["dates"])
        if dates != original["dates"] and not r.get("date_note"):
            issues.append(rid + " cite correction in date_note")
        r["date_locators"] = {
            key: origin
            for key, origin in original.get("date_locators", {}).items()
            if year(dates.get(key)) == year(original["dates"].get(key))
        }
        if original.get("source_ambiguity") and not r.get("source_note"):
            issues.append(rid + " ambiguous source_id: check original source table")
        for key, other_id in r.get("date_from", {}).items():
            target = str(other_id)
            donor = index.get(target, {})
            item = edits.get(target, {})
            other_year = donor.get("dates", {}).get(key)
            if (
                item.get("decision") != "duplicate"
                or str(item.get("of")) != rid
                or not other_year
                or not r.get("date_note")
            ):
                issues.append(rid + " date_from needs date_note and direct duplicate carrying " + key)
                continue
            dates[key] = other_year
            r["date_locators"][key] = donor["date_locators"][key]
        if any(year(v) is None for v in dates.values() if v is not None):
            issues.append(rid + " invalid date")
        used = next((k for k in basis if year(dates.get(k))), None)
        r.update(year=year(dates.get(used)), year_basis=used, record_locator=locs[rid][0])
        if not r["reason"] or r["decision"] not in {
            "include",
            "exclude",
            "duplicate",
            "review",
            "missing",
        }:
            issues.append(rid + " screening unresolved")
        if r["decision"] in ("missing", "review"):
            issues.append(rid + " " + r["decision"])
        qs = r.pop("quote", "")
        quotes = qs if isinstance(qs, list) else ([qs] if qs else [])
        hits = [proof(q, r, docs, locs) for q in quotes]
        r["evidence"] = [h for h in hits if h]
        if None in hits or (not hits and r["decision"] in ("include", "exclude")):
            issues.append(rid + " unverified quote")
        if r["decision"] == "include" and (not r["fact"] or not r["topics"]):
            issues.append(rid + " missing fact/topics")
        if r["decision"] == "include" and (
            not r["evidence"]
            or not r["fact"]
            or not r["topics"]
            or (original.get("source_ambiguity") and not r.get("source_note"))
            or (original["file"] != r["file"] and not r.get("source_note"))
        ):
            r["requested_decision"] = "include"
            r["decision"] = "review"
        if not isinstance(r["topics"], list):
            raise ValueError(rid + " topics must be an array")
        r["raw_topics"] = r["topics"]
        r["topics"] = list(dict.fromkeys(d.get("aliases", {}).get(t, t) for t in r["topics"]))
    missing = sorted(set(index) - set(seen))
    if missing:
        issues.append("missing rows " + str(missing[:20]))
    identities, source_ids = {}, {}
    for r in rows:
        rid = r["id"]
        if r["decision"] == "duplicate":
            other = seen.get(str(r.get("of", "")))
            if not other or other["decision"] not in ("include", "exclude"):
                issues.append(rid + " unresolved duplicate target")
            elif (
                r["doi"]
                and other["doi"]
                and doi(r["doi"]) != doi(other["doi"])
                and not r.get("version_note")
            ):
                issues.append(rid + " explain version link")
        if r["decision"] != "include":
            continue
        if (
            r.get("same_title") in seen
            and seen[r["same_title"]]["decision"] == "include"
            and not r.get("version_note")
            and doi(r["doi"]) != doi(seen[r["same_title"]]["doi"])
        ):
            issues.append(rid + " same title: resolve version with " + r["same_title"])
            r["decision"] = "review"
            continue
        ident = doi(r["doi"])
        if not re.fullmatch(r"10\.\d{4,9}/\S+", ident):
            ident = ""
        if ident and ident in identities:
            issues.append(rid + " duplicate DOI with " + identities[ident] + ", quarantined")
            r["decision"] = "review"
            continue
        linked = index[rid].get("source_locator")
        rec = locs[rid][1]
        if not linked and rec.get("source_id") not in (None, ""):
            linked = ("source_id", str(rec["source_id"]))
        if not linked and r.get("source_id") is not None and r["file"] in docs:
            linked = (str(r["source_id"]), r["file"])
        if linked and linked in source_ids and not r.get("version_note"):
            issues.append(
                rid
                + " same source as "
                + source_ids[linked]
                + ": mark duplicate or explain separate work in version_note"
            )
            r["decision"] = "review"
            continue
        if ident:
            identities[ident] = rid
        if linked:
            source_ids[linked] = rid
    for r in rows:
        if r["decision"] == "duplicate":
            target = seen.get(str(r.get("of")), {})
            if target and target.get("decision") not in ("include", "exclude"):
                issues.append(r["id"] + " duplicate target was not resolved")
    return rows


def search(rows, queries, docs, locs):
    """Each query is AND over groups, OR within a group. A hit is only a lead."""
    out = []
    for groups in queries:
        if (
            not isinstance(groups, list)
            or not groups
            or not all(
                isinstance(g, list) and g and all(isinstance(x, str) and compact(x) for x in g)
                for g in groups
            )
        ):
            raise ValueError('queries must be [[["alias","synonym"],["condition"]]]')
        hit, unavailable = [], []
        for r in rows:
            text = " ".join(compact(s) for _, s in passages(r, docs, locs)).casefold()
            if not text:
                unavailable.append(r["id"])
            elif all(any(compact(t).casefold() in text for t in group) for group in groups):
                hit.append(r["id"])
        out.append(dict(and_of_or=groups, unit="record", hits=hit, unavailable=unavailable))
    return out


def narrative_checks(d, stages, issues):
    """Narrow diagnostics for explicit denominators. Not a semantic entailment check."""
    answer = str(d.get("synthesis", ""))
    if len(stages) == 2:
        for label, s in zip(("前窗|早期窗口", "后窗|后期窗口"), stages):
            pattern = r"(?:" + label + r")(?:口)?\s*(?:共|有|纳入|计)?\s*(\d+)\s*(?:项|篇|条)"
            for match in re.finditer(pattern, answer):
                if int(match[1]) != s["n"]:
                    issues.append("synthesis: " + match[0] + " vs " + str(s["n"]) + " " + str(s["ids"]))
    for text in [answer] + [
        str(c.get("claim", ""))
        for k in ("evolution", "gaps")
        for c in d.get(k, [])
        if isinstance(c, dict)
    ]:
        for m in re.finditer(
            r"全球首创|全球首次|全领域空白|普遍优于|普遍改善|世界首个|尚无任何研究|no studies exist|universally superior",
            text,
            re.I,
        ):
            prior = text[max(m.start() - 16, 0) : m.start()]
            if not re.search(r"未|不|无从|无法|难以|并非|没有|避免|cannot|not", prior, re.I):
                issues.append("scope: qualify unsupported generalization " + m[0])


def analyze(d, docs, locs, initial):
    issues = ["unknown row id " + str(k) for k in d.get("unmatched_rows", [])]
    rows = evidence(d, docs, locs, initial, issues)
    included = [r for r in rows if r["decision"] == "include"]
    if d.get("compact"):
        # Work from the current screening result, not numbers embedded in editable prose.
        d = dict(d, gaps=[dict(g) if isinstance(g, dict) else g for g in d.get("gaps", [])])
        n_raw = len(initial)
        unique = n_raw - sum(r["decision"] == "duplicate" for r in rows)
        scope = f"本批 {n_raw} 条候选，去重后 {unique} 条，纳入 {len(included)} 项。范围及排除条件见 protocol 和逐条证据。"
        for i, g in enumerate(d["gaps"]):
            if not isinstance(g, dict):
                continue
            if not g.get("scope"):
                g["scope"] = scope
                continue
            text = str(g["scope"])
            for match in re.finditer(
                r"(?:全样本|本批|本资料|全部|本案|本语料)(?:共|含|有)?\s*(\d+)\s*(?:条|份|项)\s*原始记录",
                text,
            ):
                if int(match[1]) != n_raw:
                    issues.append(
                        f"gaps[{i}].scope conflicts with screening. Recheck scope or set to null. {scope}"
                    )
    years = [r["year"] for r in included if r["year"]]
    if not years:
        issues.append("no dated included works")
    limits = d.get("range") or ([min(years), max(years)] if years else None)
    periods = []
    if limits:
        a, b = limits
        if not year(a) or not year(b) or b < a or b - a > 500:
            raise ValueError("invalid time range or over 501 years")
        periods = [(i, i) for i in range(a, b + 1)]
    windows = d.get("windows") or ([limits] if limits else [])
    if [n for l, h in windows for n in range(l, h + 1) if 1000 <= l <= h <= 2100] != [
        a for a, b in periods
    ]:
        raise ValueError("windows must partition range without overlap")
    topics = sorted(set(t for r in included for t in r["topics"]))
    annual = table(included, periods, topics)

    def stage_table(items):
        result = table(items, windows, topics)
        for s, (l, h) in zip(result, windows):
            s["years"] = [l, h]
            s["rate_per_year"] = round(s["n"] / (h - l + 1), 6)
            s.pop("growth", None)
            s.pop("delta", None)
        return result

    stages = stage_table(included)
    conflict_ids = {
        str(rid) for c in d.get("conflicts", []) if isinstance(c, dict) for rid in (c.get("ids") or [])
    }

    def representative_set(ids):
        return representative(
            [dict(r, pin=True) if r["id"] in conflict_ids else r for r in included if r["id"] in ids]
        )

    reps = [
        dict(
            years=s["years"],
            candidates=s["ids"],
            works=representative_set(s["ids"]),
        )
        for s in stages
    ]
    alternatives = {}
    for k in sorted(set(k for r in included for k in r["dates"])):
        moved = [
            dict(id=r["id"], main=r["year"], alternative=year(r["dates"].get(k)))
            for r in included
            if r["year"] != year(r["dates"].get(k))
        ]
        if moved:
            other = [{**r, "year": year(r["dates"].get(k))} for r in included]
            alternatives[k] = dict(
                changes=moved,
                annual=table(other, periods, topics),
                stages=stage_table(other),
                missing=[r["id"] for r in other if not r["year"]],
                outside=[r["id"] for r in other if r["year"] and (r["year"], r["year"]) not in periods],
            )
    evolution = []
    for t in topics:
        ids = [[r["id"] for r in included if r["id"] in s["ids"] and t in r["topics"]] for s in stages]
        seq = [s["share"][t] for s in stages]
        change = []
        for j in range(1, len(stages)):
            left, right = stages[j - 1 : j + 1]

            def sign(x, y, n, m):
                z = y * n - x * m
                return (z > 0) - (z < 0) if n and m else None

            x, y = left["counts"][t], right["counts"][t]
            n, m = left["n"], right["n"]
            direction = sign(x, y, n, m)
            # Test removal of every work, grouped into the four possible membership classes.
            signs = set()
            influential = []
            for side, term_ids, s in ((0, set(ids[j - 1]), left), (1, set(ids[j]), right)):
                for rid in s["ids"]:
                    hit = int(rid in term_ids)
                    alt = sign(x - hit, y, n - 1, m) if side == 0 else sign(x, y - hit, n, m - 1)
                    signs.add(alt)
                    if alt != direction:
                        influential.append(dict(id=rid, after=alt))
            change.append(
                dict(
                    to=right["years"],
                    direction=direction,
                    one_removal_stable=bool(direction) and signs == {direction},
                    possible_directions=sorted(signs, key=str),
                    influential=influential,
                )
            )
        evolution.append(dict(topic=t, ids_by_stage=ids, shares=seq, comparisons=change))
    tests = assess_trends(included, stages, alternatives, evolution)
    balance, decision_notes = comparison(
        d, included, locs, topics, annual, stages, alternatives, issues
    )
    limits_text = d.get("uncertainty")
    if (
        balance.get("source_summary")
        and isinstance(limits_text, list)
        and all(isinstance(v, str) for v in limits_text)
    ):
        limits_text = limits_text + [
            "样本权重以该窗全部工作为分母，库内主题份额以该库当窗工作为分母，两者可以反向变化。分母为零时不判趋势。"
        ]
    if balance.get("omitted_years"):
        for rep, full in zip(reps, balance["windows"]):
            ids = set(full["ids"])
            rep["incomplete_ids"] = [key for key in rep["candidates"] if key not in ids]
            rep["candidates"] = full["ids"]
            rep["works"] = representative_set(ids)
    assessed_gaps = screen_gaps(d.get("gaps", []), rows, issues)
    matches = matched_evidence(included, d.get("aliases", {}), issues)
    checked = {r["id"] for r in rows if r["evidence"]}
    narrative_checks(d, stages, issues)
    # Present computed comparisons before writing interpretive prose.
    contrasts = []
    for entry in evolution:
        for j, comp in enumerate(entry["comparisons"]):
            left, right = stages[j : j + 2]
            t = entry["topic"]
            x, y = left["counts"][t], right["counts"][t]
            direction = {-1: "下降", 0: "持平", 1: "上升", None: "无法比较"}[comp["direction"]]
            changes = [a["id"] for a in comp["influential"]]
            if comp["direction"] is None:
                robustness = "空窗，不判方向"
            elif changes:
                robustness = "删去其中一项后方向改变或无法判断 " + ", ".join(changes[:20])
            else:
                robustness = "任删一项方向不变"
            sensitivity = next(r for r in tests[j]["checks"] if r["topic"] == t)
            flags = []
            for basis, (a, n, b, m, s) in sensitivity["by_date"].items():
                if s != comp["direction"]:
                    flags.append(f"{basis} 口径 {a}/{n}→{b}/{m}，方向改变或可比性变化")
            if "boundary" in sensitivity["cautions"]:
                flags.append("移动分界一年会改变方向或可比性")
            if "undated" in sensitivity["cautions"]:
                flags.append("未定年工作分配可改变方向")
            if "single_year_only" in sensitivity["cautions"]:
                flags.append("仅见于一个年份，不判持续演化")
            tail = "，" + "，".join(flags) if flags else ""
            contrasts.append(
                f"{t} {left['years']} {x}/{left['n']} → {right['years']} {y}/{right['n']}，{direction}，{robustness}{tail}"
            )
    narrative = str(d.get("synthesis", "")) + " " + str(d.get("uncertainty", ""))
    if any(c["one_removal_stable"] for t in evolution for c in t["comparisons"]):
        if re.search(
            r"(?:删去?|移除|去掉)任一.{0,12}(?:即|就|均|都).{0,9}(?:改变|翻转|消失|即无|反转)",
            narrative,
        ):
            issues.append(
                "check universal deletion claim against contrasts; name affected topic and ID"
            )
        if not any(c["influential"] for t in evolution for c in t["comparisons"]) and re.search(
            r"(?:方向对单篇删除不稳健|删去?一篇即.{0,5}(?:翻转|改变))", narrative
        ):
            issues.append(
                "no single deletion changes direction; distinguish small sample from sign instability"
            )

    # Keep interpretive notes separate from numbers computed on the final membership.
    brief = []
    for pos, s in enumerate(stages):
        lo, hi = s["years"]
        if s["rate_per_year"] is None:
            full = balance["windows"][pos]
            brief.append(
                f"{lo}–{hi} 观测 {s['n']} 项，完整年度 {len(full['years'])} 年共 {full['n']} 项"
            )
        else:
            brief.append(f"{lo}–{hi} 共 {s['n']} 项，年均 {s['rate_per_year']:.3g} 项")
    for cell in [v for v in matches if v["cross_method"] or v["opposite"]][:4]:
        rel = "同一设置的跨方法观察" if cell["cross_method"] else "同方法方向相反"
        numbers = "、".join(f"{v['id']} {v['delta']:+g}" for v in cell["observations"][:8])
        brief.append(f"{cell['setting']} {rel}（{cell['unit']}）{numbers}")
    shift = {}
    for k, val in alternatives.items():
        pairs = list(zip(stages, val["stages"]))
        shift[k] = [s["years"] for s, z in pairs if set(s["ids"]) != set(z["ids"])]
        if val["changes"] and stages:
            message = "窗口成员变化" if shift[k] else "窗口成员不变"
            brief.append(f"改按 {k} 有 {len(val['changes'])} 项日期或可用性变化，{message}")
            if not shift[k]:
                text = str(d.get("synthesis", "")) + " " + str(d.get("uncertainty", ""))
                if (
                    re.search(r"(?:窗口成员|窗口构成|分期归属)(?:发生|有|会|均)?(?:变化|改变)", text)
                    and len(alternatives) == 1
                ):
                    issues.append(f"{k} did not change stage membership; check wording")
    for test in assessed_gaps:
        if test["counterexamples"]:
            brief.append(
                f"第 {test['gap_index']+1} 个缺证假设有满足条件的工作 {', '.join(test['counterexamples'])}，不得断言该条件下无研究"
            )
        elif test["unresolved"]:
            brief.append(
                f"第 {test['gap_index']+1} 项缺证核查有 {len(test['unresolved'])} 条未完整编码或条件未知"
            )
    intro = d.get("synthesis")
    if isinstance(intro, str) and intro.strip() and d.get("append_stats", True) and brief:
        stats = "。".join(brief) + "。"
        if decision_notes:
            stats += "\n" + "。\n".join(decision_notes) + "。"
        elif contrasts:
            stats += "\n" + "\n".join(contrasts[:12])
            if len(contrasts) > 12:
                stats += "\n其余比较见完整轨迹表。"
        intro = intro.rstrip() + "\n\n样本内复算\n" + stats

    def cite(ids):
        wanted = set(ids)
        return {r["id"]: [v["locator"] for v in r["evidence"]] for r in rows if r["id"] in wanted}

    links = []
    for k in ("question", "protocol", "synthesis", "uncertainty", "changes", "evolution", "gaps"):
        if not d.get(k):
            issues.append("missing " + k)
    for k in ("evolution", "gaps", "conflicts", "findings"):
        for c in d.get(k, []):
            if (
                not isinstance(c, dict)
                or not c.get("claim")
                or not c.get("ids")
                or set(c["ids"]) - checked
            ):
                issues.append(k + " needs claim and ids with verified evidence")
                continue
            links.append(dict(kind=k, claim=c["claim"], evidence=cite(c["ids"])))
            if k == "findings" and c.get("counter_ids"):
                if set(c["counter_ids"]) - checked:
                    issues.append("findings: verify opposing evidence IDs")
                links[-1]["against"] = cite(c["counter_ids"])
            if k == "conflicts" and any(
                r["decision"] == "duplicate" and r["id"] in c["ids"] for r in rows
            ):
                issues.append("conflict includes duplicate, compare versions separately")
            if k == "gaps" and not all(c.get(a) for a in ("scope", "against", "test")):
                issues.append("gap needs scope, against, test")
            if k == "conflicts" and (len(set(c["ids"])) < 2 or not c.get("resolution")):
                issues.append("conflict needs two sources and resolution")
    if len([s for s in stages if s["n"]]) < 2:
        issues.append("fewer than two populated stages; describe only observed works")
    if len(windows) < 2:
        issues.append("less than two windows: insufficient for change")
    aliases = d.get("aliases", {})
    if any(aliases.get(v, v) != v for v in aliases.values()):
        issues.append("alias chain: map each name directly to final term")
    if len({r["year_basis"] for r in included if r["year_basis"]}) > 1 and not d.get("basis_note"):
        issues.append("mixed years: use one date key or explain fallback in basis_note")
    if d.get("aliases") and not d.get("alias_notes"):
        issues.append("explain alias merge")
    return (
        dict(
            claim_links=links,
            contrasts=decision_notes or contrasts,
            changed_windows=shift,
            question=d.get("question"),
            protocol=d.get("protocol"),
            search_log=search(rows, d.get("queries", []), docs, locs),
            sample_size=dict(
                records=len(initial),
                included=len(included),
                in_period=sum(s["n"] for s in stages),
                undated=sum(not r["year"] for r in included),
                outside=sum(
                    bool(r["year"]) and (r["year"], r["year"]) not in periods for r in included
                ),
            ),
            screening=dict(Counter(r["decision"] for r in rows)),
            evidence_matrix=rows,
            time_policy=dict(
                basis=d["basis"],
                range=limits,
                windows=windows,
                counting="unique work; full count per topic; growth Δn/previous n",
                comparison_scope=(
                    "balance uses whole calendar years in declared coverage; stages, trajectories, sensitivity and robustness show all observed work"
                    if balance.get("omitted_years")
                    else "observed sample"
                ),
            ),
            undated=[r["id"] for r in included if not r["year"]],
            outside=[r["id"] for r in included if r["year"] and (r["year"], r["year"]) not in periods],
            annual=annual,
            stages=stages,
            sensitivity=alternatives,
            aliases=d.get("aliases", {}),
            alias_notes=d.get("alias_notes"),
            trajectories=evolution,
            topic_map=topic_map(included, stages, topics, aliases),
            robustness=tests,
            balance=balance,
            decision_notes=decision_notes,
            gap_checks=assessed_gaps,
            findings=d.get("findings", []),
            matched_evidence=matches,
            proposal=d.get("proposal", {}),
            resource_check=resource_check(d.get("proposal"), issues),
            evolution=d.get("evolution", []),
            representatives=reps,
            conflicts=d.get("conflicts", []),
            gaps=d.get("gaps", []),
            synthesis=intro,
            uncertainty=limits_text,
            changes=d.get("changes"),
        ),
        issues,
    )
