"""Inspect cases, run a finite search, and check the resulting JSON contract."""

import argparse
from datetime import date
import json
import os
from pathlib import Path
import sys
import tempfile

from pdf_pages import inspect_pages
from search import search


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, document):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(document, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def case_identity(case):
    for key in ("case_id", "id"):
        if isinstance(case.get(key), str) and case[key].strip():
            return case[key]
    raise ValueError("Missing case_id or explicit input id. Read the case before generating a result.")


TYPES = {
    "string": lambda v: isinstance(v, str), "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list), "integer": lambda v: type(v) is int,
    "number": lambda v: type(v) in (int, float), "boolean": lambda v: type(v) is bool,
    "null": lambda v: v is None,
}
TYPE_ALIASES = {"str": "string", "list": "array", "dict": "object", "int": "integer", "float": "number", "bool": "boolean"}


def field_schema(spec):
    if isinstance(spec, dict):
        return {key: value for key, value in spec.items() if key != "required" or not isinstance(value, bool)}
    if isinstance(spec, str):
        spec = TYPE_ALIASES.get(spec, spec)
    return {"type": spec} if isinstance(spec, str) and spec in TYPES else {}


def described_fields(spec):
    if isinstance(spec, dict):
        return {name: field_schema(value) for name, value in spec.items()}
    if not isinstance(spec, list):
        return None
    fields = {}
    for item in spec:
        if isinstance(item, str):
            fields[item] = {}
        elif isinstance(item, dict) and isinstance(item.get("name"), str):
            fields[item["name"]] = field_schema({key: value for key, value in item.items() if key != "name"})
        else:
            return None
    return fields


def contract_for(case):
    spec = case.get("output_contract")
    if isinstance(spec, dict) and isinstance(spec.get("schema"), dict):
        spec = spec["schema"]
    if isinstance(spec, dict) and ("properties" in spec or "required" in spec) and "fields" not in spec:
        if not isinstance(spec.get("properties", {}), dict) or not isinstance(spec.get("required", []), list):
            return None
        schema = dict(spec)
        schema.setdefault("type", "object")
        if schema["type"] != "object":
            return None
        props = dict(schema.get("properties", {}))
        required = schema.get("required", list(props))
    else:
        described = spec.get("fields", spec) if isinstance(spec, dict) else spec
        props = described_fields(described)
        if props is None:
            return None
        entries = described.values() if isinstance(described, dict) else described
        optional = {
            key for key, item in (described.items() if isinstance(described, dict) else
                                   ((item.get("name"), item) for item in entries if isinstance(item, dict)))
            if isinstance(item, dict) and item.get("required") is False
        }
        schema, required = {"type": "object"}, [key for key in props if key not in optional]
    props.setdefault("case_id", {"type": "string"})
    schema["properties"] = props
    schema["required"] = list(dict.fromkeys([*required, "case_id"]))
    return schema


def schema_errors(value, schema, location="$"):
    if not isinstance(schema, dict):
        return []
    errors = []
    for keyword in ("$ref", "allOf", "anyOf", "oneOf", "if", "not", "pattern", "format"):
        if keyword in schema:
            errors.append(f"{location}: validation of {keyword} requires review or the runtime JSON Schema validator")
    types = schema.get("type", [])
    types = [types] if isinstance(types, str) else types
    if not isinstance(types, list) or any(not isinstance(name, str) for name in types):
        return errors + [f"{location}: malformed type declaration"]
    types = [TYPE_ALIASES.get(name, name) for name in types]
    if types and not any(name in TYPES and TYPES[name](value) for name in types):
        return errors + [f"{location}: expected {types}"]
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{location}: value outside enum")
    if "const" in schema and value != schema["const"]:
        errors.append(f"{location}: expected const value")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        errors.extend(f"{location}.{key}: missing" for key in schema.get("required", []) if key not in value)
        for key, child in value.items():
            if key in props:
                errors.extend(schema_errors(child, props[key], f"{location}.{key}"))
            elif schema.get("additionalProperties") is False:
                errors.append(f"{location}.{key}: additional field")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{location}: too few items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{location}: too many items")
        if isinstance(schema.get("items"), dict):
            for index, child in enumerate(value):
                errors.extend(schema_errors(child, schema["items"], f"{location}[{index}]"))
    return errors


def draft(ledger, schema):
    if schema is None:
        return dict(ledger, status="partial"), ["Interpret the actual output_contract before treating this ledger as a final result."]
    fields = list(dict.fromkeys([*schema["properties"], *schema["required"]]))
    value, pending = {}, []
    for key in fields:
        if key in ledger:
            value[key] = ledger[key]
        elif key in schema["required"]:
            field = schema["properties"].get(key, {})
            value[key] = {"array": [], "object": {}}.get(field.get("type")) if isinstance(field.get("type"), str) else None
            pending.append(key)
    if pending and isinstance(value.get("uncertainty"), list):
        value["uncertainty"] = [*value["uncertainty"], "Still to populate from case evidence: " + ", ".join(pending)]
    return value, schema_errors(value, schema) + [f"$.{key}: pending evidence or mapping" for key in pending]


def plan(args):
    case = load(args.case)
    root = args.material_root.resolve()
    if args.seed_result and not args.seed_result.exists():
        seed, _ = draft({
            "case_id": case_identity(case), "status": "partial",
            "uncertainty": ["Case read. Retrieval and evidence verification are still pending."],
            "change_log": [{"step": "case_opened", "date": date.today().isoformat()}],
        }, contract_for(case))
        write(args.seed_result, seed)
    print(json.dumps({
        "case_id": case_identity(case),
        "case_keys": list(case),
        "output_contract": case.get("output_contract"),
        "parsed_schema": contract_for(case),
        "files": [
            {"path": path.relative_to(root).as_posix(), "bytes": path.stat().st_size}
            for path in sorted(root.rglob("*"))
            if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root)
        ],
    }, indent=2, ensure_ascii=False))


def run(args):
    case = load(args.case)
    job = combine(case, load(args.records)) if args.records else load(args.catalog)
    if job.get("case_id") != case_identity(case):
        raise ValueError("Catalogue case_id does not match input")
    job["official_register_allowed"] = case.get("official_register_allowed") is True and job.get("official_register_allowed") is True
    ledger = search(job, args.material_root.resolve())
    result, errors = draft(ledger, contract_for(case))
    if errors and isinstance(result.get("status"), str) and result["status"] == "complete":
        result["status"] = "partial"
    write(args.out / "evidence-ledger.json", ledger)
    write(args.out / "result.json", result)
    if args.early_result:
        write(args.early_result, result)
    print(json.dumps({"result": str(args.out / "result.json"), "status": ledger["status"],
                      "contract_review": errors}, ensure_ascii=False))


def combine(case, supplied):
    if not isinstance(supplied, dict) or not isinstance(supplied.get("sources"), list):
        raise ValueError("Provide authorized normalized records with a sources array. Map actual raw fields using METHOD.md.")
    job = {key: supplied.get(key, []) for key in ("sources", "patents", "literature", "queries")}
    job.update(case_id=case_identity(case), official_register_allowed=case.get("official_register_allowed") is True)
    if case.get("as_of"):
        job["as_of"] = case["as_of"]
    if isinstance(case.get("queries"), list):
        job["queries"] = case["queries"]
    if not all(isinstance(value, list) for key, value in job.items() if key in ("sources", "patents", "literature", "queries")):
        raise ValueError("sources, patents, literature and queries must be arrays")
    return job


def catalog(args):
    write(args.out, combine(load(args.case), load(args.records)))


def final_errors(case, value):
    if not isinstance(value, dict) or value.get("case_id") != case_identity(case):
        return ["$.case_id: missing, wrong case, or result is not an object"]
    schema = contract_for(case)
    return schema_errors(value, schema) if schema is not None else ["output_contract requires manual interpretation"]


def check(args):
    errors = final_errors(load(args.case), load(args.result))
    print(json.dumps({"valid": not errors, "errors": errors}, ensure_ascii=False))
    return 2 if errors else 0


def finalize(args):
    case, result = load(args.case), load(args.result)
    if args.add:
        result = result | load(args.add)
    errors = final_errors(case, result)
    if not errors:
        write(args.out, result)
    print(json.dumps({"valid": not errors, "errors": errors}, ensure_ascii=False))
    return 2 if errors else 0


def index(args):
    page_texts = {}
    for item in getattr(args, "page_text", []):
        page, separator, name = item.partition("=")
        if not separator or not page.isdigit() or not name or int(page) in page_texts:
            raise ValueError("Use --page-text PAGE=PATH once per physical PDF page.")
        page_texts[int(page)] = Path(name)
    output = inspect_pages(args.file, args.known, ocr=args.command == "ocr-index",
                           page_texts=page_texts, first_claim_page=getattr(args, "first_claim_page", None))
    write(args.out, output)
    print(json.dumps({"pages_or_segments": len(output["pages"]),
                      "claim_start_candidates": len(output["claim_start_candidates"])}, ensure_ascii=False))


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command, handler in (("plan", plan), ("catalog", catalog), ("run", run), ("check", check), ("finalize", finalize)):
        sub = commands.add_parser(command)
        sub.set_defaults(handler=handler)
        sub.add_argument("--case", type=Path, required=True)
        if command in {"plan", "run"}:
            sub.add_argument("--material-root", type=Path, required=True)
        if command == "plan":
            sub.add_argument("--seed-result", type=Path)
        if command == "catalog":
            sub.add_argument("--records", type=Path, required=True)
        if command == "run":
            material = sub.add_mutually_exclusive_group(required=True)
            material.add_argument("--catalog", type=Path)
            material.add_argument("--records", type=Path)
            sub.add_argument("--early-result", type=Path, help="Write substantive case output before supplemental verification")
        if command in {"catalog", "run", "finalize"}:
            sub.add_argument("--out", type=Path, required=True)
        if command in {"check", "finalize"}:
            sub.add_argument("--result", type=Path, required=True)
        if command == "finalize":
            sub.add_argument("--add", type=Path)
    for command in ("pdf-index", "ocr-index"):
        sub = commands.add_parser(command)
        sub.set_defaults(handler=index)
        sub.add_argument("--file", type=Path, required=True)
        sub.add_argument("--known", action="append", required=True, help="Source-backed document number with kind")
        sub.add_argument("--out", type=Path, required=True)
        if command == "pdf-index":
            sub.add_argument("--page-text", action="append", default=[], help="Actual OCR for a physical PDF page: PAGE=PATH")
            sub.add_argument("--first-claim-page", type=int, help="First claim page as visually confirmed (1-based)")
    args = parser.parse_args()
    try:
        return args.handler(args) or 0
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"{args.command}: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(cli())
