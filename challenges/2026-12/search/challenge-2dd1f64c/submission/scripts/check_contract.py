"""Check case-native fields, candidate coverage, and named artifacts before delivery."""

import argparse
from collections import Counter
from datetime import date, datetime
import json
from pathlib import Path
import re
import sys

from screening import at_pointer, evidence_path, read_json


TYPES = {
    "object": lambda value: isinstance(value, dict),
    "array": lambda value: isinstance(value, list),
    "string": lambda value: isinstance(value, str),
    "integer": lambda value: type(value) is int,
    "number": lambda value: type(value) in (int, float),
    "boolean": lambda value: type(value) is bool,
    "null": lambda value: value is None,
}
KNOWN = {
    "type", "enum", "const", "required", "required_fields", "properties", "additionalProperties",
    "items", "prefixItems", "minItems", "maxItems", "uniqueItems", "minLength", "maxLength",
    "minProperties", "maxProperties", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
    "pattern", "format", "$schema", "$id", "$comment", "title", "description", "examples", "default",
}


def top_level_schema(contract):
    if isinstance(contract, list):
        return {"type": "object", "required": contract} if all(isinstance(field, str) for field in contract) else None
    if not isinstance(contract, dict):
        return None
    fields = contract.get("required_fields")
    if isinstance(fields, list) and all(isinstance(field, str) for field in fields):
        required = contract.get("required", [])
        required = required if isinstance(required, list) else []
        return {**contract, "required": list(dict.fromkeys(
            [item for item in required if isinstance(item, str)] + fields
        ))}
    if contract.keys() & (KNOWN - {"title", "description", "examples", "default", "$schema", "$id", "$comment"}):
        return contract
    for label in ("result_json", "result_schema", "json_schema", "schema", "result.json"):
        section = contract.get(label)
        if isinstance(section, (dict, list)):
            resolved = top_level_schema(section)
            if resolved is not None:
                return resolved
    return None


def json_identity(value):
    if type(value) in (int, float):
        return ("number", value)
    if isinstance(value, list):
        return ("array", tuple(map(json_identity, value)))
    if isinstance(value, dict):
        return ("object", tuple((key, json_identity(value[key])) for key in sorted(value)))
    return (type(value).__name__, value)


def check_limits(value, schema, location, errors, minimum, maximum):
    low, high = schema.get(minimum), schema.get(maximum)
    if type(low) in (int, float) and value < low:
        errors.append(f"{location}: below {minimum} {low}")
    if type(high) in (int, float) and value > high:
        errors.append(f"{location}: above {maximum} {high}")


def check_text(value, schema, location, errors, unverified):
    check_limits(len(value), schema, location, errors, "minLength", "maxLength")
    pattern = schema.get("pattern")
    if isinstance(pattern, str):
        try:
            if not re.search(pattern, value):
                errors.append(f"{location}: does not match declared pattern")
        except re.error:
            unverified.add(f"{location}/pattern")
    style = schema.get("format")
    if style in ("date", "date-time"):
        try:
            if style == "date" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                date.fromisoformat(value)
            elif style == "date-time" and re.fullmatch(
                r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})", value
            ):
                datetime.fromisoformat(value[:-1] + "+00:00" if value[-1] in "Zz" else value)
            else:
                raise ValueError("date format")
        except ValueError:
            errors.append(f"{location}: invalid {style}")
    elif style is not None:
        unverified.add(f"{location}/format ({style})")


def check_schema(value, schema, location, errors, unverified):
    if schema is True:
        return
    if schema is False:
        errors.append(f"{location}: value prohibited by schema")
        return
    if not isinstance(schema, dict):
        unverified.add(location)
        return
    unverified.update(f"{location}/{keyword}" for keyword in schema.keys() - KNOWN)

    expected = schema.get("type")
    expected = [expected] if isinstance(expected, str) else expected
    if expected is not None:
        if not (isinstance(expected, list) and expected
                and all(isinstance(kind, str) and kind in TYPES for kind in expected)):
            unverified.add(f"{location}/type")
        elif not any(TYPES[kind](value) for kind in expected):
            errors.append(f"{location}: expected {' or '.join(expected)}")
            return

    options = schema.get("enum")
    if isinstance(options, list) and all(json_identity(option) != json_identity(value) for option in options):
        errors.append(f"{location}: value outside declared enum")
    if "const" in schema and json_identity(value) != json_identity(schema["const"]):
        errors.append(f"{location}: differs from declared constant")

    if isinstance(value, dict):
        check_limits(len(value), schema, location, errors, "minProperties", "maxProperties")
        fields = set()
        for keyword in ("required", "required_fields"):
            required = schema.get(keyword)
            if isinstance(required, list) and all(isinstance(field, str) for field in required):
                fields.update(required)
            elif required is not None:
                unverified.add(f"{location}/{keyword}")
        errors.extend(f"{location}/{field}: missing" for field in fields if field not in value)
        properties = schema.get("properties", {})
        if isinstance(properties, dict):
            for field in value.keys() & properties.keys():
                check_schema(value[field], properties[field], f"{location}/{field}", errors, unverified)
            if "patternProperties" not in schema:
                extra = schema.get("additionalProperties", True)
                for field in value.keys() - properties.keys():
                    if extra is False:
                        errors.append(f"{location}/{field}: not declared")
                    elif isinstance(extra, dict):
                        check_schema(value[field], extra, f"{location}/{field}", errors, unverified)
    elif isinstance(value, list):
        check_limits(len(value), schema, location, errors, "minItems", "maxItems")
        if schema.get("uniqueItems") is True and len(set(map(json_identity, value))) != len(value):
            errors.append(f"{location}: duplicate array items")
        prefix = schema.get("prefixItems", [])
        if isinstance(prefix, list):
            for index, (item, item_schema) in enumerate(zip(value, prefix)):
                check_schema(item, item_schema, f"{location}/{index}", errors, unverified)
            items = schema.get("items")
            if isinstance(items, (dict, bool)):
                for index, item in enumerate(value[len(prefix):], start=len(prefix)):
                    check_schema(item, items, f"{location}/{index}", errors, unverified)
            elif items is not None:
                unverified.add(f"{location}/items")
        else:
            unverified.add(f"{location}/prefixItems")
    elif isinstance(value, str):
        check_text(value, schema, location, errors, unverified)
    elif type(value) in (int, float):
        check_limits(value, schema, location, errors, "minimum", "maximum")
        for keyword, crosses in (("exclusiveMinimum", lambda v, bound: v <= bound),
                                 ("exclusiveMaximum", lambda v, bound: v >= bound)):
            bound = schema.get(keyword)
            if type(bound) in (int, float) and crosses(value, bound):
                errors.append(f"{location}: violates {keyword} {bound}")


def result_case_id(result, pointer):
    try:
        return at_pointer(result, pointer)
    except ValueError:
        return None


def check_result(case, result, unverified=None, case_id_pointer="/case_id", case_id_in_input_only=False):
    if not isinstance(case, dict) or not isinstance(result, dict):
        return ["case and result must both be JSON objects"], False
    errors = []
    case_id = case.get("case_id", case.get("id"))
    schema = top_level_schema(case.get("output_contract"))
    if case_id_in_input_only:
        if (case_id_pointer != "/case_id" or schema is None or schema.get("additionalProperties") is not False
                or "case_id" in (schema.get("properties") or {})):
            errors.append("case ID omission requires a closed output schema that excludes case_id")
    else:
        observed_id = result_case_id(result, case_id_pointer)
        if case_id is not None and (type(observed_id) is not type(case_id) or observed_id != case_id):
            errors.append(f"result{case_id_pointer}: missing or different from the input case identifier")
    if schema is not None:
        check_schema(result, schema, "result", errors, unverified if unverified is not None else set())
    return sorted(errors), schema is not None


def check_coverage(inventory, result, records_pointer, identifier_pointer, inventory_id_field="record_id"):
    expected = [row[inventory_id_field] for row in inventory["records"]]
    actual_rows = at_pointer(result, records_pointer)
    if not isinstance(actual_rows, list):
        return [f"result{records_pointer}: candidate ledger must be an array"]
    if any(identity is None for identity in expected):
        return ["inventory: missing original IDs; use matching source locations for occurrence coverage"]
    actual = []
    errors = []
    for index, row in enumerate(actual_rows):
        try:
            actual.append(at_pointer(row, identifier_pointer))
        except ValueError as exc:
            errors.append(f"result{records_pointer}/{index}: {exc}")
    wanted, present = Counter(map(json_identity, expected)), Counter(map(json_identity, actual))
    if wanted - present:
        errors.append(f"result{records_pointer}: missing {sum((wanted - present).values())} input occurrences")
    if present - wanted:
        errors.append(f"result{records_pointer}: {sum((present - wanted).values())} extra or repeated occurrences")
    return errors


def check_artifacts(result_path, names):
    errors = []
    output_root = result_path.resolve().parent
    for name in names:
        relative = evidence_path(name)
        artifact = (output_root / relative).resolve()
        if not artifact.is_relative_to(output_root) or not artifact.is_file():
            errors.append(f"output artifact missing or outside result directory: {name}")
    return errors


def check_shortlist(case, result, ranking, pointer, row_pointer, identity_field):
    case_id = case.get("case_id", case.get("id"))
    if json_identity(ranking["case_id"]) != json_identity(case_id):
        return ["ranking belongs to a different case"]
    entries = at_pointer(result, pointer)
    if not isinstance(entries, list):
        return [f"result{pointer}: shortlist must be an array"]
    ledger = {row["key"]: row for row in ranking["ledger"]}
    expected = [ledger[key][identity_field] for key in ranking["selected_keys"]]
    actual = [at_pointer(entry, row_pointer) for entry in entries]
    if any(identity is None for identity in expected):
        return ["ranked candidate is missing its display identifier; use the case's occurrence identity"]
    if list(map(json_identity, actual)) != list(map(json_identity, expected)):
        return [f"result{pointer}: shortlist identifiers or order differ from the verified ranking"]
    return []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--case-id-pointer", default="/case_id", help="case identifier location in the final result")
    parser.add_argument("--case-id-in-input-only", action="store_true",
                        help="use only for an explicit native contract with a closed schema excluding case_id")
    parser.add_argument("--inventory", type=Path, help="verify every original candidate occurrence")
    parser.add_argument("--records-pointer", help="JSON pointer to the final candidate ledger")
    parser.add_argument("--record-id-pointer", default="/record_id", help="identifier pointer within each result row")
    parser.add_argument("--inventory-id-field", choices=("record_id", "location", "key"), default="record_id")
    parser.add_argument("--artifact", action="append", default=[], help="required output path relative to result.json")
    parser.add_argument("--ranking", type=Path, help="verified ranking to compare against the delivered shortlist")
    parser.add_argument("--shortlist-pointer", help="JSON pointer to the native ordered shortlist")
    parser.add_argument("--shortlist-id-pointer", default="", help="ID pointer in each shortlist item, empty for scalar IDs")
    parser.add_argument("--shortlist-id-field", choices=("record_id", "location", "key"), default="record_id")
    args = parser.parse_args()
    if (args.inventory is None) != (args.records_pointer is None):
        parser.error("--inventory and --records-pointer must be used together")
    if (args.ranking is None) != (args.shortlist_pointer is None):
        parser.error("--ranking and --shortlist-pointer must be used together")
    try:
        case, result = read_json(args.case), read_json(args.result)
        unverified = set()
        errors, recognized = check_result(case, result, unverified, args.case_id_pointer, args.case_id_in_input_only)
        if args.inventory is not None:
            inventory = read_json(args.inventory)
            if json_identity(inventory["case_id"]) != json_identity(case.get("case_id", case.get("id"))):
                errors.append("inventory belongs to a different case")
            else:
                errors.extend(check_coverage(
                    inventory, result, args.records_pointer, args.record_id_pointer, args.inventory_id_field
                ))
        if args.ranking is not None:
            errors.extend(check_shortlist(case, result, read_json(args.ranking), args.shortlist_pointer,
                                          args.shortlist_id_pointer, args.shortlist_id_field))
        errors.extend(check_artifacts(args.result, args.artifact))
    except (KeyError, TypeError, ValueError, OSError) as exc:
        parser.exit(2, f"check_contract: {exc}\n")
    status = "failed" if errors else ("checked" if recognized and not unverified else "manual_review")
    print(json.dumps({
        "status": status,
        "errors": sorted(errors),
        "unverified_constraints": sorted(unverified),
        "scope": "Recognized schema constraints and requested coverage, shortlist and artifact checks. Verify source meaning separately.",
    }, ensure_ascii=False, indent=2))
    return 2 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
