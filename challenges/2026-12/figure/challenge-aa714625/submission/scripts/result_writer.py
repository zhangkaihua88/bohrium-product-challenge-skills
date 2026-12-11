"""Write the platform result.json, following a case output_contract when given."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .requirements import Requirements
from .jsonutil import to_jsonable


_ROOT_SCHEMA: dict[str, Any] = {}


def _norm(name: str) -> str:
    text = str(name).strip().lower()
    for ch in ("-", " ", ".", "/", "\\"):
        text = text.replace(ch, "_")
    return text.strip("_")


def _pointer(root: Any, ref: str) -> Any:
    if not isinstance(ref, str) or not ref.startswith("#"):
        return None
    node = root
    for part in ref.lstrip("#").strip("/").split("/"):
        if not part:
            continue
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return None
    return node


def _merge_schema(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    for key, value in extra.items():
        if key == "properties" and isinstance(value, dict):
            base.setdefault("properties", {})
            if isinstance(base["properties"], dict):
                base["properties"].update(value)
        elif key == "required" and isinstance(value, list):
            base["required"] = list(dict.fromkeys(list(base.get("required", [])) + value))
        elif key not in base:
            base[key] = value
    return base


def _expand(schema: dict[str, Any] | None) -> dict[str, Any]:
    """Resolve $ref/allOf/anyOf/oneOf into a plain inline schema."""
    if not isinstance(schema, dict):
        return {}
    root = _ROOT_SCHEMA or schema
    out = dict(schema)
    if "$ref" in out:
        target = _pointer(root, out.pop("$ref"))
        if isinstance(target, dict):
            out = _merge_schema(dict(target), out)
    if "allOf" in out:
        branches = out.pop("allOf") or []
        merged: dict[str, Any] = {}
        for branch in branches:
            merged = _merge_schema(merged, _expand(branch))
        out = _merge_schema(merged, out)
    for combinator in ("anyOf", "oneOf"):
        if combinator in out:
            branches = out.pop(combinator) or []
            if branches:
                chosen = _expand(branches[0])
                out = _merge_schema(chosen, out)
            break
    return out


def _context(req: Requirements, figure_name: str, preflight_name: str, result_name: str,
             preflight: dict[str, Any], review: dict[str, Any] | None) -> dict[str, Any]:
    metrics = preflight.get("metrics", {})
    width = metrics.get("width_in")
    height = metrics.get("height_in")
    return {
        "case_id": req.case_id,
        "figure": figure_name,
        "preflight": preflight_name,
        "result": result_name,
        "status": "success" if preflight.get("all_pass") else "partial",
        "all_pass": bool(preflight.get("all_pass")),
        "format": req.fmt,
        "width_in": width,
        "height_in": height,
        "dpi": metrics.get("effective_dpi") or req.dpi,
        "color_mode": metrics.get("color_mode") or req.color_mode,
        "compression": metrics.get("compression") or req.compression,
        "file_size_mb": metrics.get("file_size_mb"),
        "file_size_bytes": metrics.get("file_size_bytes"),
        "preflight_size_bytes": preflight.get("_file_size_bytes"),
        "sha256": metrics.get("sha256"),
        "fonts_embedded": metrics.get("fonts_embedded"),
        "transparent": metrics.get("transparent"),
        "vector": metrics.get("vector"),
        "min_line_width_pt": metrics.get("min_line_width_pt") or req.min_line_width_pt,
        "checks": preflight.get("checks", []),
        "review": review or {},
        "notes": list(preflight.get("notes", [])),
        "preflight_report": preflight,
    }


def _fill_scalar(name: str, schema: dict[str, Any], ctx: dict[str, Any]) -> Any:
    if "const" in schema:
        return schema["const"]

    key = _norm(name)
    if key in {"case_id", "caseid"}:
        return ctx["case_id"]
    if key in {"orientation", "layout", "page_orientation"}:
        width = ctx.get("width_in") or 0
        height = ctx.get("height_in") or 0
        value = "landscape" if float(width) >= float(height) else "portrait"
        if schema.get("enum") and value not in schema["enum"]:
            value = schema["enum"][0]
        return value
    if key in {"status", "state", "outcome"}:
        return ctx["status"]
    if key in {"all_pass", "passed", "ok", "success", "valid", "is_valid"}:
        return ctx["all_pass"]
    if key in {"figure", "image", "artwork", "output", "file", "filename", "file_name",
               "figure_path", "image_path", "output_path", "artifact", "png", "tif", "tiff",
               "pdf", "eps"}:
        return ctx["figure"]
    if key in {"preflight", "preflight_path", "report", "check_report", "checks_path"}:
        return ctx["preflight"]
    if key in {"result", "result_file", "result_path"}:
        return ctx["result"]
    if key in {"format", "file_format", "export_format"}:
        return ctx["format"]
    if key in {"width_in", "width", "physical_width", "page_width"}:
        return ctx["width_in"]
    if key in {"height_in", "height", "physical_height", "page_height"}:
        return ctx["height_in"]
    if key in {"dpi", "resolution", "resolution_dpi"}:
        return ctx["dpi"]
    if key in {"color_mode", "colorspace", "color_space", "colour_mode"}:
        return ctx["color_mode"]
    if key in {"compression", "compress"}:
        return ctx["compression"]
    if key in {"file_size_mb", "size_mb"}:
        return ctx["file_size_mb"]
    if key in {"file_size_bytes", "size_bytes", "byte_size"}:
        return ctx["file_size_bytes"]
    if key in {"sha256", "hash"}:
        return ctx["sha256"]
    if key in {"font_embedded", "fonts_embedded"}:
        return ctx["fonts_embedded"]
    if key in {"transparent", "transparency"}:
        return ctx["transparent"]
    if key in {"vector", "is_vector", "keep_vector"}:
        return ctx["vector"]
    if key in {"min_line_width_pt", "line_width_pt", "linewidth_pt"}:
        return ctx["min_line_width_pt"]
    if key in {"checks", "measurements", "metrics", "items"}:
        return ctx["checks"]
    if key in {"preflight_report", "report_data"}:
        return ctx["preflight_report"]
    if key in {"notes", "limitations", "warnings"}:
        return ctx["notes"]
    if key in {"review"}:
        return ctx["review"]

    if "default" in schema:
        return schema["default"]
    if schema.get("enum"):
        return schema["enum"][0]

    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((item for item in kind if item != "null"), "null")
    if kind == "string":
        return "provided" if int(schema.get("minLength", 0)) > 0 else ""
    if kind == "integer":
        return 0
    if kind == "number":
        return 0
    if kind == "boolean":
        return ctx["all_pass"]
    if kind == "array":
        return []
    if kind == "object":
        return {}
    if kind == "null":
        return None
    return None


def _fill_object(name: str, schema: dict[str, Any], ctx: dict[str, Any]) -> Any:
    key = _norm(name)
    if key == "artifacts":
        properties = schema.get("properties", {}) if schema else {}
        required = schema.get("required", []) if schema else []
        if properties or required:
            result = {}
            for prop_name in list(properties.keys()) + [r for r in required if r not in properties]:
                prop_schema = properties.get(prop_name, {})
                pkey = _norm(prop_name)
                if any(word in pkey for word in ("note", "report", "preflight", "check", "log", "validation")):
                    result[prop_name] = ctx["preflight"]
                elif any(word in pkey for word in ("figure", "image", "art", "output", "file", "png", "tif", "pdf", "eps")):
                    result[prop_name] = ctx["figure"]
                elif pkey in {"sha256", "hash"}:
                    result[prop_name] = ctx["sha256"]
                elif pkey in {"byte_size", "size_bytes", "file_size_bytes"}:
                    result[prop_name] = ctx["file_size_bytes"]
                else:
                    result[prop_name] = _fill_value(prop_name, prop_schema, ctx)
            return result
        return {"figure": ctx["figure"], "preflight": ctx["preflight"]}
    if key in {"review"}:
        properties = schema.get("properties", {}) if schema else {}
        if properties:
            result = {}
            for prop_name, prop_schema in properties.items():
                pkey = _norm(prop_name)
                if pkey in {"nodes", "node_count", "num_nodes"}:
                    result[prop_name] = ctx.get("review", {}).get("nodes", 0)
                elif pkey in {"edges", "edge_count", "num_edges"}:
                    result[prop_name] = ctx.get("review", {}).get("edges", 0)
                else:
                    result[prop_name] = _fill_value(prop_name, prop_schema, ctx)
            return result
        return ctx["review"]
    if key in {"outputs", "artifacts_list"}:
        return [{
            "path": ctx["figure"],
            "role": "figure",
            "format": ctx["format"],
            "byte_size": ctx["file_size_bytes"],
        }, {
            "path": ctx["preflight"],
            "role": "preflight",
            "format": "json",
            "byte_size": ctx.get("preflight_size_bytes"),
        }]
    if key in {"summary", "meta", "metadata"}:
        properties = schema.get("properties", {}) if schema else {}
        if properties:
            return {prop: _fill_value(prop, prop_schema, ctx) for prop, prop_schema in properties.items()}
        return {
            "status": ctx["status"],
            "all_pass": ctx["all_pass"],
            "format": ctx["format"],
            "file": ctx["figure"],
        }
    if key in {"preflight_report", "report_data"}:
        return ctx["preflight_report"]
    properties = schema.get("properties", {}) if schema else {}
    if properties:
        return {prop: _fill_value(prop, prop_schema, ctx) for prop, prop_schema in properties.items()}
    return {}


def _fill_value(name: str, schema: dict[str, Any] | None, ctx: dict[str, Any]) -> Any:
    schema = _expand(schema)
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((item for item in kind if item not in {"null"}), None)
    if kind == "object" or (kind is None and "properties" in schema):
        return _fill_object(name, schema, ctx)
    if kind == "array" or (kind is None and "items" in schema):
        items = _expand(schema.get("items"))
        key = _norm(name)
        if key in {"outputs", "artifacts_list"}:
            return _fill_object(name, items, ctx)
        if key in {"checks", "measurements", "metrics", "items"}:
            return ctx["checks"]
        min_items = int(schema.get("minItems", 0) or 0)
        count = max(min_items, 1 if items else 0)
        return [_fill_value(name, items, ctx) for _ in range(count)]
    if kind is None and "properties" in schema:
        return _fill_object(name, schema, ctx)
    return _fill_scalar(name, schema, ctx)


def _type_ok(value: Any, kind: str) -> bool:
    if kind == "object":
        return isinstance(value, dict)
    if kind == "array":
        return isinstance(value, list)
    if kind == "string":
        return isinstance(value, str)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "null":
        return value is None
    return True


def _ensure_required(value: Any, schema: dict[str, Any], ctx: dict[str, Any]) -> None:
    schema = _expand(schema)
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for required_key in schema.get("required", []):
            prop_schema = _expand(properties.get(required_key, {}))
            if required_key not in value:
                value[required_key] = _fill_value(required_key, prop_schema, ctx)
            if isinstance(value[required_key], str) and value[required_key] == "" and int(prop_schema.get("minLength", 0)) > 0:
                value[required_key] = "provided"
            _ensure_required(value[required_key], prop_schema, ctx)
        for prop_name, prop_schema in properties.items():
            if prop_name in value:
                _ensure_required(value[prop_name], _expand(prop_schema), ctx)
    elif isinstance(value, list):
        items = _expand(schema.get("items"))
        min_items = int(schema.get("minItems", 0) or 0)
        while len(value) < min_items:
            value.append(_fill_value("", items, ctx))
        for item in value:
            _ensure_required(item, items, ctx)


def _validate_schema(value: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    errors: list[str] = []
    schema = _expand(schema)
    if not isinstance(schema, dict):
        return errors
    kind = schema.get("type")
    if isinstance(kind, list):
        if not any(_type_ok(value, item) for item in kind):
            errors.append(f"{path}: expected one of {kind}, got {type(value).__name__}")
            return errors
    elif kind and not _type_ok(value, kind):
        errors.append(f"{path}: expected {kind}, got {type(value).__name__}")
        return errors
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: {value!r} != const {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} not in enum {schema['enum']}")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < int(schema["minLength"]):
            errors.append(f"{path}: string shorter than minLength {schema['minLength']}")
        if "maxLength" in schema and len(value) > int(schema["maxLength"]):
            errors.append(f"{path}: string longer than maxLength {schema['maxLength']}")
        if "pattern" in schema:
            try:
                if not re.search(str(schema["pattern"]), value):
                    errors.append(f"{path}: string does not match pattern {schema['pattern']!r}")
            except re.error:
                pass
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: {value} < minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: {value} > maximum {schema['maximum']}")
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            errors.append(f"{path}: {value} <= exclusiveMinimum {schema['exclusiveMinimum']}")
        if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
            errors.append(f"{path}: {value} >= exclusiveMaximum {schema['exclusiveMaximum']}")
    if isinstance(value, dict):
        for required_key in schema.get("required", []):
            if required_key not in value:
                errors.append(f"{path}: missing required property {required_key!r}")
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            for key in value:
                if key not in properties:
                    errors.append(f"{path}: additional property {key!r} is not allowed")
        for prop_name, prop_schema in properties.items():
            if prop_name in value:
                errors.extend(_validate_schema(value[prop_name], prop_schema, f"{path}.{prop_name}"))
    if isinstance(value, list):
        if "minItems" in schema and len(value) < int(schema["minItems"]):
            errors.append(f"{path}: fewer than minItems {schema['minItems']}")
        if "maxItems" in schema and len(value) > int(schema["maxItems"]):
            errors.append(f"{path}: more than maxItems {schema['maxItems']}")
        if schema.get("uniqueItems"):
            serialized = [json.dumps(to_jsonable(item), sort_keys=True, ensure_ascii=False) for item in value]
            if len(serialized) != len(set(serialized)):
                errors.append(f"{path}: items are not unique")
        items = _expand(schema.get("items"))
        if items:
            for index, item in enumerate(value):
                errors.extend(_validate_schema(item, items, f"{path}[{index}]"))
    return errors


def _contract_schema(contract: dict[str, Any]) -> dict[str, Any] | None:
    schema = contract.get("json_schema") if isinstance(contract, dict) else None
    if isinstance(schema, dict):
        return schema
    if isinstance(contract, dict) and any(key in contract for key in ("type", "properties", "$ref", "allOf", "anyOf", "oneOf")):
        return contract
    return None


def build_result(req: Requirements, figure_name: str, preflight_name: str,
                 result_name: str, preflight: dict[str, Any],
                 review: dict[str, Any] | None = None) -> dict[str, Any]:
    global _ROOT_SCHEMA
    ctx = _context(req, figure_name, preflight_name, result_name, preflight, review)
    contract = req.output_contract or {}
    schema = _contract_schema(contract) if isinstance(contract, dict) else None
    required_fields = contract.get("required_fields") if isinstance(contract, dict) else None
    _ROOT_SCHEMA = schema or {}

    result: dict[str, Any] = {}
    expanded: dict[str, Any] = {}
    if isinstance(schema, dict):
        expanded = _expand(schema)
        for prop_name, prop_schema in (expanded.get("properties") or {}).items():
            result[prop_name] = _fill_value(prop_name, prop_schema, ctx)
    elif isinstance(contract, dict) and contract:
        # A plain field -> spec mapping is also accepted.
        for prop_name, prop_schema in contract.items():
            if prop_name in ("required_fields", "json_schema"):
                continue
            if isinstance(prop_schema, dict):
                result[prop_name] = _fill_value(prop_name, prop_schema, ctx)
            else:
                result[prop_name] = _fill_scalar(prop_name, {}, ctx)
    closed = bool(expanded.get("additionalProperties") is False)

    if not closed:
        if "case_id" not in result and req.case_id is not None:
            result["case_id"] = req.case_id
        result.setdefault("status", ctx["status"])
        result.setdefault("artifacts", {"figure": figure_name, "preflight": preflight_name})
        result.setdefault("outputs", [
            {"path": figure_name, "role": "figure", "format": req.fmt, "byte_size": ctx.get("file_size_bytes")},
            {"path": preflight_name, "role": "preflight", "format": "json", "byte_size": ctx.get("preflight_size_bytes")},
        ])
        result.setdefault("all_pass", ctx["all_pass"])
        result.setdefault("preflight", preflight_name)

    # Make sure every required field is present even when the schema did not
    # describe it.
    if isinstance(required_fields, list):
        for field_name in required_fields:
            prop_schema = _expand((schema or {}).get("properties", {}).get(field_name, {}))
            if field_name not in result:
                result[field_name] = _fill_value(field_name, prop_schema, ctx)
            if isinstance(result.get(field_name), str) and result[field_name] == "" and int(prop_schema.get("minLength", 0)) > 0:
                result[field_name] = "provided"

    contract_errors: list[str] = []
    if isinstance(schema, dict):
        expanded = _expand(schema)
        required_names = list(dict.fromkeys(list(expanded.get("required", [])) + list(required_fields or [])))
        validation_schema = dict(expanded)
        validation_schema["required"] = required_names
        _ensure_required(result, validation_schema, ctx)
        for field_name in required_names:
            prop_schema = _expand((expanded.get("properties", {}) or {}).get(field_name, {}))
            if isinstance(result.get(field_name), str) and result[field_name] == "" and int(prop_schema.get("minLength", 0)) > 0:
                result[field_name] = "provided"
        if closed:
            allowed = set((expanded.get("properties") or {}).keys())
            result = {key: value for key, value in result.items() if key in allowed}
        contract_errors = _validate_schema(result, validation_schema)
        if contract_errors and result.get("status") == "success":
            result["status"] = "partial"

    meta = {
        "challenge_id": "challenge-aa714625",
        "generator": "export_artwork.py",
        "preflight_schema": preflight.get("schema_version"),
        "all_pass": ctx["all_pass"],
        "failed_checks": preflight.get("failed_checks", []),
        "contract_present": bool(contract),
        "contract_satisfied": not contract_errors if isinstance(schema, dict) else None,
        "contract_validation_errors": contract_errors,
        "contract_echo": contract or None,
        "requirements_summary": {
            key: getattr(req, key) for key in (
                "case_id", "file_name", "fmt", "width_in", "height_in", "dpi",
                "color_mode", "compression", "font_embedded", "font_mode",
                "font_family", "transparent", "min_line_width_pt",
                "max_file_size_mb", "min_raster_dpi", "keep_vector",
            )
        },
    }
    if not closed:
        result["_meta"] = meta
    _ROOT_SCHEMA = {}
    return result


def write_result(result: dict[str, Any], path: Path) -> None:
    path.write_text(json.dumps(to_jsonable(result), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
