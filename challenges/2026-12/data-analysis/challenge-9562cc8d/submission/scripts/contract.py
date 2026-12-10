"""Resolve explicit output fields using concrete artefacts and declared JSON types."""
from __future__ import annotations

import re
import json
from pathlib import PurePosixPath

from case_io import input_path


ALIASES = {
    "case_id": ("id", "input_id", "task_id", "caseId"),
    "status": ("state", "run_status"),
    "figure": ("chart", "plot", "image", "figure_path", "chart_path", "plot_path"),
    "figures": ("charts", "plots", "images", "figure_files", "figure_paths"),
    "caption": ("figure_caption", "plot_caption", "legend", "figure_legend"),
    "captions": ("figure_captions", "figure_legends"),
    "code": ("script", "plot_code", "analysis_code", "plotting_code", "drawing_code", "reproducibility_code",
             "code_path", "script_path", "reproduce_code"),
    "statistics": ("stats", "metrics", "summary_statistics", "statistical_summary", "analysis_results",
                   "statistical_results"),
    "cleaned_data": ("cleaned", "cleaned_table", "processed_data", "processed_table", "tidy_data", "clean_data"),
    "data_dictionary": ("dictionary", "field_semantics", "schema"),
    "quality_checks": ("validation", "checks", "qa", "qc", "verification", "quality_control"),
    "anomalies": ("issues", "exceptions", "warnings", "limitations"),
    "sources": ("provenance", "source", "evidence", "citations", "source_references"),
    "uncertainty": ("caveats", "uncertainties"),
    "chart_choice": ("chart_type", "selection", "rationale", "chart_selection", "figure_plan"),
    "conclusion": ("findings", "interpretation", "answer", "main_findings", "summary", "result"),
    "change_records": ("changes", "changelog", "change_log", "change_record"),
    "cleaning": ("data_cleaning", "cleaning_log", "cleaning_report", "cleaning_decisions"),
    "cleaning_rules": ("rules", "preprocessing_rules"),
    "panel_values": ("plot_data", "figure_data", "element_checks", "element_ledger", "element_values"),
    "run_manifest": ("reproducibility", "reproduction", "manifest"),
    "artifacts": ("files", "deliverables", "output_files"),
    "query": ("sql", "query_sql", "sql_query", "query_text"),
    "query_result": ("query_results", "sql_result", "query_output"),
    "figure_png": ("png", "png_path", "png_file", "preview", "figure_preview"),
    "figure_pdf": ("pdf", "pdf_path", "pdf_file", "vector_figure"),
    "figure_svg": ("svg", "svg_path", "svg_file"),
    "figure_tiff": ("tiff", "tif", "tiff_path", "tiff_file"),
    "grayscale_preview": ("grayscale", "gray_preview"),
    "caption_path": ("caption_file", "figure_caption_file"),
    "audit": ("audit_report", "verification_report", "validation_report"),
}
WRAPPERS = ("fields", "required_fields", "outputs", "artifacts", "items", "properties", "schema", "result_json", "result.json")
SCHEMA_KEYS = {"$schema", "title", "description", "version", "notes", "format", "type", "required", "additionalProperties"}
CONTRACT_KEYS = ("output_contract", "outputContract", "contract", "deliverables")
PATH_FORMATS = ("pdf", "svg", "png", "csv", "json", "txt", "py", "tiff", "eps")
STATUS_LABELS = {
    "complete": ("success", "ok", "completed", "succeeded"),
    "partial": ("incomplete", "partial_success", "partial_result"),
    "failed": ("error", "failure", "unsuccessful"),
}


def slug(key):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(key)).lower().replace("-", "_").replace(" ", "_")


def contract_from_case(case):
    return next((case[key] for key in CONTRACT_KEYS if key in case), None)


def load_contract(case, root):
    raw = contract_from_case(case)
    reference = raw.get("path") if isinstance(raw, dict) and set(raw).issubset({"path", "description"}) else raw
    if isinstance(reference, str) and reference.lower().endswith(".json"):
        path = input_path(root, reference)
        return json.loads(path.read_text(encoding="utf-8-sig")), path
    return raw, None


def fields_of(contract):
    """Keep exact field spelling and include required and optional declarations."""
    if isinstance(contract, list):
        fields = {}
        for item in contract:
            if isinstance(item, str):
                fields[item] = {"required": True}
            elif isinstance(item, dict):
                key = item.get("key") or item.get("name") or item.get("field") or item.get("id")
                if isinstance(key, str):
                    fields[key] = {"required": True, **item}
                else:
                    fields.update(fields_of(item))
        return fields
    if not isinstance(contract, dict):
        return {}
    if isinstance(contract.get("properties"), dict):
        required = contract.get("required", [])
        required = required if isinstance(required, list) else []
        fields = {key: {"required": key in required, **(spec if isinstance(spec, dict) else {})}
                  for key, spec in contract["properties"].items()}
        for key in required:
            fields.setdefault(key, {"required": True})
        return fields
    fields = {}
    for key, spec in contract.items():
        descriptor = isinstance(spec, dict) and bool({"type", "format", "enum", "path", "items", "description"}.intersection(spec))
        schema_wrapper = key in {"schema", "result_json", "result.json"} and isinstance(spec, dict) and any(
            child in spec for child in ("properties", "required_fields", "fields")
        )
        if key in WRAPPERS and isinstance(spec, (list, dict)) and (not descriptor or schema_wrapper):
            fields.update(fields_of(spec))
        elif key == "required" and isinstance(spec, list):
            for required_key in spec:
                if isinstance(required_key, str):
                    fields.setdefault(required_key, {})["required"] = True
        elif key not in SCHEMA_KEYS:
            description = spec if isinstance(spec, str) else None
            fields.setdefault(key, {}).update({"required": True, "description": description})
            if isinstance(spec, dict):
                fields[key].update(spec)
    return fields


def _select(root, expression):
    if isinstance(expression, dict):
        return {key: _select(root, child) for key, child in expression.items()}
    if not isinstance(expression, str):
        return None
    if re.match(r"^panel_values\.\d+(?:\.|$)", expression):
        expression = "elements." + expression.removeprefix("panel_values.")
    value = root
    for part in expression.split("."):
        if isinstance(value, dict):
            value = value.get(part)
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            return None
    return value


def _file_format(spec):
    fmt = str(spec.get("format", "")).lower().lstrip(".")
    if fmt in PATH_FORMATS:
        return fmt
    return None


def _to_string(value, spec):
    fmt = _file_format(spec)
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return _to_string(value[0], spec) if len(value) == 1 else None
    if isinstance(value, dict):
        context = str(spec.get("description", "")).lower()
        if fmt:
            return value.get(fmt) or value.get("path")
        for fmt in ("pdf", "svg", "png"):
            if re.search(r"\b" + fmt + r"\b", context) and value.get(fmt):
                return value[fmt]
        return value.get("path") or value.get("png")
    return None


def _path_value(value, spec):
    if not isinstance(value, str) or not value.strip():
        return False
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or "\\" in value or re.match(r"^[a-z]+:", value, re.I):
        return False
    fmt = _file_format(spec)
    return fmt is None or path.suffix.lower() == "." + fmt


def _typed(value, spec):
    if value is None:
        return None
    kind = spec.get("type")
    if isinstance(kind, list):
        for item in kind:
            if item != "null":
                candidate = _typed(value, {**spec, "type": item})
                if candidate is not None:
                    return candidate
        return None
    if kind in {"string", "text", "path", "file"}:
        value = _to_string(value, spec)
        if value is None or (kind in {"path", "file"} or _file_format(spec)) and not _path_value(value, spec):
            return None
        if len(value) < spec.get("minLength", 0):
            return None
    elif kind in {"array", "list"}:
        if not isinstance(value, list):
            return None
        if isinstance(spec.get("items"), dict):
            value = [_typed(item, spec["items"]) for item in value]
            if any(item is None for item in value):
                return None
        if len(value) < spec.get("minItems", 0):
            return None
    elif kind in {"object", "dict"}:
        if not isinstance(value, dict):
            return None
        if isinstance(spec.get("properties"), dict):
            children = {} if spec.get("additionalProperties") is False else dict(value)
            for key, child_spec in fields_of(spec).items():
                child = _typed(value.get(key), child_spec)
                if child is None and child_spec["required"]:
                    return None
                if child is not None:
                    children[key] = child
                else:
                    children.pop(key, None)
            value = children
        if len(value) < spec.get("minProperties", 0):
            return None
    elif kind in {"integer", "number", "boolean"}:
        wanted = {"integer": (int,), "number": (float, int), "boolean": (bool,)}[kind]
        if type(value) not in wanted:
            return None
    if "const" in spec and value != spec["const"]:
        return None
    enum = spec.get("enum")
    return value if not isinstance(enum, list) or value in enum else None


def _serialized_status(status, fields):
    allowed = fields.get("status", {}).get("enum")
    if isinstance(allowed, list) and status not in allowed:
        return next((label for label in STATUS_LABELS.get(status, ()) if label in allowed), status)
    return status


def resolve_result(case, canonical, field_map, contract=None):
    if contract is None:
        contract = contract_from_case(case)
    fields = fields_of(contract)
    names = {slug(alias): actual for actual, aliases in ALIASES.items() for alias in (actual, *aliases)}
    names.update({slug(key): key for key in canonical})
    result = {"case_id": canonical["case_id"], "status": _serialized_status(canonical["status"], fields)}
    resolved, unresolved, required_missing = {}, [], []
    for key, spec in fields.items():
        expression = field_map.get(key) or names.get(slug(key))
        if key in result:
            expression = key
        value = _select(canonical, expression)
        if expression == "status":
            value = _serialized_status(canonical["status"], {key: spec, "status": spec})
        if expression == "conclusion" and spec.get("type") in ("object", "dict"):
            value = canonical.get("statistics")
        if expression == "figure" and spec.get("type") == "array":
            value = canonical.get("figures")
        if expression == "panel_values" and spec.get("type") in ("array", "list"):
            value = canonical.get("elements")
        paths = {
            "query": "sources.0.query", "figure_png": "figures.0.png",
            "figure_pdf": "figures.0.pdf", "figure_svg": "figures.0.svg", "figure_tiff": "figures.0.tiff",
            "grayscale_preview": "figures.0.grayscale_preview", "caption_path": "figures.0.caption_path",
        }
        if isinstance(expression, str) and expression in paths:
            if value is None:
                value = _select(canonical, paths[expression])
        value = _typed(value, spec)
        if expression == "query_result" and not _select(canonical, "sources.0.query"):
            value = None
        if value is None:
            unresolved.append(key)
            if spec.get("required", True):
                required_missing.append(key)
        else:
            resolved[key] = expression
        result.setdefault(key, value)
    result["canonical"] = canonical
    result["output_contract_echo"] = {"fields": list(fields), "resolved": resolved, "unresolved": unresolved,
                                     "missing_required": required_missing, "schema_recognized": bool(fields) or not contract}
    return result
