"""Command-line entry point. Reads only files under the supplied input root."""

import argparse
import json
import re
import sys
from itertools import islice
from pathlib import Path

from assemble import build_bundle, judgment_template, merge_judgments, project, write_outputs
from contract import check_anchors, check_artifacts, check_result, get_contract, materialize_linked_tables
from discovery import discover, find_case, write_plan
from identity import Resolver, coverage, merge
from sources import adapt_source, embedded_query, escape, load_json, map_row, read_rows, write_json
from workflows import compare_imports, expand, quality, queries, read_graph, screen


FAILURES = {"not_provided", "not_run", "rate_limited", "permission_denied", "timeout", "error", "unavailable"}
STAGES = ("sources", "queries", "references", "expand", "imports")


def discover_case(root, case_path=None):
    plan, report = discover(root, case_path)
    return plan, report


def assemble_case(root, plan, ledger, case_path=None, judgments=None, result_dir=None,
                  work_dir=None, override=None, native=None):
    if isinstance(judgments, (str, Path)):
        judgments = load_json(judgments)
    if isinstance(override, (str, Path)):
        override = load_json(override)
    if judgments is not None:
        plan = merge_judgments(plan, judgments)
        ledger = run(root, plan)
        if work_dir:
            write_json(Path(work_dir) / "ledger.final.json", ledger)
    if work_dir:
        write_json(Path(work_dir) / "plan.final.json", plan)
    if case_path is not None:
        case = load_json(case_path)
    else:
        _, case = find_case(root)
        case = case or {}
    bundle = build_bundle(case, ledger)
    result, gaps = project(bundle, case)
    overrides = []
    if isinstance(override, dict):
        for key, value in override.items():
            result[key] = value
            overrides.append(key)
        overridden_paths = {f"result/{escape(key)}" for key in override}
        gaps = [gap for gap in gaps if not any(gap["path"] == prefix or gap["path"].startswith(prefix + "/")
                                               for prefix in overridden_paths)]
    if native is not None:
        result = load_json(native)
        gaps = []
        overrides.append("native")
    blocking = any(gap.get("blocking") for gap in gaps)
    contract_errors, unchecked = check_result(case, result) if case else ([], [])
    evidence_errors, evidence_manual = check_anchors(result, root)
    contract_errors.extend(evidence_errors)
    unchecked.extend(evidence_manual)
    if result_dir is not None:
        output_dir = Path(result_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        artifact_errors, artifact_manual = check_artifacts(case, result, output_dir, pending_result=True)
        contract_errors.extend(artifact_errors)
        unchecked.extend(artifact_manual)
    final_ok = not blocking and not contract_errors
    report = {"case_id": bundle.get("case_id"), "ledger_state": ledger.get("ledger_state"),
              "counts": bundle.get("counts"), "sources": bundle.get("sources", []),
              "topic_sources": bundle.get("topic_sources", []),
              "source_gaps": bundle.get("uncertainty", {}).get("source_gaps", []),
              "contract_errors": contract_errors, "unchecked": unchecked,
              "blocking_gaps": sum(bool(gap.get("blocking")) for gap in gaps), "final_written": final_ok,
              "screened": [record["id"] for record in bundle.get("records", [])
                           if record.get("decision") in {"include", "exclude", "review"}]}
    files = write_outputs(result_dir, result, report, gaps, overrides=overrides,
                          final_ok=final_ok, contract_errors=contract_errors, work_dir=work_dir)
    if work_dir:
        write_json(Path(work_dir) / "result.canonical.json", bundle)
    return result, gaps, report, ledger, files


def brief_anchor(selected):
    evidence = {key: selected[key] for key in ("source", "file", "locator", "pointer", "lines") if key in selected}
    locator = selected.get("locator")
    pointer = selected.get("pointer")
    if (isinstance(locator, str) and (locator == "" or locator.startswith("/"))
            and isinstance(pointer, str) and (pointer == "" or pointer.startswith("/"))):
        evidence["json_pointer"] = locator + pointer
    return evidence


def query_summary(item, doi_by_work):
    keys = ("id", "state", "mode", "predicate", "batches", "works_in_response_order", "iteration",
            "bounded_batches", "error", "scope_states", "raw_occurrences", "unique_editions", "match_unit",
            "incomplete_batches", "unknown_editions", "hard_exclusions")
    view = {key: item[key] for key in keys if key in item}
    view["hits"] = len(item["hits"])
    if "works_in_response_order" in item:
        view["dois_in_response_order"] = [doi_by_work.get(work) for work in item["works_in_response_order"]]
    if item.get("source_stats"):
        view["source_stats"] = [
            {key: source[key] for key in ("source", "state", "status", "retained_rows", "reported_total",
                                         "observed_totals", "unique_editions", "edition_ids", "repeated_editions", "states")}
            | {"repeated_dois": [doi_by_work[work] for work in source["repeated_editions"] if doi_by_work.get(work)]}
            for source in item["source_stats"]
        ]
    if item.get("mode") == "local":
        found = set(item.get("works_in_response_order", []))
        view["unknown_editions"] = list(dict.fromkeys(row["work"] for row in item["outcomes"]
                                                     if row["state"] == "unknown" and row["work"] and row["work"] not in found))
        if item.get("match_unit") == "edition":
            view["term_evidence"] = {row["work"]: [{"term": match["term"], "quote": match["quote"],
                                                   **terminal_anchor(brief_anchor(match))}
                                                  for match in row["matched_terms"]]
                                     for row in item["outcomes"] if row["state"] == "match"}
    if item.get("iteration") and "added_hits" in item["iteration"]:
        view["iteration"] = dict(item["iteration"])
        view["iteration"]["dois"] = {key: [doi_by_work.get(work) for work in item["iteration"][key]]
                                     for key in ("added_hits", "retained_hits", "no_longer_hits")}
    return view


def reference_summary(item, graphs):
    graph_states = item.get("graph_states", {})
    result = {key: item[key] for key in ("id", "state", "max_depth", "seeds", "comparison", "error") if key in item}
    result["graph_gaps"] = {key: {"state": state, "file": graphs[key].get("file"), "issues": graphs[key].get("issues", []),
                                  "error": graphs[key].get("error")} for key, state in graph_states.items() if state != "read"}
    groups = item.get("paths_by_seed", {}).values()
    if not groups and len(item.get("seeds", [])) == 1:
        groups = [{"seed": item["seeds"][0], "paths_by_direction": item.get("paths_by_direction", {}),
                   "unresolved": item.get("unresolved_edge_evidence", [])}]
    result["paths"], result["boundaries"] = [], []
    for group in groups:
        seed = group["seed"]["input"]
        for direction, rows in group["paths_by_direction"].items():
            for row in sorted(rows, key=lambda path: (path["hops"], path["work"])):
                steps = [{"id": edge["source_edge_id"] if edge["source_edge_id"] is not None else edge["edge"],
                          "file": edge["file"], "pointer": edge["locator"], "from": edge["from_work"], "to": edge["to_work"]}
                         for edge in row["path"]]
                result["paths"].append({"seed": seed, "direction": direction, "target": row["work"],
                                        "hops": row["hops"], "steps": steps})
        result["boundaries"].extend({"seed": seed, "direction": gap["direction"], "target": gap["endpoint"]["input"],
                                     "from_work": gap["from_work"], "id": gap["source_edge_id"] if gap["source_edge_id"] is not None else gap["edge"],
                                     "file": gap["file"], "pointer": gap["locator"]} for gap in group["unresolved"])
    return result


def import_summary(item, doi_by_work):
    view = {key: item[key] for key in ("id", "state", "present_in_both", "only_observed_in_previous",
                                       "only_observed_in_current", "reason", "error", "observed_field_differences",
                                       "works_with_metadata_on_both_sides") if key in item}
    for name in ("previous", "current"):
        if name in item:
            state = item[name]
            entries = []
            for row in state["observed_entries"]:
                entries.append({key: row[key] for key in ("work", "input", "state", "candidates") if key in row}
                               | {"doi": doi_by_work.get(row["work"])} | terminal_anchor(brief_anchor(row)))
            view[name] = state | {"entries": entries}
    return view


def prepare_case(root, work, case_path=None, judgments=None, limit=None, result_dir=None, plan_path=None):
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    plan, discovery = discover_case(root, case_path)
    if plan_path:
        supplied = load_json(plan_path)
        if discovery.get("case_file") and supplied.get("case_id") != plan["case_id"]:
            raise ValueError("The supplied plan has a different case_id")
        plan = supplied
    ledger = run(root, plan)
    write_json(work / "plan.json", plan)
    write_json(work / "discovery.json", discovery)
    write_json(work / "ledger.json", ledger)
    case = load_json(case_path) if case_path else (find_case(root)[1] or {})
    hints = None
    if isinstance(case, dict):
        hints = {key: case[key] for key in ("research_question", "question", "objective", "topic",
                                            "inclusion_criteria", "exclusion_criteria") if key in case}
    template = judgment_template(case, ledger, limit=limit, hints=hints or None)
    judgment_path = work / "judgments.json"
    if isinstance(judgments, (str, Path)):
        judgment_path = Path(judgments)
        template = load_json(judgment_path)
    elif judgment_path.exists():
        write_json(work / "judgments.template.json", template)
    else:
        write_json(judgment_path, template)
    decisions = [item for item in template.get("works", []) if item.get("decision") in {"include", "exclude", "review"}]
    raw = {item["id"]: item for item in ledger["occurrences"]}
    batches = {item["id"]: item for item in ledger["batches"]}
    bundle = build_bundle(case, ledger)
    scopes = {record["id"]: record["evidence_scope"] for record in bundle["records"]}
    records = []
    for edition in ledger["works"]:
        fields = {field: edition["fields"].get(field, {}).get("selected")
                  for field in ("doi", "pmid", "title", "year", "venue", "type", "abstract")}
        evidence, conflicts = {}, {}
        for field, selected in fields.items():
            choices = edition["fields"].get(field, {})
            if selected:
                evidence[field] = brief_anchor(selected)
                if isinstance(selected.get("raw"), str):
                    evidence[field]["raw_excerpt"] = selected["raw"][:450 if field == "abstract" else 250]
            if choices.get("has_alternatives") or choices.get("state") == "conflict":
                if field != "abstract":
                    conflicts[field] = [{"value": item["value"], **brief_anchor(item)}
                                        for item in choices["observations"] if item["state"] == "present"]
        observed_fields = {}
        for field in ("doi", "title", "year", "venue", "indexed_date"):
            observations = edition["fields"].get(field, {}).get("observations", [])
            present = [{"value": item["value"], **brief_anchor(item), "source": batches[item["batch"]]["source_label"]}
                       for item in observations if item["state"] == "present"]
            if present:
                observed_fields[field] = present
        source_records = [{"source": batches[raw[member]["batch"]]["source_label"],
                           "file": raw[member]["file"], "locator": raw[member]["locator"]}
                          for member in edition["members"]]
        records.append({"id": edition["id"], "sources": edition["sources"], "members": edition["members"],
                        "scope": scopes[edition["id"]],
                        "source_records": source_records,
                        "source_labels": list(dict.fromkeys(item["source"] for item in source_records)),
                        "aliases": sorted({str(alias["value"]) for member in edition["members"]
                                           for alias in raw[member]["aliases"]}),
                        "fields": {field: selected.get("value") if selected else None
                                   for field, selected in fields.items() if field != "abstract"},
                        "evidence": evidence, "field_observations": observed_fields,
                        **({"field_conflicts": conflicts} if conflicts else {})})
    doi_by_work = {record["id"]: record["fields"]["doi"] for record in records}
    preview = None
    if get_contract(case)[0] is not None:
        try:
            draft, gaps = project(bundle, case)
            write_json(work / "result.preview.json", {"result": draft, "unmapped": gaps})
            preview = {"file": "result.preview.json", "blocking_fields": [gap["path"] for gap in gaps if gap.get("blocking")]}
        except (TypeError, ValueError, KeyError) as exc:
            preview = {"issue": f"Build the native result from the case contract. Mechanical projection failed: {exc}"}
    topic_sources = ledger["topic_coverage"]["per_source"]
    labels = {batch["source"]: batch["source_label"] for batch in reversed(ledger["batches"])}
    shared = []
    for pair in ledger["topic_coverage"]["overlaps"]:
        left, right = pair["sources"]
        editions = sorted(set(topic_sources[left]["works"]) & set(topic_sources[right]["works"]))
        shared.append({"sources": pair["sources"], "editions": editions,
                       "dois": [doi_by_work[work] for work in editions]})
    summary = {
        "case_id": ledger.get("case_id"),
        "ledger_state": ledger.get("ledger_state"),
        "batches": [{"id": item["id"], "source": item["source_label"], "role": item["role"],
                     "state": item["state"], "rows": item["retained_rows"], "file": item.get("file"),
                     "request": item.get("request"), "request_evidence": item.get("request_evidence"),
                     "pagination": item.get("pagination")} for item in ledger["batches"]],
        "counts": {"raw_occurrences": ledger["coverage"].get("raw_occurrences"),
                   "unique_editions": ledger["coverage"].get("unique_editions"),
                   "topic_raw_occurrences": ledger.get("topic_coverage", {}).get("raw_occurrences"),
                   "topic_unique_editions": ledger.get("topic_coverage", {}).get("unique_editions")},
        "topic_coverage": {key: {"source_label": labels.get(key, key), "editions": value["works"],
                                 "only_here": value["exclusive_in_inputs"],
                                 "dois": [doi_by_work[work] for work in value["works"]],
                                 "only_here_dois": [doi_by_work[work] for work in value["exclusive_in_inputs"]]}
                           for key, value in topic_sources.items()},
        "topic_shared": shared,
        "outside_topic": [item["id"] for item in records if "topic_search" not in item["scope"]],
        "outside_topic_dois": [item["fields"]["doi"] for item in records
                               if "topic_search" not in item["scope"] and item["fields"]["doi"]],
        "queries": [query_summary(item, doi_by_work) for item in ledger["queries"]],
        "source_gaps": ledger.get("source_gaps", []),
        "bounded_pages": ledger.get("bounded_pages", []),
        "identity_review": len(ledger.get("identity_review", [])),
        "unclassified": discovery.get("unclassified", []),
        "warnings": discovery.get("warnings", []),
        "pending": discovery.get("pending", []),
        "preview": preview,
        "judgments_filled": len(decisions),
        "judgments_unassessed": len(template.get("works", [])) - len(decisions),
        "works": records,
        "reference_edges": [{key: edge[key] for key in ("id", "source_edge_id", "file", "locator", "observed_relation", "from", "to", "is_citation")}
                            for edge in ledger["reference_edges"]],
        "reference_expansions": ledger["reference_expansions"],
        "reference_paths": [reference_summary(item, ledger["graphs"]) for item in ledger["reference_expansions"]],
        "import_comparisons": [import_summary(item, doi_by_work) for item in ledger["local_import_comparisons"]],
        "quality_claims": [claim | {"evidence": claim["evidence"] | brief_anchor(claim["evidence"])}
                           for claim in ledger["quality"]["observed_claims"]
                           if claim.get("target") or claim.get("claim") in {"type", "publication_status"}],
    }
    write_json(work / "summary.json", summary)
    lines = ["# Prepared federation run", "",
             f"- Case: {summary['case_id']}",
             f"- Ledger state: {summary['ledger_state']}",
             f"- Records: {summary['counts']['raw_occurrences']} occurrences / {summary['counts']['unique_editions']} editions (all evidence)",
             f"- Topic coverage: {summary['counts']['topic_raw_occurrences']} occurrences / {summary['counts']['topic_unique_editions']} editions (search batches only)",
             f"- Judgments: {summary['judgments_filled']} filled, {summary['judgments_unassessed']} unassessed", "",
             "## Batches", ""]
    lines += [f"- {item['id']} [{item['role']}] {item['source']}: {item['state']}, "
              f"{item['rows'] if item['rows'] is not None else 'unknown'} row(s)"
              for item in summary["batches"]]
    lines += ["", "## Queries", ""]
    lines += [f"- {item['id']}: {item['state']}, {item['hits']} hit(s)" for item in summary["queries"]] or ["- none"]
    lines += ["", "## Unresolved", ""]
    if summary["source_gaps"]:
        lines += [f"- gap: {item.get('batch')} ({item.get('source')}) {item.get('state')}" for item in summary["source_gaps"]]
    if summary["bounded_pages"]:
        lines += [f"- bounded page: {item}" for item in summary["bounded_pages"]]
    if summary["unclassified"]:
        lines += [f"- unclassified: {item.get('file')} ({item.get('reason')})" for item in summary["unclassified"]]
    if summary["warnings"]:
        lines += [f"- warning: {item.get('file')} {item.get('issue')}" for item in summary["warnings"]]
    if summary["pending"]:
        lines += [f"- pending parameter: {item.get('id')} {item.get('reason')}" for item in summary["pending"]]
    if summary["identity_review"]:
        lines.append(f"- identity review pairs: {summary['identity_review']}")
    if not any((summary["source_gaps"], summary["bounded_pages"], summary["unclassified"],
                summary["warnings"], summary["pending"], summary["identity_review"])):
        lines.append("- none observed in the supplied evidence")
    lines += ["", "## First 20 records", ""]
    lines += [f"- {item['id']} | {item['fields']['year']} | {(item['fields']['title'] or '')[:110]}"
              for item in summary["works"][:20]] or ["- none"]
    lines += ["", f"Judgment template: {judgment_path}", "Fill decisions and reasons there, then run assemble (or prepare with --judgments)."]
    (work / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    if result_dir and decisions:
        assemble_case(root, plan, ledger, case_path=case_path, judgments=judgment_path,
                      result_dir=result_dir, work_dir=work)
    return plan, discovery, ledger, template, summary


def terminal_anchor(anchor):
    value = dict(anchor)
    if "json_pointer" in value:
        value["pointer"] = value.pop("json_pointer")
        value.pop("locator", None)
    value.pop("raw_excerpt", None)
    return value


def terminal_record(record):
    if not isinstance(record, dict):
        return record
    row = {key: record[key] for key in ("id", "fields", "scope", "sources", "source_labels", "aliases")}
    row["evidence"] = {field: terminal_anchor(anchor) for field, anchor in record["evidence"].items()}
    if index_dates := record.get("field_observations", {}).get("indexed_date"):
        row["index_dates"] = [terminal_anchor(anchor) for anchor in index_dates]
    if record.get("field_conflicts"):
        row["field_conflicts"] = {field: [terminal_anchor(anchor) for anchor in anchors[:4]]
                                  for field, anchors in record["field_conflicts"].items()}
    return row


def terminal_summary(summary):
    """Bound terminal size while keeping the complete evidence packet on disk."""
    limits = {"works": 16, "reference_edges": 24, "quality_claims": 12, "queries": 12, "batches": 24}
    result = {key: value[:limits[key]] if key in limits else value for key, value in summary.items()
              if key not in {"judgments_filled", "judgments_unassessed"}}
    omitted = {}
    if result.get("reference_paths"):
        for key in ("reference_expansions", "reference_edges"):
            if result.get(key):
                omitted[key] = len(summary[key])
                result.pop(key)
    if result["works"] and isinstance(result["works"][0], dict):
        topic = [item for item in summary["works"] if "topic_search" in item["scope"]]
        supplemental = [item for item in summary["works"] if "topic_search" not in item["scope"]]
        selected = topic[:limits["works"] - min(2, len(supplemental))]
        selected += supplemental[:limits["works"] - len(selected)]
        result["works"] = [terminal_record(record) for record in selected]
    if "import_comparisons" in result:
        result["import_comparisons"] = [dict(item) for item in result["import_comparisons"]]
        for item in result["import_comparisons"]:
            for name in ("previous", "current"):
                if name in item:
                    item[name] = {key: item[name][key] for key in ("state", "entries", "unavailable_or_partial_batches")}
    omitted.update({key: len(summary[key]) - len(result[key]) for key in limits
                    if key in result and len(summary[key]) > len(result[key])})

    def over_budget():
        return len(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > 18000

    if (result["works"] and isinstance(result["works"][0], dict)
            and over_budget()):
        for record in result["works"]:
            record["evidence"] = {field: anchor for field, anchor in record["evidence"].items()
                                  if field in {"title", "year", "venue"}}
        omitted["work_field_details"] = len(result["works"])
        while len(result["works"]) > 8 and over_budget():
            result["works"].pop(-3 if len(supplemental) >= 2 and topic else -1)
            omitted["works"] = len(summary["works"]) - len(result["works"])
    if over_budget():
        for key in ("reference_expansions", "reference_edges", "quality_claims",
                    "reference_paths", "import_comparisons", "queries", "batches"):
            if result.get(key) and over_budget():
                omitted[key] = len(summary[key])
                result.pop(key)
    if omitted:
        result["additional_in_summary_json"] = omitted
    return result


def scan(root):
    def shapes(value, path="", depth=0):
        if isinstance(value, list):
            sample = value[0] if value else None
            yield {"pointer": path, "items": len(value), "first_keys": list(sample)[:24] if isinstance(sample, dict) else None}
        elif isinstance(value, dict) and depth < 4:
            for key, item in value.items():
                yield from shapes(item, f"{path}/{escape(key)}", depth + 1)

    files = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or not path.resolve().is_relative_to(root):
            continue
        entry = {"path": path.relative_to(root).as_posix(), "bytes": path.stat().st_size}
        if path.suffix.casefold() == ".json":
            try:
                value = load_json(path)
                if isinstance(value, dict):
                    entry["keys"] = list(value)[:40]
                entry["arrays"] = list(islice(shapes(value), 48))
            except (ValueError, OSError) as exc:
                entry["read_issue"] = str(exc)
        files.append(entry)
    return {"files": files}


def check_plan(plan):
    if not isinstance(plan, dict) or "sources" not in plan:
        raise ValueError("The plan needs an object with a sources array")
    for section in (*STAGES, "screening"):
        specs = plan.get(section, [])
        if not isinstance(specs, list) or any(not isinstance(item, dict) for item in specs):
            raise ValueError(f"The {section} section must be an array of objects")
        if section in STAGES:
            keys = [item.get("id") for item in specs]
            if any(not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", key) for key in keys):
                raise ValueError(f"Use nonempty letters/digits/._- identifiers in {section}")
            if len(set(keys)) != len(keys):
                raise ValueError(f"Ids must be unique within {section}")
    priorities = plan.get("field_priority", {})
    if not isinstance(priorities, dict) or any(not isinstance(order, list) or not all(isinstance(item, str) for item in order)
                                               for order in priorities.values()):
        raise ValueError("The field_priority map needs an ordered array of source names per field")
    if type(plan.get("allow_title_match", True)) is not bool:
        raise ValueError("allow_title_match must be true or false")


def source_batch(root, spec):
    label = spec["source"]
    family = adapt_source(label)
    adapter = spec.get("adapter", family)
    source = family if family != "generic" else label
    declared = spec.get("state")
    role = spec.get("role", "metadata")
    if role not in {"search", "metadata"} or adapter not in {"generic", "crossref", "europe_pmc", "publisher"}:
        raise ValueError("Invalid source role or adapter")
    info = {"id": spec["id"], "source": source, "source_label": label, "adapter": adapter,
            "role": role, "file": spec.get("file"),
            "request": spec.get("request"), "request_evidence": spec.get("request_evidence"), "snapshot": spec.get("snapshot"),
            "declared_state": declared, "reason": spec.get("reason"), "rows": 0, "retained_rows": None, "issues": []}
    if not info["file"]:
        info["state"] = declared if declared in FAILURES else "not_provided"
        return info, []
    try:
        rows, metadata, issues = read_rows(root, spec, adapter)
        info.update(metadata)
        info["issues"] = issues
        fields = spec.get("fields", {})
        if not isinstance(fields, dict) or any(not isinstance(paths, (str, list)) for paths in fields.values()):
            raise ValueError("Field overrides must be a map from a field to JSON pointer(s)")
        mapped = [map_row(row, adapter, fields, locator, info["file"], info["id"], source, lines,
                          f"{info['id']}:{index}") | {"adapter": adapter}
                  for index, (locator, row, lines) in enumerate(rows, 1)]
        info["rows"] = len(mapped)
        info["unassigned_rows"] = sum(bool(row["issues"]) for row in mapped)
        receipts = info.get("observed_response", {})
        if role == "search" and info["request"] is None:
            request, pointer = embedded_query(receipts.get, adapter)
            if request is not None:
                info["request"] = request
                info["request_evidence"] = f"{info['file']}#{pointer}"
        http_status = receipts.get("/http_status", receipts.get("/status_code"))
        response_state = receipts.get("/status")
        response_state = response_state.strip().casefold() if isinstance(response_state, str) else None
        if type(http_status) is int and http_status >= 400:
            declared = {401: "permission_denied", 403: "permission_denied", 408: "timeout", 429: "rate_limited"}.get(http_status, "error")
            info["reason"] = info["reason"] or f"Observed HTTP status {http_status}"
        elif response_state in FAILURES | {"failed", "failure", "unauthorized", "forbidden", "partial"}:
            declared = {"failed": "error", "failure": "error", "unauthorized": "permission_denied",
                        "forbidden": "permission_denied"}.get(response_state, response_state)
            info["reason"] = info["reason"] or f"Observed response status {response_state}"
        total = receipts.get("/hitCount", receipts.get("/message/total-results"))
        cursor = receipts.get("/nextCursorMark", receipts.get("/message/next-cursor"))
        if declared in FAILURES and not mapped:
            info["state"] = declared
        elif issues or info["unassigned_rows"] or declared in FAILURES | {"partial"}:
            info["state"] = "partial"
        else:
            info["state"] = "captured" if mapped else "observed_empty"
        if mapped or info["state"] == "observed_empty":
            info["retained_rows"] = len(mapped)
        if role == "search":
            retained = info["retained_rows"]
            info["pagination"] = {"reported_total": total, "cursor_present": bool(cursor) if retained is not None else None,
                                  "selected_rows": retained,
                                  "more_reported_than_selected": type(total) is int and retained is not None and total > retained}
        return info, mapped
    except (OSError, KeyError, IndexError, TypeError, ValueError) as exc:
        info["state"] = declared if declared in FAILURES else "error"
        info["issues"].append({"reason": str(exc)})
        return info, []


def topic_coverage(batches, occurrences, works, membership):
    searching = [batch for batch in batches if batch["role"] == "search"]
    if not searching:
        return {"scope": "no_search_receipts", "raw_occurrences": 0, "unique_editions": 0,
                "per_source": {}, "overlaps": [], "note": "No batch carries an executed topic query."}
    ids = {batch["id"] for batch in searching}
    rows = [row for row in occurrences if row["batch"] in ids]
    subset = {row["id"]: membership[row["id"]] for row in rows if row["id"] in membership}
    works = [work for work in works if any(member in subset for member in work["members"])]
    result = coverage(searching, rows, works, subset)
    result["scope"] = "search_batches_only"
    return result


def run(root, plan):
    check_plan(plan)
    batches, occurrences = {}, []
    for spec in plan["sources"]:
        source, rows = source_batch(root, spec)
        batches[source["id"]] = source
        occurrences.extend(rows)
    priorities = plan.get("field_priority", {})
    works, membership, joins, review = merge(occurrences, priorities, plan.get("allow_title_match", True))
    resolver = Resolver(occurrences, membership)
    query_results = queries(plan.get("queries", []), batches, occurrences, membership)
    edges, graphs = read_graph(root, plan.get("references", []), resolver)
    paths = expand(plan.get("expand", []), edges, graphs, resolver, query_results)
    imports = compare_imports(root, plan.get("imports", []), batches, occurrences, membership, resolver, priorities)
    screening = screen(plan.get("screening", []), works, occurrences, membership, resolver)
    gaps = [{"batch": batch["id"], "source": batch["source"], "state": batch["state"], "reason": batch["reason"],
             "issues": batch["issues"], "unassigned_rows": batch.get("unassigned_rows", 0)}
            for batch in batches.values() if batch["state"] not in {"captured", "observed_empty"}]
    bounds = [batch["id"] for batch in batches.values() if batch.get("pagination", {}).get("more_reported_than_selected")]
    available = any(batch["state"] in {"captured", "observed_empty", "partial"} for batch in batches.values())
    pending = any(item["state"] in {"partial", "blocked", "unavailable"}
                  for item in [*query_results.values(), *graphs.values(), *paths, *imports])
    pending = (pending or any(work["identity_conflicts"] for work in works) or bool(screening["rejected_assessments"])
               or any(item.get("reason") == "incompatible_identity" for item in review))
    topic = topic_coverage(list(batches.values()), occurrences, works, membership)
    return {"ledger_version": "1.0", "case_id": plan.get("case_id"), "scope": "supplied_material_only",
            "ledger_state": "blocked" if not available else "partial" if gaps or pending else "evaluated",
            "batches": list(batches.values()), "occurrences": occurrences, "works": works, "membership": membership,
            "unassigned_occurrences": [row["id"] for row in occurrences if row["id"] not in membership],
            "identity_joins": joins, "identity_review": review, "coverage": coverage(batches.values(), occurrences, works, membership),
            "topic_coverage": topic, "source_gaps": gaps, "bounded_pages": bounds, "queries": list(query_results.values()), "graphs": graphs,
            "reference_edges": edges, "reference_expansions": paths, "local_import_comparisons": imports,
            "quality": quality(occurrences, membership, resolver), "screening": screening}



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    scanner = commands.add_parser("scan", help="Inventory files and JSON array locations")
    scanner.add_argument("--input", type=Path, required=True)
    scanner.add_argument("--out", type=Path, required=True)
    runner = commands.add_parser("run", help="Generate the intermediate evidence ledger")
    runner.add_argument("--input", type=Path, required=True)
    runner.add_argument("--plan", type=Path, required=True)
    runner.add_argument("--out", type=Path, required=True)
    verifier = commands.add_parser("check", help="Check ledger replay and/or case-native result structure")
    verifier.add_argument("--input", type=Path)
    verifier.add_argument("--plan", type=Path)
    verifier.add_argument("--ledger", type=Path)
    verifier.add_argument("--case", type=Path)
    verifier.add_argument("--result", type=Path)
    verifier.add_argument("--evidence-root", type=Path, help="Verify supported evidence anchors against the case input")
    verifier.add_argument("--materialize-tables", action="store_true", help="Create missing, explicitly linked CSV/TSV after result.json exists")
    discoverer = commands.add_parser("discover", help="Recognise supplied responses and draft a replay plan")
    discoverer.add_argument("--input", type=Path, required=True)
    discoverer.add_argument("--out", type=Path, required=True)
    discoverer.add_argument("--report", type=Path)
    discoverer.add_argument("--case", type=Path)
    judger = commands.add_parser("judge", help="Write a compact, evidence-anchored judgment template")
    judger.add_argument("--input", type=Path, required=True)
    judger.add_argument("--ledger", type=Path, required=True)
    judger.add_argument("--out", type=Path, required=True)
    judger.add_argument("--case", type=Path)
    judger.add_argument("--limit", type=int)
    assembler = commands.add_parser("assemble", help="Project the ledger onto the case output contract")
    assembler.add_argument("--input", type=Path, required=True)
    assembler.add_argument("--plan", type=Path, required=True)
    assembler.add_argument("--ledger", type=Path, required=True)
    assembler.add_argument("--out", type=Path, required=True)
    assembler.add_argument("--case", type=Path)
    assembler.add_argument("--judgments", type=Path)
    assembler.add_argument("--override", type=Path)
    assembler.add_argument("--native", type=Path)
    assembler.add_argument("--work", type=Path)
    preparer = commands.add_parser("prepare", help="Discover, replay, write the judgment template and a short summary")
    preparer.add_argument("--input", type=Path, required=True)
    preparer.add_argument("--work", type=Path, required=True)
    preparer.add_argument("--case", type=Path)
    preparer.add_argument("--plan", type=Path, help="Replay a corrected plan and regenerate its evidence summary")
    preparer.add_argument("--judgments", type=Path)
    preparer.add_argument("--limit", type=int)
    preparer.add_argument("--result", type=Path)
    preparer.add_argument("--brief", action="store_true", help="Print the evidence summary as compact JSON")
    args = parser.parse_args()
    try:
        if args.command in {"scan", "run", "discover"}:
            root = args.input.resolve(strict=True)
            if not root.is_dir():
                raise ValueError("The input root must be a directory")
            if args.command == "scan":
                output = scan(root)
                write_json(args.out, output)
                print(f"Inventoried {len(output['files'])} files")
            elif args.command == "run":
                output = run(root, load_json(args.plan))
                write_json(args.out, output)
                print(f"{output['ledger_state']}: {len(output['occurrences'])} occurrence(s), {len(output['works'])} edition(s)")
            else:
                plan, report = discover_case(root, args.case)
                write_plan(args.out, plan)
                if args.report:
                    write_json(args.report, report)
                print(f"Discovered {len(plan['sources'])} batch(es), {len(plan['queries'])} query(ies), "
                      f"{len(report['unclassified'])} unclassified file(s)")
            return 0
        if args.command == "prepare":
            root = args.input.resolve(strict=True)
            plan, discovery, ledger, template, summary = prepare_case(
                root, args.work, case_path=args.case, judgments=args.judgments,
                limit=args.limit, result_dir=args.result, plan_path=args.plan)
            if args.brief:
                print(json.dumps(terminal_summary(summary), ensure_ascii=False, separators=(",", ":")))
            else:
                counts = summary["counts"]
                print(f"Prepared {args.work}/summary.md: {counts['raw_occurrences']} occurrence(s), "
                      f"{counts['unique_editions']} edition(s), topic {counts['topic_unique_editions']}; "
                      f"{summary['judgments_unassessed']} judgment row(s) to fill")
            return 0
        if args.command == "judge":
            root = args.input.resolve(strict=True)
            ledger = load_json(args.ledger)
            case = load_json(args.case) if args.case else (find_case(root)[1] or {})
            hints = None
            if isinstance(case, dict):
                hints = {key: case[key] for key in ("research_question", "question", "objective", "topic",
                                                    "inclusion_criteria", "exclusion_criteria") if key in case}
            template = judgment_template(case, ledger, limit=args.limit, hints=hints or None)
            write_json(args.out, template)
            print(f"Wrote {len(template['works'])} judgment row(s) to {args.out}")
            return 0
        if args.command == "assemble":
            root = args.input.resolve(strict=True)
            plan = load_json(args.plan)
            ledger = load_json(args.ledger)
            judgments = load_json(args.judgments) if args.judgments else None
            override = load_json(args.override) if args.override else None
            result, gaps, report, final_ledger, files = assemble_case(
                root, plan, ledger, case_path=args.case, judgments=judgments,
                result_dir=args.out, work_dir=args.work, override=override, native=args.native)
            errors, unchecked = report["contract_errors"], report["unchecked"]
            for issue in errors:
                print("ERROR", issue, file=sys.stderr)
            for issue in unchecked:
                print("MANUAL CHECK", issue)
            status = "result.json" if report.get("final_written") else "result.draft.json (blocked by gaps or contract errors)"
            print(f"Assembled {args.out / status}: {len(gaps)} structural gap(s) "
                  f"({report.get('blocking_gaps', 0)} blocking), {len(errors)} contract error(s); "
                  f"ledger {final_ledger['ledger_state']}")
            return not report.get("final_written")
        errors, unchecked = [], []
        if args.input and args.plan and args.ledger:
            regenerated = run(args.input.resolve(strict=True), load_json(args.plan))
            if regenerated != load_json(args.ledger):
                errors.append("The ledger differs from a fresh replay of the declared inputs and plan")
        elif args.input or args.plan or args.ledger:
            parser.error("Ledger replay requires --input, --plan and --ledger together")
        if args.case and args.result:
            case, result = load_json(args.case), load_json(args.result)
            contract_errors, unchecked = check_result(case, result)
            errors.extend(contract_errors)
            if args.materialize_tables:
                output_dir = args.result.parent.resolve()
                if args.result.name != "result.json":
                    parser.error("--materialize-tables requires the native output result.json")
                if output_dir.is_relative_to((args.evidence_root or args.case.parent).resolve()):
                    parser.error("Linked tables must be written outside the supplied evidence root")
                if not contract_errors:
                    created, diagnostics = materialize_linked_tables(case, result, output_dir)
                    for name in created:
                        print("WROTE", name)
                    for issue in diagnostics:
                        if ": created from " in issue or ": existing file left untouched" in issue:
                            print("TABLE", issue)
                        else:
                            unchecked.append(issue)
            artifact_errors, artifact_manual = check_artifacts(case, result, args.result.parent)
            errors.extend(artifact_errors)
            unchecked.extend(artifact_manual)
            if args.evidence_root:
                anchor_errors, anchor_manual = check_anchors(result, args.evidence_root)
                errors.extend(anchor_errors)
                unchecked.extend(anchor_manual)
        elif args.case or args.result or args.materialize_tables or not args.ledger:
            parser.error("Case-native result checking requires --case and --result together")
        for issue in errors:
            print("ERROR", issue, file=sys.stderr)
        for issue in unchecked:
            print("MANUAL CHECK", issue)
        if not errors:
            print("Mechanical checks passed within the implemented scope")
        return bool(errors)
    except (OSError, KeyError, IndexError, TypeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
