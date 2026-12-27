"""Reconcile explicitly declared case targets with compiled evidence."""

import re

from source_index import normalize


TARGET_KEYS = ("requested_targets", "targets")
RESOLVED = {"supported", "inferred"}
OPEN_STATES = {"source_missing", "unavailable", "uncertain", "conflict", "not_assessed", "pending"}
ABSENCE_STATES = {"not_reported", "not_measured", "not_tested", "not_applicable"}


def target_ids(record):
    for field in TARGET_KEYS:
        entries = record.get(field)
        if not isinstance(entries, list):
            continue
        labels = []
        for item in entries:
            if isinstance(item, dict):
                item = item.get("id") or item.get("target_id") or item.get("target")
            if not isinstance(item, str) or not normalize(item):
                labels = []
                break
            labels.append(normalize(item))
        if labels:
            return list(dict.fromkeys(labels))
    return []


def cited_search(coverage):
    items = coverage.get("searched", [])
    if not isinstance(items, list):
        items = [items]
    return any(isinstance(item, str) and normalize(item) for item in items)


def corroborated_missing_targets(draft, sources):
    missing = [re.escape(source["ref"]) for source in sources if source["state"] == "missing"]
    if not missing:
        return set()
    reference = re.compile(r"(?<![\w.-])(?:" + "|".join(missing) + r")(?![\w/-]|\.\w)")
    return {normalize(row["target"]) for row in draft.get("uncertainties", [])
            if isinstance(row, dict) and row.get("kind") == "source_missing"
            and isinstance(row.get("target"), str) and isinstance(row.get("reason"), str)
            and reference.search(row["reason"].replace("\\", "/"))}


def reconcile(case, draft, claims, sources, queue):
    previous = draft.get("coverage", [])
    expected = target_ids(case) or target_ids(draft)
    if not expected:
        return previous
    missing_targets = corroborated_missing_targets(draft, sources)
    notes = {}
    if isinstance(previous, list):
        for entry in previous:
            if isinstance(entry, dict) and isinstance(entry.get("target"), str):
                notes[normalize(entry["target"])] = entry
    readable = any(row["state"] in {"readable", "partial_text"} for row in sources)
    answer = []
    for target in expected:
        note = notes.get(target, {})
        linked = [item for item in claims if target in item["targets"]]
        accepted = [item["id"] for item in linked if item["support_status"] in RESOLVED and not item.get("conflict_id")]
        state = note.get("state")
        if isinstance(state, str) and state in OPEN_STATES:
            pass
        elif any(item.get("conflict_id") for item in linked):
            state = "conflict"
        elif accepted:
            state = "answered"
        elif target in missing_targets:
            state = "source_missing"
        elif not (isinstance(state, str) and state in ABSENCE_STATES and readable and cited_search(note)):
            state = "pending"
        if state in OPEN_STATES:
            queue.append({"code": "target_unresolved", "target": target,
                          "reason": f"{state}: review the requested evidence and source coverage."})
        answer.append({**note, "target": target, "state": state, "assertion_ids": accepted,
                       "review_assertion_ids": [item["id"] for item in linked if item["id"] not in accepted]})
    return answer
