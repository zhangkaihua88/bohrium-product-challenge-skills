#!/usr/bin/env python3
"""Run and semantically verify a source-bound native coverage case."""

import argparse
import hashlib
import sys
from pathlib import Path

from audit import CoverageAudit, bind_case_budget
from case_inputs import adapt_case, describe_files, envelopes
from coverage import inventory, matrix_csv, report, read_json, write_artifacts, write_json
from evidence import EvidenceStore, canonical
from identity import freeze
from imports import compare_imports
from projection import check_claims, make_projection, view
from verify import case_metadata, verify_audit, verify_result


FAILURES = (AttributeError, IndexError, KeyError, OSError, TypeError, ValueError)


def case_file(root, supplied):
    path = Path(supplied).resolve() if supplied else root / "case.json"
    return path, path.relative_to(root).as_posix()


def case_digest(path, name):
    raw = path.read_bytes()
    return {"path": name, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}


def manifest_for(case, name, root, supplied):
    if supplied:
        return read_json(supplied), "supplied_manifest", []
    manifest_path = root / "manifest.json"
    if (case.get("schema_version") == "coverage-audit/v1" or any(
            any(key in node for key in ("coverage_manifest", "reference_set", "known_reference_set")) or
            (isinstance(node.get("reference"), dict) and "basis" in node["reference"]) for node, _ in envelopes(case))):
        declared = adapt_case(case, name, root)
        notes = []
        if manifest_path.is_file():
            conflict = case_digest(manifest_path, "manifest.json")
            try:
                alternate = read_json(manifest_path)
            except (OSError, ValueError):
                alternate = None
            if alternate != declared:
                notes = [{**conflict, "issue": "Original case role declarations selected over the alternate input manifest."}]
        return declared, "case_roles", notes
    if manifest_path.is_file():
        manifest = read_json(manifest_path)
        if isinstance(manifest, dict) and manifest.get("schema_version") == "coverage-audit/v1":
            return manifest, "input_manifest", []
    return adapt_case(case, name, root), "case_roles", []


def audit_case(manifest, store, lock, case_input, policy, baseline_only=False):
    audit = CoverageAudit(manifest, store, lock).run(policy, baseline_only)
    audit["case_input"] = case_input
    if "local_import_snapshots" in manifest:
        local = compare_imports(manifest["local_import_snapshots"], store)
        audit["local_import"] = local
        if local["status"] == "partial":
            audit["status"] = "partial"
            audit["uncertainty"].append("Organizer-local membership evidence is incomplete. See local_import.")
            audit["summary"].update(status="partial", uncertainty=list(audit["uncertainty"]))
    return audit


def emit_projection(case, audit, out, mapping, origin):
    observed_facts = view(audit)
    result, projection = make_projection(case, observed_facts, mapping)
    if projection["unbound_required"] or projection["mapping_issues"]:
        if result.get("status") == "complete":
            checkpoint, _ = make_projection(case, {"status": "partial"})
            result.update({key: value for key, value in checkpoint.items() if key == "status"})
        if isinstance(result.get("uncertainty"), list):
            result["uncertainty"] = list(result["uncertainty"]) + ["Some requested output fields still need case-specific evidence or a projection map."]
    write_json(out / "result.json", result)
    errors, warnings = verify_result(case, result)
    complete = not (errors or warnings or projection["unbound_required"] or projection["mapping_issues"] or projection["contract_notes"])
    receipt = {"case_id": result.get("case_id"), "status": "projected" if complete else "needs_projection",
               "manifest_origin": origin, "audit_status": audit["status"], "contract_errors": errors, "contract_warnings": warnings,
               "projection": projection, "confirmed_before": audit["coverage"]["baseline"]["counts"]["hit"],
               "confirmed_after": audit["coverage"]["final"]["counts"]["hit"], "eligible": audit["coverage"]["final"]["eligible"],
               "queries_used": audit["supplement"]["queries_used"]}
    if not complete:
        receipt["fact_pointer_roots"] = sorted("/" + key for key in observed_facts)
    if not receipt["eligible"]:
        receipt["review_next"] = "Check the case's independent reference eligibility and material state."
    elif (audit["omissions"]["residual"] and not audit["supplement"]["baseline_only"]
          and audit["supplement"]["queries_used"] < audit["supplement"]["query_budget"]):
        receipt["review_next"] = "Inspect per-reference blockers and any remaining case-authorized repair options."
    write_json(out / "case-status.json", receipt)
    return receipt


def run_case(args, root, case, path, name, mapping):
    out = args.out
    status = out / "case-status.json"
    if not (out / "result.json").exists():
        checkpoint, _ = make_projection(case, {"status": "partial", "uncertainty": ["Coverage replay and source verification pending."]})
        write_json(out / "result.json", checkpoint)
    try:
        manifest, origin, binding_notes = manifest_for(case, name, root, args.manifest)
        bind_case_budget(manifest, case_metadata(case))
        write_json(out / "manifest.json", manifest)
        store = EvidenceStore(root)
        lock_path = out / "reference-lock.json"
        if not lock_path.exists():
            write_json(lock_path, freeze(manifest["reference"], store))
    except FAILURES as error:
        layout = inventory(root)
        layout["record_layouts"] = describe_files(root, layout["files"])
        inventory_path = (args.work or out) / "input-inventory.json"
        write_json(inventory_path, layout)
        receipt = {"case_id": case_metadata(case).get("case_id"), "status": "needs_binding", "issue": str(error),
                   "survey": inventory_path.name, "result_path": "result.json"}
        write_json(status, receipt)
        return receipt, 2
    stage = "replay_failed"
    try:
        audit = audit_case(manifest, store, read_json(lock_path), case_digest(path, name), args.policy, args.baseline_only)
        write_artifacts(out, audit)
        stage = "projection_failed"
        receipt = emit_projection(case, audit, out, mapping, origin)
        if binding_notes:
            receipt["binding_notes"] = binding_notes
            write_json(status, receipt)
        return receipt, 0 if receipt["status"] == "projected" else 2
    except FAILURES as error:
        receipt = {"case_id": case_metadata(case).get("case_id"), "status": stage, "issue": str(error),
                   "result_path": "result.json"}
        write_json(status, receipt)
        return receipt, 2


def check_case(args, root, case, path, name, mapping):
    out = args.out
    try:
        result = read_json(out / "result.json")
        audit = read_json(out / "audit.json")
        errors, warnings = verify_result(case, result)
        errors.extend(verify_audit(audit, EvidenceStore(root)))
        manifest = read_json(out / "manifest.json")
        bind_case_budget(manifest, case_metadata(case))
        fresh = audit_case(manifest, EvidenceStore(root), read_json(out / "reference-lock.json"), case_digest(path, name),
                           audit["supplement"]["policy"], audit["supplement"].get("baseline_only", False))
        if fresh != audit:
            errors.append("Replay disagrees with saved audit or original case bytes")
        if read_json(out / "summary.json") != fresh["summary"]:
            errors.append("summary.json disagrees with replayed evidence")
        if (out / "report.md").read_text(encoding="utf-8") != report(fresh):
            errors.append("report.md disagrees with replayed evidence")
        if (out / "match-matrix.csv").read_text(encoding="utf-8") != matrix_csv(fresh):
            errors.append("match-matrix.csv disagrees with replayed evidence")
        projection_errors, projection = check_claims(case, fresh, result, mapping)
        errors.extend(projection_errors)
        warnings.extend(projection["contract_notes"])
        if projection["mapping_issues"] and mapping:
            errors.extend(projection["mapping_issues"])
        receipt = {"case_id": audit["case_id"], "status": "failed" if errors else "manual_review" if warnings else "passed",
                   "audit_status": fresh["status"], "errors": errors, "warnings": list(dict.fromkeys(warnings)),
                   "verified_projection_fields": projection["checked_fields"], "manual_projection_fields": projection["manual_fields"]}
    except FAILURES as error:
        receipt = {"status": "failed", "errors": [str(error)]}
    write_json(out / "case-check.json", receipt)
    return receipt, {"passed": 0, "failed": 1, "manual_review": 2}[receipt["status"]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("run", "project", "check"))
    parser.add_argument("--root", type=Path, required=True, help="bounded case input directory")
    parser.add_argument("--case", type=Path, help="defaults to case.json under --root")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--work", type=Path, help="directory for shape inventory on a binding error")
    parser.add_argument("--manifest", type=Path, help="use a mapped coverage-audit/v1 manifest")
    parser.add_argument("--map", type=Path, help="bind original output names to JSON pointers in examined facts")
    parser.add_argument("--policy", choices=("targeted", "declared"), default="targeted")
    parser.add_argument("--baseline-only", action="store_true", help="leave an audited checkpoint before supplements")
    args = parser.parse_args()
    root = args.root.resolve()
    try:
        path, name = case_file(root, args.case)
        case = read_json(path)
        if not isinstance(case, dict):
            raise ValueError("original case must be a JSON object")
        mapping = read_json(args.map) if args.map else None
        if args.command == "run":
            receipt, code = run_case(args, root, case, path, name, mapping)
        elif args.command == "check":
            receipt, code = check_case(args, root, case, path, name, mapping)
        else:
            receipt = emit_projection(case, read_json(args.out / "audit.json"), args.out, mapping, "saved_audit")
            code = 0 if receipt["status"] == "projected" else 2
    except FAILURES as error:
        receipt, code = {"status": "failed", "issue": str(error)}, 2
        if args.command == "run" and not (args.out / "result.json").exists():
            write_json(args.out / "result.json", {"status": "partial", "uncertainty": [f"Original case setup failed: {error}"]})
        write_json(args.out / ("case-check.json" if args.command == "check" else "case-status.json"), receipt)
    print(canonical(receipt))
    return code


if __name__ == "__main__":
    sys.exit(main())
