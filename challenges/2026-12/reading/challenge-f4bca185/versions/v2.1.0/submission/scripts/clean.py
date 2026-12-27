import argparse
import csv
from decimal import Decimal, InvalidOperation
import io
import json
from pathlib import Path
import sys
import tempfile

from cleaning import expand_rows, prepare_row, reconcile, summarize
from contract import fields_of, projection
from materials import configure, discover, identity_data, join_identities
from inputs import (
    Profile, case_tables, existing_input_paths, first, json_bytes, key, label, nested_tables,
    read_json, schema_case, sha,
)
from quantities import RuleError, UnitCatalog


VERSION = "2.1.0"
RULES = Path(__file__).resolve().parent.parent / "rules"
CATALOG = RULES / "units.json"
PROFILE = RULES / "default.json"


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
    tables = nested_tables(case)
    summarised = []
    for pointer, rows, inherited in tables:
        summarised.append({
            "pointer": pointer, "row_count": len(rows), "inherited_source": inherited,
            "columns": list(dict.fromkeys(k for row in rows[:20] if isinstance(row, dict) for k in row)),
            "first_rows": rows[:2]
        })
    output = {
        "case_id": case_identity(args, case),
        "case_keys": list(case), "output_contract_fields": contract_names, "output_contract": contract,
        "input_paths": existing_input_paths(path, root), "inline_tables": summarised,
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
    names = ["id", "input_members", "entity", "metric","condition","source_context","value_kind","qualifier","value","lower","upper",
             "uncertainty", "uncertainty_type", "unit", "analysis_ready", "raw_value", "raw_unit",
             "paper_id","page","table","cell","observation_id","locator","source","input_ref","identity_ref",
             "conversion_rule","formula","issues","rule_ids","context"]
    writer = csv.DictWriter(buffer, names, lineterminator="\n")
    writer.writeheader()
    for row in result["records"]:
        cells = {name: row.get(name,row["source"].get(name,row["context"].get(name))) for name in names}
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
    render = (key(projection(result, contract, binding, draft)) + "\n").encode("utf8")
    files[publication_path(render)] = json_bytes({
        "case_id": result["case_id"],
        "physical_input_rows": result["summary"]["physical_input_rows"],
        "logical_input_rows": result["summary"]["input_rows"],
        "inputs": result["reproducibility"]["inputs"],
        "result_sha256": sha(render),
    })
    files["result.json"] = render
    return files


def publication_path(render):
    return f"evidence/publications/{sha(render)}.json"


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
    report["summary"]["conclusion"] = str(error)
    report["status"] = "unable" if error.code == "missing_records" else "failed"
    report["status_reason"] = str(error)
    return report


def run_or_verify(args):
    case, case_path, root = schema_case(args)
    case_id = case_identity(args, case)
    profile = Profile(PROFILE)
    catalog = UnitCatalog(CATALOG)
    binding = read_json(args.binding) if args.binding else None
    try:
        plan, inline, embedded = discover(args, case, root)
        profile, rule_files = configure(PROFILE, args, case, root, plan, embedded)
        tables = case_tables(args, case, case_path, root, profile.data)
        rows, physical = expand_rows(tables, profile)
        identities = identity_data(plan, inline, profile, case_path)
        extras = join_identities(rows, identities, profile)
        for row in rows:
            prepare_row(row, profile, catalog)
        duplicates = reconcile(rows)
        result = summarize(case_id, tables + identities + rule_files, rows, physical, duplicates, sha(json_bytes(profile.data)),
                           catalog, profile.data["version"], extras)
        if rule_files:
            result["summary"]["rule_sources"] = [f.name for f in rule_files]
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
    for relative, content in files.items():
        if (args.out / relative).read_bytes() != content:
            raise RuleError("write_mismatch", f"Failed to read back {relative}.")
    print(json.dumps({"case_id": case_id, "status": result["status"], "reason": result["status_reason"],
                      "result": str(current), "table":result["artifacts"]["cleaned_table"],
                      "summary": result["summary"]}, ensure_ascii=False))
    return 2 if result["status"] == "failed" else 0


def parser():
    application = argparse.ArgumentParser(description="Normalize literature extraction tables with row provenance.")
    application.add_argument("--version", action="version", version=VERSION)
    commands = application.add_subparsers(dest="command", required=True)
    discover = commands.add_parser("inspect", help="Inspect declared output and candidate input layout.")
    discover.add_argument("--case", required=True, type=Path)
    discover.set_defaults(case_id=None, input=[])
    for command in ("run", "verify"):
        item = commands.add_parser(command, help="Clean or independently replay and compare the saved files.")
        item.add_argument("--case", type=Path)
        item.add_argument("--case-id")
        item.add_argument("--input", type=Path, action="append", help="Input JSON, JSONL, CSV or TSV. Repeat for multiple tables.")
        item.add_argument("--pointer", help="Select a JSON array by pointer, such as /input/rows.")
        item.add_argument("--profile", type=Path, help="Versioned mapping and conversion rules.")
        item.add_argument("--identities", type=Path, help="Identity table keyed by extraction ID.")
        item.add_argument("--binding", type=Path, help="Bind exact output contract names and nested fields.")
        item.add_argument("--draft", action="store_true", help="Write canonical data for review without projecting the external contract.")
        item.add_argument("--out", type=Path, required=True, help="Output directory for evidence and result.json.")
        if command == "run":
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
        return run_or_verify(args)
    except (OSError, UnicodeError, json.JSONDecodeError, RuleError) as exc:
        fields = {"status": "failed", "code": getattr(exc, "code", "io_or_json_error"), "error": str(exc)}
        print(json.dumps(fields, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
