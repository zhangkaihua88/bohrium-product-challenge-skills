#!/usr/bin/env python3
"""Prepare, assemble and verify a source-bound research quality appraisal."""

import argparse
import csv
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

from contract import apply_contract, validate_fields
from judgments import PRIMARY, expand_rows, numeric_checks, unresolved
from sources import EvidenceIndex, build_inventory, digest, dump, extracted, local_path, read_json


VERSION = "2.0.0"
RUBRIC = Path(__file__).resolve().parents[1] / "references" / "rubric.json"
RATINGS = {"low", "some_concerns", "high", "insufficient", "not_applicable"}
BIAS_SIGNALS = {"low": "none_observed", "some_concerns": "possible", "high": "documented_risk", "insufficient": "insufficient", "not_applicable": "not_applicable"}
ROLES_FOR_JUDGMENT = PRIMARY
LIMITED_ACCESS = {"abstract_only", "metadata_only", "unavailable"}
LANES = ("candidates", "search_log", "screening", "reference_graph", "iteration_log", "local_state", "omissions")
STATUS_VOCABULARY = {"complete": {"complete", "completed", "success", "ok"}, "partial": {"partial", "incomplete", "partial_success"}, "no_results": {"no_results", "empty", "no_result"}, "failed": {"failed", "error", "failure"}}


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
        if candidate.get("span_error"):
            evidence.append({**candidate, "verification": str(candidate["span_error"])})
        elif not isinstance(candidate.get("path"), str) or candidate["path"] not in allowed_paths:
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
    if unresolved(conflict, evidence):
        policy.append("conflicting_sources_unresolved")
        rating = "insufficient"
        gap = gap or "核对双方版本、分析人群、时间点与方向，取得勘误或逐组原始数据后裁决。"
    if rating in {"low", "some_concerns", "high"} and evidence_state in ("unreported_in_supplied", "access_limited", "unclear"):
        policy.append("rating_conflicts_with_evidence_state")
        rating = "insufficient"
    applicable_anchor = any(
        item["verification"] == "matched" and item["role"] in ROLES_FOR_JUDGMENT and item["stance"] == "supports"
        for item in evidence
    )
    if rating not in {"not_applicable", "insufficient"} and (not applicable_anchor or paper["access"] in LIMITED_ACCESS):
        policy.append("judgment_needs_a_matching_primary_source")
        rating = "insufficient"
    basis = draft.get("prespecification_basis")
    if identifier == "B3" and rating in {"low", "some_concerns", "high"}:
        dated_plan = basis == "dated_target_plan" and any(
            item["verification"] == "matched" and item["role"] == "protocol" and item["stance"] == "supports"
            and re.search(r"(?<!\d)(?:19|20)\d{2}(?!\d)", item["quote"])
            for item in evidence
        ) and applicable_anchor
        discrepancy = basis == "documented_target_discrepancy" and rating in {"some_concerns", "high"}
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
            policy.append("specific_gap_missing")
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
        if request in ("low", "some_concerns", "high") and rating == "insufficient":
            row["draft_rationale"] = rationale
            row["rationale"] = "暂缓判断，原判依据未通过复核。" + gap
    if isinstance(conflict, dict):
        row["conflict"] = conflict
    elif "conflicting_sources_unresolved" in policy:
        row["conflict"] = {"status": "unresolved"}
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
    for number, entry in enumerate(objects(draft.get("assessments")), 1):
        paper_id = str(entry.get("paper_id") or "").strip()
        target = judgment_scope(entry)
        if not paper_id or not target:
            warnings.append(f"assessment {number}: paper_id and explicit target are required")
            continue
        key = (paper_id, target)
        if key in seen:
            warnings.append(f"assessment {number}: duplicate paper and target")
            continue
        seen.add(key)
        proposed_id = str(entry.get("assessment_id") or f"A{number:02d}")
        if any(paper["assessment_id"] == proposed_id for paper in papers):
            warnings.append(f"assessment {number}: duplicate assessment_id {proposed_id}")
            proposed_id = f"A{number:02d}-{digest(proposed_id.encode())[:8]}"
        design = entry.get("design")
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
            # Withholding an unsupported value must not alter the saved input used for replay.
            "result_fact": dict(entry["result_fact"]) if isinstance(entry.get("result_fact"), dict) else entry.get("result_fact"),
        }
        requested = {}
        checks = criteria_for(design, rubric)
        expected = {check["id"] for check in checks}
        for field in ("target_id", "interpretation", "independent_unit", "analysis_unit", "claim"):
            if entry.get(field):
                paper[field] = entry[field]
        for row in expand_rows(entry, paper, evidence_index):
            row_id = row.get("criterion_id")
            if isinstance(row_id, str) and row_id in expected and row_id not in requested:
                requested[row_id] = row
            else:
                warnings.append(f"{paper_id}: unknown or duplicate criterion {row_id!r}")
        paper["rows"] = [assess_row(check, requested.get(check["id"], {}), paper, evidence_index) for check in checks]
        claims = numeric_checks(paper, entry.get("fact_links"))
        if claims:
            paper["numeric_checks"] = claims
            for claim in claims:
                if claim["verification"] == "withheld":
                    warnings.append(f"{paper_id} {claim['field']} withheld: {claim['issue']}. Check {claim['criterion_id']} and correct the draft.")
        paper["overall_risk"] = "insufficient" if design == "other" else grade(paper["rows"])
        paper["overall_basis"] = {
            "critical_unresolved": [row["criterion_id"] for row in paper["rows"] if row["critical"] and row["rating"] == "insufficient"],
            "observed_high": [row["criterion_id"] for row in paper["rows"] if row["category"] != "reporting" and row["rating"] == "high"],
            "observed_concerns": [row["criterion_id"] for row in paper["rows"] if row["category"] != "reporting" and row["rating"] == "some_concerns"],
            "other_unresolved": [row["criterion_id"] for row in paper["rows"] if row["category"] != "reporting" and not row["critical"] and row["rating"] == "insufficient"],
        }
        paper["reporting"] = {row["criterion_id"]: row["rating"] for row in paper["rows"] if row["category"] == "reporting"}
        paper["coverage"] = {
            "expected": len(checks), "explicit_judgments": len(requested),
            "graded": sum(row["rating"] in {"high", "some_concerns", "low"} for row in paper["rows"]),
            "abstained": sum(row["rating"] == "insufficient" for row in paper["rows"]),
        }
        papers.append(paper)
    return papers, warnings


def clean_candidates(values, files):
    candidates = []
    warnings = []
    for candidate in objects(values):
        raw_paths = candidate.get("source_paths")
        paths = [path for path in raw_paths if isinstance(path, str) and path in files and files[path].get("kind") != "case_instruction"] if isinstance(raw_paths, list) else []
        row = {**candidate, "source_paths": list(dict.fromkeys(paths))}
        if not paths:
            row["verification"] = "source_unresolved"
            if row.get("decision") == "include":
                row["decision"] = "pending"
            warnings.append(f"candidate {row.get('paper_id', '?')}: no supporting local record")
        candidates.append(row)
    return candidates, warnings


def read_case(path):
    case = read_json(path)
    if not isinstance(case, dict):
        raise ValueError("case input must be a JSON object")
    return case


def material_sources(files):
    return [source for source in files if source.get("kind") != "case_instruction"]


def starter(case, root, output, status, issues):
    missing = {lane: [] for lane in LANES}
    payload, contract_issues = apply_contract({
        "case_id": case.get("case_id", case.get("id")), "status": status, "assessments": [], "sources": [],
        "uncertainty": issues, "change_log": [{"stage": "prepare", "status": status}], **missing,
    }, case.get("output_contract"), {})
    if not (output / "result.json").exists():
        dump(output / "result.json", payload)
    dump(root / "contract-review.json", {"output_contract": case.get("output_contract"), "starter_issues": contract_issues})


def spreadsheet_cell(value):
    value = "" if value is None else str(value)
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


def write_tables(output, papers, queue):
    with (output / "assessment.tsv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["assessment_id", "paper_id", "target", "design", "category", "criterion_id", "criterion", "rating", "rationale", "anchors", "gap", "overall_risk", "evidence_state", "searched", "critical", "conflict", "review_flags"])
        for paper in papers:
            for row in paper["rows"]:
                anchors = [{k: item.get(k) for k in ("path", "page", "line_start", "line_end", "locator", "quote", "role", "stance", "verification")} for item in row["evidence"]]
                values = [paper["assessment_id"], paper["paper_id"], paper["target"], paper["design"], row["category"], row["criterion_id"], row["criterion"], row["rating"], row["rationale"], json.dumps(anchors, ensure_ascii=False), row["gap"], paper["overall_risk"]]
                values.extend([row["evidence_state"], " | ".join(row["searched"]), row["critical"],
                               json.dumps(row.get("conflict", {}), ensure_ascii=False), ", ".join(row["review_flags"])])
                writer.writerow(map(spreadsheet_cell, values))
    with (output / "review_queue.tsv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["assessment_id", "criterion_id", "priority", "reasons", "next_evidence", "resolution"])
        for row in queue:
            writer.writerow(map(spreadsheet_cell, [row["assessment_id"], row["criterion_id"], row["priority"], ", ".join(row["reasons"]), row["next_evidence"], row["resolution"]]))


def missing_targets(case, draft, papers):
    missing = []
    for records in (case.get("required_assessments"), case.get("required_papers"), draft.get("target_plan")):
        for record in records if isinstance(records, list) else []:
            row = record if isinstance(record, dict) else {"paper_id": record}
            identifier = row.get("paper_id") or row.get("doi") or row.get("id")
            if not identifier:
                continue
            key = "target_id" if row.get("target_id") else "target"
            if not any(str(identifier).strip().casefold() == item["paper_id"].casefold() and
                       (not row.get(key) or row[key] == item.get(key)) for item in papers):
                message = f"Missing target: {identifier} {row.get(key, '')}".strip()
                if message not in missing:
                    missing.append(message)
    return missing


def assemble(args):
    case = read_case(args.case)
    draft = read_case(args.draft)
    inventory = read_json(args.work / "inventory.json")["files"]
    rubric = read_json(RUBRIC)
    index = EvidenceIndex(args.work, inventory)
    papers, warnings = assess_papers(draft, index, rubric)
    warnings.extend(missing_targets(case, draft, papers))
    candidates, candidate_warnings = clean_candidates(draft.get("candidates"), index.files)
    warnings.extend(candidate_warnings)
    lanes = {key: draft.get(key, []) for key in LANES}
    lanes["candidates"] = candidates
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
    if status == "no_results" and (papers or any(c.get("decision") == "include" for c in candidates)):
        warnings.append("An included result is incompatible with no_results.")
        status = "partial"
    if pending or availability or blocked_rows or warnings or (not papers and status == "complete"):
        if status == "complete":
            status = "partial"
    if not papers and status != "no_results":
        warnings.append("no target appraisal was available for assembly")
    change_log = draft.get("change_log") if isinstance(draft.get("change_log"), list) else []
    audit = {
        "case_id": case.get("case_id", case.get("id")), "status": status, "scope": draft.get("scope"),
        "assessments": papers, "sources": sources, "uncertainty": [*uncertainty, *warnings], "review_queue": queue,
        "change_log": [*change_log, {"stage": "assemble", "rubric_version": rubric["version"], "skill_version": VERSION}],
        **lanes,
    }
    mappings = draft.get("contract_values")
    if not isinstance(mappings, dict):
        mappings = {}
    # Explicit mappings are for case-specific semantics and serialization, never for replacing checked evidence.
    # An alternate name can reference a checked value using {"from_audit": "assessments"}.
    protected = {"case_id", "assessments", "sources", "review_queue", "uncertainty", "change_log"}
    for key in protected:
        mappings.pop(key, None)
    aliases = {
        key: value["from_audit"] for key, value in mappings.items()
        if isinstance(value, dict) and set(value) == {"from_audit"} and
        isinstance(value["from_audit"], str) and value["from_audit"] in audit
    }
    mappings = {
        name: audit.get(value["from_audit"], value) if isinstance(value, dict) and set(value) == {"from_audit"} and isinstance(value["from_audit"], str) else value
        for name, value in mappings.items()
    }
    mapped_status = mappings.get("status")
    if "status" in mappings and (not isinstance(mapped_status, str) or mapped_status not in STATUS_VOCABULARY[status]):
        mappings.pop("status")
        audit["uncertainty"].append("Status mapping rejected because it differs from the computed status.")
    result, issues = apply_contract(audit, case.get("output_contract"), mappings)
    audit["contract_issues"] = issues
    if issues:
        audit["status"] = "partial" if status == "complete" else status
        if result.get("status") == "complete":
            result["status"] = "partial"
    if audit["status"] != "complete" and isinstance(result.get("status"), str) and result["status"] in STATUS_VOCABULARY["complete"]:
        result["status"] = audit["status"]
    args.output.mkdir(parents=True, exist_ok=True)
    dump(args.work / "compiled-draft.json", {"draft": draft, "aliases": aliases})
    write_tables(args.output, papers, queue)
    dump(args.output / "audit.json", audit)
    dump(args.output / "result.json", result)
    repairs = [{"assessment_id": paper["assessment_id"], "criterion_id": row["criterion_id"], "issues": row["review_flags"],
                "anchors": [{key: item[key] for key in ("path", "page", "verification", "possible_pages") if key in item} for item in row["evidence"] if item["verification"] != "matched"]}
               for paper in papers for row in paper["rows"] if row["review_flags"]]
    print(json.dumps({"case_id": audit["case_id"], "status": audit["status"], "assessments": len(papers), "unresolved_contract": issues[:10], "repairs": repairs[:12], "warnings": warnings[:10], "repair_count": len(repairs)}, ensure_ascii=False))
    return 1 if issues else 0


class FreshIndex(EvidenceIndex):
    def __init__(self, root, files):
        super().__init__(root, files)

    def pages(self, source):
        name = source["path"]
        if name not in self.cache:
            path = local_path(self.work, name)
            if not path or not path.is_file():
                raise ValueError(f"source unavailable: {name}")
            data = path.read_bytes()
            if digest(data) != source["sha256"]:
                raise ValueError(f"source bytes changed: {name}")
            self.cache[name] = extracted(path, data, source.get("method"))[0]
        return self.cache[name]


def verify(args):
    case = read_case(args.case)
    audit = read_case(args.output / "audit.json")
    result = read_case(args.output / "result.json")
    index = FreshIndex(args.input_root, audit["sources"])
    issues = list(audit["contract_issues"])
    if result.get("case_id") != case.get("case_id", case.get("id")):
        issues.append("case_id differs from the input case")
    # Recheck the final file itself; a retained audit is not a substitute for the final contract.
    final_issues = validate_fields(result, case.get("output_contract"))
    issues.extend(problem for problem in final_issues if problem not in issues)
    for key in ("assessments", "sources", "uncertainty", "change_log", "review_queue"):
        if key in result and result[key] != audit[key]:
            issues.append(f"{key} differs from the verified audit")
    anchors = 0
    rubric = read_json(RUBRIC)
    compiled = read_case(args.work / "compiled-draft.json")
    rebuilt, _ = assess_papers(compiled["draft"], index, rubric)
    if rebuilt != audit["assessments"]:
        issues.append("Replaying the saved draft against the originals changed the appraisal or numeric checks.")
    for key, origin in compiled["aliases"].items():
        if key in result and result[key] != audit[origin]:
            issues.append(f"{key} differs from the verified {origin}")
    checkdir = args.work / "replay"
    checkdir.mkdir(parents=True, exist_ok=True)
    write_tables(checkdir, audit["assessments"], audit["review_queue"])
    for name in ("assessment.tsv", "review_queue.tsv"):
        if not (args.output / name).is_file() or (checkdir / name).read_bytes() != (args.output / name).read_bytes():
            issues.append(f"{name} absent or inconsistent with audit")
    for paper in audit["assessments"]:
        expected = [check["id"] for check in criteria_for(paper["design"], rubric)]
        if [row["criterion_id"] for row in paper["rows"]] != expected:
            issues.append(f"criteria mismatch: {paper['assessment_id']}")
        if paper["overall_risk"] != ("insufficient" if paper["design"] == "other" else grade(paper["rows"])):
            issues.append(f"risk grade mismatch: {paper['assessment_id']}")
        for row in paper["rows"]:
            matches = []
            for item in row["evidence"]:
                if item["verification"] == "matched":
                    anchors += 1
                    replayed = index.anchor(item)
                    if replayed["verification"] != "matched" or replayed.get("source_sha256") != item.get("source_sha256"):
                        issues.append(f"anchor mismatch: {paper['assessment_id']}/{row['criterion_id']}")
                    else:
                        matches.append(replayed)
            if row["rating"] in {"high", "some_concerns", "low"} and (paper["access"] in LIMITED_ACCESS or not any(item["stance"] == "supports" and item["role"] in ROLES_FOR_JUDGMENT for item in matches)):
                issues.append(f"judgment lacks admissible evidence: {paper['assessment_id']}/{row['criterion_id']}")
    if audit["review_queue"] != make_review_queue(audit["assessments"]):
        issues.append("review queue differs from the appraisal")
    revisions = [f"{p['assessment_id']}/{r['criterion_id']}" for p in audit["assessments"] for r in p["rows"]
                 if r.get("requested_rating") in ("low", "some_concerns", "high") and r["rating"] == "insufficient"]
    for p in audit["assessments"]:
        for fact in p.get("numeric_checks", []):
            if fact["verification"] == "withheld":
                issues.append(f"{p['assessment_id']}: revise {fact['field']} or use null and document the gap.")
        for row in p["rows"]:
            if row.get("requested_rating") in ("low", "some_concerns", "high") and (
                {"conflicting_sources_unresolved", "rating_conflicts_with_evidence_state"} & set(row["review_flags"])
            ):
                issues.append(f"{p['assessment_id']}/{row['criterion_id']}: explicitly adjudicate or abstain in the draft.")
    print(json.dumps({"status": audit["status"], "replayed_anchors": anchors, "issues": issues[:12], "downgraded": revisions[:12]}, ensure_ascii=False))
    return 1 if issues else 0


def compare_reviews(args):
    def indexed(audit):
        return {(p["paper_id"], p["target"], r["criterion_id"]): (p["design"], r)
                for p in audit["assessments"] for r in p["rows"]}
    one, two = read_case(args.output / "audit.json"), read_case(args.other)
    if one.get("case_id") != two.get("case_id"):
        raise ValueError("Case identifiers differ. Match papers, results and cases before comparison.")
    a, b = indexed(one), indexed(two)
    counts = {"matched": 0, "same_rating": 0, "unpaired": 0, "design_mismatch": 0}
    with (args.output / "comparison.tsv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["paper_id", "target", "criterion_id", "comparison", "left", "right",
                         "left_reason", "right_reason", "left_evidence", "right_evidence", "adjudication", "basis"])
        for key in sorted(a.keys() | b.keys()):
            da, x = a.get(key, (None, {}))
            db, y = b.get(key, (None, {}))
            if not x or not y:
                state = "unpaired"
            elif da != db:
                state = "design_mismatch"
            else:
                counts["matched"] += 1
                state = "same_rating" if x["rating"] == y["rating"] else "different_rating"
            if state in counts:
                counts[state] += 1
            evidence = [json.dumps([f"{e.get('path')} p{e.get('page')} L{e.get('line_start')}-{e.get('line_end')} {e.get('stance')}"
                                    for e in r.get("evidence", [])], ensure_ascii=False) for r in (x, y)]
            writer.writerow(map(spreadsheet_cell, [*key, state, x.get("rating"), y.get("rating"),
                                                    x.get("rationale"), y.get("rationale"), *evidence, "", ""]))
    print(json.dumps(counts))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "assemble", "verify", "finish", "compare"))
    parser.add_argument("--other", type=Path, help="Independent reviewer's audit.json for compare")
    parser.add_argument("--case", type=Path, default=Path("/input/case.json"))
    parser.add_argument("--input-root", type=Path, default=None)
    parser.add_argument("--work", type=Path, default=Path("/app/work/quality"))
    parser.add_argument("--output", type=Path, default=Path("/app/output"))
    parser.add_argument("--draft", type=Path)
    args = parser.parse_args()
    args.input_root = args.input_root or args.case.parent
    args.draft = args.draft or args.work / "draft.json"
    try:
        if args.command == "prepare":
            try:
                case = read_case(args.case)
            except (OSError, ValueError) as error:
                starter({}, args.work, args.output, "failed", [f"Case file unavailable or invalid: {error}"])
                raise
            starter(case, args.work, args.output, "partial", ["Source assessment in progress; no judgments issued yet."])
            records = build_inventory(args.input_root, args.case, args.work)
            locators = [[s["path"], s.get("locator") or s["status"]] for s in records if s.get("kind") != "case_instruction"]
            print(json.dumps({"case_id": case.get("case_id", case.get("id")), "files": len(records), "indexed": sum(source["status"] == "indexed" for source in records), "first_sources": locators[:14]}, ensure_ascii=False))
            return 0
        if args.command == "compare":
            if not args.other:
                raise ValueError("compare requires --other path/to/audit.json")
            return compare_reviews(args)
        if args.command == "finish":
            code = assemble(args)
            return max(code, verify(args))
        return assemble(args) if args.command == "assemble" else verify(args)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"{args.command}: {type(error).__name__}: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
