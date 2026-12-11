"""Apply the output contract discovered in the current case."""

import json
import re
from pathlib import PurePosixPath

TYPE_MAP = {
    "array": list, "object": dict, "string": str, "integer": int,
    "number": (int, float), "boolean": bool, "null": type(None),
}
TYPE_ALIASES = {
    "list": "array", "dict": "object", "map": "object", "str": "string",
    "int": "integer", "float": "number", "bool": "boolean",
}
WRAPPERS = ("schema", "json_schema", "result_schema", "result_json", "result", "output_schema")
FILE_GROUPS = ("outputs", "files", "artifacts", "required_artifacts", "required_files")


def pointer_value(value, pointer):
    """Return a value at a JSON Pointer. Fail on malformed or unresolved locations."""
    if pointer == "":
        return value
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        raise KeyError(pointer)
    for part in pointer[1:].split("/"):
        if re.search(r"~(?![01])", part):
            raise KeyError(pointer)
        key = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list):
            if re.fullmatch(r"0|[1-9][0-9]*", key) is None or int(key) >= len(value):
                raise KeyError(pointer)
            value = value[int(key)]
        elif isinstance(value, dict):
            value = value[key]
        else:
            raise KeyError(pointer)
    return value


def declared_files(contract):
    """Read explicitly declared relative artifact names without guessing from prose."""
    if not isinstance(contract, dict):
        return
    for group in FILE_GROUPS:
        entries = contract.get(group)
        if isinstance(entries, dict):
            entries = [{"path": path, **(detail if isinstance(detail, dict) else {})} for path, detail in entries.items()]
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if isinstance(entry, str):
                entry = {"path": entry}
            if not isinstance(entry, dict):
                continue
            path = next((entry[k] for k in ("path", "file", "filename", "name") if isinstance(entry.get(k), str)), "")
            if path and PurePosixPath(path.replace("\\", "/")).name not in ("", ".", ".."):
                yield path, entry


def result_spec(value, depth=0):
    if depth > 30:
        return value
    if not isinstance(value, dict):
        return value
    if "result.json" in value:
        return result_spec(value["result.json"], depth + 1)
    properties = value.get("properties")
    for path, entry in declared_files(value):
        if PurePosixPath(path.replace("\\", "/")).name == "result.json":
            return result_spec(entry, depth + 1)
    for key in WRAPPERS:
        if isinstance(value.get(key), (dict, list)) and (not isinstance(properties, dict) or key not in properties):
            if key == "result" and isinstance(value[key], dict) and value[key].get("type") in ("array", "list", "string", "number", "integer", "boolean", "null"):
                continue
            nested = result_spec(value[key], depth + 1)
            if isinstance(nested, dict):
                return {**{name: value[name] for name in ("$defs", "definitions") if name in value}, **nested}
            return nested
    ref = value.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/"):
        try:
            target = pointer_value(value, ref[1:])
        except KeyError:
            return value
        if isinstance(target, dict):
            expanded = {k: v for k, v in value.items() if k != "$ref"}
            return result_spec({**expanded, **target}, depth + 1)
    return value


def matches_type(value, rule):
    if not isinstance(rule, dict):
        return True
    types = rule.get("type")
    if isinstance(types, str):
        types = [types]
    if not isinstance(types, list):
        return True
    return any(
        name not in TYPE_MAP or (isinstance(value, TYPE_MAP[name]) and not (isinstance(value, bool) and name in {"integer", "number"}))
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
    value = result_spec(value)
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
    controls = {"type", "properties", "required", "required_fields", "required_keys", "fields", "keys", "schema", "$schema", "$defs", "definitions", "description", "title", "path", "file", "filename", "name", "format", "encoding", "mime_type", "content_type", "example", "additionalProperties", "allOf", "anyOf", "oneOf", *FILE_GROUPS}
    properties = value.get("properties", value.get("fields", value.get("keys")))
    if isinstance(properties, list):
        properties, list_required, _ = contract_fields(properties)
    elif isinstance(properties, dict):
        properties = {key: read_rule(spec) for key, spec in properties.items()}
        compact = "properties" not in value
        list_required = {k for k, spec in properties.items() if spec.get("required", compact) is True}
    else:
        properties = {
            key: read_rule(spec) for key, spec in value.items()
            if key not in controls and not key.startswith("$") and (key != "version" or read_rule(spec))
        }
        list_required = set(properties)
    required = value.get("required", value.get("required_fields", value.get("required_keys")))
    if isinstance(required, dict):
        properties = {**{k: read_rule(v) for k, v in required.items()}, **properties}
        list_required = set(required)
    elif isinstance(required, list):
        declared, list_required, _ = contract_fields(required)
        properties = {**declared, **properties}
    return properties, list_required, value.get("additionalProperties") is False


def check_value(value, rule, path, schema=None, hops=0):
    if rule is False:
        return [f"{path}: field disallowed by schema"]
    if not isinstance(rule, dict):
        return []
    if hops > 60:
        return [f"{path}: schema nesting limit exceeded"]
    if "$ref" in rule:
        ref = rule["$ref"]
        if isinstance(ref, str) and ref.startswith("#"):
            try:
                resolved = pointer_value(schema, ref[1:])
            except KeyError:
                return [f"{path}: unresolved local schema reference {ref}"]
            return check_value(value, resolved, path, schema, hops + 1)
        return [f"{path}: external schema reference requires review"]
    if not matches_type(value, rule):
        return [f"{path}: expected type {rule.get('type')}"]
    issues = []
    for keyword in ("anyOf", "oneOf", "allOf"):
        variants = rule.get(keyword)
        if isinstance(variants, list):
            valid = sum(not check_value(value, option, path, schema, hops + 1) for option in variants)
            if (keyword == "allOf" and valid != len(variants)) or (keyword == "anyOf" and not valid) or (keyword == "oneOf" and valid != 1):
                issues.append(f"{path}: {keyword} constraint not satisfied")
    if isinstance(rule.get("enum"), list) and value not in rule["enum"]:
        issues.append(f"{path}: value outside enum")
    if "const" in rule and rule["const"] != value:
        issues.append(f"{path}: value differs from const")
    if isinstance(value, dict):
        properties = rule.get("properties") if isinstance(rule.get("properties"), dict) else {}
        required = rule.get("required")
        if isinstance(required, list):
            issues.extend(f"{path}.{key}: missing" for key in required if isinstance(key, str) and key not in value)
        for key, item in value.items():
            if key in properties:
                issues.extend(check_value(item, properties[key], f"{path}.{key}", schema, hops + 1))
            elif rule.get("additionalProperties") is False:
                issues.append(f"{path}.{key}: unexpected field")
    if isinstance(value, list):
        if isinstance(rule.get("minItems"), int) and len(value) < rule["minItems"]:
            issues.append(f"{path}: fewer than {rule['minItems']} items")
        if isinstance(rule.get("maxItems"), int) and len(value) > rule["maxItems"]:
            issues.append(f"{path}: more than {rule['maxItems']} items")
        if rule.get("uniqueItems") is True and len({json.dumps(v, sort_keys=True) for v in value}) != len(value):
            issues.append(f"{path}: array items must be unique")
        for index, item in enumerate(value):
            issues.extend(check_value(item, rule.get("items"), f"{path}[{index}]", schema, hops + 1))
    if isinstance(value, str):
        for key, too_short in (("minLength", True), ("maxLength", False)):
            length = rule.get(key)
            if type(length) is int and (len(value) < length if too_short else len(value) > length):
                issues.append(f"{path}: {key} constraint not satisfied")
        if isinstance(rule.get("pattern"), str):
            try:
                if not re.search(rule["pattern"], value):
                    issues.append(f"{path}: pattern constraint not satisfied")
            except re.error:
                issues.append(f"{path}: pattern requires review")
    return issues


def allows_null(rule, schema, depth=0):
    if depth > 20 or not isinstance(rule, dict):
        return False
    types = rule.get("type")
    if types == "null" or (isinstance(types, list) and "null" in types):
        return True
    if ("const" in rule and rule["const"] is None) or (isinstance(rule.get("enum"), list) and None in rule["enum"]):
        return True
    ref = rule.get("$ref")
    if isinstance(ref, str) and ref.startswith("#"):
        try:
            return allows_null(pointer_value(schema, ref[1:]), schema, depth + 1)
        except KeyError:
            return False
    return any(
        allows_null(item, schema, depth + 1)
        for key in ("anyOf", "oneOf")
        for item in (rule[key] if isinstance(rule.get(key), list) else [])
    )


def validate_fields(result, declarations):
    schema = result_spec(declarations)
    rules, required, closed = contract_fields(declarations)
    issues = []
    for key in sorted(required - result.keys()):
        issues.append(f"{key}: required field missing")
    for key, value in result.items():
        if key in required and value is None and not allows_null(rules.get(key), schema):
            issues.append(f"{key}: required value unresolved (null)")
        if closed and key not in rules and key not in required and key != "case_id":
            issues.append(f"{key}: unexpected field")
        issues.extend(check_value(value, rules.get(key), key, schema))
    return issues


def apply_contract(payload, declarations, mappings):
    rules, required, closed = contract_fields(declarations)
    result = {key: value for key, value in payload.items() if not closed or key in rules or key in required or key == "case_id"}
    for key, value in mappings.items():
        if key in ("case_id", "audit") or (closed and key not in rules and key not in required):
            continue
        result[key] = value
    for key in sorted(required):
        if key not in result:
            result[key] = None
    return result, validate_fields(result, declarations)


def project_declared(value, rule, schema, hops=0):
    """Trim extra fields only where a case explicitly requests a closed representation."""
    if not isinstance(rule, dict) or hops > 60:
        return value
    ref = rule.get("$ref")
    if isinstance(ref, str) and ref.startswith("#"):
        try:
            return project_declared(value, pointer_value(schema, ref[1:]), schema, hops + 1)
        except KeyError:
            return value
    if isinstance(value, list) and "items" in rule:
        return [project_declared(item, rule["items"], schema, hops + 1) for item in value]
    if isinstance(value, dict):
        properties = rule.get("properties") if isinstance(rule.get("properties"), dict) else {}
        return {
            key: project_declared(item, properties.get(key), schema, hops + 1)
            for key, item in value.items() if key in properties or rule.get("additionalProperties") is not False
        }
    return value
