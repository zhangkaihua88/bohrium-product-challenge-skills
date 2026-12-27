"""Recomputable distinctions between counts, annual output, shares and measured effects."""

from decimal import Decimal
from fractions import Fraction
import re

# Only linear units of length and time, with explicit signs. No dimensional inference.
SCALES = {
    "m": ("length", 0),
    "cm": ("length", -2),
    "mm": ("length", -3),
    "μm": ("length", -6),
    "nm": ("length", -9),
    "s": ("time", 0),
    "ms": ("time", -3),
    "μs": ("time", -6),
    "ns": ("time", -9),
}
ALIASES = {
    "µm": "μm",
    "um": "μm",
    "微米": "μm",
    "毫米": "mm",
    "厘米": "cm",
    "纳米": "nm",
    "µs": "μs",
    "us": "μs",
    "微秒": "μs",
    "毫秒": "ms",
    "纳秒": "ns",
    "秒": "s",
}
UNITS = "|".join(map(re.escape, sorted(set(SCALES) | set(ALIASES), key=len, reverse=True)))
SIGNED = re.compile(
    r"(?<![\d.eE×±])([+−-])\s*(\d+(?:\.\d+)?|\.\d+)\s*(" + UNITS + r")(?![a-zA-Z0-9²³⁻⁺/*^·])"
)


def canonical(u):
    return ALIASES.get(u, u)


def values(row):
    found = []
    for h in row["evidence"]:
        for m in SIGNED.finditer(h["quote"]):
            before = h["quote"][: m.start()].rstrip()
            after = h["quote"][m.end() :].lstrip()
            if (
                before.endswith(("/", "±", "+", "−"))
                or (before and before[-1].isdigit())
                or after.startswith(("/", "*", "^", "·"))
            ):
                continue
            value = Decimal(m[2]) * (1 if m[1] == "+" else -1)
            found.append((value, canonical(m[3]), dict(literal=m[0], locator=h["locator"])))
    return found


def convert(value, source, target):
    dim, power = SCALES[source]
    dim2, other = SCALES[target]
    if dim != dim2:
        raise ValueError("incompatible units")
    return value.scaleb(power - other)


def harmonize(rows, d, issues):
    """Only compare an agent-selected endpoint and reference. Preserve each reported value."""
    by_id = {r["id"]: r for r in rows}
    for study in d.get("comparisons", []):
        ids = study.get("ids", [])
        setting = study.get("setting")
        target = canonical(study.get("unit"))
        if not setting or target not in SCALES or not isinstance(ids, list) or not ids:
            issues.append("comparison requires ids, setting and supported target unit")
            continue
        for key in ids:
            row = by_id.get(str(key))
            if row is None:
                issues.append(f"{key} excluded or unverified; remove from comparison")
                continue
            obs = values(row)
            if len(obs) != 1:
                issues.append(f"{key} needs one original signed measurement; narrow its quote")
                continue
            value, unit, origin = obs[0]
            if SCALES[unit][0] != SCALES[target][0]:
                issues.append(f"{key} incompatible comparison units: {unit} to {target}")
                continue
            method = study.get("method") or (row["topics"][0] if len(row["topics"]) == 1 else None)
            if not method:
                issues.append(f"{key} comparison needs unambiguous method")
                continue
            row["contrast"] = dict(
                method=method, setting=setting, unit=target, delta=float(convert(value, unit, target))
            )
            row["measurement_source"] = origin

    # Original row protocol also benefits, even when storage units differ within one setting.
    targets = {}
    for row in rows:
        c = row.get("contrast")
        if (
            not isinstance(c, dict)
            or not isinstance(c.get("unit"), str)
            or not isinstance(c.get("setting"), str)
        ):
            continue
        unit = canonical(c["unit"].strip())
        if unit not in SCALES or type(c.get("delta")) not in (int, float):
            continue
        value = Decimal(str(c["delta"]))
        if not value.is_finite():
            continue
        hits = values(row)
        if len(hits) == 1:
            raw, source, origin = hits[0]
            if SCALES[source][0] != SCALES[unit][0] or convert(raw, source, unit) != value:
                issues.append(row["id"] + " signed contrast disagrees with quoted source or unit")
                row["unverified_contrast"] = row.pop("contrast")
                continue
            row["measurement_source"] = origin
        target = targets.setdefault((c["setting"].strip(), SCALES[unit][0]), unit)
        row["contrast"] = dict(c, unit=target, delta=float(convert(value, unit, target)))


def change(a, b):
    if a is None or b is None:
        return "不可比较"
    return "持平" if a == b else ("上升" if b > a else "下降")


def fmt_rate(x):
    return f"{float(x):.4g}"


def direction_card(topic, left, right):
    sizes = [s["n"] for s in (left, right)]
    hits = [s["counts"][topic] for s in (left, right)]
    lengths = [s["years"][1] - s["years"][0] + 1 for s in (left, right)]
    rates = [Fraction(x, length) for x, length in zip(hits, lengths)]
    shares = [Fraction(x, n) if n else None for x, n in zip(hits, sizes)]
    dirs = [change(*v) for v in (hits, rates, shares)]
    text = (
        f"{topic}工作数 {hits[0]}→{hits[1]}（{dirs[0]}），"
        f"年均 {fmt_rate(rates[0])}→{fmt_rate(rates[1])} 项（{dirs[1]}），"
        f"样本占比 "
        + "→".join(f"{x}/{n}" if n else "未定义" for x, n in zip(hits, sizes))
        + f"（{dirs[2]}）"
    )
    return dict(
        topic=topic,
        windows=[s["years"] for s in (left, right)],
        years=lengths,
        hits=hits,
        total=sizes,
        annual_rate=[round(float(x), 6) for x in rates],
        direction=dict(count=dirs[0], annual_rate=dirs[1], share=dirs[2]),
        text=text,
    )


def validate_signs(d, rows, issues):
    """Check direct ID–signed-number attributions, without inferring signs from arbitrary prose."""
    texts = [d.get("synthesis", ""), *d.get("uncertainty", [])]
    texts.extend(
        c.get("claim", "")
        for key in ("conflicts", "gaps", "evolution")
        for c in d.get(key, [])
        if isinstance(c, dict)
    )
    for r in rows:
        if not r.get("measurement_source"):
            continue
        actual = r["contrast"]
        unit = actual["unit"]
        prefix = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(r["id"]) + r"[ \t:：=（(]*$")
        for text in map(str, texts):
            for m in SIGNED.finditer(text):
                reported = canonical(m[3])
                if prefix.search(text[: m.start()]) and SCALES[reported][0] == SCALES[unit][0]:
                    value = Decimal(m[2]) * (-1 if m[1] != "+" else 1)
                    if convert(value, reported, unit) != Decimal(str(actual["delta"])):
                        issues.append(
                            f"{r['id']} quote is {r['measurement_source']['literal']}, check attribution {m[0]}"
                        )


def validate_direction(d, cards, issues):
    """Only flag an explicit assertion about the selected topic in a two-window comparison."""
    if len(cards) != 1 or not d.get("focus"):
        return
    card = cards[0]
    phrase = re.compile(
        re.escape(card["topic"])
        + r"(?:的)?(年均工作数|年均数|年均产出|工作数|篇数|样本占比|占比|份额)(?:在后窗|较前窗|由前窗到后窗)?(上升|增加|提高|下降|减少|降低|持平|不变)"
    )
    fields = {
        "年均工作数": "annual_rate",
        "年均产出": "annual_rate",
        "年均数": "annual_rate",
        "工作数": "count",
        "篇数": "count",
    }
    for raw in [d.get("synthesis", ""), *d.get("uncertainty", [])]:
        text = re.sub(r"\s+", "", str(raw))
        for hit in phrase.finditer(text):
            if re.search(
                r"否|不|未|无|难|假设|如果|怀疑|可能|若|无法",
                text[max(0, hit.start() - 9) : hit.start()],
            ):
                continue
            expected = card["direction"][fields.get(hit[1], "share")]
            stated = (
                "持平"
                if hit[2] in ("持平", "不变")
                else "上升" if hit[2] in ("上升", "增加", "提高") else "下降"
            )
            if expected != stated:
                issues.append(f"核对主口径表述「{hit[0]}」，复算为{expected}。如属另一口径请明确分列。")


def decision_lines(cards, matches, proposal):
    lines = []
    for card in cards:
        if len(lines) >= 3:
            break
        a, b = card["windows"]
        display = lambda bounds: (
            str(bounds[0]) if bounds[0] == bounds[1] else f"{bounds[0]}–{bounds[1]}"
        )
        note = f"{display(a)} 对 {display(b)}，" + card["text"] + "。"
        if card["direction"]["share"] == "不可比较":
            note += "空窗不能用于判断普及趋势。"
        elif len(set(card["direction"].values())) > 1:
            note += "工作量与占比须分开解读。"
        lines.append(note)
    for m in matches:
        if m["opposite"] or len(m["observations"]) > 1:
            pairs = "、".join(f"{r['id']} {r['delta']:+g} {m['unit']}" for r in m["observations"][:6])
            verdict = "方向相反，需核查可比性" if m["opposite"] else "仅在共同设置下并列观察"
            lines.append(f"{m['setting']}，{pairs}，{verdict}。")
        if len(lines) >= 5:
            break
    if isinstance(proposal, dict) and proposal.get("action"):
        lines.append("下一步拟" + str(proposal["action"]).removeprefix("拟").rstrip("。") + "。")
    return lines
