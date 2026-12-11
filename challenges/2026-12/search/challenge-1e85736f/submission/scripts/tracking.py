"""Persist an auditable local snapshot history and a transactional notification queue."""

import copy
import hashlib
import json
import sqlite3
from collections import Counter, defaultdict
from datetime import timedelta

from evidence import (NOTICE_RECORD_KINDS, NOTICE_TYPES, VERSION_RELATIONS, canonical, digest, evidence_path, iso,
                      pages_incomplete, point, publication_range, snapshot_evidence, text_key, time_range, zone)

SCHEMA = "literature-tracking/v1"
DEFAULT_ALERTS = {"new_import", "newly_observed", "version_of_record", "revision", "correction", "retraction", "withdrawal",
                  "expression_of_concern"}
SOURCE_STATES = {"ok", "complete", "empty"}
STOP_NOTICES = {"retraction", "withdrawal"}
DISCOVERY_EVENTS = {"new_import", "late_import", "newly_observed", "version_of_record", "revision"}
ALERT_PRIORITY = {"retraction": 0, "withdrawal": 0, "expression_of_concern": 1, "correction": 1,
                  "version_of_record": 2, "revision": 2, "new_import": 3, "newly_observed": 3, "late_import": 4}


def connect(path):
    db = sqlite3.connect(path, timeout=15)
    try:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS subscriptions(
              id TEXT PRIMARY KEY, config TEXT NOT NULL, state TEXT NOT NULL, paused INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS windows(
              subscription TEXT, window TEXT, start TEXT, end TEXT, fingerprint TEXT, report TEXT,
              PRIMARY KEY(subscription, window)
            );
            CREATE TABLE IF NOT EXISTS replays(
              subscription TEXT, window TEXT, fingerprint TEXT, report TEXT,
              PRIMARY KEY(subscription, window, fingerprint)
            );
            CREATE TABLE IF NOT EXISTS outbox(
              event_id TEXT PRIMARY KEY, subscription TEXT, window TEXT, event TEXT
            );
        """)
    except sqlite3.Error:
        db.close()
        raise
    return db


def config_from(manifest):
    config = manifest["subscription"]
    if not isinstance(config.get("id"), str) or not config["id"].strip():
        raise ValueError("subscription.id is required")
    if not config.get("topic") or not config.get("sources"):
        raise ValueError("subscription.topic and subscription.sources are required")
    sources = config["sources"]
    if not isinstance(sources, list) or not all(isinstance(source, str) and source.strip() for source in sources):
        raise ValueError("subscription.sources must be a list of source names")
    if len(set(sources)) != len(sources):
        raise ValueError("duplicate source in subscription")
    if float(config.get("lookback_hours", 0)) < 0:
        raise ValueError("lookback_hours must be nonnegative")
    limit = config.get("max_alert_groups")
    if limit is not None and (type(limit) is not int or limit < 0):
        raise ValueError("max_alert_groups must be a nonnegative integer")
    zone(config.get("timezone"))
    return config


def state_for(config):
    return {
        "works": {}, "aliases": {}, "claims": {}, "redirects": {}, "watermarks": dict.fromkeys(config["sources"]),
        "baseline": None, "last_window_start": None, "last_window_end": None, "serial": 0,
    }


def registration(db, config):
    db.execute("INSERT OR IGNORE INTO subscriptions(id, config, state) VALUES(?, ?, ?)",
               (config["id"], canonical(config), canonical(state_for(config))))
    stored, state, paused = db.execute("SELECT config, state, paused FROM subscriptions WHERE id = ?",
                                       (config["id"],)).fetchone()
    if json.loads(stored) != config:
        raise ValueError("subscription configuration changed; use a new subscription id")
    return json.loads(state), bool(paused)


def local_key(row):
    return "source:" + canonical(row["source_key"]) if row["source_key"] is not None else None


def row_keys(row):
    return set(row["ids"].values()) | ({local_key(row)} if local_key(row) else set())


def redirect(state, work_id):
    while work_id in state["redirects"]:
        work_id = state["redirects"][work_id]
    return work_id


def edition_matches(row, edition):
    doi, previous = row["ids"].get("doi"), edition["ids"].get("doi")
    if doi and previous and doi != previous:
        return (all(item.startswith("doi:10.48550/arxiv.") for item in (doi, previous))
                and row["ids"].get("arxiv") is not None and row["ids"]["arxiv"] == edition["ids"].get("arxiv"))
    if {row["kind"], edition["kind"]} == {"preprint", "journal"} and doi != previous:
        return False
    return bool(row_keys(row) & set(edition["keys"]))


def metadata(row):
    fields = ("source", "source_key", "ids", "title", "authors", "venue", "publisher", "kind", "version", "publication_date",
              "publication_date_field", "dates", "imported_at", "import_basis", "modified_at", "locator", "url",
              "selection", "selection_reason", "access", "quality_flags", "field_evidence", "relations")
    result = {field: row[field] for field in fields}
    result["missing"] = [field for field in ("title", "authors", "venue", "publication_date")
                         if not result[field]]
    return result


def similarity(row):
    title = text_key(row["title"])
    return title if len(title.split()) >= 3 else ""


def weak_key(row):
    title = similarity(row)
    authors = row["authors"]
    if title and authors:
        lead = text_key(authors[0]).split()
        if lead:
            return title, lead[-1]
    return None


def conflict_signatures(rows, state):
    claims = defaultdict(lambda: defaultdict(set))
    def assert_claim(anchor, column, value):
        if not (anchor.startswith("arxiv:") and column == "doi" and value.startswith("doi:10.48550/arxiv.")):
            claims[anchor][column].add(value)
    for anchor, columns in state["claims"].items():
        for column, value in columns.items():
            assert_claim(anchor, column, value)
    for row in rows:
        for anchor in row_keys(row):
            for column, value in row["ids"].items():
                assert_claim(anchor, column, value)
    return {anchor for anchor, columns in claims.items() if any(len(terms) > 1 for terms in columns.values())}


def join_works(state, keys):
    works = state["works"]
    aliases = state["aliases"]
    existing = sorted({aliases[key] for key in keys if key in aliases}, key=lambda key: works[key]["serial"])
    previous = []
    if existing:
        work_id = existing[0]
        for other in existing[1:]:
            state["redirects"][other] = work_id
            previous.append(other)
            works[work_id]["editions"].extend(works[other]["editions"])
            works[work_id]["signatures"] = sorted(set(works[work_id]["signatures"] + works[other]["signatures"]))
            works[work_id]["statuses"] = sorted(set(works[work_id]["statuses"] + works[other]["statuses"]))
            works[work_id].setdefault("notices", []).extend(works[other].get("notices", []))
            for alias in works[other]["aliases"]:
                aliases[alias] = work_id
                if alias not in works[work_id]["aliases"]:
                    works[work_id]["aliases"].append(alias)
            del works[other]
    else:
        work_id = "work-" + digest(sorted(keys))[:20]
        state["serial"] += 1
        works[work_id] = {"serial": state["serial"], "aliases": [], "editions": [], "signatures": [], "statuses": []}
    for key in sorted(keys):
        aliases[key] = work_id
        if key not in works[work_id]["aliases"]:
            works[work_id]["aliases"].append(key)
    return work_id, previous


def save_edition(work, row):
    same = [entry for entry in work["editions"] if edition_matches(row, entry)]
    entry = metadata(row)
    entry["keys"] = sorted(row_keys(row))
    comparable = {key: entry[key] for key in ("keys", "kind", "version", "title", "authors", "venue", "publication_date", "source")}
    previous = [
        {key: old[key] for key in comparable}
        for old in same
    ]
    if comparable not in previous:
        work["editions"].append(entry)
    return entry


def notice_record(row, kind, relation, window_id, event_id=None):
    return {"type": kind, "target_id": relation["target"], "notice_ids": row["ids"], "source": row["source"],
            "locator": relation["locator"], "record_locator": row["locator"], "window": window_id, "event_id": event_id}


def remember_notice(work, note):
    notes = work.setdefault("notices", [])
    if note not in notes:
        notes.append(note)


def seed_baseline(state, manifest, base, tz):
    baseline = manifest.get("baseline")
    if baseline is None:
        state["baseline"] = {"status": "missing", "sources": [], "rows": [], "files": []}
        return
    as_of = point(baseline["as_of"], tz)
    complete = set(baseline.get("complete_sources", []))
    for source in complete:
        if source in state["watermarks"]:
            state["watermarks"][source] = iso(as_of)
    rows, files, errors = [], [], []
    for index, snapshot in enumerate(baseline.get("snapshots", [])):
        source = snapshot["source"]
        context = f"manifest#/baseline/snapshots/{index}"
        from_source, hashes, issues = snapshot_evidence(snapshot, base, context)
        status = str(snapshot.get("status", "ok")).lower()
        if issues or status not in SOURCE_STATES or (status == "empty" and from_source) or pages_incomplete(snapshot):
            complete.discard(source)
            if source in state["watermarks"]:
                state["watermarks"][source] = None
            errors.append({"source": source, "status": status, "issues": issues, "locator": snapshot.get("locator", context)})
        rows.extend(from_source)
        files.extend(hashes)
    included = [row for row in rows if row["selection"] == "include"]
    conflicts = conflict_signatures(included, state)
    for row in sorted(included, key=lambda item: (item["source"], item["locator"])):
        keys = row_keys(row)
        if not keys or keys & conflicts:
            complete.discard(row["source"])
            if row["source"] in state["watermarks"]:
                state["watermarks"][row["source"]] = None
            continue
        links = {rel["target"] for rel in row["relations"] if rel["type"] in VERSION_RELATIONS}
        work_id, _ = join_works(state, keys | (links - conflicts))
        for key in keys:
            state["claims"].setdefault(key, {}).update(row["ids"])
        save_edition(state["works"][work_id], row)
        for rel in row["relations"]:
            if rel["type"] in NOTICE_TYPES:
                target, _ = join_works(state, {rel["target"]})
                event_type = NOTICE_TYPES[rel["type"]]
                notice = row["ids"].get("doi") or sorted(keys)[0]
                signature = event_type + ":" + notice
                target_work = state["works"][target]
                if signature not in target_work["signatures"]:
                    target_work["signatures"].append(signature)
                    target_work["statuses"].append(event_type)
                remember_notice(target_work, notice_record(row, event_type, rel, "baseline"))
    state["baseline"] = {"status": "partial" if errors or set(state["watermarks"]) - complete else "retained",
                         "as_of": iso(as_of), "sources": sorted(complete),
                         "rows": [metadata(row) | {"identity_conflict": bool(row_keys(row) & conflicts)} for row in rows],
                         "files": files, "locator": baseline.get("locator", "manifest#/baseline"), "errors": errors}


def baseline_ticket(manifest, base):
    baseline = manifest.get("baseline")
    files = {}
    if baseline is not None:
        for snapshot in baseline.get("snapshots", []):
            for spec in snapshot.get("files", []):
                name = spec if isinstance(spec, str) else spec["path"]
                try:
                    source = evidence_path(base, name)
                    files[name] = hashlib.sha256(source.read_bytes()).hexdigest()
                except (ValueError, OSError):
                    files[name] = None
    return digest([baseline, files])


def row_timing(row, audit, start, effective, end, tz, clock=None):
    clock = clock or ("modified_at" if row["modified_at"] else "imported_at")
    raw_time = row[clock]
    if not raw_time:
        return ("snapshot_only", None, None) if audit["mode"] == "state" else ("date_missing", None, None)
    try:
        lo, hi, precision = time_range(raw_time, tz)
    except (TypeError, ValueError, OverflowError):
        return "date_invalid", None, None
    timing = {"raw": raw_time, "start_utc": iso(lo), "end_utc": iso(hi) if hi != lo else None,
              "precision": precision, "basis": "explicit_local_change" if clock == "modified_at" else row["import_basis"],
              "locator": row["field_evidence"].get(clock, row["locator"])}
    if lo < effective and hi <= effective and audit["mode"] == "state":
        return "snapshot_only", timing, None
    if lo >= end or (lo < effective and hi <= effective):
        return "outside_window", timing, lo
    if lo < effective or (hi > end and hi != lo) or (lo < start < hi):
        return "uncertain_boundary", timing, lo
    return ("recovered" if lo < start else "in_window"), timing, lo


def source_snapshot(snapshot, base, context, start, end, previous, tz, lookback):
    status = str(snapshot.get("status", "missing")).lower()
    mode = snapshot.get("mode", "delta")
    records, hashes, issues = snapshot_evidence(snapshot, base, context)
    problem = issues[0]["error"] if issues else None
    try:
        if status in SOURCE_STATES:
            if mode not in {"delta", "state"}:
                raise ValueError("snapshot mode must be delta or state")
            if status == "empty" and records:
                raise ValueError("empty snapshot contains records")
            if not (hashes or isinstance(snapshot.get("records"), list)):
                raise ValueError("complete snapshot has no retained row inventory")
            if issues:
                status = "source_parse_error"
    except (ValueError, TypeError, KeyError, AttributeError, OSError) as error:
        problem = f"{type(error).__name__}: {error}"
        status = "source_parse_error"
    try:
        coverage_start = point(snapshot.get("coverage_start") or iso(start), tz)
        coverage_end = point(snapshot.get("coverage_end") or iso(end), tz)
    except (ValueError, TypeError, OverflowError) as error:
        coverage_start, coverage_end = start, start
        problem = str(error)
        status = "invalid_coverage"
    if coverage_start > start or coverage_end < end:
        if status in SOURCE_STATES:
            status = "incomplete_coverage"
    if status in SOURCE_STATES and pages_incomplete(snapshot):
        status = "truncated_pages"
    if status in SOURCE_STATES and previous and coverage_start > previous:
        status = "watermark_gap"
    allowed = status in SOURCE_STATES
    effective = max(coverage_start, min(previous or start, start - lookback))
    audit = {
        "source": snapshot["source"], "status": status, "declared_status": snapshot.get("status"), "mode": mode,
        "state_basis": snapshot.get("state_basis"),
        "coverage": {"start": iso(coverage_start), "end": iso(coverage_end), "evaluation_start": iso(effective)},
        "watermark_before": iso(previous), "watermark_after": iso(end if allowed else previous),
        "query": snapshot.get("query"), "query_ids": snapshot.get("query_ids", []), "pages": snapshot.get("pages"),
        "captured_at": snapshot.get("captured_at"), "retry_after": snapshot.get("retry_after"),
        "reason": problem or snapshot.get("reason"),
        "locator": snapshot.get("locator", context), "files": hashes, "row_count": len(records), "issues": issues,
        "coverage_clock": snapshot.get("coverage_clock"),
    }
    return audit, records, effective


def known_key_match(row, others):
    return any(edition_matches(row, edition) for edition in others)


def new_type(row, decision, audit, start, tz):
    if not audit["watermark_before"]:
        return "first_seen_unverified"
    timing = decision.get("import_timing", decision["timing"])
    if timing == "snapshot_only" and (decision["time_evidence"] or {}).get("earlier_import"):
        return "newly_observed"
    state_import = timing == "snapshot_only" and audit["state_basis"] == "local_import_state"
    if timing == "snapshot_only" and not state_import:
        return "newly_observed"
    if not state_import and (not row["imported_at"] or timing not in {"in_window", "recovered"}):
        return "first_seen_unverified"
    try:
        published_start, published_end = publication_range(row["publication_date"], tz)
    except (TypeError, ValueError, OverflowError):
        return "new_import"
    return "late_import" if published_start < start and published_end <= start else "new_import"


def add_event(work, work_id, kind, signature, row, timing, subscription, events, evidence=None):
    token = kind + ":" + signature
    if token in work["signatures"]:
        return None
    work["signatures"].append(token)
    event = {
        "id": "event-" + digest([subscription, work_id, token])[:24], "type": kind, "work_id": work_id,
        "record": metadata(row), "timing": timing, "evidence": evidence or [row["locator"]],
    }
    events.append(event)
    return event


def classify(state, prepared, window, config, tz):
    start, end = window
    ledger, events, candidates = [], [], []
    pending = []
    valid = {"in_window", "recovered", "snapshot_only"}
    for audit, records, effective in prepared:
        for row in records:
            timing, evidence, instant = row_timing(row, audit, start, effective, end, tz)
            modification = None
            if row["imported_at"] and row["modified_at"]:
                modification = timing, evidence
                membership, import_evidence, admitted = row_timing(row, audit, start, effective, end, tz, "imported_at")
                if timing not in valid and membership in valid:
                    timing, evidence, instant = membership, import_evidence, admitted
            if timing == "snapshot_only":
                evidence = {"basis": audit["state_basis"] or "retained_snapshot",
                            "after_snapshot_utc": audit["watermark_before"], "until_utc": iso(end),
                            "snapshot_locator": audit["locator"], "earlier_import": evidence, "exact_time": None}
            decision = {
                "record": metadata(row), "relations": row["relations"], "dedupe_keys": sorted(row_keys(row)),
                "timing": timing, "time_evidence": evidence, "status": "eligible",
            }
            if modification is not None:
                decision.update(import_timing=membership, import_evidence=import_evidence,
                                modification_timing=modification[0], modification_evidence=modification[1])
            ledger.append(decision)
            if audit["status"] not in SOURCE_STATES:
                decision["status"] = "source_deferred"
            elif row["selection"] != "include":
                decision["status"] = "excluded" if row["selection"] == "exclude" else "relevance_review"
            elif timing in {"date_missing", "date_invalid", "uncertain_boundary", "outside_window"}:
                decision["status"] = timing
            else:
                pending.append((row, decision, audit, instant))
    conflicts = conflict_signatures([row for row, _, _, _ in pending], state)
    admissible = []
    for row, decision, audit, instant in pending:
        keys = row_keys(row)
        if not keys or keys & conflicts:
            decision["status"] = "identity_conflict" if keys else "identity_missing"
        else:
            admissible.append((row, decision, audit, instant))
    pending = admissible

    before = {key: copy.deepcopy(value["editions"]) for key, value in state["works"].items()}
    weak_matches = defaultdict(list)
    for work_id, entries in before.items():
        for entry in entries:
            if key := weak_key(entry):
                weak_matches[key].append((work_id, set(entry["keys"])))
    for row, _, _, _ in pending:
        if key := weak_key(row):
            weak_matches[key].append((None, row_keys(row)))

    pending.sort(key=lambda item: (item[3] or start, item[0]["locator"], item[0]["source"]))
    for row, decision, _, _ in pending:
        keys = row_keys(row)
        relations = [rel for rel in row["relations"] if rel["type"] in VERSION_RELATIONS and rel["target"] not in conflicts]
        anchors = keys | {rel["target"] for rel in relations}
        already_known = any(key in state["aliases"] for key in anchors)
        near = [owner for owner, prior in weak_matches.get(weak_key(row), []) if prior.isdisjoint(anchors)]
        if not relations and not already_known and near and not any(rel["type"] in NOTICE_TYPES for rel in row["relations"]):
            decision["status"] = "possible_duplicate_review"
            decision["related_work_ids"] = sorted({owner for owner in near if owner})
            continue
        work_id, merged = join_works(state, anchors)
        for older in merged:
            before.setdefault(work_id, []).extend(before.pop(older, []))
        for key in keys:
            state["claims"].setdefault(key, {}).update(row["ids"])
        decision["work_id"] = work_id
        decision["merge_evidence"] = relations
        if merged:
            decision["superseded_work_ids"] = merged

    groups = defaultdict(list)
    for row, decision, audit, instant in pending:
        if "work_id" in decision:
            decision["work_id"] = redirect(state, decision["work_id"])
            groups[decision["work_id"]].append((row, decision, audit, instant))

    for work_id, entries in groups.items():
        work = state["works"][work_id]
        prior = before.get(work_id, [])
        ordered_editions = []
        highest_version = {}
        for row, decision, _, instant in entries:
            field = row["ids"].get("arxiv") or row["ids"].get("doi") or sorted(row_keys(row))[0]
            if instant and isinstance(row["version"], int):
                stamp = (field, instant)
                highest_version[stamp] = max(row["version"], highest_version.get(stamp, row["version"]))
        sources = set()
        discovery = None
        if not prior:
            options = [(row, decision, audit, instant) for row, decision, audit, instant in entries
                       if not any(rel["type"] in NOTICE_TYPES for rel in row["relations"])
                       and row["kind"] not in NOTICE_RECORD_KINDS]
            if options:
                def by_evidence(item):
                    row, decision, audit, instant = item
                    action = new_type(row, decision, audit, start, tz)
                    confidence = {"new_import": 0, "late_import": 0, "newly_observed": 1, "first_seen_unverified": 2}
                    return confidence[action], decision["timing"] == "snapshot_only", instant or start, row["locator"]
                discovery = min(options, key=by_evidence)[1]
        for row, decision, audit, instant in entries:
            recorded = decision["time_evidence"] or {}
            history = prior + [edition for lo, hi, edition in ordered_editions
                               if instant is not None and lo is not None and lo < instant and hi <= instant]
            prior_links = {rel["target"] for entry in history for rel in entry["relations"] if rel["type"] in VERSION_RELATIONS}
            prior_anchors = {key for entry in history for key in entry["keys"]} | prior_links
            sources.add(row["source"])
            notices = [rel for rel in row["relations"] if rel["type"] in NOTICE_TYPES]
            decision["status"] = "duplicate_in_window" if not known_key_match(row, prior) else "already_known"
            if notices:
                for relation in notices:
                    kind = NOTICE_TYPES[relation["type"]]
                    if relation["target"] in conflicts:
                        decision["status"] = "notice_target_conflict"
                        held = state.setdefault("held_notices", {}).setdefault(relation["target"], [])
                        note = notice_record(row, kind, relation, audit.get("window_id"))
                        if note not in held:
                            held.append(note)
                        continue
                    target, _ = join_works(state, {relation["target"]})
                    target_work = state["works"][target]
                    signature = row["ids"].get("doi") or sorted(row_keys(row))[0]
                    event = add_event(target_work, target, kind, signature, row, decision["time_evidence"],
                                      config["id"], events, [row["locator"], relation["locator"]])
                    if event:
                        event["target_id"] = relation["target"]
                        target_work["statuses"].append(kind)
                        decision["status"] = kind
                    elif decision["status"] != kind:
                        decision["status"] = "notice_already_known"
                    remember_notice(target_work, notice_record(row, kind, relation, audit.get("window_id"),
                                                               event["id"] if event else None))
                save_edition(work, row)
                continue
            if row["kind"] in NOTICE_RECORD_KINDS:
                decision["status"] = "status_evidence_insufficient"
                continue
            kind, signature = None, None
            same_edition_before = known_key_match(row, history)
            known_editions = [entry for entry in history if edition_matches(row, entry)]
            same_source = [entry for entry in known_editions if entry["source"] == row["source"]]
            if known_editions:
                decision["previous_evidence"] = sorted({entry["locator"] for entry in known_editions})
                comparable = ("title", "authors", "venue", "kind", "publication_date")
                changed = [field for field in comparable if row[field] and same_source
                           and all(entry[field] and entry[field] != row[field] for entry in same_source)]
                if changed:
                    decision["metadata_changes_observed"] = changed
                    decision["status"] = "metadata_change"
                elif not same_source:
                    decision["status"] = "cross_source_duplicate"
            prior_versions = [entry["version"] for entry in known_editions if isinstance(entry["version"], int)]
            edition = save_edition(work, row)
            until = point(recorded["end_utc"]) if recorded.get("end_utc") else instant
            ordered_editions.append((instant, until, edition))
            if history and decision is not discovery:
                if not same_edition_before and row["kind"] == "journal" and any(entry["kind"] == "preprint" for entry in history):
                    kind = "version_of_record"
                    signature = row["ids"].get("doi") or sorted(row_keys(row))[0]
                elif (isinstance(row["version"], int) and prior_versions and row["version"] > max(prior_versions)
                      and row["version"] == highest_version.get((row["ids"].get("arxiv") or row["ids"].get("doi")
                                                                 or sorted(row_keys(row))[0], instant), row["version"])):
                    kind = "revision"
                    signature = (row["ids"].get("arxiv") or row["ids"].get("doi") or sorted(row_keys(row))[0]) + f"/v{row['version']}"
                elif not same_edition_before and any(rel["type"] in {"is-new-version-of", "is-version-of"}
                                                    and rel["target"] in prior_anchors for rel in row["relations"]):
                    kind = "revision"
                    signature = row["ids"].get("doi") or sorted(row_keys(row))[0]
            elif decision is discovery:
                kind = new_type(row, decision, audit, start, tz)
                signature = "first"
            if kind is None and not history and decision is not discovery:
                order_unknown = [other["locator"] for other, _, _, _ in entries if other is not row and (
                    isinstance(row["version"], int) and isinstance(other["version"], int) and row["version"] != other["version"]
                    and bool(row_keys(row) & row_keys(other)) or {row["kind"], other["kind"]} == {"journal", "preprint"})]
                if order_unknown:
                    decision["status"] = "version_order_uncertain"
                    decision["other_edition_evidence"] = sorted(set(order_unknown))
            if kind:
                locators = [row["locator"], *[rel["locator"] for rel in decision["merge_evidence"]]]
                if kind in {"version_of_record", "revision"}:
                    locators.extend(entry["locator"] for entry in (known_editions or history))
                    for entry in history:
                        locators.extend(rel["locator"] for rel in entry["relations"]
                                        if rel["type"] in VERSION_RELATIONS and (rel["target"] in row_keys(row) or
                                            any(link["target"] == rel["target"] for link in decision["merge_evidence"])))
                    locators = list(dict.fromkeys(locators))
                if kind == "first_seen_unverified":
                    decision["status"] = kind
                event_clock = (decision.get("import_evidence") or decision["time_evidence"]
                               if kind in {"new_import", "late_import"} else decision["time_evidence"])
                if event_clock and event_clock.get("locator"):
                    locators = list(dict.fromkeys(locators + [event_clock["locator"]]))
                if kind != "first_seen_unverified" and add_event(work, work_id, kind, signature, row, event_clock,
                                                                config["id"], events, locators):
                    decision["status"] = kind
        candidates.append({
            "work_id": work_id, "aliases": sorted(work["aliases"]), "sources_this_run": sorted(sources),
            "records": [decision["record"] for _, decision, _, _ in entries],
            "observed_editions": work["editions"],
        })
    for item in candidates:
        item["retained_statuses"] = sorted(set(state["works"][item["work_id"]]["statuses"]))
    return ledger, events, candidates


def blocking_notice(state, event):
    if event["type"] not in DISCOVERY_EVENTS:
        return None, None, []
    work = state["works"][redirect(state, event["work_id"])]
    stopped = sorted(STOP_NOTICES.intersection(work["statuses"]))
    if stopped:
        return "suppressed_status", ",".join(stopped), [note for note in work.get("notices", []) if note["type"] in stopped]
    held = [note for key in work["aliases"] for note in state.get("held_notices", {}).get(key, [])
            if note["type"] in STOP_NOTICES]
    if held:
        return "needs_notice_review", "conflicting_notice_target", held
    return None, None, []


def event_priority(event):
    return (ALERT_PRIORITY.get(event["type"], 9), (event.get("timing") or {}).get("start_utc") or "", event["id"])


def reconcile_notifications(db, state, config, window_id, events, cancel_pending):
    allow = set(config.get("alert_types", DEFAULT_ALERTS))
    allowed_groups = defaultdict(list)
    triggers = defaultdict(list)
    for event in events:
        work_id = redirect(state, event["work_id"])
        if work_id != event["work_id"]:
            event["resolved_work_id"] = work_id
        if event["type"] in STOP_NOTICES:
            triggers[work_id].append(event["id"])
        blocked, reason, witnesses = blocking_notice(state, event)
        if blocked:
            event["notification"], event["notification_reason"] = blocked, reason
            event["notice_evidence"] = witnesses
        elif event["type"] in allow:
            event["notification"], event["notification_reason"] = "queued_local", "subscription_policy"
            allowed_groups[work_id].append(event)
        else:
            event["notification"], event["notification_reason"] = "ledger_only", "excluded_by_subscription_policy"
    limit = config.get("max_alert_groups")
    ordered = sorted(allowed_groups, key=lambda work_id: min(map(event_priority, allowed_groups[work_id])))
    if limit is not None:
        for work_id in ordered[limit:]:
            for event in allowed_groups[work_id]:
                event["notification"], event["notification_reason"] = "deferred_limit", "work_group_budget"
    inserted = 0
    for event in events:
        if event["notification"] == "queued_local":
            pending = db.execute("SELECT 1 FROM outbox WHERE event_id = ?", (event["id"],)).fetchone()
            db.execute("INSERT OR REPLACE INTO outbox VALUES (?, ?, ?, ?)",
                       (event["id"], config["id"], window_id, canonical(event)))
            inserted += pending is None
        else:
            db.execute("DELETE FROM outbox WHERE event_id = ?", (event["id"],))

    changes = []
    previous = db.execute("SELECT event_id, window, event FROM outbox WHERE subscription = ? AND window != ?",
                          (config["id"], window_id)).fetchall() if cancel_pending else []
    for event_id, previous_window, raw in previous:
        event = json.loads(raw)
        blocked, reason, witnesses = blocking_notice(state, event)
        if blocked:
            work_id = redirect(state, event["work_id"])
            db.execute("DELETE FROM outbox WHERE event_id = ?", (event_id,))
            changes.append({"event_id": event_id, "window": previous_window, "work_id": work_id,
                            "status": blocked, "reason": reason, "trigger_event_ids": triggers[work_id],
                            "evidence": event["evidence"], "notice_evidence": witnesses})
    return inserted, changes


def merge_candidates(state, candidates):
    merged = {}
    for entry in candidates:
        work_id = redirect(state, entry["work_id"])
        row = merged.setdefault(work_id, {"work_id": work_id, "records": [], "sources_this_run": []})
        row["records"].extend(entry["records"])
        row["sources_this_run"] = sorted(set(row["sources_this_run"] + entry["sources_this_run"]))
    for work_id, row in merged.items():
        work = state["works"][work_id]
        row.update(aliases=sorted(work["aliases"]), observed_editions=work["editions"],
                   retained_statuses=sorted(set(work["statuses"])), retained_notices=work.get("notices", []))
    return list(merged.values())


def run_window(db, state, manifest, base, window, *, require_current=False):
    config = manifest["subscription"]
    sub_id, window_id = config["id"], window["id"]
    tz = zone(config.get("timezone"))
    start, end = point(window["start"], tz), point(window["end"], tz)
    if start >= end:
        raise ValueError("window start must precede its end")
    if state["baseline"].get("as_of") and point(state["baseline"]["as_of"]) > start:
        raise ValueError("baseline must represent a time at or before the window start")
    old = db.execute("SELECT start, end, report, fingerprint FROM windows WHERE subscription = ? AND window = ?",
                     (sub_id, window_id)).fetchone()
    old_report = json.loads(old[2]) if old else None
    if old and (old[0], old[1]) != (iso(start), iso(end)):
        raise ValueError("window boundaries changed for an existing id")
    snapshots = {snap["source"]: (index, snap) for index, snap in enumerate(window.get("snapshots", []))}
    if len(snapshots) != len(window.get("snapshots", [])):
        raise ValueError("use one retained snapshot per source and window; combine pages explicitly")
    if snapshots.keys() - set(config["sources"]):
        raise ValueError("window contains sources absent from the subscription")
    prepared, fingerprints = [], {}
    previous_sources = {item["source"]: item for item in old_report["sources"]} if old_report else {}
    for source in config["sources"]:
        index, snap = snapshots.get(source, ("missing", {"source": source, "status": "missing", "reason": "snapshot not provided"}))
        previous_mark = state["watermarks"][source]
        previous = point(previous_mark) if previous_mark else None
        if source in previous_sources and previous_sources[source]["status"] in SOURCE_STATES:
            mark = previous_sources[source]["watermark_before"]
            previous = point(mark) if mark else None
        context = f"manifest#/windows/{manifest['windows'].index(window)}/snapshots/{index}"
        audit, rows, effective = source_snapshot(snap, base, context, start, end, previous, tz,
                                                 timedelta(hours=float(config.get("lookback_hours", 0))))
        audit["window_id"] = window_id
        fingerprints[source] = digest([snap, audit["files"]])
        prepared.append((audit, rows, effective))
    fingerprint = digest([window_id, iso(start), iso(end), fingerprints, window.get("queries", [])])
    cached = db.execute("SELECT report FROM replays WHERE subscription = ? AND window = ? AND fingerprint = ?",
                        (sub_id, window_id, fingerprint)).fetchone()
    if cached:
        if old and old[3] != fingerprint:
            if require_current:
                raise ValueError("window snapshot revision was superseded by a later recovered capture")
            return dict(json.loads(cached[0]), replayed=True, newly_queued=0, superseded=True,
                        current_fingerprint=old[3])
        return dict(json.loads(cached[0]), replayed=True, newly_queued=0, superseded=False)
    if state["last_window_start"] and start < point(state["last_window_start"]):
        raise ValueError("out-of-order window revision; cover the gap in the next retained window")
    if not old_report and state["last_window_end"] and start < point(state["last_window_end"]):
        raise ValueError("scheduled windows overlap; use snapshot.coverage_start for overlap/backfill")
    frozen = {source for source, audit in previous_sources.items() if audit["status"] in SOURCE_STATES}
    if any(fingerprints[source] != old_report["source_fingerprints"][source] for source in frozen):
        raise ValueError("an already committed source snapshot changed; add a new window with backfill coverage")
    active = [entry for entry in prepared if entry[0]["source"] not in frozen]
    old_sources = [item for item in previous_sources.values() if item["source"] in frozen]
    source_reports = old_sources + [audit for audit, _, _ in active]
    ledger, events, candidates = classify(state, active, (start, end), config, tz)
    for audit in source_reports:
        if audit["status"] in SOURCE_STATES:
            state["watermarks"][audit["source"]] = audit["watermark_after"]
    previous_ledger = [row for row in old_report["ledger"] if row["record"]["source"] in frozen] if old_report else []
    previous_events = old_report["events"] if old_report else []
    previous_candidates = old_report["candidates"] if old_report else []
    all_ledger, all_events = previous_ledger + ledger, previous_events + events
    cancel_pending = config.get("cancel_pending_on_status", manifest.get("mapping_version", 1) == 2)
    new_count, outbox_changes = reconcile_notifications(db, state, config, window_id, all_events, cancel_pending)
    counts = dict(Counter(item["status"] for item in all_ledger))
    coverage_complete = len(source_reports) == len(config["sources"]) and all(item["status"] in SOURCE_STATES for item in source_reports)
    unresolved = {"date_missing", "date_invalid", "uncertain_boundary", "identity_conflict", "identity_missing",
                  "possible_duplicate_review", "first_seen_unverified", "status_evidence_insufficient", "notice_target_conflict",
                  "relevance_review", "version_order_uncertain"}
    status = ("partial" if not coverage_complete or unresolved.intersection(counts) else
              "ok" if all_events else "empty")
    notices_held = sum(event["notification"] == "needs_notice_review" for event in all_events)
    if notices_held:
        status = "partial"
    digests = defaultdict(list)
    for event in all_events:
        if event["notification"] == "queued_local":
            digests[event.get("resolved_work_id", event["work_id"])].append(event)
    report = {
        "id": window_id, "start": window["start"], "end": window["end"], "start_utc": iso(start), "end_utc": iso(end),
        "interval": "[start,end)", "status": status, "coverage_complete": coverage_complete,
        "sources": sorted(source_reports, key=lambda item: config["sources"].index(item["source"])),
        "queries": window.get("queries", []), "ledger": all_ledger, "counts": counts,
        "events": all_events, "candidates": merge_candidates(state, previous_candidates + candidates),
        "source_fingerprints": fingerprints,
        "digest": [{"work_id": work_id, "event_ids": [event["id"] for event in ordered],
                    "categories": list(dict.fromkeys(event["type"] for event in ordered)),
                    "evidence": list(dict.fromkeys(ref for event in ordered for ref in event["evidence"])),
                    "delivery_status": "queued_local"}
                   for work_id, group in sorted(digests.items(), key=lambda item: min(map(event_priority, item[1])))
                   for ordered in [sorted(group, key=event_priority)]],
        "outbox_changes": (old_report.get("outbox_changes", []) if old_report else []) + outbox_changes,
        "undelivered": [{"event_id": event["id"], "type": event["type"], "status": event["notification"],
                         "reason": event["notification_reason"], "evidence": event["evidence"]}
                        for event in all_events if event["notification"] != "queued_local"],
        "newly_queued": new_count, "replayed": False,
        "uncertainty": ([{"status": reason, "rows": counts[reason]} for reason in sorted(unresolved & counts.keys())]
                        + ([{"status": "needs_notice_review", "events": notices_held}] if notices_held else [])),
    }
    state.update(last_window_start=iso(start), last_window_end=iso(end))
    db.execute("INSERT OR REPLACE INTO windows VALUES (?, ?, ?, ?, ?, ?)",
               (sub_id, window_id, iso(start), iso(end), fingerprint, canonical(report)))
    db.execute("INSERT INTO replays VALUES (?, ?, ?, ?)", (sub_id, window_id, fingerprint, canonical(report)))
    return report


def window_error(window, error):
    window = window if isinstance(window, dict) else {}
    return {
        "id": window.get("id"), "start": window.get("start"), "end": window.get("end"),
        "start_utc": None, "end_utc": None, "interval": "[start,end)", "status": "partial",
        "coverage_complete": False, "sources": [], "ledger": [], "counts": {}, "events": [], "digest": [],
        "newly_queued": 0, "replayed": False,
        "uncertainty": [{"status": "window_error", "message": f"{type(error).__name__}: {error}"}],
    }


def replay(db, manifest, base, *, keep_completed=False):
    config = config_from(manifest)
    reports = []
    with db:
        db.execute("BEGIN IMMEDIATE")
        state, paused = registration(db, config)
        if not paused:
            if state["baseline"] is None:
                seed_baseline(state, manifest, base, zone(config.get("timezone")))
                state["baseline_ticket"] = baseline_ticket(manifest, base)
            elif manifest.get("baseline") is not None and state.get("baseline_ticket") not in (None, baseline_ticket(manifest, base)):
                raise ValueError("the retained baseline changed; use a new subscription id for a new history")
            for window in manifest.get("windows", []):
                if not keep_completed:
                    reports.append(run_window(db, state, manifest, base, window))
                    continue
                proposed = copy.deepcopy(state)
                db.execute("SAVEPOINT case_window")
                try:
                    record = run_window(db, proposed, manifest, base, window, require_current=True)
                except (ValueError, KeyError, TypeError, OverflowError) as error:
                    db.execute("ROLLBACK TO case_window")
                    record = window_error(window, error)
                else:
                    state = proposed
                finally:
                    db.execute("RELEASE case_window")
                reports.append(record)
            db.execute("UPDATE subscriptions SET state = ? WHERE id = ?", (canonical(state), config["id"]))
    return {
        "schema": SCHEMA, "case_id": manifest.get("case_id"), "subscription": config, "scope": "retained_local_snapshots",
        "status": "paused" if paused else "partial" if not reports or any(
            item["status"] == "partial" or item.get("superseded") for item in reports)
        else "empty" if all(item["status"] == "empty" for item in reports) else "ok", "baseline": state["baseline"],
        "windows": reports, "watermarks": state["watermarks"], "work_redirects": state["redirects"],
        "limitations": [
            "Novelty is relative to the provided local state and evidence scope.",
            "Queued digests are local artifacts. External delivery was not attempted.",
        ],
    }
