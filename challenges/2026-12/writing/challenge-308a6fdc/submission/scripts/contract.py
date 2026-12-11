"""Interpret the structured part of a case's result contract."""
from __future__ import annotations

import re


TYPES = {"string": str, "array": list, "object": dict, "boolean": bool, "integer": int,
         "number": (float, int), "null": type(None)}
ALIASES = {"str": "string", "list": "array", "dict": "object", "bool": "boolean",
           "int": "integer", "float": "number"}
WRAPPERS = ("result.json", "result_json", "result_schema", "json_schema", "output_schema", "schema")
ARTIFACT_GROUPS = ("artifact", "artifacts", "output_files", "files", "previews", "outputs", "deliverables")
COMPOSITIONS = ("allOf", "anyOf", "oneOf")
CONTROLS = {*WRAPPERS, *ARTIFACT_GROUPS, "type", "properties", "fields", "required", "required_fields",
            "required_keys", "format", "description", "example", "examples", "path", "filename",
            "file", "name", "additionalProperties"}
FILE_KEYS = ("path", "file", "filename", "name")
FILE_ENDING = re.compile(r"\.(?:md|txt|docx|tex|rst|pdf|png|jpg|jpeg|svg|csv|tsv|json|html|bib|ris|odt|xlsx)$", re.I)
OUTPUT_NOUNS = {"draft", "manuscript", "section", "caption", "abstract", "report", "preview",
                "artifact", "bibliography", "revision", "deliverable", "result", "output"}


def rule(value):
    if isinstance(value, dict):
        normalized = {key: member for key, member in value.items() if key != "required" or not isinstance(member, bool)}
        if isinstance(normalized.get("type"), str):
            normalized["type"] = ALIASES.get(normalized["type"], normalized["type"])
        if normalized.get("type") == "array" and type(normalized.get("count")) is int:
            count = normalized.pop("count")
            if count >= 0:
                normalized.setdefault("minItems", count)
                normalized.setdefault("maxItems", count)
        if normalized.get("type") == "array" and "items" not in normalized and "fields" in normalized:
            normalized["items"] = result_schema({"fields": normalized.pop("fields")})
        return normalized
    if isinstance(value, str) and (value in TYPES or value in ALIASES):
        return {"type": ALIASES.get(value, value)}
    return {}


def field_list(values):
    properties, required = {}, []
    for value in values:
        if isinstance(value, str) and value:
            properties[value] = {}
            required.append(value)
        elif isinstance(value, dict):
            name = value.get("name") or value.get("field") or value.get("key")
            if isinstance(name, str) and name:
                properties[name] = rule(value)
                if value.get("required", True) is not False:
                    required.append(name)
    return properties, required


def result_schema(contract):
    if isinstance(contract, list):
        properties, required = field_list(contract)
        return {"type": "object", "properties": properties, "required": required}
    if not isinstance(contract, dict):
        return {"type": "object"}
    if isinstance(contract.get("properties"), dict) or any(key in contract for key in ("$ref", *COMPOSITIONS)):
        return contract
    for name in WRAPPERS:
        if isinstance(contract.get(name), (dict, list)):
            return result_schema(contract[name])
    for group in ARTIFACT_GROUPS:
        collection = contract.get(group)
        if isinstance(collection, dict) and "result.json" in collection:
            return result_schema(collection["result.json"])
        for item in collection if isinstance(collection, list) else ():
            if isinstance(item, dict) and any(item.get(key) == "result.json" for key in FILE_KEYS):
                return result_schema(item)
    if isinstance(contract.get("result"), dict) and (
        {"fields", "properties", "required", "schema", "result.json"} & contract["result"].keys()
    ):
        return result_schema(contract["result"])
    fields = contract.get("fields", contract.get("properties"))
    if isinstance(fields, list):
        properties, required = field_list(fields)
    else:
        fields = fields if isinstance(fields, dict) else {
            key: value for key, value in contract.items() if key not in CONTROLS and not key.startswith("$")
        }
        properties = {name: rule(value) for name, value in fields.items()}
        required = [name for name, spec in fields.items()
                    if not isinstance(spec, dict) or spec.get("required", True) is not False]
    explicit = contract.get("required", contract.get("required_fields", contract.get("required_keys")))
    if isinstance(explicit, list):
        extra, required = field_list(explicit)
        properties = {**extra, **properties}
    elif isinstance(explicit, dict):
        required = list(explicit)
        properties = {**{name: rule(value) for name, value in explicit.items()}, **properties}
    derived = {
        "type": "object", "properties": properties, "required": required,
        "additionalProperties": contract.get("additionalProperties", True),
    }
    for key in ("$schema", "$defs", "definitions"):
        if key in contract:
            derived[key] = contract[key]
    return derived


def local_schema_ref(root, link):
    if link == "#":
        return root
    if not isinstance(link, str) or not link.startswith("#/"):
        raise ValueError("only local JSON Schema references are supported")
    current = root
    for part in link[2:].split("/"):
        current = current[part.replace("~1", "/").replace("~0", "~")]
    return current


def fallback(value, schema, path="$", root=None, depth=0):
    if depth > 60:
        yield f"{path}: schema nesting exceeds the fallback validator"
        return
    if not isinstance(schema, dict):
        if schema is False:
            yield f"{path}: schema prohibits this value"
        return
    if root is None:
        root = schema
    if "$ref" in schema:
        try:
            ref = local_schema_ref(root, schema["$ref"])
            yield from fallback(value, ref, path, root, depth + 1)
        except (KeyError, TypeError, ValueError):
            yield f"{path}: could not resolve local schema reference"
    for name in COMPOSITIONS:
        choices = schema.get(name)
        if not isinstance(choices, list):
            continue
        errors = [list(fallback(value, child, path, root, depth + 1)) for child in choices]
        matched = sum(not item for item in errors)
        if name == "allOf":
            for item in errors:
                yield from item
        elif (name == "anyOf" and not matched) or (name == "oneOf" and matched != 1):
            yield f"{path}: {name} matched {matched} alternatives"
    if "not" in schema and not list(fallback(value, schema["not"], path, root, depth + 1)):
        yield f"{path}: value matches a prohibited schema"
    names = schema.get("type", [])
    names = [names] if isinstance(names, str) else names
    if names and not any(name not in TYPES or (isinstance(value, TYPES[name])
                         and not (isinstance(value, bool) and name in ("number", "integer")))
                         for name in names):
        yield f"{path}: expected type {names}"
        return
    if "enum" in schema and value not in schema["enum"]:
        yield f"{path}: expected one of {schema['enum']}"
    if "const" in schema and value != schema["const"]:
        yield f"{path}: does not match const"
    if isinstance(value, dict):
        required = schema.get("required", [])
        for name in required if isinstance(required, list) else ():
            if name not in value:
                yield f"{path}.{name}: missing required field"
        properties = schema.get("properties", {})
        for name, item in value.items():
            yield from fallback(item, properties.get(name, schema.get("additionalProperties", True)),
                                f"{path}.{name}", root, depth + 1)
    elif isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            yield f"{path}: fewer than {schema['minItems']} items"
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            yield f"{path}: more than {schema['maxItems']} items"
        for index, item in enumerate(value):
            yield from fallback(item, schema.get("items"), f"{path}[{index}]", root, depth + 1)
    elif isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            yield f"{path}: shorter than {schema['minLength']} characters"
        if "pattern" in schema and not re.search(schema["pattern"], value):
            yield f"{path}: string does not match pattern"


def check_result(case, result):
    if not isinstance(result, dict):
        return ["result.json must be an object"]
    issues = []
    if "case_id" not in case or "case_id" not in result or result["case_id"] != case["case_id"]:
        issues.append("$.case_id: must equal the original case_id")
    schema = result_schema(case.get("output_contract"))
    if schema.get("type") == "object" and isinstance(schema.get("properties"), dict):
        schema = {**schema, "properties": {"case_id": {}, **schema["properties"]}}
    try:
        from jsonschema.validators import validator_for
        from referencing import Registry
    except ImportError:
        return issues + list(fallback(result, schema))
    # A result contract may include local JSON Schema references. Never resolve remote resources.
    validator = validator_for(schema)(schema, registry=Registry())
    try:
        for error in validator.iter_errors(result):
            issues.append(f"{error.json_path}: {error.message}")
    except (ValueError, TypeError, AttributeError) as exc:
        issues.append(f"Result contract needs manual interpretation: {type(exc).__name__}")
    except Exception as exc:
        if "Unresolv" not in type(exc).__name__:
            raise
        issues.append("Result contract contains an unresolved schema reference. Interpret it from the provided input.")
    return issues


def looks_like_file(value):
    return (isinstance(value, str) and not any(character in value for character in ("\n", "\r", "://"))
            and len(value) <= 350 and bool(FILE_ENDING.search(value)))


def named_files(collection, optional=False):
    if looks_like_file(collection):
        yield collection
    elif isinstance(collection, list):
        for item in collection:
            yield from named_files(item, optional)
    elif isinstance(collection, dict):
        if not optional and (collection.get("required") is False or collection.get("optional") is True):
            return
        explicit = next((collection[key] for key in FILE_KEYS if looks_like_file(collection.get(key))), None)
        if explicit:
            yield explicit
            for key in ("preview", "previews", "preview_path", "preview_file"):
                yield from named_files(collection.get(key), optional)
            return
        for key, item in collection.items():
            if looks_like_file(key):
                if optional or not isinstance(item, dict) or (
                    item.get("required") is not False and item.get("optional") is not True
                ):
                    yield key
            elif key in ARTIFACT_GROUPS or key in {"primary", "preview", "attachment", "editable"}:
                yield from named_files(item, optional)


def case_files(contract):
    if not isinstance(contract, dict):
        return
    for group in ARTIFACT_GROUPS:
        yield from named_files(contract.get(group))
    for wrapper in (*WRAPPERS, "result"):
        yield from case_files(contract.get(wrapper))


def result_files(result, schema):
    if not isinstance(result, dict):
        return
    props = schema.get("properties", {}) if isinstance(schema, dict) else {}
    for key, value in result.items():
        if key in ARTIFACT_GROUPS:
            yield from named_files(value, optional=True)
            continue
        if key in ("result", "main_result", "deliverable") and isinstance(value, dict):
            yield from result_files(value, props.get(key, {}))
            continue
        if not isinstance(value, str):
            continue
        parts = set(key.lower().split("_"))
        shape = props.get(key, {})
        if isinstance(shape, dict) and shape.get("format") in ("file", "path", "file-path"):
            yield value
        elif parts & OUTPUT_NOUNS and parts & {"path", "file", "filename"}:
            yield value
        elif parts & OUTPUT_NOUNS and looks_like_file(value):
            yield value
