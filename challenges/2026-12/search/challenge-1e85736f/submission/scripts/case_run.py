"""Run a declared retained case and write a complete, auditable projection."""

import copy
import hashlib
from collections import defaultdict
from collections.abc import Mapping
from pathlib import Path

from contract import check_result, describe_contract, schema_sections
from evidence import discover, evidence_path, load, pointer, record_id, write_json
from tracking import connect, replay

NO_ROW = object()


def case_manifest(case, case_path, explicit, root):
    if explicit is not None:
        return load(explicit)
    for key in ("replay_manifest", "manifest"):
        supplied = case.get(key)
        if isinstance(supplied, dict):
            return supplied
        if isinstance(supplied, str):
            return load(evidence_path(root, supplied))
    if ("subscription" in case and isinstance(case.get("windows"), list)) or any(key in case for key in ("catalogs", "queries")):
        return {name: value for name, value in case.items() if name not in {"output_contract"}}
    materials = case.get("material_paths", [])
    if isinstance(materials, list):
        candidates = [path for path in materials if isinstance(path, str)
                      and Path(path).name in {"manifest.json", "replay-manifest.json"}]
        if len(candidates) == 1:
            candidate = load(evidence_path(root, candidates[0]))
            if any(key in candidate for key in ("subscription", "catalogs")):
                return candidate
    raise ValueError(f"{case_path.name} requires an explicit mapping of its actual retained evidence")


def canonical_event(event, window_index, event_index):
    row = event["record"]
    return {**event, "identifier": record_id(row), "title": row["title"],
            "doi": row["ids"].get("doi"), "authors": row["authors"], "venue": row["venue"],
            "publication_date": row["publication_date"], "version": row["version"],
            "ledger_locator": f"tracking-ledger.json#/windows/{window_index}/events/{event_index}"}


def build_facts(case_id, tracking, discovery):
    windows = []
    uncertainty = []
    for index, window in enumerate(tracking.get("windows", [])):
        entry = {key: window[key] for key in ("id", "status", "start", "end", "start_utc", "end_utc",
                                              "interval", "sources", "counts", "digest", "coverage_complete")}
        entry.update(
            row_count=len(window["ledger"]), event_count=len(window["events"]),
            events=[canonical_event(event, index, pos) for pos, event in enumerate(window["events"])],
            queued_count=sum(len(group["event_ids"]) for group in window["digest"]),
            newly_queued=window["newly_queued"], uncertainty=window["uncertainty"],
            outbox_changes=window.get("outbox_changes", []),
            replayed=window["replayed"], locator=f"tracking-ledger.json#/windows/{index}",
        )
        windows.append(entry)
        uncertainty.extend({"window": window["id"], **item} for item in window["uncertainty"])
        uncertainty.extend({"window": window["id"], "source": item["source"], "status": item["status"],
                            "reason": item.get("reason"), "locator": item["locator"]}
                           for item in window["sources"] if item["status"] not in ("ok", "empty", "complete"))
    queries = defaultdict(list)
    for index, report in enumerate(discovery.get("queries", [])):
        query = report["query"]
        key = query.get("id") or f"query-{index + 1}"
        queries[key].append({
            "status": report["status"], "selected_identifiers": report["selected_identifiers"],
            "query": query, "scope_sources": report["scope_sources"], "candidates": report["candidates"],
            "comparison": report.get("comparison"), "edge_targets_missing_metadata": report["edge_targets_missing_metadata"],
            "edge_targets_outside_query_scope": report["edge_targets_outside_query_scope"],
            "positive_partial_identifiers": report["positive_partial_identifiers"],
            "retained_hits_missing_metadata": report["retained_hits_missing_metadata"],
            "locator": f"discovery-ledger.json#/queries/{index}",
        })
    query_map = {name: items[0] for name, items in queries.items() if len(items) == 1}
    if any(len(items) != 1 for items in queries.values()):
        uncertainty.append({"status": "ambiguous_query_ids", "query_ids": sorted(name for name, items in queries.items() if len(items) != 1)})
    for name, query in query_map.items():
        if query["status"] != "ok":
            uncertainty.append({"status": query["status"], "query_id": name, "locator": query["locator"]})
    statuses = [report["status"] for report in (tracking, discovery) if report]
    state = ("partial" if uncertainty or not statuses or any(s not in {"ok", "empty"} for s in statuses)
             else "empty" if all(s == "empty" for s in statuses) else "ok")
    result = {
        "case_id": case_id, "status": state, "windows": windows, "uncertainty": uncertainty,
        "queued_count": sum(window["queued_count"] for window in windows),
        "discovery": {name: item["selected_identifiers"] for name, item in query_map.items()},
        "limitations": list(dict.fromkeys(tracking.get("limitations", []) + discovery.get("limitations", []))),
        "baseline": tracking.get("baseline"), "watermarks": tracking.get("watermarks", {}),
    }
    return {
        "case_id": case_id, "result": result, "windows_by_id": {entry["id"]: entry for entry in windows},
        "queries_by_id": query_map, "ledger_files": {"tracking": "tracking-ledger.json" if tracking else None,
                                                     "discovery": "discovery-ledger.json" if discovery else None},
    }


def schema_shape(value, schema, root=None):
    if not isinstance(schema, dict):
        return value
    root = schema if root is None else root
    sections = schema_sections(schema, root)
    if isinstance(value, list):
        children = [section["items"] for section in sections if "items" in section]
        return [schema_shape(item, {"allOf": children}, root) for item in value] if children else value
    if not isinstance(value, dict):
        return value
    fields = defaultdict(list)
    closed = []
    for section in sections:
        if not isinstance(section.get("properties"), dict):
            continue
        for name, spec in section["properties"].items():
            fields[name].append(spec)
        if section.get("additionalProperties") is False:
            closed.append(section["properties"])
    return {name: schema_shape(item, {"allOf": fields[name]}, root) if name in fields else item
            for name, item in value.items() if all(name in allowed for allowed in closed)}


def bound_value(location, facts, row):
    if not isinstance(location, str):
        raise ValueError("binding location must be a JSON pointer")
    if location == "." or location.startswith("./"):
        if row is NO_ROW:
            raise ValueError("row pointers require $each")
        return pointer(row, location[1:])
    return pointer(facts, location)


def bind_values(template, facts, row=NO_ROW):
    if isinstance(template, list):
        return [bind_values(item, facts, row) for item in template]
    if not isinstance(template, dict):
        return template
    if set(template) == {"$from"}:
        return bound_value(template["$from"], facts, row)
    if set(template) == {"$each", "as"}:
        items = bound_value(template["$each"], facts, row)
        if not isinstance(items, list):
            raise ValueError("$each requires an existing array")
        return [bind_values(template["as"], facts, item) for item in items]
    return {name: bind_values(item, facts, row) for name, item in template.items()}


def contract_projection(case, facts, bindings=None):
    contract = describe_contract(case)
    recognized = set(contract["fields"]) | {"case_id"}
    result = {name: value for name, value in facts["result"].items() if name in recognized}
    if bindings is not None:
        if not isinstance(bindings, dict) or "case_id" in bindings:
            raise ValueError("bindings must be an object without case_id")
        result.update(bind_values(bindings, facts))
    return schema_shape(result, contract["schema"]) | {"case_id": facts["case_id"]}


def hash_files(root, reported):
    """Check only retained files actually accounted for by the engines."""
    hashes = {}
    for entry in reported:
        name, sha = entry.get("path"), entry.get("sha256")
        if isinstance(name, str) and isinstance(sha, str):
            hashes[name] = sha
    failures = []
    for name, expected in sorted(hashes.items()):
        try:
            actual = hashlib.sha256(evidence_path(root, name).read_bytes()).hexdigest()
        except (OSError, ValueError):
            actual = None
        if actual != expected:
            failures.append(name)
    return {"verified": len(hashes) - len(failures), "mismatches": failures}


def locations_check(root, mapping, facts, tracking, discovery):
    parsed = {}

    def resolvable(ref):
        if not isinstance(ref, str) or not ref:
            return False
        file, _, mark = ref.partition("#")
        try:
            if file == "manifest":
                content = mapping
            else:
                path = evidence_path(root, file)
                if not path.is_file():
                    return False
                if mark.startswith("line="):
                    line = int(mark.partition("=")[-1])
                    if path not in parsed:
                        parsed[path] = len(path.read_text(encoding="utf-8-sig").splitlines())
                    return 1 <= line <= parsed[path]
                if mark.startswith(("page=", "section=")):
                    return bool(mark.partition("=")[-1])
                if not mark:
                    return True
                if path not in parsed:
                    parsed[path] = load(path)
                content = parsed[path]
            if mark and mark != "/":
                pointer(content, mark)
            return True
        except (OSError, ValueError, TypeError, KeyError, IndexError):
            return False

    events = [event for window in facts["result"]["windows"] for event in window["events"]]
    edges = [edge["locator"] for edge in discovery.get("edges", [])]
    refs = list(dict.fromkeys([ref for event in events for ref in event["evidence"]] + edges))
    verified = {ref for ref in refs if resolvable(ref)}
    missing = [{"event_id": event["id"], "locators": event["evidence"]} for event in events
               if not set(event["evidence"]) & verified]
    file_facts = list(tracking.get("baseline", {}).get("files", [])) if tracking.get("baseline") else []
    file_facts.extend(item for window in tracking.get("windows", []) for source in window["sources"] for item in source["files"])
    file_facts.extend(discovery.get("files", []))
    file_audit = hash_files(root, file_facts)
    return {
        "event_count": len(events), "events_without_resolved_input": missing,
        "checked_locators": len(refs), "unresolved_locators": [ref for ref in refs if ref not in verified],
        "files": file_audit,
        "scope": "Source paths and structured locations were resolved. Text and page claims require content review.",
    }


def write_projected(case, facts, out, bindings=None):
    result = contract_projection(case, facts, bindings)
    report = check_result(case, result)
    write_json(out / "result.json", result)
    write_json(out / "contract-check.json", report)
    return report


def run_case(case_path, explicit, root, work, out, bindings=None):
    case = load(case_path)
    case_id = case.get("case_id", case.get("id"))
    if case_id is None:
        raise ValueError("case identifier missing")
    minimal = out / "result.json"
    if not minimal.exists():
        write_json(minimal, {"case_id": case_id})
    mapping = copy.deepcopy(case_manifest(case, case_path, explicit, root))
    if not isinstance(mapping, Mapping) or ("case_id" in mapping and mapping["case_id"] != case_id):
        raise ValueError("mapping must match the original case identifier")
    mapping["case_id"] = case_id
    write_json(out / "replay-manifest.json", mapping)
    tracking, discovery, errors = {}, {}, []
    if "subscription" in mapping:
        work.mkdir(parents=True, exist_ok=True)
        db = connect(work / "subscriptions.sqlite")
        try:
            tracking = replay(db, mapping, root, keep_completed=True)
        except (ValueError, TypeError, KeyError, OSError) as error:
            errors.append({"stage": "replay", "message": f"{type(error).__name__}: {error}"})
        finally:
            db.close()
        if tracking:
            write_json(out / "tracking-ledger.json", tracking)
    if any(key in mapping for key in ("catalogs", "queries", "edges", "edge_files")):
        try:
            discovery = discover(mapping, root)
        except (ValueError, TypeError, KeyError, OSError) as error:
            errors.append({"stage": "discover", "message": f"{type(error).__name__}: {error}"})
        if discovery:
            write_json(out / "discovery-ledger.json", discovery)
    facts = build_facts(case_id, tracking, discovery)
    if errors:
        facts["result"]["status"] = "partial"
        facts["result"]["uncertainty"].extend(errors)
    audit = locations_check(root, mapping, facts, tracking, discovery)
    if audit["unresolved_locators"] or audit["files"]["mismatches"]:
        facts["result"]["status"] = "partial"
        facts["result"]["uncertainty"].append({"status": "unresolved_evidence", "locator": "evidence-check.json"})
    write_json(out / "evidence-check.json", audit)
    write_json(out / "case-facts.json", facts)
    report = write_projected(case, facts, out, bindings)
    return {
        "status": facts["result"]["status"], "case_id": case_id, "output": str(out / "result.json"),
        "contract_status": report["status"], "contract_errors": report["errors"], "events": audit["event_count"],
        "unsupported_events": len(audit["events_without_resolved_input"]), "stages_failed": errors,
        "queries": len(discovery.get("queries", [])), "queued": facts["result"]["queued_count"],
    }
