"""Build a short, source-anchored decision from explicit human selections."""

import re
from material import compact, passages, proof

TAG = re.compile(r"\[([^\[\]#\n]+?)(?:#|\s+第)(\d+)(?:段)?\]")


def paragraphs(row, docs, locs):
    """Use actual blank-line separated paragraphs of a single body, never preview indices."""
    fields = {"text", "abstract", "body", "summary", "excerpt", "content", "snippet", "source_text"}
    originals = [
        (p, s)
        for p, s in passages(row, docs, locs)
        if ("#/" not in p or p.rsplit("/", 1)[-1].lower() in fields) and not re.search(r"#p\d+$", p)
    ]
    if len(originals) != 1:
        return []
    loc, text = originals[0]
    seq = [compact(p) for p in re.split(r"\n\s*\n", text) if compact(p)]
    return [dict(at=loc, quote=q, paragraph=n) for n, q in enumerate(seq, 1)]


def vague_subgroup(decision):
    """Flag explicit claims about an unnamed beneficiary, never scan quoted material."""
    group = r"(?:部分|某些|有些|一些|个别|少数|一类|某类|特定|某种|子群|子组|亚组|\b(?:some|subset|subgroup)\b)"
    claim = (r"(?:适用|有效|可用|获益|受益|奏效|可(?:以|先|直接)?(?:采用|推广|部署|启用|使用|替代)"
             r"|\b(?:benefit|effective|suitable|usable|deployable|works for)\b)")
    for clause in re.split(r"[，,。；;：:！？!?]|(?:但是|但|不过|然而)", decision):
        if re.search(r"未|无|不|否|难以|缺乏|没有|尚待|仍需|待[定核验查确判识]|能否|是否|\b(?:not|unknown|cannot|unclear|whether)\b",
                     clause, re.I):
            continue
        if re.search(group, clause, re.I) and re.search(claim, clause, re.I):
            return True
    return False


def expand(d, docs, locs):
    """Interpret the small authoring form; the full row interface remains available."""
    if not d.get("topics") or not isinstance(d.get("topics"), dict):
        return d, []
    out = dict(d, rows=[dict(r) for r in d["rows"]], append_stats=False)
    errors = []
    rows = {r["id"]: r for r in out["rows"]}
    chosen = {}
    for topic, ids in d["topics"].items():
        if not isinstance(ids, list):
            raise ValueError("topics maps each method to an array of IDs")
        for rid in ids:
            chosen.setdefault(str(rid), []).append(topic)
    excluded = d.get("exclude", {})
    copies = d.get("copies", {})
    for rid in sorted((set(chosen) | set(excluded) | set(copies)) - rows.keys()):
        errors.append("unknown record " + rid)
    bodies = {}
    for rid, r in rows.items():
        if sum(rid in g for g in (chosen, excluded, copies)) > 1:
            errors.append(rid + " contradictory screening")
            continue
        if rid in copies:
            target = rows.get(str(copies[rid]), {})
            match = next((k for k in ("doi", "source_id") if r.get(k) and r[k] == target.get(k)), None)
            if match or r.get("version_note"):
                r.update(
                    decision="duplicate",
                    of=str(copies[rid]),
                    reason=r.get("version_note") or f"与 {copies[rid]} 的 {match} 相同",
                )
            continue
        if rid not in chosen and rid not in excluded:
            continue
        if rid in chosen:
            r.update(decision="include", topics=chosen[rid])
            r["reason"] = r.get("reason") or "按方案纳入，主测" + "、".join(chosen[rid])
        else:
            r.update(decision="exclude", reason=excluded[rid])
        body = bodies[rid] = paragraphs(r, docs, locs)
        if not r.get("quote") and body and sum(len(q["quote"]) for q in body) <= 480:
            r["quote"] = body
            r["fact"] = " ".join(q["quote"] for q in body)

    parts = [str(d.get("decision", "")).strip()]
    if not parts[0]:
        errors.append("decision required")
    if d.get("support") and d.get("counter") and vague_subgroup(parts[0]):
        errors.append("decision: 相反结果不足以识别适用子组。若有分层对照，指明具体条件与组内观察；否则说明范围待核。")
    anchors = []
    for role in ("support", "counter", "boundary"):
        tags = d.get(role, [])
        for tag in [tags] if isinstance(tags, str) else tags:
            rid, sep, n = str(tag).rpartition("#")
            field = bodies.get(rid, [])
            if not sep or not n.isdecimal() or not 1 <= int(n) <= len(field) or rid not in chosen:
                errors.append(f"{role} {tag} needs a real paragraph of an included work")
                continue
            q = field[int(n) - 1]
            if any(a["id"] == rid and a["paragraph"] == int(n) for a in anchors):
                errors.append(f"{tag} is already assigned; choose a different passage")
                continue
            if not 4 <= len(q["quote"]) <= 240:
                errors.append(f"{tag} needs a short complete paragraph; use explicit rows otherwise")
                continue
            r = rows[rid]
            if not r.get("quote"):
                r["quote"] = [q]
                r["fact"] = q["quote"]
            elif isinstance(r["quote"], list) and q not in r["quote"]:
                r["quote"] = list(r["quote"]) + [q]
            r["pin"] = True
            anchors.append(dict(role=role, id=rid, paragraph=int(n)))
            parts.append(f"[{rid} 第{int(n)}段]“{q['quote']}”")
    if not anchors:
        errors.append("supply at least one direct supporting or opposing paragraph")
    next_step = str(d.get("next", "")).strip()
    if not next_step:
        errors.append("next needs a verification action or a reason to stop")
    parts.append(next_step)
    out["synthesis"] = "".join(parts)
    out["decision_anchors"] = anchors
    out["changes"] = d.get("changes") or ["按原文段落核实判断，按独立工作复算年表。"]
    uncertain = d.get("uncertainty", [])
    out["uncertainty"] = [uncertain] if isinstance(uncertain, str) else uncertain

    def refs(s):
        return list(dict.fromkeys(re.findall(r"\[([^\[\]#\n]+)(?:#\d+)?\]", s)))

    ids = list(dict.fromkeys(a["id"] for a in anchors))
    if isinstance(d.get("change"), str):
        out["evolution"] = [dict(claim=d["change"], ids=refs(d["change"]) or ids)]
    if isinstance(d.get("gap"), str):
        related = refs(d["gap"]) or ids
        out["gaps"] = [
            dict(
                claim=d["gap"],
                ids=related,
                scope=d.get("protocol"),
                against={i: rows[i].get("fact") or rows[i].get("reason") for i in related if i in rows},
                test=next_step,
            )
        ]
    opposing = list(dict.fromkeys(a["id"] for a in anchors if a["role"] != "boundary"))
    if not d.get("conflicts") and d.get("support") and d.get("counter") and len(opposing) > 1:
        out["conflicts"] = [
            dict(
                claim=d.get("conflict") or "支持与反向证据并列，参见主结论原句。",
                ids=opposing,
                resolution=next_step,
            )
        ]
    return out, errors


def check_main(core, d, docs, locs):
    """Audit each main-text quotation independently against its exact source paragraph."""
    s = core["synthesis"]
    if not isinstance(s, str):
        return []
    rows = {r["id"]: r for r in core["evidence_matrix"]}
    roles = {(a["id"], a["paragraph"]): a["role"] for a in d.get("decision_anchors", [])}
    links, errors = [], []
    for match in TAG.finditer(s):
        rid, n = match[1], int(match[2])
        row = rows.get(rid)
        body = paragraphs(row, docs, locs) if row else []
        q = body[n - 1] if 1 <= n <= len(body) else None
        hit = proof(q, row, docs, locs) if q else None
        following = s[match.end() :].lstrip()
        opening = following[:1]
        closing = {"「": "」", "“": "”"}.get(opening)
        if (
            not hit
            or row["decision"] != "include"
            or (closing and not following.startswith(opening + hit["quote"] + closing))
        ):
            errors.append(f"check main quotation [{rid}#{n}] against original")
            continue
        if not any(
            h["locator"] == hit["locator"] and h["span"] == hit["span"] for h in row["evidence"]
        ):
            errors.append(f"main quotation [{rid}#{n}] missing from verified matrix")
            continue
        links.append(dict(role=roles.get((rid, n), "citation"), id=rid, paragraph=n, **hit))
    if links:
        core["decision_evidence"] = links
        seen = {}
        for anchor in links:
            key = (anchor["locator"], tuple(anchor["span"]))
            if key in seen and seen[key] != anchor["role"]:
                errors.append("same passage assigned to opposing roles")
            seen[key] = anchor["role"]
        core["claim_links"].insert(
            0, dict(kind="synthesis", claim=s, evidence=[v["locator"] for v in links])
        )
    if roles and len(links) != len(roles):
        errors.append("main paragraph selection unresolved")
    limit = d.get("limit")
    if limit is not None and len(s) > int(limit):
        errors.append(f"shorten decision or next step: {len(s)} characters, limit {limit}")
    return errors
