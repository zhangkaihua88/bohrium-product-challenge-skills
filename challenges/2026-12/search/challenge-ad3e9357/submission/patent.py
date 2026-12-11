"""Inspect cases, run a finite search, and check the resulting JSON contract."""

import argparse
from datetime import date
import json
import os
from pathlib import Path
import re
import sys
import tempfile

from identity import application, document_id
from pdf_pages import inspect_pages
from raw_scan import scan_source
from search import document_versions, in_root, search, source_inventory


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, document):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(document, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        if temporary is not None:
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
    if isinstance(spec, dict) and "fields" not in spec and (
        "properties" in spec or "required" in spec or spec.get("type") == "object"
        or any(key in spec for key in ("$schema", "$defs", "$ref", "allOf", "anyOf", "oneOf"))
    ):
        if not isinstance(spec.get("properties", {}), dict) or not isinstance(spec.get("required", []), list):
            return None
        schema = dict(spec)
        schema.setdefault("type", "object")
        if schema["type"] != "object":
            return None
        props = dict(schema.get("properties", {}))
        required = schema.get("required", [])
    else:
        explicit_required = spec.get("required_fields", spec.get("required")) if isinstance(spec, dict) else None
        described = spec.get("fields", explicit_required if isinstance(explicit_required, list) else spec) if isinstance(spec, dict) else spec
        props = described_fields(described)
        if props is None:
            return None
        entries = described.values() if isinstance(described, dict) else described
        optional = {
            key for key, item in (described.items() if isinstance(described, dict) else
                                   ((item.get("name"), item) for item in entries if isinstance(item, dict)))
            if isinstance(item, dict) and item.get("required") is False
        }
        schema = {"type": "object"}
        if isinstance(spec, dict) and isinstance(spec.get("additionalProperties"), bool):
            schema["additionalProperties"] = spec["additionalProperties"]
        required = explicit_required if isinstance(explicit_required, list) else [key for key in props if key not in optional]
        for name in required:
            if isinstance(name, str):
                props.setdefault(name, {})
    if any(not isinstance(key, str) for key in required):
        return None
    props.setdefault("case_id", {"type": "string"})
    schema["properties"] = props
    schema["required"] = list(dict.fromkeys([*required, "case_id"]))
    return schema


ADVANCED_SCHEMA_KEYS = frozenset({
    "$ref", "$dynamicRef", "$recursiveRef", "allOf", "anyOf", "oneOf", "if", "not", "pattern", "format",
    "patternProperties", "propertyNames", "dependentRequired", "dependentSchemas", "dependencies",
    "unevaluatedProperties", "unevaluatedItems", "prefixItems", "contains", "uniqueItems", "minLength", "maxLength",
    "minProperties", "maxProperties", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
})


def advanced_schema(schema):
    if not isinstance(schema, dict):
        return False
    if ADVANCED_SCHEMA_KEYS.intersection(schema) or isinstance(schema.get("additionalProperties"), dict):
        return True
    props = schema.get("properties", {})
    if not isinstance(props, dict):
        return True
    return any(advanced_schema(child) for child in props.values()) or advanced_schema(schema.get("items"))


def validate_advanced(value, schema):
    try:
        from jsonschema import FormatChecker
        from jsonschema.exceptions import SchemaError
        from jsonschema.validators import validator_for
    except ImportError:
        return ["$: the actual contract needs the local jsonschema validator or an independent contract check"]
    validator_type = validator_for(schema)
    try:
        validator_type.check_schema(schema)
        try:
            from referencing import Registry
        except ImportError:
            from jsonschema import RefResolver

            class LocalResolver(RefResolver):
                def resolve_remote(self, uri):
                    raise ValueError("Only references into the supplied local schema can be resolved")

            validator = validator_type(schema, resolver=LocalResolver.from_schema(schema), format_checker=FormatChecker())
        else:
            validator = validator_type(schema, registry=Registry(), format_checker=FormatChecker())
        return [f"{error.json_path}: {error.validator} validation failed" for error in validator.iter_errors(value)]
    except SchemaError:
        return ["$: malformed native JSON Schema"]
    except Exception as error:
        # A missing reference or unsupported dialect must never trigger a network fetch.
        return [f"$: contract evaluation unavailable ({type(error).__name__})"]


def schema_errors(value, schema, location="$"):
    if schema is False:
        return [f"{location}: rejected by boolean schema"]
    if not isinstance(schema, dict):
        return []
    errors = []
    if location == "$" and advanced_schema(schema):
        return validate_advanced(value, schema)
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
        required = schema.get("required", [])
        if not isinstance(props, dict) or not isinstance(required, list) or any(not isinstance(key, str) for key in required):
            return errors + [f"{location}: malformed object contract"]
        errors.extend(f"{location}.{key}: missing" for key in required if key not in value)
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


def bound_fields(ledger, schema, bindings):
    if bindings is None:
        return {}
    if not isinstance(bindings, dict) or schema is None:
        raise ValueError("Use output field to JSON Pointer bindings with a recognized contract")
    fields = {}
    for name, pointer in bindings.items():
        if name not in schema["properties"] or name in {"case_id", "status"} or not isinstance(pointer, str) or not pointer.startswith("/"):
            raise ValueError(f"Invalid binding for output field {name}")
        value = ledger
        for part in pointer[1:].split("/"):
            key = part.replace("~1", "/").replace("~0", "~")
            if isinstance(value, dict) and key in value:
                value = value[key]
            elif isinstance(value, list) and re.fullmatch(r"0|[1-9]\d*", key) and int(key) < len(value):
                value = value[int(key)]
            else:
                raise ValueError(f"Ledger pointer cannot be resolved for {name}")
        fields[name] = value
    return fields


def draft(ledger, schema, bindings=None):
    if schema is None:
        return dict(ledger, status="partial"), ["Interpret the actual output_contract before treating this ledger as a final result."]
    binding_errors = []
    try:
        mapped = bound_fields(ledger, schema, bindings)
        ledger = ledger | mapped
        if mapped and isinstance(ledger.get("change_log"), list):
            ledger["change_log"] = [*ledger["change_log"], {"step": "bound_case_fields", "bindings": bindings}]
    except ValueError as error:
        binding_errors.append(f"$: {error}")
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
    return value, binding_errors + schema_errors(value, schema) + [f"$.{key}: pending evidence or mapping" for key in pending]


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


def attach_ocr(ledger, ids, root):
    if not ids:
        return
    known = list(dict.fromkeys(row["document_id"] for row in ledger["patent_records"] if row["document_id"]))
    sources = {row["id"]: row for row in ledger["sources"]}
    boundaries, tentative_ranges, gaps = [], [], []
    for source_id in dict.fromkeys(ids):
        source = sources.get(source_id, {})
        if not (source.get("tier") == "green" and source.get("state") == "available"
                and source.get("path") and source.get("kind") == "ocr"):
            gaps.append(f"OCR {source_id}: authorized local text not available.")
            continue
        try:
            path = in_root(root, source["path"])
            index = inspect_pages(path, known, ocr=True)
        except (OSError, ValueError):
            gaps.append(f"OCR {source_id}: authorized text could not be indexed.")
            continue
        for row in index["pages"]:
            boundaries.append({
                **row, "source_id": source_id, "page_index_basis": index["page_index_basis"],
                "evidence": {"source_id": source_id, "locator": {"segment": row["segment"],
                             "start_line": row["start_line"], "end_line": row["end_line"],
                             "start_char": row["start_char"], "end_char": row["end_char"]}},
            })
        tentative_ranges.extend({**row, "source_id": source_id} for row in index["tentative_cover_ranges"])
        if any(row["candidate_document_id"] is None or row["quality"] != "review_required" for row in index["pages"]):
            gaps.append(f"OCR {source_id}: unresolved boundaries or original page mapping. Verify against the originals.")
    ledger["ocr_boundaries"] = boundaries
    if tentative_ranges:
        ledger["ocr_cover_cues"] = tentative_ranges
    if gaps:
        ledger["status"] = "partial"
        ledger["uncertainty"].extend(gaps)


def substantive(result):
    return any(value for key, value in result.items()
               if key not in {"case_id", "status", "uncertainty", "change_log"})


def checkpoint(case, file, pending):
    try:
        previous = load(file)
    except (OSError, ValueError):
        return True
    if not isinstance(previous, dict) or previous.get("case_id") != case_identity(case):
        return True
    progress = substantive(previous)
    if progress and not final_errors(case, previous) and previous.get("status") not in ("partial", "pending"):
        return False
    return not (pending and progress)


def case_records(case, root):
    for key in ("catalogue", "records"):
        entry = case.get(key)
        if isinstance(entry, dict) and "sources" in entry:
            return entry
        if isinstance(entry, str):
            path = Path(entry)
            if path.parts and path.parts[0] == root.name:
                path = Path(*path.parts[1:])
            candidate = in_root(root, path)
            if not candidate.is_file() and path.parts and path.parts[0] == "input":
                candidate = in_root(root, Path(*path.parts[1:]))
            if candidate.is_file():
                return load(candidate)
    if isinstance(case.get("sources"), list) and ("patents" in case or "literature" in case):
        return case
    raise ValueError("Provide --records or --catalog after mapping the authorized raw records. Read the actual case.")


def apply_scan(job, report, root):
    """Supplement absent bibliography from the matching local cover; keep disagreements available for review."""
    sources = source_inventory(job["sources"], root, date.today().isoformat())
    scans = {}
    for entry in load(report).get("sources", []):
        origin = sources.get(entry.get("source_id"), {})
        name = entry.get("inspection")
        if origin.get("tier") != "green" or origin.get("kind") != "official_document" or not origin.get("sha256") or not isinstance(name, str):
            continue
        report_root = report.parent.resolve()
        observed = load(in_root(report_root, name))
        if observed.get("source_id") == origin["id"] and observed.get("source_sha256") == origin["sha256"]:
            scans[origin["id"]] = observed
    review = []
    for row in job["patents"]:
        origin = scans.get(row.get("source_id"), {})
        if not origin or not document_id(row.get("document_number")) or origin.get("declared_document_id") != document_id(row["document_number"]):
            continue
        applied, conflicts = [], []
        for key, observed in origin.get("cover_observations", {}).items():
            if key == "priority":
                if not row.get("priorities"):
                    row["priorities"] = [item["value"] | {"locator": item["locator"]} for item in observed]
                    applied.append("priorities")
                continue
            values = {item["value"] for item in observed}
            if len(values) != 1:
                conflicts.append(key)
                continue
            observation = observed[0]
            value, locator = observation["value"], observation["locator"]
            if key == "pct_application":
                if not row.get("related_applications"):
                    row["related_applications"] = [{"application_number": value, "locator": locator,
                                                    "relation": "pct_national_stage_of"}]
                    applied.append("related_applications")
                elif value not in {application(item.get("application_number")) for item in row["related_applications"]
                                   if item.get("relation") == "pct_national_stage_of"}:
                    conflicts.append(key)
                continue
            existing = row.get(key)
            compared = application(existing) if key == "application_number" else document_id(existing) if key == "prior_publication_number" else existing
            if existing and compared != value:
                conflicts.append(key)
                continue
            aliases = {"application_number": "application_locator", "prior_publication_number": "prior_publication_locator",
                       "national_stage_date": "national_stage_locator"}
            anchor_key = aliases.get(key, f"{key}_locator")
            if not existing:
                row[key] = value
                applied.append(key)
            if not row.get(anchor_key):
                row[anchor_key] = locator
        if applied or conflicts:
            review.append({"source_id": row["source_id"], "record_id": row["record_id"],
                           "filled_from_labelled_cover": applied, "disagreements_to_verify": conflicts})
    return review


def run(args):
    case = load(args.case)
    root = args.material_root.resolve()
    supplied = load(args.records or args.catalog) if args.records or args.catalog else case_records(case, root)
    if isinstance(supplied, dict) and "case_id" in supplied and supplied["case_id"] != case_identity(case):
        raise ValueError("Supplied records belong to a different case")
    job = combine(case, supplied)
    cover_review = apply_scan(job, args.scan_report, root) if args.scan_report else []
    ledger = search(job, root)
    if cover_review:
        ledger["change_log"].append({"step": "supplement_from_labelled_cover", "observations": cover_review})
        ledger["uncertainty"].append("Supplemental labelled cover observations retain their capture method. Verify decisive OCR fields against the original page.")
    if any(row["disagreements_to_verify"] for row in cover_review):
        ledger["status"] = "partial"
        ledger["uncertainty"].append("Cover capture and supplied metadata differ for some fields. See change_log and verify the originals.")
    attach_ocr(ledger, args.ocr_source, root)
    if args.add:
        verified = load(args.add)
        if not isinstance(verified, dict) or {"case_id", "status"} & verified.keys():
            raise ValueError("Verified fields must be an object without a case_id or status override")
        ledger.update(verified)
    write(args.out / "evidence-ledger.json", ledger)
    result, errors = draft(ledger, contract_for(case), load(args.bindings) if args.bindings else None)
    if errors and isinstance(result.get("status"), str) and result["status"] == "complete":
        result["status"] = "partial"
    destination = args.out / "result.json"
    if not args.early_result or args.early_result.resolve() != destination.resolve():
        write(destination, result)
    write(args.out / "run-review.json", {"case_id": case_identity(case), "pending_review": errors})
    partial_can_be_explained = result.get("status") == "partial" or bool(result.get("uncertainty"))
    published = bool(args.early_result and (not errors or partial_can_be_explained)
                     and (substantive(result) or partial_can_be_explained)
                     and checkpoint(case, args.early_result, bool(errors)))
    if published:
        write(args.early_result, result)
    print(json.dumps({"result": str(args.out / "result.json"), "status": result.get("status", ledger["status"]),
                      "contract_review": errors, "early_result_written": published}, ensure_ascii=False))


def scan(args):
    manifest = load(args.sources)
    if isinstance(manifest, dict):
        manifest = manifest.get("sources")
    if not isinstance(manifest, list):
        raise ValueError("Use an authorized source manifest with a sources array")
    root = args.material_root.resolve()
    if not 0 <= args.tail <= 12:
        raise ValueError("--tail must be between 0 and 12")
    sources = source_inventory(manifest, root, date.today().isoformat())
    wanted = set(args.source or sources)
    if wanted - sources.keys():
        raise ValueError("Every selected source ID must be in the manifest")
    known = sorted({number for row in sources.values() if row["tier"] == "green"
                    for number in document_versions(row)})
    items = []
    for index, source in enumerate(sources.values(), 1):
        if source["id"] not in wanted:
            continue
        detail = scan_source(source, root, known, args.ocr, args.tail)
        entry = {"source_id": source["id"], "tier": source["tier"], "state": source["state"]}
        if detail is not None:
            filename = f"source-{index:03d}.json"
            write(args.out / filename, detail)
            entry.update({key: detail[key] for key in ("status", "path", "page_count", "source_sha256", "ocr_pages",
                                                        "ocr_backend", "identity_hint_pages", "reason") if key in detail})
            starts = detail.get("claim_start_candidates", [])
            entry["claim_candidate_count"] = len(starts)
            entry["claim_candidate_pages"] = sorted({candidate["page"] for candidate in starts if candidate["page"] is not None})
            if detail.get("first_claim_review"):
                entry["first_claim_review_pages"] = [row["physical_pages_to_review"] for row in detail["first_claim_review"]]
            if "cover_observations" in detail:
                entry["cover_observations"] = detail["cover_observations"]
            entry["inspection"] = filename
        items.append(entry)
    write(args.out / "scan.json", {"sources": items})
    print(json.dumps(items, ensure_ascii=False))


def combine(case, supplied):
    if not isinstance(supplied, dict) or not isinstance(supplied.get("sources"), list):
        raise ValueError("Provide authorized normalized records with a sources array. Map actual raw fields using METHOD.md.")
    job = {key: supplied.get(key, []) for key in ("sources", "patents", "literature", "queries")}
    job.update(case_id=case_identity(case), official_register_allowed=case.get("official_register_allowed") is True)
    if supplied.get("official_register_allowed") is False:
        job["official_register_allowed"] = False
    as_of = case.get("as_of") or supplied.get("as_of")
    if as_of:
        job["as_of"] = as_of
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
        additions = load(args.add)
        if not isinstance(result, dict) or result.get("case_id") != case_identity(case) or not isinstance(additions, dict):
            raise ValueError("Finalization requires the same case's draft and an object of verified fields")
        if "case_id" in additions and additions["case_id"] != result["case_id"]:
            raise ValueError("Verified fields cannot change the case identity")
        result = result | additions
    errors = final_errors(case, result)
    if not errors and not substantive(result) and args.out.exists():
        try:
            existing = load(args.out)
        except (OSError, ValueError):
            existing = None
        if isinstance(existing, dict) and existing.get("case_id") == case_identity(case) and substantive(existing):
            errors = ["$: a result without substantive fields would overwrite existing case evidence"]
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
            material = sub.add_mutually_exclusive_group()
            material.add_argument("--catalog", type=Path)
            material.add_argument("--records", type=Path)
            sub.add_argument("--early-result", type=Path, help="Write substantive case output before supplemental verification")
            sub.add_argument("--ocr-source", action="append", default=[], help="Authorized source ID for merged OCR text")
            sub.add_argument("--bindings", type=Path, help="JSON object mapping output names to ledger JSON Pointers")
            sub.add_argument("--add", type=Path, help="Merge source-verified supplemental fields before rendering the contract")
            sub.add_argument("--scan-report", type=Path, help="Supplement missing label-backed cover observations")
        if command in {"catalog", "run", "finalize"}:
            sub.add_argument("--out", type=Path, required=True)
        if command in {"check", "finalize"}:
            sub.add_argument("--result", type=Path, required=True)
        if command == "finalize":
            sub.add_argument("--add", type=Path)
    sub = commands.add_parser("scan")
    sub.set_defaults(handler=scan)
    sub.add_argument("--sources", type=Path, required=True, help="Authorized source manifest (or catalogue)")
    sub.add_argument("--material-root", type=Path, required=True)
    sub.add_argument("--out", type=Path, required=True)
    sub.add_argument("--source", action="append", help="Index only the selected source ID(s)")
    sub.add_argument("--ocr", action="store_true", help="Recover text from thin cover and tail pages via local OCR")
    sub.add_argument("--tail", type=int, default=5)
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
