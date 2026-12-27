"""Apply the output contract discovered in the current case."""

TYPE_MAP = {
    "array": list,
    "object": dict,
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "null": type(None),
}
TYPE_ALIASES = {
    "list": "array",
    "dict": "object",
    "map": "object",
    "str": "string",
    "int": "integer",
    "float": "number",
    "bool": "boolean",
}


def matches_type(value, rule):
    if not isinstance(rule, dict):
        return True
    types = rule.get("type")
    if isinstance(types, str):
        types = [types]
    if not isinstance(types, list):
        return True
    return any(
        name not in TYPE_MAP
        or (
            isinstance(value, TYPE_MAP[name])
            and not (isinstance(value, bool) and name in {"integer", "number"})
        )
        for name in (TYPE_ALIASES.get(item, item) for item in types if isinstance(item, str))
    )


def read_rule(spec):
    if isinstance(spec, dict):
        return spec
    if isinstance(spec, str) and (spec in TYPE_MAP or spec in TYPE_ALIASES):
        return {"type": spec}
    return {}


def contract_fields(value):
    """Return declared top-level fields, required names, and whether extra keys are disallowed."""
    if isinstance(value, list):
        properties = {}
        for field in value:
            if isinstance(field, str):
                properties[field] = {}
            elif isinstance(field, dict):
                name = field.get("name") or field.get("field") or field.get("key")
                if isinstance(name, str):
                    properties[name] = field
        return properties, {k for k, rule in properties.items() if rule.get("required", True)}, False
    if not isinstance(value, dict):
        return {}, set(), False
    if "result.json" in value:
        return contract_fields(value["result.json"])
    properties_hint = value.get("properties") if isinstance(value.get("properties"), dict) else {}
    for key in ("schema", "json_schema", "result_schema", "result_json", "result", "output_schema"):
        if isinstance(value.get(key), dict) and key not in properties_hint:
            return contract_fields(value[key])
    controls = {
        "type",
        "properties",
        "required",
        "required_fields",
        "required_keys",
        "fields",
        "keys",
        "schema",
        "$schema",
        "$defs",
        "description",
        "title",
        "path",
        "file",
        "filename",
        "outputs",
        "artifacts",
        "files",
        "example",
        "additionalProperties",
    }
    properties = value.get("properties", value.get("fields", value.get("keys")))
    if isinstance(properties, list):
        properties, list_required, _ = contract_fields(properties)
    elif isinstance(properties, dict):
        properties = {key: read_rule(spec) for key, spec in properties.items()}
        list_required = {k for k, spec in properties.items() if spec.get("required") is True}
    else:
        properties = {
            key: read_rule(spec)
            for key, spec in value.items()
            if key not in controls and not key.startswith("$")
        }
        list_required = set(properties)
    required = value.get("required", value.get("required_fields", value.get("required_keys")))
    if isinstance(required, dict):
        properties = {**{k: read_rule(v) for k, v in required.items()}, **properties}
        list_required = set(required)
    elif isinstance(required, list):
        declared, list_required, _ = contract_fields(required)
        properties = {**declared, **properties}
    if not properties and not list_required:
        for group in ("outputs", "files", "artifacts"):
            items = value.get(group)
            if isinstance(items, dict) and "result.json" in items:
                return contract_fields(items["result.json"])
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict) and any(
                        str(item.get(k, "")).endswith("result.json")
                        for k in ("path", "file", "name", "filename")
                    ):
                        return contract_fields(item)
    return properties, list_required, value.get("additionalProperties") is False


def check_value(value, rule, path):
    if not isinstance(rule, dict):
        return []
    if not matches_type(value, rule):
        return [f"{path}: expected type {rule.get('type')}"]
    issues = []
    if isinstance(rule.get("enum"), list) and value not in rule["enum"]:
        issues.append(f"{path}: value outside enum")
    if "const" in rule and rule["const"] != value:
        issues.append(f"{path}: value differs from const")
    if isinstance(value, str) and len(value) < rule.get("minLength", 0):
        issues.append(f"{path}: too short")
    if isinstance(value, dict):
        properties = rule.get("properties") if isinstance(rule.get("properties"), dict) else {}
        required = rule.get("required")
        if isinstance(required, list):
            issues.extend(
                f"{path}.{key}: missing" for key in required if isinstance(key, str) and key not in value
            )
        for key, item in value.items():
            if key in properties:
                issues.extend(check_value(item, properties[key], f"{path}.{key}"))
            elif rule.get("additionalProperties") is False:
                issues.append(f"{path}.{key}: unexpected field")
    if isinstance(value, list):
        if isinstance(rule.get("minItems"), int) and len(value) < rule["minItems"]:
            issues.append(f"{path}: fewer than {rule['minItems']} items")
        for index, item in enumerate(value):
            issues.extend(check_value(item, rule.get("items"), f"{path}[{index}]"))
    return issues


def validate_fields(result, declarations):
    rules, required, closed = contract_fields(declarations)
    issues = []
    for key in sorted(required - result.keys()):
        issues.append(f"{key}: required field missing")
    for key, value in result.items():
        if key in required and isinstance(value, str) and not value.strip():
            issues.append(f"{key}: required text empty")
        if key in required and value is None:
            issues.append(f"{key}: required value unresolved (null)")
        if closed and key not in rules and key not in required and key != "case_id":
            issues.append(f"{key}: unexpected field")
        issues.extend(check_value(value, rules.get(key), key))
    return issues


def apply_contract(payload, declarations, mappings):
    rules, required, closed = contract_fields(declarations)
    result = {
        key: value
        for key, value in payload.items()
        if not closed or key in rules or key in required or key == "case_id"
    }
    for key, value in mappings.items():
        if key in ("case_id", "audit") or (closed and key not in rules and key not in required):
            continue
        result[key] = value
    for key in sorted(required):
        if key not in result:
            result[key] = None
    return result, validate_fields(result, declarations)
