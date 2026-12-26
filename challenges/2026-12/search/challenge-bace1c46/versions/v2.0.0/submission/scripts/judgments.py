"""Expand human-selected text spans and audit numeric transcriptions, without guessing ratings."""

import re
from decimal import Decimal

from sources import normalized

SPAN = re.compile(r"([!?]?)(?:(\d+)@)?(?:p(\d+)\s*)?L(\d+)(?:-(?:L)?(\d+))?(?:\s+(.+))?", re.I)
NUMBER = re.compile(r"(?<![0-9.])[+-]?(?:\d{1,3}(?:,\d{3})+|\d+|\.\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?(?!\d|\.\d)")
PRIMARY = {"full_text", "supplement"}


def expand_span(value, paper, entry, index):
    """Read short ranges of the prepared index. The ordinary matcher still verifies the quote."""
    if isinstance(value, dict):
        return value
    match = SPAN.fullmatch(str(value).strip())
    ref = {"span": value, "stance": "supports", "role": "full_text", "required": True}
    if not match:
        return {**ref, "span_error": "invalid_span"}
    polarity, number, page, first, last, locator = match.groups()
    ordinal = int(number or 1)
    raw = entry.get("source_paths")
    if not isinstance(raw, list) or not 0 < ordinal <= len(raw) or raw[ordinal-1] not in paper["source_paths"]:
        return {**ref, "span_error": "source_not_bound_to_paper"}
    path = raw[ordinal-1]
    first, last = int(first), int(last or first)
    page = int(page) if page else None
    roles = entry.get("source_roles")
    default = {"abstract_only": "abstract", "metadata_only": "metadata"}.get(paper["access"], "full_text")
    role = roles.get(path, default) if isinstance(roles, dict) else default
    stance = {"!": "counter", "?": "context", "": "supports"}[polarity]
    ref = dict(path=path, role=role, stance=stance, line_start=first, line_end=last,
               locator=locator or str(value))
    if page is not None:
        ref["page"] = page
    source = index.files[path]
    if source.get("status") != "indexed":
        return {**ref, "span_error": "source_not_indexed"}
    text = next((s for p, s in index.pages(source) if p == page), None)
    if text is None:
        return {**ref, "span_error": "check_physical_page"}
    lines = text.splitlines()
    if first < 1 or last < first or last > len(lines):
        return {**ref, "span_error": "invalid_line_range"}
    quote = normalized(" ".join(lines[first-1:last]))
    if len(quote) > 600 or last-first > 7:
        return {**ref, "span_error": "use_shorter_range_or_literal_quote"}
    ref["quote"] = quote
    return ref


def expand_rows(entry, paper, index):
    rows = entry.get("rows")
    if isinstance(rows, dict):
        items = []
        fields = ("rating", "rationale", "evidence", "gap", "searched")
        for key, data in rows.items():
            row = dict(zip(fields, data)) if isinstance(data, list) else data if isinstance(data, dict) else {}
            items.append({**row, "criterion_id": key})
    else:
        items = [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    for row in items:
        raw = row.get("evidence")
        if raw is None:
            raw = []
        evidence = [expand_span(e, paper, entry, index) for e in (raw if isinstance(raw, list) else [raw])]
        searched = row.get("searched", entry.get("searched", []) if row.get("rating") == "insufficient" else [])
        yield {**row, "evidence": evidence, "searched": [searched] if isinstance(searched, str) else searched}


def unresolved(conflict, evidence):
    counters = [e for e in evidence if e.get("stance") == "counter"]
    if not counters and not conflict:
        return False
    if not isinstance(conflict, dict) or conflict.get("resolved") is False:
        return True
    reason = conflict.get("resolution")
    if not isinstance(reason, str) or reason.strip().lower() in {
        "", "unresolved", "unclear", "pending", "unknown", "n/a", "none", "未解决", "无法裁决", "待核查", "未裁决"
    } or conflict.get("status") in {"unresolved", "pending", "unclear"}:
        return True
    supports = {(e.get("path"), e.get("page"), e.get("line_start"), e.get("line_end"), e.get("quote"))
                for e in evidence if e.get("stance") == "supports" and e.get("verification") == "matched"}
    return not supports or not any(
        e.get("verification") == "matched" and
        (e.get("path"), e.get("page"), e.get("line_start"), e.get("line_end"), e.get("quote")) not in supports
        for e in counters
    )


def numeric_literals(text):
    text = re.sub(r"([−+-])\s+(?=\d)", r"\1", text).replace("−", "-")
    return [Decimal(m.group().replace(",", "")) for m in NUMBER.finditer(text)]


def numeric_checks(paper, links):
    """Only standard numeric fields and explicit links. No re-interpretation of arbitrary case fields."""
    facts = paper.get("result_fact")
    if not isinstance(facts, dict):
        return []
    links = links if isinstance(links, dict) else {}
    rows = {row["criterion_id"]: row for row in paper["rows"]}
    checks = []
    for field, value in list(facts.items()):
        if value is None:
            continue
        if field in links:
            link = links[field]
        elif field in {"estimate", "effect", "effect_size", "ci95", "interval", "confidence_interval", "adjusted_estimate"}:
            link = "E2"
        elif field in {"n_analyzed", "target_model_n", "adjusted_model_n", "analysis_n"}:
            link = "D2"
        else:
            continue
        values = value if isinstance(value, list) else [value]
        if not values or not all(type(n) in (int, float) for n in values):
            continue
        expected = [Decimal(str(n)) for n in values]
        name, _, which = str(link).partition("#")
        row = rows.get(name, {})
        issue = None
        matched = []
        if unresolved(row.get("conflict"), row.get("evidence", [])):
            issue = "conflicting_sources_unresolved"
        elif field in {"ci95", "interval", "confidence_interval"} and (
            len(expected) != 2 or expected[0] > expected[1]
        ):
            issue = "check_interval_order"
        elif field in {"n_analyzed", "target_model_n", "adjusted_model_n", "analysis_n"} and (
            len(expected) != 1 or expected[0] < 0 or expected[0] != int(expected[0])
        ):
            issue = "check_analysis_count"
        else:
            for number, anchor in enumerate(row.get("evidence", []), 1):
                if which and which != str(number):
                    continue
                if anchor.get("verification") != "matched" or anchor.get("stance") != "supports":
                    continue
                if anchor.get("role") not in PRIMARY | {"abstract"} or paper["access"] in {"metadata_only", "unavailable"}:
                    continue
                observed = numeric_literals(anchor["quote"])
                if any(observed[i:i + len(expected)] == expected for i in range(len(observed))):
                    matched.append(number)
            if not matched:
                issue = "no_matching_ordered_literals"
        record = {"field": field, "criterion_id": name, "evidence_indices": matched,
                  "verification": "withheld" if issue else "numeric_literals_only"}
        if issue:
            record.update(issue=issue, draft_value=value)
            facts[field] = None
            if row:
                row["review_flags"].append(f"{field}: {issue}")
                if row["rating"] in ("low", "some_concerns", "high"):
                    row.update(requested_rating=row["rating"], rating="insufficient")
                    row["draft_rationale"] = row["rationale"]
                    row["rationale"] = f"暂缓判断，{field} 尚未按原文复现。"
                    if row.get("category") == "bias":
                        row["bias_signal"] = "insufficient"
                if not row["gap"]:
                    row["gap"] = f"复核 {field} 的原始行、口径、正负号与列序。"
        checks.append(record)
    return checks
