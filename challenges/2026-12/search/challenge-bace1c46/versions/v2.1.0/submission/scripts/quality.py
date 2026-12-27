#!/usr/bin/env python3
"""Prepare, assemble and verify a source-bound research quality appraisal."""

import argparse
import csv
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

from contract import apply_contract, contract_fields, validate_fields
from sources import EvidenceIndex, build_inventory, digest, dump, extracted, local_path, read_json


VERSION = "2.1.0"
RUBRIC = Path(__file__).resolve().parents[1] / "references" / "rubric.json"
RATINGS = {"low", "some_concerns", "high", "insufficient", "not_applicable"}
BIAS_SIGNALS = {"low": "none_observed", "some_concerns": "possible", "high": "documented_risk", "insufficient": "insufficient", "not_applicable": "not_applicable"}
ROLES_FOR_JUDGMENT = {"full_text", "supplement"}
DOCUMENT_RISK = {"protocol": "planned_design_only", "report": "documented_use_only"}
LIMITED_ACCESS = {"abstract_only", "metadata_only", "unavailable"}
LANES = ("candidates", "search_log", "screening", "reference_graph", "iteration_log", "local_state", "omissions")
STATUS_VOCABULARY = {"complete": {"complete", "completed", "success", "ok"}, "partial": {"partial", "incomplete", "partial_success"}, "no_results": {"no_results", "empty", "no_result"}, "failed": {"failed", "error", "failure"}}


def objects(value):
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def judgment_scope(item):
    return (item.get("target") or "").strip() if isinstance(item.get("target"), str) else ""


def criteria_for(design, rubric):
    if design in DOCUMENT_RISK:
        return rubric["designs"][design]
    return rubric["core"] + rubric["designs"].get(design, [])


def can_support(item, paper):
    return (item.get("stance") == "supports" and item.get("verification") == "matched" and
            (item.get("role") in ROLES_FOR_JUDGMENT or
             (paper.get("design") == "protocol" and item.get("role") == "protocol")))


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
    supplied = draft.get("evidence", [])
    for value in supplied if isinstance(supplied, list) else [supplied]:
        candidate = dict(value) if isinstance(value, dict) else {"quote": value if isinstance(value, str) else ""}
        if len(allowed_paths) == 1:
            candidate.setdefault("path", allowed_paths[0])
        candidate.setdefault("stance", "supports")
        if paper.get("design") == "protocol":
            candidate.setdefault("role", "protocol")
        elif paper.get("access") in {"full_text","partial_text","abstract_only"}:
            candidate.setdefault("role", "abstract" if paper["access"] == "abstract_only" else "full_text")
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
    counter = [e for e in evidence if e.get("stance") == "counter"]
    applicable_anchor = any(can_support(item, paper) for item in evidence)
    if counter or isinstance(conflict, dict):
        decision = conflict if isinstance(conflict, dict) else {}
        reason = str(decision.get("resolution") or "").strip().casefold()
        if (reason in {"", "pending", "unresolved", "未解决", "未裁决", "未知"} or
                decision.get("status") in ("pending", "unresolved") or not applicable_anchor or
                not any(e.get("verification") == "matched" for e in counter)):
            if rating != "insufficient":
                policy.append("conflicting_sources_unresolved")
            conflict = {**decision, "status": "unresolved"}
            rating = "insufficient"
    if evidence_state in ("unreported_in_supplied", "access_limited", "unclear") and rating in ("low", "some_concerns", "high"):
        policy.append("evidence_state_does_not_support_judgment")
        rating = "insufficient"
    if rating not in {"not_applicable", "insufficient"} and (not applicable_anchor or paper["access"] in LIMITED_ACCESS):
        policy.append("judgment_needs_a_matching_primary_source")
        rating = "insufficient"
    basis = draft.get("prespecification_basis")
    if identifier == "B3" and rating in {"low", "some_concerns", "high"}:
        dated_plan = basis == "dated_target_plan" and any(
            item["verification"] == "matched" and item["role"] == "protocol" and item["stance"] == "supports"
            and re.search(r"(?<!\d)(?:19|20)\d{2}(?!\d)", item["quote"])
            for item in evidence
        ) and any(item["verification"] == "matched" and item["role"] == "full_text" for item in evidence)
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
            row["draft_rationale"] = row["rationale"]
            row["rationale"] = "原判缺少适用证据或存在冲突，暂不定级。"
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
            "result_fact": entry.get("result_fact"),
        }
        for field in ("claim", "interpretation", "target_id"):
            if entry.get(field):
                paper[field] = entry[field]
        if design in DOCUMENT_RISK:
            paper["risk_scope"] = DOCUMENT_RISK[design]
            paper["empirical_effect_assessed"] = False
        requested = {}
        checks = criteria_for(design, rubric)
        expected = {check["id"] for check in checks}
        raw = entry.get("rows")
        if isinstance(raw, dict):
            raw = [{**(v if isinstance(v, dict) else {}), "criterion_id": k} for k, v in raw.items()]
        for row in objects(raw):
            row_id = row.get("criterion_id")
            if isinstance(row_id, str) and row_id in expected and row_id not in requested:
                requested[row_id] = row
            else:
                warnings.append(f"{paper_id}: unknown or duplicate criterion {row_id!r}")
        paper["rows"] = [assess_row(check, requested.get(check["id"], {}), paper, evidence_index) for check in checks]
        if isinstance(paper["result_fact"], dict):
            facts = paper["result_fact"].copy()
            for row in paper["rows"]:
                if row["criterion_id"] not in ("D2", "E2"):
                    continue
                unresolved = row.get("conflict", {}).get("status") == "unresolved"
                plan_only = bool(row["evidence"]) and all(e.get("role") == "protocol" for e in row["evidence"])
                if not (unresolved or plan_only or design == "protocol"):
                    continue
                fields = ("n_analyzed", "n_enrolled", "analysis_n") if row["criterion_id"] == "D2" else ("estimate", "effect", "ci95", "effect_size")
                for field in fields:
                    if facts.get(field) is not None:
                        row.setdefault("withheld", {})[field] = facts[field]
                        facts[field] = None
                        warnings.append(f"{paper_id}: {field} needs observed, consistent evidence.")
            paper["result_fact"] = facts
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
        writer.writerow(["assessment_id", "paper_id", "target", "design", "category", "criterion_id", "criterion", "rating", "rationale", "anchors", "gap", "overall_risk"])
        for paper in papers:
            for row in paper["rows"]:
                anchors = [{k: item.get(k) for k in ("path", "page", "line_start", "line_end", "locator", "quote", "verification")} for item in row["evidence"]]
                values = [paper["assessment_id"], paper["paper_id"], paper["target"], paper["design"], row["category"], row["criterion_id"], row["criterion"], row["rating"], row["rationale"], json.dumps(anchors, ensure_ascii=False), row["gap"], paper["overall_risk"]]
                writer.writerow(map(spreadsheet_cell, values))
    with (output / "review_queue.tsv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["assessment_id", "criterion_id", "priority", "reasons", "next_evidence", "resolution"])
        for row in queue:
            writer.writerow(map(spreadsheet_cell, [row["assessment_id"], row["criterion_id"], row["priority"], ", ".join(row["reasons"]), row["next_evidence"], row["resolution"]]))


def assemble(args):
    case = read_case(args.case)
    draft = read_case(args.draft)
    inventory = read_json(args.work / "inventory.json")["files"]
    rubric = read_json(RUBRIC)
    index = EvidenceIndex(args.work, inventory)
    papers, warnings = assess_papers(draft, index, rubric)
    for key in ("required_papers", "required_assessments"):
        required = case.get(key)
        for item in required if isinstance(required, list) else []:
            target = item if isinstance(item, dict) else {"paper_id": item}
            pid = target.get("paper_id") or target.get("id")
            field = "target_id" if target.get("target_id") else "target"
            if pid and not any(p["paper_id"] == str(pid) and (not target.get(field) or
                               p.get(field) == target[field]) for p in papers):
                warnings.append(f"Missing appraisal: {pid} {target.get(field, '')}".strip())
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
        warnings.append("Check no_results against retained papers.")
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
    rules, required, closed = contract_fields(case.get("output_contract"))
    for key in rules.keys() | required:
        if key in draft and key not in audit and key != "contract_values":
            mappings.setdefault(key, draft[key])
        if key in {"appraisals", "quality_assessments", "quality_appraisals"} and (
            rules.get(key, {}).get("type") in (None, "array", "list")
        ):
            mappings.setdefault(key, {"from_audit": "assessments"})
    # Explicit mappings are for case-specific semantics and serialization, never for replacing checked evidence.
    # An alternate name can reference a checked value using {"from_audit": "assessments"}.
    protected = {"case_id", "assessments", "sources", "review_queue", "uncertainty", "change_log"}
    for key in protected:
        mappings.pop(key, None)
    aliases = [key for key, val in mappings.items() if val == {"from_audit": "assessments"}
               and (not closed or key in rules or key in required)]
    mappings = {
        name: audit.get(value["from_audit"], value) if isinstance(value, dict) and set(value) == {"from_audit"} and isinstance(value["from_audit"], str) else value
        for name, value in mappings.items()
    }
    mapped_status = mappings.get("status")
    if "status" in mappings and (not isinstance(mapped_status, str) or mapped_status not in STATUS_VOCABULARY[status]):
        mappings.pop("status")
        audit["uncertainty"].append("Status mapping rejected because it differs from the computed status.")
    # Keep the native list once. The audit always keeps the normalized assessments.
    payload = dict(audit)
    if aliases and "assessments" not in rules and "assessments" not in required:
        payload.pop("assessments", None)
    result, issues = apply_contract(payload, case.get("output_contract"), mappings)
    audit["appraisal_fields"] = aliases
    audit["contract_issues"] = issues
    if issues:
        audit["status"] = "partial" if status == "complete" else status
        if result.get("status") == "complete":
            result["status"] = "partial"
    if audit["status"] != "complete" and isinstance(result.get("status"), str) and result["status"] in STATUS_VOCABULARY["complete"]:
        result["status"] = audit["status"]
    args.output.mkdir(parents=True, exist_ok=True)
    write_tables(args.output, papers, queue)
    dump(args.output / "audit.json", audit)
    dump(args.output / "result.json", result)
    repairs = [{"assessment_id": paper["assessment_id"], "criterion_id": row["criterion_id"], "issues": row["review_flags"],
                "anchors": [{key: item[key] for key in ("path", "page", "verification", "possible_pages") if key in item} for item in row["evidence"] if item["verification"] != "matched"]}
               for paper in papers for row in paper["rows"] if row["review_flags"]]
    print(json.dumps({"case_id": audit["case_id"], "status": audit["status"], "assessments": len(papers), "unresolved_contract": issues[:8], "warnings": warnings[:8], "repairs": repairs[:8], "repair_count": len(repairs)}, ensure_ascii=False))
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
    for key in audit.get("appraisal_fields", []):
        if result.get(key) != audit["assessments"]:
            issues.append(f"{key} differs from the assessed results")
    anchors = 0
    rubric = read_json(RUBRIC)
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
            if row["rating"] in {"high", "some_concerns", "low"} and (paper["access"] in LIMITED_ACCESS or not any(can_support(item, paper) for item in matches)):
                issues.append(f"judgment lacks admissible evidence: {paper['assessment_id']}/{row['criterion_id']}")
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
    parser.add_argument("--check", action="store_true", help="Verify immediately after assembling")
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
            locators = {s["path"]:s.get("locator", s["status"]) for s in records if s.get("kind") != "case_instruction"}
            print(json.dumps({"case_id": case.get("case_id", case.get("id")), "files": len(records), "indexed": sum(source["status"] == "indexed" for source in records), "first_sources":dict(list(locators.items())[:12])}, ensure_ascii=False))
            return 0
        if args.command == "assemble" and args.check:
            return max(assemble(args), verify(args))
        return assemble(args) if args.command == "assemble" else verify(args)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"{args.command}: {type(error).__name__}: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
