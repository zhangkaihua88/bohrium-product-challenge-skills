"""Read the declared result contract and check the actual output against it."""

from collections.abc import Mapping
from inspect import signature

from evidence import canonical, pointer

SCHEMA_KEYS = {"$schema", "$ref", "$defs", "$dynamicRef", "type", "properties", "required", "allOf", "anyOf", "oneOf"}
FIELD_KEYS = SCHEMA_KEYS | {"items", "enum", "const", "additionalProperties", "minItems", "maxItems", "minLength",
                           "minimum", "maximum", "uniqueItems", "pattern", "format", "description"}
RESERVED = {"format", "file", "filename", "path", "name", "description", "notes", "example", "schema",
            "json_schema", "type", "additionalProperties", "preferred_format", "version", "files", "artifacts"}
VALUE_TYPES = {
    "object": lambda value: isinstance(value, dict), "array": lambda value: isinstance(value, list),
    "string": lambda value: isinstance(value, str), "integer": lambda value: type(value) is int,
    "number": lambda value: type(value) in (float, int), "boolean": lambda value: type(value) is bool,
    "null": lambda value: value is None,
}


def file_name(spec):
    if isinstance(spec, dict):
        for key in ("file", "filename", "path", "name"):
            name = spec.get(key)
            if isinstance(name, str) and name.lower().endswith(".json"):
                return name.replace("\\", "/").rsplit("/", 1)[-1]
    return None


def result_contract(contract):
    if isinstance(contract, dict) and "result.json" in contract:
        return contract["result.json"]
    if isinstance(contract, dict) and ("files" in contract or "artifacts" in contract):
        files = contract.get("files", contract.get("artifacts"))
        if isinstance(files, dict):
            return files.get("result.json")
        if isinstance(files, list):
            results = [item for item in files if file_name(item) == "result.json"]
            return results[0] if len(results) == 1 else None
    if isinstance(contract, list) and any(file_name(item) for item in contract):
        results = [item for item in contract if file_name(item) == "result.json"]
        return results[0] if len(results) == 1 else None
    return contract


def field_specs(specification):
    if isinstance(specification, dict):
        return specification
    if isinstance(specification, list):
        specs = {}
        for entry in specification:
            if isinstance(entry, str):
                specs[entry] = {}
            elif isinstance(entry, dict):
                label = entry.get("name", entry.get("field"))
                if isinstance(label, str):
                    specs[label] = entry
        return specs
    return {}


def schema_sections(schema, root=None, seen=None):
    """Collect conjunctive declarations without assuming optional branches apply."""
    root = schema if root is None else root
    seen = set() if seen is None else seen
    if not isinstance(schema, dict) or id(schema) in seen:
        return []
    seen.add(id(schema))
    sections = [schema]
    reference = schema.get("$ref")
    if isinstance(reference, str) and reference.startswith("#/"):
        try:
            target = pointer(root, reference[1:])
        except (ValueError, KeyError, TypeError, IndexError):
            pass
        else:
            sections.extend(schema_sections(target, root, seen))
    if isinstance(schema.get("allOf"), list):
        for member in schema["allOf"]:
            sections.extend(schema_sections(member, root, seen))
    return sections


def describe_contract(case):
    raw = result_contract(case.get("output_contract"))
    fields, schema = {}, None
    required = set()
    if isinstance(raw, list):
        fields = field_specs(raw)
        required.update(name for name, field in fields.items() if not isinstance(field, Mapping) or field.get("required") is not False)
    elif isinstance(raw, dict):
        schema = raw.get("schema", raw.get("json_schema"))
        if not isinstance(schema, dict):
            schema = raw if (set(raw) & (SCHEMA_KEYS - {"type", "required"}) or raw.get("type") == "object"
                             or isinstance(raw.get("required"), list)) else None
        fields = field_specs(raw.get("fields"))
        required.update(field_specs(raw.get("required_fields")))
        required.update(name for name, field in fields.items() if (isinstance(field, dict) and field.get("required") is True)
                        or not raw.get("required_fields") and (not isinstance(field, dict) or field.get("required") is not False))
        if schema is None and not fields and not required and not file_name(raw):
            fields = {key: value for key, value in raw.items() if key not in RESERVED}
            required.update(fields)
    typed = {}
    for field, description in fields.items():
        if isinstance(description, str) and description in VALUE_TYPES:
            typed[field] = {"type": description}
        elif isinstance(description, dict):
            spec = {key: value for key, value in description.items() if key in FIELD_KEYS}
            if isinstance(spec.get("required"), bool):
                spec.pop("required")
            if set(spec) - {"description"}:
                typed[field] = spec
    if typed and schema is None:
        schema = {"type": "object", "properties": typed, "required": sorted(required)}
    for section in schema_sections(schema):
        if isinstance(section.get("required"), list):
            required.update(name for name in section["required"] if isinstance(name, str))
        properties = section.get("properties")
        if isinstance(properties, dict):
            fields = {**fields, **properties}
    return {"fields": sorted(set(fields) | required), "required": sorted(required), "schema": schema}


def check_subset(value, schema, root=None, label="$", depth=0):
    """Validate common nested constraints without loading packages or remote schemas."""
    root = schema if root is None else root
    if schema is False:
        return [f"{label}: disallowed by schema"]
    if not isinstance(schema, dict) or depth >= 40:
        return []
    errors = []
    reference = schema.get("$ref")
    if isinstance(reference, str) and reference.startswith("#/"):
        try:
            target = pointer(root, reference[1:])
        except (ValueError, TypeError, KeyError, IndexError):
            pass
        else:
            errors.extend(check_subset(value, target, root, label, depth + 1))
    if isinstance(schema.get("allOf"), list):
        for member in schema["allOf"]:
            errors.extend(check_subset(value, member, root, label, depth + 1))
    declared = schema.get("type", [])
    kinds = declared if isinstance(declared, list) else [declared]
    known = [kind for kind in kinds if isinstance(kind, str) and kind in VALUE_TYPES]
    if known and not any(VALUE_TYPES[kind](value) for kind in known):
        return errors + [f"{label}: expected {' or '.join(known)}"]
    if "const" in schema and canonical(value) != canonical(schema["const"]):
        errors.append(f"{label}: differs from const")
    if isinstance(schema.get("enum"), list) and all(canonical(value) != canonical(item) for item in schema["enum"]):
        errors.append(f"{label}: value outside enum")
    if isinstance(value, dict):
        properties = schema.get("properties")
        properties = properties if isinstance(properties, dict) else {}
        required = schema.get("required")
        if isinstance(required, list):
            errors.extend(f"{label}.{name}: missing" for name in required if isinstance(name, str) and name not in value)
        for key, item in value.items():
            if key in properties:
                errors.extend(check_subset(item, properties[key], root, f"{label}.{key}", depth + 1))
            elif schema.get("additionalProperties") is False and "properties" in schema:
                errors.append(f"{label}.{key}: extra property")
    if isinstance(value, list):
        items = schema.get("items")
        if isinstance(items, (dict, bool)):
            for index, child in enumerate(value):
                errors.extend(check_subset(child, items, root, f"{label}[{index}]", depth + 1))
        for bound, valid in (("minItems", lambda limit: len(value) >= limit), ("maxItems", lambda limit: len(value) <= limit)):
            if type(schema.get(bound)) is int and not valid(schema[bound]):
                errors.append(f"{label}: violates {bound}")
    return errors


def offline_validator(validator_class, schema):
    if "registry" in signature(validator_class).parameters:
        from referencing import Registry

        return validator_class(schema, registry=Registry())

    from jsonschema.validators import RefResolver

    class LocalRefResolver(RefResolver):
        def resolve_remote(self, uri):
            raise ValueError(f"schema reference unavailable in the supplied contract: {uri}")

    return validator_class(schema, resolver=LocalRefResolver.from_schema(schema))


def check_result(case, result):
    if not isinstance(result, dict):
        return {"status": "invalid", "errors": ["result.json must contain an object"], "checked_fields": []}
    errors = []
    expected_id = case.get("case_id", case.get("id"))
    if "case_id" not in result or (expected_id is not None and result["case_id"] != expected_id):
        errors.append("case_id is missing or differs from the original input")
    contract = describe_contract(case)
    fields, schema = contract["required"], contract["schema"]
    errors.extend(f"missing field: {field}" for field in fields if field not in result)
    validator, status = "top_level", "checked" if fields else "requires_manual_contract_check"
    if isinstance(schema, dict):
        try:
            from jsonschema.validators import validator_for
        except ImportError:
            validator, status = "stdlib_nested_subset", "partially_checked"
            errors.extend(check_subset(result, schema))
        else:
            validator = "jsonschema"
            try:
                cls = validator_for(schema)
                cls.check_schema(schema)
                errors.extend(f"{failure.json_path}: {failure.message}"
                              for failure in offline_validator(cls, schema).iter_errors(result))
            except Exception as error:
                status, validator = "partially_checked", f"schema_unresolved_{type(error).__name__}"
                errors.extend(check_subset(result, schema))
            else:
                status = "checked"
    return {"status": "invalid" if errors else status, "validator": validator,
            "errors": list(dict.fromkeys(errors)), "checked_fields": fields}
