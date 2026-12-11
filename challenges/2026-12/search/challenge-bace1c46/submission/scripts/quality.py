#!/usr/bin/env python3
"""Prepare, assemble and verify a source-bound research quality appraisal."""

import argparse
import csv
import json
import sys
from io import StringIO
from pathlib import Path

sys.dont_write_bytecode = True

from claims import matches_fact, review_facts, target_coverage
from contract import apply_contract, contract_fields, declared_files, pointer_value, project_declared, result_spec, validate_fields
from retained import has_identity, identity, records_from, review_edges, review_iterations, review_states, source_identifies
from sources import EvidenceIndex, build_inventory, digest, dump, extracted, local_path, read_json, write_text


VERSION = "1.1.0"
RUBRIC = Path(__file__).resolve().parents[1] / "references" / "rubric.json"
RATINGS = {"low", "some_concerns", "high", "insufficient", "not_applicable"}
BIAS_SIGNALS = {"low": "none_observed", "some_concerns": "possible", "high": "documented_risk", "insufficient": "insufficient", "not_applicable": "not_applicable"}
ROLES_FOR_JUDGMENT = {"full_text", "supplement", "protocol"}
LIMITED_ACCESS = {"abstract_only", "metadata_only", "unavailable"}
LANES = ("candidates", "search_log", "screening", "reference_graph", "iteration_log", "local_state", "omissions")
STATUS_VOCABULARY = {"complete": {"complete", "completed", "success", "ok"}, "partial": {"partial", "incomplete", "partial_success"}, "no_results": {"no_results", "empty", "no_result"}, "failed": {"failed", "error", "failure"}}
RESULT_ALIASES = ("appraisals", "quality_assessments", "quality_table")
DESIGN_ALIASES = {
    "randomized controlled trial": "rct", "randomised controlled trial": "rct", "cluster randomized trial": "rct",
    "cross-sectional": "observational", "cohort": "observational", "case-control": "observational",
    "systematic review": "synthesis", "meta-analysis": "synthesis", "benchmark": "computational",
}


def objects(value):
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def judgment_scope(item):
    return (item.get("target") or "").strip() if isinstance(item.get("target"), str) else ""


def criteria_for(design, rubric):
    return rubric["core"] + rubric["designs"].get(design, [])


def grade(rows):
    risk = [row for row in rows if row["category"] != "reporting" and row["rating"] != "not_applicable"]
    critical = [row for row in risk if row["critical"]]
    if not critical or any(row["rating"] == "insufficient" for row in critical):
        return "insufficient"
    if any(row["rating"] == "high" for row in critical):
        return "high"
    if any(row["rating"] in {"high", "some_concerns"} for row in risk):
        return "some_concerns"
    if any(row["rating"] == "insufficient" for row in risk):
        return "insufficient"
    return "low"


def assess_row(check, draft, paper, evidence_index):
    identifier = check["id"]
    rationale = str(draft.get("rationale") or "").strip()
    gap = str(draft.get("gap") or "").strip()
    evidence_state = draft.get("evidence_state")
    request = draft.get("rating")
    rating = request if isinstance(request, str) and request in RATINGS else "insufficient"
    searched = [str(place) for place in (draft.get("searched") or [])] if isinstance(draft.get("searched"), list) else []
    allowed_paths = paper["source_paths"]
    evidence = []
    for candidate in objects(draft.get("evidence")):
        if not isinstance(candidate.get("path"), str) or candidate["path"] not in allowed_paths:
            evidence.append({**candidate, "verification": "source_not_bound_to_paper"})
        else:
            evidence.append(evidence_index.anchor(candidate))
    policy = []
    if not rationale:
        rationale = "No explicit judgment was recorded for this criterion."
        policy.append("judgment_missing")
        rating = "insufficient"
    if rating == "not_applicable" and (check["critical"] or not gap):
        policy.append("applicability_reason_required_or_criterion_critical")
        rating = "insufficient"
    conflict = draft.get("conflict")
    if isinstance(conflict, dict) and (not str(conflict.get("resolution") or "").strip() or not any(item["verification"] == "matched" and item["stance"] == "counter" for item in evidence)):
        policy.append("conflicting_sources_unresolved")
        rating = "insufficient"
    applicable_anchor = any(
        item["verification"] == "matched" and item["role"] in ROLES_FOR_JUDGMENT and item["stance"] == "supports"
        for item in evidence
    )
    if rating not in {"not_applicable", "insufficient"} and (not applicable_anchor or paper["access"] in LIMITED_ACCESS):
        policy.append("judgment_needs_a_matching_primary_source")
        rating = "insufficient"
    if rating not in {"not_applicable", "insufficient"} and evidence_state in ("unreported_in_supplied", "access_limited"):
        policy.append("rating_conflicts_with_evidence_state")
        rating = "insufficient"
    basis = draft.get("prespecification_basis")
    if identifier == "B3" and rating in {"low", "some_concerns", "high"}:
        def location(item):
            return tuple(item.get(key) for key in ("path", "page", "line_start", "line_end"))

        article = {location(item) for item in evidence if item["verification"] == "matched" and item["role"] in {"full_text", "supplement"} and item["stance"] == "supports"}
        protocols = {location(item) for item in evidence if item["verification"] == "matched" and item["role"] == "protocol" and item["stance"] == "supports"}
        dated_plan = basis == "dated_target_plan" and bool(article and (protocols - article))
        discrepancy = basis == "documented_target_discrepancy" and bool(article) and rating in {"some_concerns", "high"}
        if not dated_plan and not discrepancy:
            policy.append("target_prespecification_not_established")
            rating = "insufficient"
    bad_evidence = [item["verification"] for item in evidence if item["verification"] != "matched"]
    material_error = any(item["verification"] != "matched" and (item.get("stance") in {"supports", "counter"} or item.get("required") is True) for item in evidence)
    if material_error and rating not in {"not_applicable", "insufficient"}:
        policy.append("material_evidence_link_needs_repair")
        rating = "insufficient"
    if rating == "insufficient":
        if not gap:
            gap = "The supplied material does not establish the requested judgment. Inspect the criterion's primary evidence."
        if not searched:
            policy.append("bounded_search_missing")
    if evidence_state not in ("reported", "partially_reported", "unreported_in_supplied", "access_limited", "unclear"):
        evidence_state = "reported" if applicable_anchor else "access_limited" if paper["access"] in LIMITED_ACCESS else "unclear"
    row = {
        "criterion_id": identifier, "category": check["category"], "criterion": check["name"], "critical": check["critical"],
        "rating": rating, "evidence_state": evidence_state, "rationale": rationale, "gap": gap, "searched": searched, "evidence": evidence,
        "review_flags": policy + sorted(set(bad_evidence)),
    }
    if request != rating:
        row["requested_rating"] = request
    if isinstance(conflict, dict):
        row["conflict"] = conflict
    if identifier == "B3":
        row["prespecification_basis"] = basis
    if check["category"] == "bias":
        row["bias_signal"] = BIAS_SIGNALS[rating]
    return row


def make_review_queue(assessments):
    queue = []
    for paper in assessments:
        for row in paper["rows"]:
            reasons = list(row["review_flags"])
            if row["rating"] in {"high", "some_concerns", "insufficient"}:
                reasons.append(row["rating"])
            if reasons:
                queue.append({
                    "assessment_id": paper["assessment_id"], "criterion_id": row["criterion_id"],
                    "priority": "high" if row["critical"] or row["rating"] == "high" else "normal",
                    "reasons": reasons, "next_evidence": row["gap"] or row["rationale"], "resolution": "pending",
                })
    return queue


def assess_papers(draft, evidence_index, rubric):
    papers = []
    warnings = []
    seen = set()
    seen_ids = set()
    for number, entry in enumerate(objects(draft.get("assessments")), 1):
        paper_id = str(entry.get("paper_id") or "").strip()
        target = judgment_scope(entry)
        if not paper_id or not target:
            warnings.append(f"assessment {number}: paper_id and explicit target are required")
            continue
        target_id = entry.get("target_id")
        target_id = target_id.strip() if isinstance(target_id, str) else ""
        key = (identity(paper_id), target_id or " ".join(target.casefold().split()))
        if key in seen:
            warnings.append(f"assessment {number}: duplicate paper and target")
            continue
        seen.add(key)
        proposed_id = str(entry.get("assessment_id") or f"A{number:02d}")
        if proposed_id in seen_ids:
            warnings.append(f"assessment {number}: duplicate assessment_id {proposed_id}")
            proposed_id = f"A{number:02d}-{digest(proposed_id.encode())[:8]}"
            while proposed_id in seen_ids:
                proposed_id += "-repeat"
        seen_ids.add(proposed_id)
        design = entry.get("design")
        if isinstance(design, str):
            design = design.strip().casefold()
            design = DESIGN_ALIASES.get(design, design)
        if not isinstance(design, str) or design not in rubric["designs"]:
            design = "other"
            warnings.append(f"{paper_id}: study design unresolved; common criteria only")
        raw_paths = entry.get("source_paths")
        source_paths = list(dict.fromkeys(path for path in raw_paths if isinstance(path, str) and path in evidence_index.files and evidence_index.files[path].get("kind") != "case_instruction")) if isinstance(raw_paths, list) else []
        if not source_paths:
            warnings.append(f"{paper_id}: no primary input path was bound to this appraisal")
        access = entry.get("access")
        if access not in ("full_text", "partial_text", "abstract_only", "metadata_only", "unavailable"):
            access = "unavailable"
            warnings.append(f"{paper_id}: source access unresolved")
        paper = {
            "assessment_id": proposed_id, "paper_id": paper_id, "target": target, "design": design,
            "design_basis": str(entry.get("design_basis") or ""), "access": access,
            "source_paths": source_paths, "scope_limit": str(entry.get("scope_limit") or ""),
            "result_fact": entry.get("result_fact"),
        }
        if target_id:
            paper["target_id"] = target_id
        if "fact_checks" in entry:
            paper["result_fact"], paper["fact_checks"], fact_warnings = review_facts(
                paper["result_fact"], entry["fact_checks"], source_paths, evidence_index,
            )
            warnings.extend(f"{paper_id}: {message}" for message in fact_warnings)
        requested = {}
        checks = criteria_for(design, rubric)
        expected = {check["id"] for check in checks}
        for row in objects(entry.get("rows")):
            row_id = row.get("criterion_id")
            if isinstance(row_id, str) and row_id in expected and row_id not in requested:
                requested[row_id] = row
            else:
                warnings.append(f"{paper_id}: unknown or duplicate criterion {row_id!r}")
        paper["rows"] = [assess_row(check, requested.get(check["id"], {}), paper, evidence_index) for check in checks]
        paper["overall_risk"] = "insufficient" if design == "other" else grade(paper["rows"])
        paper["overall_basis"] = {
            "critical_unresolved": [row["criterion_id"] for row in paper["rows"] if row["critical"] and row["rating"] == "insufficient"],
            "observed_high": [row["criterion_id"] for row in paper["rows"] if row["category"] != "reporting" and row["rating"] == "high"],
            "observed_concerns": [row["criterion_id"] for row in paper["rows"] if row["category"] != "reporting" and row["rating"] == "some_concerns"],
        }
        paper["coverage"] = {
            "expected": len(checks), "explicit_judgments": len(requested),
            "graded": sum(row["rating"] in {"high", "some_concerns", "low"} for row in paper["rows"]),
            "abstained": sum(row["rating"] == "insufficient" for row in paper["rows"]),
        }
        papers.append(paper)
    return papers, warnings


def clean_candidates(values, index, catalog):
    files = index.files
    candidates = []
    warnings = []
    placed = {}
    for candidate in objects(values):
        raw_paths = candidate.get("source_paths")
        paths = [path for path in raw_paths if isinstance(path, str) and path in files and files[path].get("kind") != "case_instruction"] if isinstance(raw_paths, list) else []
        row = {**{key: value for key, value in candidate.items() if key != "identity_sources"}, "source_paths": list(dict.fromkeys(paths))}
        if not paths:
            row["verification"] = "source_unresolved"
            if row.get("decision") == "include":
                row["decision"] = "pending"
            warnings.append(f"candidate {row.get('paper_id', '?')}: no supporting local record")
        identifier = identity(row.get("doi") or row.get("paper_id"))
        bibliographic = [item for item in catalog if item["path"] in paths and item["kind"] == "bibliographic_api_snapshot"]
        matches = [item for item in bibliographic if has_identity(item, identifier)]
        if matches:
            row["identity_sources"] = [{key: item[key] for key in ("path", "pointer")} for item in matches]
        elif identifier.startswith("10.") and bibliographic and not any(source_identifies(index, path, identifier) for path in paths):
            row["verification"] = "identifier_unresolved"
            if row.get("decision") == "include":
                row["decision"] = "pending"
            warnings.append(f"candidate {identifier}: DOI does not match its supplied bibliographic records")
        version = row.get("version")
        version = version.strip().casefold() if isinstance(version, str) else canonical_digest(version)
        dedup_key = (identifier, version)
        if identifier.startswith("10.") and dedup_key in placed:
            previous = placed[dedup_key]
            for key in ("source_paths", "identity_sources"):
                for value in row.get(key, []):
                    if value not in previous.setdefault(key, []):
                        previous[key].append(value)
            if row.get("decision") and previous.get("decision") and row["decision"] != previous["decision"]:
                previous["duplicate_decisions"] = list(dict.fromkeys([*previous.get("duplicate_decisions", []), previous["decision"], row["decision"]]))
                previous["decision"] = "pending"
                warnings.append(f"candidate {identifier}: conflicting decisions across matching DOI and version")
            continue
        if identifier.startswith("10."):
            placed[dedup_key] = row
        candidates.append(row)
    return candidates, warnings


def read_case(path):
    case = read_json(path)
    if not isinstance(case, dict):
        raise ValueError("case input must be a JSON object")
    return case


def material_sources(files):
    return [source for source in files if source.get("kind") != "case_instruction"]


def canonical_digest(value):
    return digest(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8"))


def native_status(status, contract, chosen=None):
    rules, _, _ = contract_fields(contract)
    rule = rules.get("status") or {}
    allowed = [rule["const"]] if "const" in rule else rule.get("enum")
    vocabulary = STATUS_VOCABULARY[status]
    if isinstance(chosen, str) and chosen in vocabulary and (not isinstance(allowed, list) or chosen in allowed):
        return chosen
    if isinstance(allowed, list) and status not in allowed:
        return next((item for item in allowed if isinstance(item, str) and item in vocabulary), status)
    return status


def compile_result(audit, contract, provided):
    rules, _, _ = contract_fields(contract)
    schema = result_spec(contract)
    payload = {**audit, "status": native_status(audit["status"], contract, provided.get("status"))}
    mappings = {}
    for name, value in provided.items():
        if name in payload or name in ("audit", "contract_issues", "result_sha256", "artifact_sha256"):
            continue
        if isinstance(value, dict) and set(value) == {"from_audit"}:
            source = value["from_audit"]
            if isinstance(source, str) and source in payload:
                mappings[name] = payload[source]
        else:
            mappings[name] = value
    for name in RESULT_ALIASES:
        if name in rules and (binding := alias_value(name, rules[name], schema, payload["assessments"])) is not None:
            mappings[name] = binding
    result, _ = apply_contract(payload, contract, mappings)
    result = {name: project_declared(value, rules.get(name), schema) for name, value in result.items()}
    return result, validate_fields(result, contract)


def alias_value(name, rule, schema, papers):
    item_rule = rule.get("items")
    if isinstance(item_rule, dict) and isinstance(item_rule.get("$ref"), str) and item_rule["$ref"].startswith("#/"):
        try:
            item_rule = pointer_value(schema, item_rule["$ref"][1:])
        except KeyError:
            return None
    fields = item_rule.get("properties") if isinstance(item_rule, dict) else None
    if not fields and isinstance(item_rule, dict) and isinstance(item_rule.get("required"), list):
        fields = dict.fromkeys(key for key in item_rule["required"] if isinstance(key, str))
    if name == "quality_table" and isinstance(fields, dict):
        if "criterion_id" in fields:
            return [{**row, "paper_id": paper["paper_id"], "assessment_id": paper["assessment_id"]} for paper in papers for row in paper["rows"]]
        if fields and not fields.keys() & {"paper_id", "rows", "assessment_id", "target", "design"}:
            return None
    return papers if rule.get("type") in (None, "array", "list") else None


def case_artifacts(contract):
    for path, rule in declared_files(contract):
        if rule.get("required", True) is False:
            continue
        name = path.replace("\\", "/").removeprefix("/app/output/").removeprefix("output/").removeprefix("outputs/")
        if name != "result.json":
            yield name


def audit_lane(value, key, check):
    if isinstance(value, dict):
        if isinstance(value.get(key), list):
            rows, issues = check(objects(value[key]))
            return {**value, key: rows}, issues
        return value, []
    return check(objects(value))


def starter(case, root, output, status, issues):
    missing = {lane: [] for lane in LANES}
    contract = case.get("output_contract")
    payload, contract_issues = compile_result({
        "case_id": case.get("case_id", case.get("id")), "status": status, "assessments": [], "sources": [],
        "uncertainty": issues, "change_log": [{"stage": "prepare", "status": status}], **missing,
    }, contract, {})
    result_file = output / "result.json"
    try:
        previous = read_case(result_file)
    except (OSError, ValueError):
        previous = {}
    if not previous or (payload["case_id"] is not None and previous.get("case_id") != payload["case_id"]):
        dump(result_file, payload)
    _, required, _ = contract_fields(contract)
    dump(root / "contract-review.json", {
        "output_contract": contract, "required_fields": sorted(required),
        "required_artifacts": list(case_artifacts(contract)), "starter_issues": contract_issues,
    })


def spreadsheet_cell(value):
    value = "" if value is None else str(value)
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


def tables_for(papers, queue):
    assessment = StringIO()
    writer = csv.writer(assessment, delimiter="\t", lineterminator="\n")
    writer.writerow(["assessment_id", "paper_id", "target", "design", "category", "criterion_id", "criterion", "rating", "rationale", "anchors", "gap", "overall_risk"])
    for paper in papers:
        for row in paper["rows"]:
            anchors = [{k: item.get(k) for k in ("path", "page", "line_start", "line_end", "locator", "quote", "verification")} for item in row["evidence"]]
            values = [paper["assessment_id"], paper["paper_id"], paper["target"], paper["design"], row["category"], row["criterion_id"], row["criterion"], row["rating"], row["rationale"], json.dumps(anchors, ensure_ascii=False), row["gap"], paper["overall_risk"]]
            writer.writerow(map(spreadsheet_cell, values))
    pending = StringIO()
    writer = csv.writer(pending, delimiter="\t", lineterminator="\n")
    writer.writerow(["assessment_id", "criterion_id", "priority", "reasons", "next_evidence", "resolution"])
    for row in queue:
        writer.writerow(map(spreadsheet_cell, [row["assessment_id"], row["criterion_id"], row["priority"], ", ".join(row["reasons"]), row["next_evidence"], row["resolution"]]))
    return {"assessment.tsv": assessment.getvalue(), "review_queue.tsv": pending.getvalue()}


def prior_delivery(output, case, sources):
    """A schema-invalid retry leaves a prior verified-format result for the same materials usable."""
    try:
        result = read_case(output / "result.json")
        audit = read_case(output / "audit.json")
    except (OSError, ValueError):
        return None
    source_hashes = lambda items: {item["path"]: item.get("sha256") for item in objects(items)}
    if (
        result.get("case_id") == case.get("case_id", case.get("id"))
        and audit.get("case_sha256") == canonical_digest(case)
        and audit.get("result_sha256") == canonical_digest(result)
        and source_hashes(audit.get("sources")) == source_hashes(sources)
        and not validate_fields(result, case.get("output_contract"))
        and not audit.get("contract_issues")
    ):
        return audit
    return None


def assemble(args):
    case = read_case(args.case)
    draft = read_case(args.draft)
    inventory = read_json(args.work / "inventory.json")["files"]
    catalog_file = args.work / "catalog.json"
    catalog = objects(read_json(catalog_file).get("records")) if catalog_file.is_file() else []
    rubric = read_json(RUBRIC)
    index = EvidenceIndex(args.work, inventory)
    papers, warnings = assess_papers(draft, index, rubric)
    coverage = target_coverage(case, draft.get("target_plan"), papers)
    warnings.extend(f"Required appraisal missing: {item}" for item in coverage["missing"])
    lanes = {key: draft.get(key, []) for key in LANES}
    lanes["candidates"], candidate_warnings = clean_candidates(draft.get("candidates"), index, catalog)
    lanes["reference_graph"], edge_warnings = audit_lane(lanes["reference_graph"], "edges", lambda rows: review_edges(rows, catalog, index))
    lanes["local_state"], state_warnings = audit_lane(lanes["local_state"], "items", lambda rows: review_states(rows, catalog))
    lanes["iteration_log"], iteration_warnings = audit_lane(lanes["iteration_log"], "rounds", review_iterations)
    warnings.extend(candidate_warnings + edge_warnings + state_warnings + iteration_warnings)
    queue = make_review_queue(papers)
    uncertainty = draft.get("uncertainty", [])
    if not isinstance(uncertainty, list):
        uncertainty = [uncertainty]
    sources = material_sources(inventory)
    availability = any(paper["access"] in LIMITED_ACCESS or paper["access"] == "partial_text" for paper in papers)
    pending = any(paper["coverage"]["explicit_judgments"] < paper["coverage"]["expected"] for paper in papers)
    blocked_rows = any(row["review_flags"] for paper in papers for row in paper["rows"])
    status = draft.get("status", "complete")
    if status not in ("complete", "partial", "no_results", "failed"):
        status = "partial"
        warnings.append("invalid run status in draft")
    have_retrieval = any(lanes.get(name) for name in ("candidates", "search_log", "reference_graph", "local_state"))
    if pending or availability or blocked_rows or warnings or (not papers and not have_retrieval and status == "complete"):
        if status == "complete":
            status = "partial"
    if not papers and status != "no_results" and not have_retrieval:
        warnings.append("no target appraisal was available for assembly")
    change_log = draft.get("change_log") if isinstance(draft.get("change_log"), list) else []
    audit = {
        "case_id": case.get("case_id", case.get("id")), "status": status, "scope": draft.get("scope"),
        "case_sha256": canonical_digest(case),
        "assessments": papers, "assessment_coverage": coverage, "sources": sources, "uncertainty": [*uncertainty, *warnings], "review_queue": queue,
        "change_log": [*change_log, {"stage": "assemble", "rubric_version": rubric["version"], "skill_version": VERSION}],
        **lanes,
    }
    mappings = draft.get("contract_values")
    if not isinstance(mappings, dict):
        mappings = {}
    contract = case.get("output_contract")
    if isinstance(mappings.get("status"), str) and mappings["status"] not in STATUS_VOCABULARY[status]:
        audit["uncertainty"].append("Status mapping differs from the computed status.")
    result, issues = compile_result(audit, contract, mappings)
    if issues and status == "complete":
        audit["status"] = "partial"
        result, revised = compile_result(audit, contract, mappings)
        issues = list(dict.fromkeys(issues + revised))
    audit["contract_issues"] = issues
    audit["result_sha256"] = canonical_digest(result)
    tables = tables_for(papers, queue)
    audit["artifact_sha256"] = {name: digest(text.encode("utf-8")) for name, text in tables.items()}
    prior = prior_delivery(args.output, case, sources)
    lost_main_result = prior and prior.get("assessments") and not papers and not have_retrieval and status != "no_results"
    lost_required_target = prior and coverage["missing"] and not prior.get("assessment_coverage", {}).get("missing")
    preserve = bool(prior and (issues or lost_main_result or lost_required_target))
    args.output.mkdir(parents=True, exist_ok=True)
    if preserve:
        dump(args.work / "rejected-result.json", {"result": result, "audit": audit})
    else:
        for name, text in tables.items():
            write_text(args.output / name, text)
        dump(args.output / "audit.json", audit)
        dump(args.output / "result.json", result)
    repairs = [{"assessment_id": paper["assessment_id"], "criterion_id": row["criterion_id"], "issues": row["review_flags"],
                "anchors": [{key: item[key] for key in ("path", "page", "verification", "possible_pages") if key in item} for item in row["evidence"] if item["verification"] != "matched"]}
               for paper in papers for row in paper["rows"] if row["review_flags"]]
    print(json.dumps({"case_id": audit["case_id"], "status": audit["status"], "assessments": len(papers),
                      "missing_assessments": coverage["missing"], "unresolved_contract": issues,
                      "previous_result_preserved": preserve, "repairs": repairs[:24], "repair_count": len(repairs)}, ensure_ascii=False))
    return 1 if issues or preserve else 0


class FreshIndex(EvidenceIndex):
    def __init__(self, root, files):
        super().__init__(root, files)

    def bytes(self, source):
        name = source["path"]
        path = local_path(self.work, name)
        if not path or not path.is_file():
            raise ValueError(f"source unavailable: {name}")
        data = path.read_bytes()
        if digest(data) != source.get("sha256"):
            raise ValueError(f"source bytes changed: {name}")
        return path, data

    def pages(self, source):
        name = source["path"]
        if name not in self.cache:
            path, data = self.bytes(source)
            self.cache[name] = extracted(path, data, source.get("method"))[0]
        return self.cache[name]

    def catalog(self):
        result = []
        for file in self.files.values():
            if file.get("kind") in {"bibliographic_api_snapshot", "local_import_snapshot"}:
                result.extend(records_from(file["path"], json.loads(self.bytes(file)[1])))
        return result


def verify(args):
    case = read_case(args.case)
    audit = read_case(args.output / "audit.json")
    result = read_case(args.output / "result.json")
    index = FreshIndex(args.input_root, audit["sources"])
    issues = list(audit["contract_issues"])
    if result.get("case_id") != case.get("case_id", case.get("id")):
        issues.append("case_id differs from the input case")
    final_issues = validate_fields(result, case.get("output_contract"))
    issues.extend(problem for problem in final_issues if problem not in issues)
    if audit.get("result_sha256") != canonical_digest(result):
        issues.append("result.json differs from the assembled result, including case-specific mappings")
    if audit.get("case_sha256") != canonical_digest(case):
        issues.append("case.json changed after assembly")
    rules, _, _ = contract_fields(case.get("output_contract"))
    schema = result_spec(case.get("output_contract"))
    for name in RESULT_ALIASES:
        if name not in result or name not in rules:
            continue
        expected = alias_value(name, rules[name], schema, audit["assessments"])
        if expected is not None and result[name] != project_declared(expected, rules[name], schema):
            issues.append(f"{name} differs from the checked assessment projection")
    for name, text in tables_for(audit["assessments"], audit["review_queue"]).items():
        table = args.output / name
        if not table.is_file() or digest(table.read_bytes()) != digest(text.encode("utf-8")):
            issues.append(f"{name} differs from the audit")
    for name in case_artifacts(case.get("output_contract")):
        artifact = local_path(args.output, name)
        if not artifact or not artifact.is_file():
            issues.append(f"Required artifact unavailable: {name}")
    expected_targets = audit.get("assessment_coverage", {}).get("expected")
    if target_coverage(case, expected_targets, audit["assessments"])["missing"]:
        issues.append("One or more required appraisals are missing")
    anchors = 0
    rubric = read_json(RUBRIC)
    for paper in audit["assessments"]:
        expected = criteria_for(paper["design"], rubric)
        if [row["criterion_id"] for row in paper["rows"]] != [check["id"] for check in expected]:
            issues.append(f"criteria mismatch: {paper['assessment_id']}")
        if paper["overall_risk"] != ("insufficient" if paper["design"] == "other" else grade(paper["rows"])):
            issues.append(f"risk grade mismatch: {paper['assessment_id']}")
        for row, check in zip(paper["rows"], expected):
            if row.get("critical") != check["critical"] or row.get("category") != check["category"]:
                issues.append(f"criterion policy differs: {paper['assessment_id']}/{row['criterion_id']}")
            for item in row["evidence"]:
                if item["verification"] == "matched":
                    anchors += 1
                    replayed = index.anchor(item)
                    if item.get("path") not in paper["source_paths"] or replayed["verification"] != "matched" or replayed.get("source_sha256") != item.get("source_sha256"):
                        issues.append(f"anchor mismatch: {paper['assessment_id']}/{row['criterion_id']}")
            if row["rating"] in {"high", "some_concerns", "low", "not_applicable"} and assess_row(check, row, paper, index)["rating"] != row["rating"]:
                issues.append(f"judgment fails evidence policy: {paper['assessment_id']}/{row['criterion_id']}")
        for fact in paper.get("fact_checks", []):
            if fact.get("verification") != "numerical_literals_replayed":
                continue
            evidence = [index.anchor(item) for item in fact["evidence"] if item.get("path") in paper["source_paths"]]
            if not matches_fact(pointer_value(paper["result_fact"], fact["field"]), evidence):
                issues.append(f"numerical evidence mismatch: {paper['assessment_id']}/{fact['field']}")
    catalog = index.catalog()
    candidates, _ = clean_candidates(audit.get("candidates"), index, catalog)
    edges, _ = audit_lane(audit.get("reference_graph"), "edges", lambda rows: review_edges(rows, catalog, index))
    states, _ = audit_lane(audit.get("local_state"), "items", lambda rows: review_states(rows, catalog))
    iterations, _ = audit_lane(audit.get("iteration_log"), "rounds", review_iterations)
    for label, replayed in (("candidates", candidates), ("reference_graph", edges), ("local_state", states), ("iteration_log", iterations)):
        if replayed != audit.get(label):
            issues.append(f"{label} differs after replay from supplied sources")
    if audit["review_queue"] != make_review_queue(audit["assessments"]):
        issues.append("review queue differs from the appraisal")
    print(json.dumps({"status": audit["status"], "replayed_anchors": anchors, "issues": issues}, ensure_ascii=False))
    return 1 if issues else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "assemble", "verify"))
    parser.add_argument("--case", type=Path, default=Path("/input/case.json"))
    parser.add_argument("--input-root", type=Path, default=None)
    parser.add_argument("--work", type=Path, default=Path("/app/work/quality"))
    parser.add_argument("--output", type=Path, default=Path("/app/output"))
    parser.add_argument("--draft", type=Path)
    args = parser.parse_args()
    args.input_root = args.input_root or args.case.parent
    args.draft = args.draft or args.work / "draft.json"
    try:
        if args.work.resolve() == args.output.resolve() or args.input_root.resolve() in {args.work.resolve(), args.output.resolve()}:
            raise ValueError("Use distinct input, work and output directories")
        if args.command == "prepare":
            try:
                case = read_case(args.case)
            except (OSError, ValueError) as error:
                starter({}, args.work, args.output, "failed", [f"Case file unavailable or invalid: {error}"])
                raise
            starter(case, args.work, args.output, "partial", ["Source assessment in progress; no judgments issued yet."])
            records = build_inventory(args.input_root, args.case, args.work, args.output)
            print(json.dumps({"case_id": case.get("case_id", case.get("id")), "files": len(records), "indexed": sum(source["status"] == "indexed" for source in records)}, ensure_ascii=False))
            return 0
        return assemble(args) if args.command == "assemble" else verify(args)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"{args.command}: {type(error).__name__}: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
