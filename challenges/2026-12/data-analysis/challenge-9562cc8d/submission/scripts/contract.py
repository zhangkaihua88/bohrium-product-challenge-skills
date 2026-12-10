"""Resolve explicit output fields using concrete artefacts and declared JSON types."""
from __future__ import annotations

import re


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
    "grayscale_preview": ("grayscale", "gray_preview"),
}
WRAPPERS = ("fields", "required_fields", "outputs", "artifacts", "items", "properties", "schema", "result_json", "result.json")
SCHEMA_KEYS = {"$schema", "title", "description", "version", "notes", "format", "type", "required", "additionalProperties"}


def slug(key):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(key)).lower().replace("-", "_").replace(" ", "_")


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
        descriptor = isinstance(spec, dict) and bool({"type", "format", "enum", "path"}.intersection(spec))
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
    value = root
    for part in expression.split("."):
        if isinstance(value, dict):
            value = value.get(part)
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            return None
    return value


def _to_path(value, spec):
    if isinstance(value, str):
        return value if value else None
    if isinstance(value, list):
        return _to_path(value[0], spec) if len(value) == 1 else None
    if isinstance(value, dict):
        context = f"{spec.get('format', '')} {spec.get('description', '')}".lower()
        for fmt in ("pdf", "svg", "png"):
            if re.search(r"\b" + fmt + r"\b", context) and value.get(fmt):
                return value[fmt]
        return value.get("path") or value.get("png")
    return None


def _typed(value, spec):
    if value is None:
        return None
    kind = spec.get("type")
    if isinstance(kind, list):
        kind = next((item for item in kind if item != "null"), None)
    if kind in {"string", "text", "path", "file"}:
        value = _to_path(value, spec)
    elif kind in {"array", "list"}:
        if not isinstance(value, list):
            return None
        if isinstance(spec.get("items"), dict):
            value = [_typed(item, spec["items"]) for item in value]
            if any(item is None for item in value):
                return None
    elif kind in {"object", "dict"}:
        if not isinstance(value, dict):
            return None
        if isinstance(spec.get("properties"), dict):
            children = {}
            for key, child_spec in fields_of(spec).items():
                child = _typed(value.get(key), child_spec)
                if child is None and child_spec["required"]:
                    return None
                if child is not None:
                    children[key] = child
            value = children
    elif kind in {"integer", "number", "boolean"}:
        wanted = {"integer": (int,), "number": (float, int), "boolean": (bool,)}[kind]
        if type(value) not in wanted:
            return None
    enum = spec.get("enum")
    return value if not isinstance(enum, list) or value in enum else None


def resolve_result(case, canonical, field_map, contract=None):
    if contract is None:
        contract = next((case[key] for key in ("output_contract", "outputContract", "contract", "deliverables")
                         if key in case), None)
    fields = fields_of(contract)
    names = {slug(alias): actual for actual, aliases in ALIASES.items() for alias in (actual, *aliases)}
    names.update({slug(key): key for key in canonical})
    result = {"case_id": canonical["case_id"], "status": canonical["status"]}
    resolved, unresolved, required_missing = {}, [], []
    for key, spec in fields.items():
        expression = field_map.get(key) or names.get(slug(key))
        if key in result:
            expression = key
        value = _select(canonical, expression) if isinstance(expression, str) else None
        if expression == "conclusion" and spec.get("type") in ("object", "dict"):
            value = canonical.get("statistics")
        if expression == "figure" and spec.get("type") == "array":
            value = canonical.get("figures")
        if expression in {"query", "query_result", "figure_png", "figure_pdf", "figure_svg", "grayscale_preview"}:
            if value is None:
                value = _select(canonical, {
                    "query": "sources.0.query", "query_result": "cleaned_data",
                    "figure_png": "figures.0.png", "figure_pdf": "figures.0.pdf",
                    "figure_svg": "figures.0.svg", "grayscale_preview": "figures.0.grayscale_preview",
                }[expression])
        value = _typed(value, spec)
        if value is None:
            unresolved.append(key)
            if spec.get("required", True):
                required_missing.append(key)
        else:
            resolved[key] = expression
        result.setdefault(key, value)
    result["canonical"] = canonical
    result["output_contract_echo"] = {"fields": list(fields), "resolved": resolved, "unresolved": unresolved,
                                     "missing_required": required_missing}
    return result
