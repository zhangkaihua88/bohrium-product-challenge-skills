"""Project checked results onto the case's declared result fields."""

import math
import re


TYPES = {"null", "boolean", "integer", "number", "string", "array", "object"}
SUCCESS_LABELS = {"success", "successful", "succeeded", "complete", "completed", "done", "ok", "成功", "完成", "已完成"}
STATUS_EQUIVALENTS = {
    "success": ("completed", "complete", "successful", "succeeded", "done", "ok", "已完成"),
    "partial": ("partially_completed", "partial_success", "incomplete", "部分完成"),
    "undetermined": ("unable_to_determine", "insufficient_evidence", "无法判断"),
    "failed": ("error", "failure", "运行失败"),
    "refused": ("rejected", "拒答"),
}
STATE_FIELDS = {"status", "run_status", "execution_status", "result_status"}
ALIASES = {
    "claims": "assertions",
    "nanopublications": "assertions",
    "source_records": "sources",
    "provenance": "sources",
    "uncertainty": "uncertainties",
    "changes": "change_log",
    "run_status_reason": "status_reason",
    "execution_status_reason": "status_reason",
    "result_status_reason": "status_reason",
    **{key: "status" for key in STATE_FIELDS if key != "status"},
}
ASSERTION_ALIASES = {"claim_id": "id", "assertion_id": "id", "claim_text": "statement",
                     "assertion_text": "statement", "predicate": "relation", "qualifiers": "scope",
                     "conditions": "scope", "confidence_reason": "confidence_basis", "evidence_type": "knowledge"}


def field_schema(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value in TYPES:
        return {"type": value}
    return {}


def declaration_schema(declaration):
    if isinstance(declaration, dict):
        return {key: field_schema(spec) for key, spec in declaration.items()}
    if isinstance(declaration, list):
        fields = {}
        for entry in declaration:
            if isinstance(entry, str):
                fields[entry] = {}
            elif isinstance(entry, dict):
                name = entry.get("name") or entry.get("key")
                if not isinstance(name, str) or not name:
                    raise ValueError("output_contract field entry requires a name or key")
                fields[name] = {key: value for key, value in entry.items() if key not in {"name", "key"}}
            else:
                raise ValueError("output_contract field entries must be names or objects")
        return fields
    raise ValueError("output_contract fields must be an object or an array")


def contract_schema(contract):
    if contract is None:
        return {"type": "object", "properties": {}, "required": ["case_id"]}
    if isinstance(contract, list):
        fields = declaration_schema(contract)
        return {"type": "object", "properties": fields, "required": list(fields)}
    if not isinstance(contract, dict):
        raise ValueError("Read the output contract prose and map its requirements explicitly")
    for key in ("result.json", "result_json", "json_schema", "schema"):
        if isinstance(contract.get(key), (dict, list)):
            return contract_schema(contract[key])
    if any(key in contract for key in ("properties", "$ref", "allOf", "anyOf", "oneOf")) or (
        contract.get("type") == "object" and "required" in contract
    ):
        return contract
    if isinstance(contract.get("required"), list) and not any(key in contract for key in ("fields", "required_fields")):
        fields = declaration_schema(contract["required"])
        return {"type": "object", "properties": fields, "required": list(fields)}
    wrapper = next((key for key in ("fields", "required_fields") if key in contract), None)
    if wrapper:
        fields = declaration_schema(contract[wrapper])
        required = contract.get("required", contract.get("required_fields", list(fields)))
        return {"type": "object", "properties": fields, "required": list(declaration_schema(required)),
                "additionalProperties": contract.get("additionalProperties", True)}
    fields = declaration_schema(contract)
    return {"type": "object", "properties": fields, "required": list(fields)}


def kind(value):
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return "null"


def includes_type(schema, type_name):
    declared = schema.get("type") if isinstance(schema, dict) else None
    return declared == type_name or isinstance(declared, list) and type_name in declared


def equivalent(first, second):
    if kind(first) == "boolean" or kind(second) == "boolean":
        return kind(first) == kind(second) and first == second
    return first == second


def schema_target(root, reference):
    if not isinstance(reference, str) or not reference.startswith("#/"):
        return None
    cursor = root
    for token in reference[2:].split("/"):
        if not isinstance(cursor, dict):
            return None
        cursor = cursor.get(token.replace("~1", "/").replace("~0", "~"))
    return cursor


def shape_errors(value, schema, path="$", *, root=None, depth=0):
    if root is None:
        root = schema
    if depth > 40:
        return [f"{path}: schema depth exceeds the local validator limit"]
    if schema is True:
        return []
    if schema is False:
        return [f"{path}: forbidden by the contract"]
    if not isinstance(schema, dict):
        return [f"{path}: schema is malformed"]
    errors = []

    def check(child, spec, child_path=path):
        return shape_errors(child, spec, child_path, root=root, depth=depth + 1)

    if "$ref" in schema:
        target = schema_target(root, schema["$ref"])
        if target is None:
            errors.append(f"{path}: cannot resolve local schema reference {schema['$ref']!r}")
        else:
            errors.extend(check(value, target))
    for combination in ("allOf", "anyOf", "oneOf"):
        if combination not in schema:
            continue
        branches = [check(value, spec) for spec in schema[combination]]
        if combination == "allOf":
            errors.extend(issue for branch in branches for issue in branch)
        elif not any(not branch for branch in branches):
            errors.append(f"{path}: violates {combination}")
        elif combination == "oneOf" and sum(not branch for branch in branches) != 1:
            errors.append(f"{path}: matches multiple oneOf branches")
    actual = kind(value)
    expected = schema.get("type")
    accepted = [expected] if isinstance(expected, str) else expected
    if accepted and actual not in accepted and not (actual == "integer" and "number" in accepted):
        return errors + [f"{path}: expected {expected!r}, got {actual}"]
    if "const" in schema and not equivalent(value, schema["const"]):
        errors.append(f"{path}: violates const")
    if "enum" in schema and not any(equivalent(value, option) for option in schema["enum"]):
        errors.append(f"{path}: value is outside enum")
    if actual == "object":
        properties = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}.{key}: required field missing")
        for key, child in value.items():
            spec = properties.get(key, schema.get("additionalProperties", True))
            errors.extend(check(child, spec, f"{path}.{key}"))
    elif actual == "array":
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{path}: too few items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{path}: too many items")
        if schema.get("uniqueItems") and any(
            equivalent(child, other) for index, child in enumerate(value) for other in value[:index]
        ):
            errors.append(f"{path}: duplicate array values")
        if "items" in schema:
            for index, child in enumerate(value):
                errors.extend(check(child, schema["items"], f"{path}[{index}]"))
    elif actual == "string":
        if len(value) < schema.get("minLength", 0):
            errors.append(f"{path}: string is too short")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{path}: string is too long")
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            errors.append(f"{path}: string does not match pattern")
    elif actual in ("integer", "number"):
        if (actual == "number" and not math.isfinite(value)) or (
            "minimum" in schema and value < schema["minimum"]
        ) or ("maximum" in schema and value > schema["maximum"]):
            errors.append(f"{path}: number outside permitted range")
    return errors


def case_identifier(case):
    value = case.get("case_id")
    if isinstance(value, bool) or not isinstance(value, (str, int)) or value == "":
        raise ValueError("Read and preserve a valid case_id from the actual case.json")
    return value


def projected_tree(data, schema, root):
    if not isinstance(schema, dict):
        return data
    if "$ref" in schema:
        resolved = schema_target(root, schema["$ref"])
        if isinstance(resolved, dict) and "$ref" not in resolved:
            schema = {**resolved, **schema}
    if isinstance(data, list):
        return [projected_tree(child, schema.get("items", {}), root) for child in data]
    if isinstance(data, dict):
        properties = schema.get("properties", {})
        remapped = dict(data)
        if "statement" in data and "evidence" in data:
            for alias, field in ASSERTION_ALIASES.items():
                if alias in properties and alias not in remapped and field in data:
                    remapped[alias] = data[field]
            if "quantity" not in remapped and includes_type(properties.get("quantity"), "null"):
                remapped["quantity"] = None
            if "source_id" in properties and len(data.get("source_ids", [])) == 1:
                remapped["source_id"] = data["source_ids"][0]
            if "evidence" in properties and includes_type(properties["evidence"], "object") and len(data["evidence"]) == 1:
                remapped["evidence"] = data["evidence"][0]
        if "locator" in data and "quote" in data:
            for alias, field in {"evidence_id":"id", "location":"locator", "snippet":"quote", "source_ref":"source"}.items():
                if alias in properties:
                    remapped[alias] = data[field]
            for key, value in data["locator"].items():
                if key in properties:
                    remapped[key] = value
        metadata = data.get("metadata")
        if isinstance(metadata, dict):
            if "id" in properties and data.get("source_id"):
                remapped["id"] = data["source_id"]
            for key in metadata.keys() & properties.keys() - remapped.keys():
                remapped[key] = metadata[key]
        keep = remapped.keys() & properties.keys() if schema.get("additionalProperties") is False else remapped
        additional = schema.get("additionalProperties", {})
        return {key: projected_tree(remapped[key], properties.get(key, additional), root)
                for key in remapped if key in keep}
    return data


def ledger_binding(value, canonical, path, errors):
    if isinstance(value, list):
        return [ledger_binding(item, canonical, f"{path}[{index}]", errors) for index, item in enumerate(value)]
    if not isinstance(value, dict):
        return value
    if set(value) != {"$ledger"}:
        return {key: bind_field(key, item, canonical, f"{path}.{key}", errors) for key, item in value.items()}
    pointer = value["$ledger"]
    cursor = canonical
    if isinstance(pointer, str) and pointer.startswith("#/"):
        try:
            for token in pointer[2:].split("/"):
                key = token.replace("~1", "/").replace("~0", "~")
                if isinstance(cursor, list) and key.isdecimal():
                    cursor = cursor[int(key)]
                else:
                    cursor = cursor[key]
            return cursor
        except (KeyError, TypeError, IndexError, ValueError):
            pass
    errors.append(f"{path}: unresolved ledger pointer {pointer!r}")
    return None


def assertion_pointer(value):
    if not isinstance(value, dict) or set(value) != {"$ledger"}:
        return False
    pointer = value["$ledger"]
    return isinstance(pointer, str) and (pointer == "#/assertions" or pointer.startswith("#/assertions/"))


def projection_sources(value):
    if assertion_pointer(value):
        parts = value["$ledger"].split("/")
        return {parts[2]} if len(parts) > 2 and parts[2].isdecimal() else {None}
    if isinstance(value, dict):
        return set().union(*(projection_sources(item) for item in value.values()))
    if isinstance(value, list):
        return set().union(*(projection_sources(item) for item in value))
    return {None}


def checked_projection(original, bound, canonical):
    if assertion_pointer(original):
        return True
    return isinstance(original, list) and all(
        item in canonical or (None not in (sources := projection_sources(raw)) and len(sources) == 1)
        for raw, item in zip(original, bound)
    )


def bind_field(key, value, canonical, path, errors):
    error_count = len(errors)
    bound = ledger_binding(value, canonical, path, errors)
    if (len(errors) == error_count and key in {"assertions", "claims", "nanopublications"} and isinstance(bound, list)
            and not checked_projection(value, bound, canonical["assertions"])):
        errors.append(f"{path}: project the checked assertions from the ledger")
        return canonical["assertions"]
    return bound


def pick_state(state, current, labels, properties, declared):
    if state in labels:
        return current
    permitted = set()
    for key in sorted(STATE_FIELDS & declared):
        spec = properties.get(key)
        enum = spec.get("enum", []) if isinstance(spec, dict) else []
        allowed = {option for option in enum if isinstance(option, str)} if isinstance(enum, list) else set()
        if allowed:
            permitted = allowed if not permitted else permitted & allowed
    if not permitted or current in permitted:
        return current
    return next((label for label in STATUS_EQUIVALENTS.get(state, ()) if label in permitted), current)


def canonical_field(name, schema, record):
    field = ALIASES.get(name, name)
    if field == "sources" and includes_type(schema, "object") and isinstance(record.get(field), list):
        return True, {row["ref"]: row for row in record[field]}
    if field in record:
        return True, record[field]
    if name in {"evidence", "evidence_records"} and not includes_type(schema, "object"):
        return True, [{"assertion_id":row["id"], **item} for row in record["assertions"] for item in row["evidence"]]
    if name in {"assertion_ids", "claim_ids"}:
        return True, [row["id"] for row in record["assertions"]]
    if name in {"assertion_count", "claim_count"}:
        return True, len(record["assertions"])
    return False, None


def assemble_result(case, canonical, explicit, status_labels=None):
    if not isinstance(explicit, dict):
        raise ValueError("contract_values must be an object")
    status_labels = {} if status_labels is None else status_labels
    if not isinstance(status_labels, dict) or any(not isinstance(value, str) or not value.strip()
                                                  for value in status_labels.values()):
        raise ValueError("status_labels must map ledger states to the corresponding contract strings")
    schema = contract_schema(case.get("output_contract"))
    properties = schema.get("properties", {})
    declared = set(properties) | set(schema.get("required", []))
    errors = []
    active = canonical["status"]
    case_state = pick_state(active, status_labels.get(active, active), status_labels, properties, declared)
    preferred_success = status_labels.get("success", "success")
    if active != "success" and case_state.strip().casefold() in SUCCESS_LABELS | {preferred_success.casefold()}:
        errors.append("$.status: an unresolved run requires an incomplete status label")
        case_state = active
    normalized = {**canonical, "status": case_state}
    if schema.get("additionalProperties") is False:
        result = {key: normalized[key] for key in normalized if key in declared or key == "case_id"}
    else:
        result = dict(normalized)
        # Avoid two complete copies of claims when an open contract renames the array.
        if declared & {"claims", "nanopublications"} and "assertions" not in declared:
            result.pop("assertions", None)
    for name in sorted(declared):
        found, value = canonical_field(name, properties.get(name, {}), normalized)
        if found:
            result[name] = value
        elif name in {"findings", "results"} and isinstance(properties.get(name), dict):
            nested = {}
            for child, spec in properties[name].get("properties", {}).items():
                found, value = canonical_field(child, spec, normalized)
                if found:
                    nested[child] = value
            if nested:
                result[name] = nested
    result = {key: projected_tree(value, properties.get(key, {}), schema) for key, value in result.items()}
    for key, value in explicit.items():
        bound = bind_field(key, value, normalized, f"$.{key}", errors)
        if key == "case_id" or key in STATE_FIELDS:
            expected = canonical["case_id"] if key == "case_id" else case_state
            if not equivalent(bound, expected):
                errors.append(f"$.{key}: use the computed case identifier or run status")
            continue
        result[key] = projected_tree(bound, properties.get(key, {}), schema)
    return result, errors + shape_errors(result, schema)
