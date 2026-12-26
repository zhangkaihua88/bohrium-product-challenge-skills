import argparse
import csv
from decimal import Decimal, InvalidOperation
import io
import json
from pathlib import Path
import sys
import tempfile

from cleaning import check_paper_cells, expand_rows, prepare_row, reconcile, summarize
from identity import identity_tables, join_identities
from contract import fields_of, projection
from inputs import (
    Profile, case_tables, existing_input_paths, first, json_bytes, key, label, nested_tables,
    file_table, read_json, schema_case, sha,
)
from quantities import RuleError, UnitCatalog


VERSION = "2.0.0"
RULES = Path(__file__).resolve().parent.parent / "rules"
CATALOG = RULES / "units.json"
PROFILE = RULES / "default.json"


def profile_for(args, case):
    chosen = read_json(args.profile) if args.profile else case.get("cleaning_profile", {})
    if not args.profile and isinstance(chosen, dict):
        # Only consume declarations whose names unambiguously state their scope.
        for k in ("target_units", "locale_rules", "entity_aliases", "unit_rules", "missing_tokens", "censored_tokens"):
            if k in case and k not in chosen:
                chosen = {**chosen, k: case[k]}
    profile = Profile(PROFILE, chosen)
    profile.missing = {label(item) for item in profile.data["missing_tokens"]}
    profile.censored = {label(item) for item in profile.data["censored_tokens"]}
    return profile


def case_identity(args, case):
    value = first(case.get("case_id"), case.get("id"), args.case_id)
    if value is None:
        value = args.input[0].stem if args.input and len(args.input) == 1 else "local-cleaning"
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        raise RuleError("invalid_case_id", "case_id must be a string or integer.")
    if args.case_id is not None and str(value) != args.case_id:
        raise RuleError("invalid_case_id", "--case-id disagrees with the original case ID.")
    return value


def inspect_command(args):
    case, path, root = schema_case(args)
    contract = case.get("output_contract")
    try:
        contract_names = list(fields_of(contract) or {})
    except RuleError:
        contract_names = []
    default = Profile(PROFILE)
    tables = nested_tables(case, fields=default.fields)
    summarised = []
    for pointer, rows, inherited in tables:
        columns = list(dict.fromkeys(k for row in rows if isinstance(row, dict) for k in row))
        summarized_fields = {k: default.fields.get(label(k)) for k in columns}
        hints = {}
        for k, field in summarized_fields.items():
            if field in ("metric", "unit", "locale", "decimal_separator", "qualifier"):
                hints[k] = list(dict.fromkeys(str(row[k]) for row in rows if isinstance(row, dict) and k in row))[:10]
        summarised.append({
            "pointer": pointer, "row_count": len(rows), "inherited_source": inherited,
            "columns": columns, "default_fields": summarized_fields, "samples": hints,
            "first_rows": rows[:2]
        })
    output = {
        "case_id": case_identity(args, case),
        "case_keys": list(case), "output_contract_fields": contract_names, "output_contract": contract,
        "input_paths": existing_input_paths(path, root), "inline_tables": summarised,
        "identity_count": len(case["row_identities"]) if isinstance(case.get("row_identities"), (list, dict)) else None,
        "rule_keys_to_read": [k for k in case if any(part in label(k) for part in
                              ("rule", "locale", "unit", "identit", "format", "profile", "alias", "missing"))],
    }
    print(json_bytes(output).decode("utf-8"), end="")


def safe_csv(value):
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return key(value)
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        try:
            Decimal(value)
        except InvalidOperation:
            return "'" + value
    return value


def table_csv(result):
    buffer = io.StringIO(newline="")
    names = ["id", "input_members", "entity", "metric", "value_kind", "qualifier", "value", "lower", "upper",
             "uncertainty", "uncertainty_type", "unit", "analysis_ready", "raw_value", "raw_unit",
             "source", "input_ref", "issues", "rule_ids", "context", "decision", "conversion_rule", "formula",
             "locale", "source_unit", "identity_ref", "paper_id", "locator", "table", "page", "observation_id"]
    writer = csv.DictWriter(buffer, names, lineterminator="\n")
    writer.writeheader()
    for row in result["records"]:
        cells = {name: row.get(name, row["source"].get(name)) for name in names}
        for name, text in row["decimal"].items():
            cells[name] = text
        writer.writerow({name: safe_csv(value) for name, value in cells.items()})
    return buffer.getvalue().encode("utf-8")


def atomic_file(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix="." + path.name + ".", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def output_files(result, contract, binding, draft):
    # A rerun writes immutable, content-addressed evidence first and publishes result.json last.
    canonical = json_bytes(result)
    process_id = sha(canonical)[:24]
    directory = f"evidence/{process_id}"
    members = {
        "cleaned_table": ("cleaned.csv", table_csv(result)),
        "changes": ("changes.jsonl", b"".join((key(change) + "\n").encode("utf-8") for change in result["changes"])),
        "review": ("review.json", json_bytes(result["review"])),
        "row_audit": ("row-audit.json", json_bytes(result["row_audit"])),
        "report": ("report.json", json_bytes(result["summary"])),
    }
    result["artifacts"] = {kind: directory + "/" + name for kind, (name, _) in members.items()}
    result["reproducibility"]["manifest_sha256"] = sha(canonical)
    files = {rel: members[kind][1] for kind, rel in result["artifacts"].items()}
    render = json_bytes(projection(result, contract, binding, draft))
    files[publication_path(render)] = json_bytes({
        "case_id": result["case_id"],
        "physical_input_rows": result["summary"]["physical_input_rows"],
        "logical_input_rows": result["summary"]["input_rows"],
        "inputs": result["reproducibility"]["inputs"],
        "result_sha256": sha(render),
        "artifacts": result["artifacts"],
        "artifact_sha256": {kind: sha(content) for kind, (_, content) in members.items()},
    })
    files["result.json"] = render
    return files


def publication_path(render):
    return f"evidence/publications/{sha(render)}.json"


def trace_command(args):
    """Open evidence for one input ID, including aliases, even after strict contract projection."""
    folder = args.out.resolve()
    render = (folder / "result.json").read_bytes()
    manifest = read_json(folder / publication_path(render))
    if manifest.get("result_sha256") != sha(render):
        raise RuleError("evidence_differs", "The result and evidence manifest disagree.")

    def read_artifact(name):
        path = (folder / manifest["artifacts"][name]).resolve()
        if not path.is_relative_to(folder):
            raise RuleError("unsafe_artifact_path", "The artifact is outside its result folder.")
        data = path.read_bytes()
        if sha(data) != manifest["artifact_sha256"][name]:
            raise RuleError("evidence_differs", f"Modified evidence: {name}")
        return data

    audit = json.loads(read_artifact("row_audit"))
    selected = [row for row in audit if args.id in (row["id"], row["input_id"], row["parent_input_id"], row["input_ref"])]
    if not selected:
        raise RuleError("unknown_row", "Use an audit id, input id or input_ref.")
    ids = {row["canonical_id"] for row in selected}
    family = [row for row in audit if row["canonical_id"] in ids]
    selected_ids = {row["id"] for row in family}
    changes = [json.loads(line) for line in read_artifact("changes").splitlines() if line]
    review = json.loads(read_artifact("review"))
    result = {"case_id": manifest["case_id"], "query": args.id, "members": family,
              "changes": [c for c in changes if c["id"] in selected_ids and c["field"] != "columns"],
              "review": [c for c in review if c["id"] in selected_ids]}
    print(json_bytes(result).decode("utf-8"), end="")
    return 0


def preserve_previous(args, result, files):
    path = args.out / "result.json"
    if not path.is_file():
        return
    if result["status"] in ("unable", "failed"):
        raise RuleError("failed_rerun_preserved", result["status_reason"])
    previous = path.read_bytes()
    if previous == files["result.json"]:
        return
    old_data = read_json(path)
    if isinstance(old_data, dict) and "case_id" in old_data and old_data["case_id"] != result["case_id"]:
        raise RuleError("different_case_preserved", "This directory holds a different case result; choose a new output directory.")
    previous_manifest = args.out / publication_path(previous)
    if previous_manifest.is_file():
        manifest = read_json(previous_manifest)
        old_files = {item["name"] for item in manifest["inputs"]}
        current_files = {item["name"] for item in result["reproducibility"]["inputs"]}
        scope_reduced = (result["summary"]["physical_input_rows"] < manifest["physical_input_rows"]
                         or result["summary"]["input_rows"] < manifest["logical_input_rows"]
                         or bool(current_files) and current_files < old_files)
        if scope_reduced and not args.replace_narrower:
            raise RuleError("narrower_rerun_preserved",
                            "This candidate covers fewer observed inputs. Use a fresh directory to verify it; "
                            "then pass --replace-narrower for an intentional reduction.")


def failure_report(case_id, profile, catalog, error):
    report = summarize(case_id, [], [], 0, [], sha(json_bytes(profile.data)), catalog, profile.data["version"])
    report["review"] = [{
        "id": None, "input_id": None, "input_ref": None, "source": {}, "rule_id": "I01",
        "code": error.code, "message": str(error), "severity": "review", "blocks_statistics": True,
    }]
    report["summary"]["issue_counts"] = {error.code: 1}
    report["status"] = "unable" if error.code == "missing_records" else "failed"
    report["status_reason"] = str(error)
    return report


def run_or_verify(args):
    case, case_path, root = schema_case(args)
    case_id = case_identity(args, case)
    profile = profile_for(args, case)
    catalog = UnitCatalog(CATALOG)
    binding = read_json(args.binding) if args.binding else None
    try:
        tables = case_tables(args, case, case_path, root, profile.data)
        rows, physical = expand_rows(tables, profile)
        identity_set = identity_tables(args.identities, case, case_path, profile)
        orphan_issues = join_identities(rows, identity_set, profile)
        for row in rows:
            prepare_row(row, profile, catalog)
        references = []
        if args.paper_cells:
            paper = args.paper_cells.resolve()
            if case_path == paper or any(p.resolve() == paper for p in args.input or ()):
                raise RuleError("source_not_independent", "Use a separate transcription from the original paper.")
            name = paper.relative_to(root).as_posix() if root and paper.is_relative_to(root) else paper.name
            references = file_table(paper, "paper/" + name, profile.data)
            cells, _ = expand_rows(references, profile)
            for cell in cells:
                prepare_row(cell, profile, catalog)
            check_paper_cells(rows, cells)
        duplicates = reconcile(rows)
        result = summarize(case_id, tables + identity_set + references, rows, physical, duplicates, sha(json_bytes(profile.data)),
                           catalog, profile.data["version"], orphan_issues)
        result["reproducibility"].update(skill_version=VERSION, unit_catalog_sha256=sha(CATALOG.read_bytes()),
                                         case_sha256=sha(case_path.read_bytes()) if case_path else None,
                                         binding_sha256=sha(args.binding.read_bytes()) if args.binding else None)
    except (OSError, UnicodeError, json.JSONDecodeError, RuleError) as exc:
        if args.command == "run" and (args.out / "result.json").exists():
            raise
        error = exc if isinstance(exc, RuleError) else RuleError("input_read_error", str(exc))
        result = failure_report(case_id, profile, catalog, error)
    files = output_files(result, case.get("output_contract"), binding, args.draft)
    if args.command == "verify":
        for relative, expected in files.items():
            target = args.out / relative
            if not target.is_file() or target.read_bytes() != expected:
                raise RuleError("evidence_differs", f"Missing or changed deterministic output: {relative}")
        print(f"Verified all {len(files)} files for case {case_id}.")
        return 0
    current = args.out / "result.json"
    preserve_previous(args, result, files)
    for relative, content in files.items():
        atomic_file(args.out / relative, content)
    if args.check:
        args.command = "verify"
        run_or_verify(args)
    print(json.dumps({"case_id": case_id, "status": result["status"], "reason": result["status_reason"],
                      "result": str(current), "summary": result["summary"]}, ensure_ascii=False))
    return 2 if result["status"] == "failed" else 0


def parser():
    application = argparse.ArgumentParser(description="Normalize literature extraction tables with row provenance.")
    application.add_argument("--version", action="version", version=VERSION)
    commands = application.add_subparsers(dest="command", required=True)
    discover = commands.add_parser("inspect", help="Inspect declared output and candidate input layout.")
    discover.add_argument("--case", required=True, type=Path)
    discover.set_defaults(case_id=None, input=[])
    trace = commands.add_parser("trace", help="Find the original row, source, conversion and duplicate family.")
    trace.add_argument("--out", required=True, type=Path)
    trace.add_argument("--id", required=True)
    for command in ("run", "verify"):
        item = commands.add_parser(command, help="Clean or independently replay and compare the saved files.")
        item.add_argument("--case", type=Path)
        item.add_argument("--case-id")
        item.add_argument("--input", type=Path, action="append", help="Input JSON, JSONL, CSV or TSV. Repeat for multiple tables.")
        item.add_argument("--pointer", help="Select a JSON array by pointer, such as /input/rows.")
        item.add_argument("--profile", type=Path, help="Versioned mapping and conversion rules.")
        item.add_argument("--identities", type=Path, help="Join an extraction identity table by unique row ID.")
        item.add_argument("--paper-cells", type=Path, help="Cross-check an independent transcription of original paper cells.")
        item.add_argument("--binding", type=Path, help="Bind exact output contract names and nested fields.")
        item.add_argument("--draft", action="store_true", help="Write canonical data for review without projecting the external contract.")
        item.add_argument("--out", type=Path, required=True, help="Output directory for evidence and result.json.")
        if command == "run":
            item.add_argument("--check", action="store_true", help="Re-read original inputs and compare outputs immediately.")
            item.add_argument("--replace-narrower", action="store_true", help="Publish a deliberate reduction in input coverage.")
    return application


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    args = parser().parse_args()
    try:
        if args.command == "inspect":
            inspect_command(args)
            return 0
        if args.command == "trace":
            return trace_command(args)
        return run_or_verify(args)
    except (OSError, UnicodeError, json.JSONDecodeError, RuleError) as exc:
        fields = {"status": "failed", "code": getattr(exc, "code", "io_or_json_error"), "error": str(exc)}
        print(json.dumps(fields, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
