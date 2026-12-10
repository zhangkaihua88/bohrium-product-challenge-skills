"""JSON Schema subset checks shared by the runner and the result assembler."""

import json
import re


TYPES = {"object": lambda item: isinstance(item, dict), "array": lambda item: isinstance(item, list),
         "string": lambda item: isinstance(item, str), "integer": lambda item: type(item) is int,
         "number": lambda item: type(item) in (int, float), "boolean": lambda item: type(item) is bool,
         "null": lambda item: item is None}


def basic_schema(value, schema, path, errors, unchecked):
    if not isinstance(schema, dict):
        unchecked.add(path + " schema syntax")
        return
    known = {"type", "required", "properties", "items", "enum", "const", "additionalProperties",
             "$schema", "title", "description", "default", "examples", "$comment",
             "minItems", "maxItems", "minLength", "maxLength", "pattern", "minimum", "maximum",
             "exclusiveMinimum", "exclusiveMaximum", "uniqueItems", "minProperties", "maxProperties"}
    unchecked.update(f"{path} {key}" for key in schema.keys() - known)
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if any(kind not in TYPES for kind in types):
            unchecked.add(f"{path} type declaration {types}")
        elif not any(TYPES[kind](value) for kind in types):
            errors.append(f"{path}: expected type {types}")
            return
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: value outside the allowed enum")
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: value differs from const")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(f"{path}: string is shorter than minLength")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{path}: string is longer than maxLength")
        if "pattern" in schema:
            try:
                if re.search(schema["pattern"], value) is None:
                    errors.append(f"{path}: string does not match the declared pattern")
            except re.error:
                unchecked.add(f"{path} pattern syntax")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: value is below minimum")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: value is above maximum")
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            errors.append(f"{path}: value is not above exclusiveMinimum")
        if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
            errors.append(f"{path}: value is not below exclusiveMaximum")
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{path}: fewer items than minItems")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{path}: more items than maxItems")
        if schema.get("uniqueItems"):
            try:
                if len({json.dumps(item, ensure_ascii=False, sort_keys=True) for item in value}) != len(value):
                    errors.append(f"{path}: items are not unique")
            except (TypeError, ValueError):
                unchecked.add(f"{path} uniqueItems comparison")
    if isinstance(value, dict):
        if "minProperties" in schema and len(value) < schema["minProperties"]:
            errors.append(f"{path}: fewer properties than minProperties")
        if "maxProperties" in schema and len(value) > schema["maxProperties"]:
            errors.append(f"{path}: more properties than maxProperties")
    if isinstance(value, dict):
        for field in schema.get("required", []):
            if field not in value:
                errors.append(f"{path}/{field}: required field is missing")
        properties = schema.get("properties", {})
        for key, item in value.items():
            if key in properties:
                basic_schema(item, properties[key], f"{path}/{key}", errors, unchecked)
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}/{key}: unexpected extra field")
            elif isinstance(schema.get("additionalProperties"), dict):
                basic_schema(item, schema["additionalProperties"], f"{path}/{key}", errors, unchecked)
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            basic_schema(item, schema["items"], f"{path}/{index}", errors, unchecked)


def field_contract(contract):
    """Return the declaration map that check_result will validate."""
    if isinstance(contract, list):
        return contract
    if not isinstance(contract, dict):
        return None
    if "properties" in contract or contract.get("type") == "object":
        return contract
    return next((contract[key] for key in ("fields", "required_fields", "required") if key in contract), contract)


def check_result(case, output):
    errors, unchecked = [], set()
    case_id = next((case[key] for key in ("case_id", "id", "task_id") if key in case), None)
    if case_id is None:
        unchecked.add("case identity is absent from input")
    if not isinstance(output, dict):
        return ["result.json must be an object"], []
    if "case_id" not in output or (case_id is not None and (output["case_id"] != case_id or type(output["case_id"]) is not type(case_id))):
        errors.append("result.json case_id differs from input or is absent")
    contract = case.get("output_contract")
    if isinstance(contract, dict) and ("properties" in contract or contract.get("type") == "object"):
        basic_schema(output, contract, "result", errors, unchecked)
    elif isinstance(contract, (dict, list)):
        fields = field_contract(contract)
        if isinstance(contract, dict):
            unchecked.update(f"contract/{key} requires manual review" for key in contract if key in {
                "artifacts", "files", "notes", "additional_requirements", "deliverables", "format", "description",
            })
        if isinstance(fields, list):
            fields = {(item if isinstance(item, str) else (item.get("name") or item.get("field") or item.get("key"))): item
                      for item in fields if isinstance(item, (str, dict))}
        if isinstance(fields, dict):
            for key, declaration in fields.items():
                if key in {"files", "artifacts", "deliverables", "notes", "description", "format", "additional_requirements"} or not key:
                    unchecked.add(f"contract entry {key!r} requires manual review")
                elif key not in output and not (isinstance(declaration, dict) and declaration.get("required") is False):
                    errors.append(f"result/{key}: declared field is missing")
                elif key in output and isinstance(declaration, dict):
                    schema = {name: item for name, item in declaration.items() if name not in {"name", "field", "key"}
                              and (name != "required" or isinstance(item, list))}
                    basic_schema(output[key], schema, f"result/{key}", errors, unchecked)
        else:
            unchecked.add("field declaration format")
    else:
        unchecked.add("No machine-readable output_contract found")
    return errors, sorted(unchecked)
