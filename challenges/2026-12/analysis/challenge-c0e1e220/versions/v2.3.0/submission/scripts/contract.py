"""Resolve the case's output_contract fields against computed analysis results.

The evaluator supplies a different output_contract per case. This module reads
the contract from case.json, keeps the exact field names it declares, and maps
each one to a concrete value from the canonical analysis object. Fields whose
name is unknown fall back to a typed best-effort lookup; anything still missing
is reported in output_contract_echo.missing_required with a reason.
"""
from __future__ import annotations

import json
import re
from pathlib import PurePosixPath


ALIASES = {
    "analysis_results": ("analysis_result","main_results","result","analysis"),
    "results": ("outcome_results","endpoint_results","outcomes","endpoints_results"),
    "pairs": ("paired_table","pairs_csv","paired_data"),
    "reproducibility": ("reproduction","reproducibility_evidence","quality_and_reproducibility"),
    "anomaly_notes": ("exception_notes","anomaly_description","exceptions_and_limitations"),
    "case_id": ("id", "input_id", "task_id", "caseId"),
    "status": ("state", "run_status", "result_status"),
    "descriptive": ("descriptive_statistics", "summary_statistics", "descriptives",
                    "description", "summary_stats", "statistical_summary", "stats_summary"),
    "assumptions": ("assumption_checks", "assumption_check", "assumption_tests",
                    "test_assumptions", "model_assumptions"),
    "tests": ("test_results", "inferential", "inferential_statistics", "hypothesis_tests",
              "hypothesis_test", "statistical_tests", "test_result", "inference"),
    "effect_sizes": ("effect_size", "effect_size_results", "effect", "effects"),
    "confidence_intervals": ("confidence_interval", "ci", "cis", "intervals",
                             "interval_estimates"),
    "posthoc": ("post_hoc","post_hoc_tests"),
    "comparisons": ("pairwise_comparisons","multiple_comparisons","contrasts"),
    "decision": ("recommendation","practical_decision"),
    "chart": ("chart_choice","figure_choice","plot_rationale"),
    "df": ("degrees_of_freedom", "dof"),
    "association": ("correlation", "correlations", "relationship", "association_results"),
    "interpretation": ("conclusion", "conclusions", "findings", "result_interpretation",
                       "answer", "main_findings", "interpretation_text", "discussion",
                       "explanation", "result_summary"),
    "cleaning": ("data_cleaning", "cleaning_log", "cleaning_report", "cleaning_decisions",
                 "preprocessing", "data_preparation"),
    "cleaned_table": ("cleaned_data", "cleaned", "processed_table", "processed_data",
                      "tidy_data", "clean_data", "analysis_table"),
    "source_snapshot": ("source_rows", "original_snapshot", "raw_snapshot",
                        "pre_aggregation_table", "snapshot", "raw_table"),
    "missing_values": ("missing", "missingness", "missing_data", "missing_report"),
    "outliers": ("outlier_report", "outlier_check", "outlier_detection", "outliers_report"),
    "duplicates": ("duplicate_records", "duplicate_report", "duplicate_check", "duplicates_report"),
    "retained_n": ("n_retained", "kept_n", "rows_kept", "retained"),
    "normality": ("normality_test", "normality_tests", "normality_check", "distribution_check"),
    "variance": ("variance_test", "variance_homogeneity", "homogeneity", "homoscedasticity",
                 "equal_variance"),
    "figure": ("chart", "plot", "image", "figure_path", "chart_path", "plot_path", "visualization"),
    "figures": ("charts", "plots", "images", "figure_files", "figure_paths"),
    "caption": ("figure_caption", "plot_caption", "legend", "figure_legend"),
    "captions": ("figure_captions", "figure_legends"),
    "code": ("script", "analysis_code", "source_code", "code_path", "script_path",
             "reproducibility_code", "reproduce_code", "executed_code"),
    "data_dictionary": ("dictionary", "field_semantics", "schema", "fields", "column_definitions"),
    "quality_checks": ("validation", "checks", "qa", "qc", "verification", "quality_control",
                       "quality_report", "self_check"),
    "anomalies": ("issues", "exceptions", "warnings", "limitations", "problems"),
    "sources": ("provenance", "source", "evidence", "citations", "source_references",
                "input_sources", "data_sources"),
    "uncertainty": ("caveats", "uncertainties", "notes"),
    "change_records": ("changes", "changelog", "change_log", "change_record"),
    "cleaning_rules": ("rules", "preprocessing_rules", "cleaning_rule"),
    "report": ("markdown_report", "writeup", "report_md", "analysis_report"),
    "query": ("sql", "query_sql", "sql_query", "query_text", "database_query"),
    "query_result": ("query_results", "sql_result", "query_output"),
    "database_fields": ("db_fields", "field_types", "column_types", "database_field"),
    "statistic": ("test_statistic", "test_stat", "observed_statistic"),
    "p_value": ("pvalue", "p", "p_val", "significance"),
    "sample_size": ("n", "n_total", "total_n", "observations","n_analysed","analysed_n","analyzed_n","valid_n","n_used"),
    "groups": ("group_summary", "group_statistics", "by_group"),
    "summary": ("overview", "abstract", "brief"),
    "method": ("methods", "test_method", "chosen_test", "statistical_method"),
    "input_manifest": ("manifest", "inputs", "input_files"),
    "figure_png": ("png", "png_path", "png_file", "preview", "figure_preview"),
    "figure_pdf": ("pdf", "pdf_path", "pdf_file", "vector_figure"),
    "figure_svg": ("svg", "svg_path", "svg_file"),
    "caption_path": ("caption_file", "figure_caption_file"),
    "audit": ("audit_report", "verification_report", "validation_report"),
}
WRAPPERS = ("fields", "required_fields", "outputs", "artifacts", "items",
            "properties", "schema", "result_json", "result.json", "results")
SCHEMA_KEYS = {"$schema", "title", "description", "version", "notes", "format",
               "type", "required", "additionalProperties", "minLength", "minItems"}
CONTRACT_KEYS = ("output_contract", "outputContract", "contract", "deliverables",
                 "output_schema", "output")
PATH_FORMATS = ("pdf", "svg", "png", "csv", "json", "txt", "py", "tiff", "eps", "md")
STATUS_LABELS = {
    "success": ("success", "complete", "ok", "completed", "succeeded", "answered"),
    "complete": ("success", "ok", "completed", "succeeded", "answered"),
    "partial": ("incomplete", "partial_success", "partial_result"),
    "insufficient_input": ("insufficient", "no_data", "cannot_determine"),
    "failed": ("error", "failure", "unsuccessful"),
}
PATH_TARGETS = {
    "df":"tests.df","figure": "figures.0.pdf", "figure_pdf": "figures.0.pdf",
    "figure_png": "figures.0.png", "figure_svg": "figures.0.svg",
    "caption_path": "figures.0.caption_path", "query": "sources.0.query",
    "cleaned_table": "cleaned_table", "code": "code_path",
}


def slug(key):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(key)).lower().replace("-", "_").replace(" ", "_")


def contract_from_case(case):
    if not isinstance(case, dict):
        return None
    for key in CONTRACT_KEYS:
        if key in case:
            return case[key]
    return None


def fields_of(contract):
    """Keep exact field spelling; include required and optional declarations."""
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
        if key in SCHEMA_KEYS and key != "required":
            continue
        is_scalar_decl = isinstance(spec, dict) and spec.get("type") in (
            "string", "number", "integer", "boolean")
        if key=="results" and isinstance(spec,dict) and spec.get("type") in ("object","array","list"):
            fields[key]={"required":True,**spec}
        elif key in WRAPPERS and isinstance(spec, (list, dict)) and not is_scalar_decl:
            # e.g. {"fields": {...}}, {"fields": [...]}, {"properties": {...}}
            fields.update(fields_of(spec))
        elif key == "required" and isinstance(spec, list):
            for required_key in spec:
                if isinstance(required_key, str):
                    fields.setdefault(required_key, {})["required"] = True
        else:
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
    return fmt if fmt in PATH_FORMATS else None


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
        for candidate in ("pdf", "svg", "png", "csv", "json", "md"):
            if re.search(r"\b" + candidate + r"\b", context) and value.get(candidate):
                return value[candidate]
        return value.get("path") or value.get("png") or value.get("text")
    return None


def _path_ok(value, spec):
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
        if value is None:
            return None
        if (kind in {"path", "file"} or _file_format(spec)) and not _path_ok(value, spec):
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
                if child is None and child_spec.get("required"):
                    return None
                if child is not None:
                    children[key] = child
                else:
                    children.pop(key, None)
            value = children
        # an empty object is still a valid object value; do not drop it
    elif kind in {"integer", "number"}:
        wanted = (int,) if kind == "integer" else (float, int)
        if isinstance(value, bool) or type(value) not in wanted:
            if isinstance(value, float) and value.is_integer() and kind == "integer":
                value = int(value)
            else:
                return None
    elif kind == "boolean":
        if not isinstance(value, bool):
            return None
    if "const" in spec and value != spec["const"]:
        return None
    enum = spec.get("enum")
    return value if not isinstance(enum, list) or value in enum else None


def _serialized_status(status, spec):
    allowed = spec.get("enum")
    if isinstance(allowed, list) and status not in allowed:
        return next((label for label in STATUS_LABELS.get(status, ()) if label in allowed), status)
    return status


def _stringify_interpretation(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("text", "summary", "statement", "conclusion"):
            if isinstance(value.get(key), str):
                return value[key]
    return None


def resolve_result(case, canonical, field_map=None):
    contract = contract_from_case(case)
    fields = fields_of(contract)
    field_map = field_map or {}
    names = {slug(alias): actual for actual, aliases in ALIASES.items()
             for alias in (actual, *aliases)}
    names.update({slug(key): key for key in canonical})
    result = {"case_id": canonical.get("case_id"),
              "status": _serialized_status(canonical.get("status", "partial"),
                                           {"enum": fields.get("status", {}).get("enum")})}
    resolved, unresolved, required_missing, best_effort_keys = {}, [], [], []
    for key, spec in fields.items():
        expression = field_map.get(key) or names.get(slug(key))
        if key in result:
            expression = key
        canon_key = expression if isinstance(expression, str) else slug(key)
        value = _select(canonical, expression)
        if canon_key=="results" and spec.get("type") in ("array","list") and isinstance(value,dict):
            value=list(value.values()) if canonical.get("plan",{}).get("multi") else [value]
        if canon_key=="comparisons" and spec.get("type")=="object" and isinstance(value,list):
            value={r["first"]+" - "+r["second"]:r for r in value}
        if canon_key == "status":
            value = _serialized_status(canonical.get("status", "partial"), spec)
        elif canon_key in ("interpretation", "conclusion", "findings") and spec.get("type") in ("string", "text"):
            value = _stringify_interpretation(canonical.get("interpretation"))
        elif canon_key == "p_value" and canonical.get("tests"):
            value = canonical["tests"].get("p_value")
        elif canon_key == "statistic" and canonical.get("tests"):
            value = canonical["tests"].get("statistic")
        elif canon_key == "missing_values":
            value = canonical.get("missing_values") or canonical.get("cleaning", {}).get("missing_by_column")
        elif canon_key == "outliers":
            value = canonical.get("outliers") or canonical.get("cleaning", {}).get("outliers")
        elif canon_key == "duplicates":
            value = canonical.get("duplicates") or canonical.get("cleaning", {}).get("duplicates")
        elif canon_key == "normality" and canonical.get("assumptions"):
            value = canonical["assumptions"].get("normality")
        elif canon_key == "variance" and canonical.get("assumptions"):
            value = canonical["assumptions"].get("variance")
        elif canon_key == "figure" and spec.get("type") in ("array", "list"):
            value = canonical.get("figures")
        elif canon_key == "caption" and canonical.get("figures"):
            value = canonical["figures"][0].get("caption") if canonical["figures"] else None
        if canon_key=="effect_sizes" and spec.get("type")=="number" and value:
            value=next((value[k] for k in ("cohens_dz","cohens_d","eta_squared","mean_difference","rank_biserial","epsilon_squared","r","cramers_v") if value.get(k) is not None),None)
        if canon_key == "figure" and canonical.get("figures") and _file_format(spec):
            value=canonical["figures"][0].get(_file_format(spec))
        if canon_key == "report" and _file_format(spec)=="md":
            value=canonical.get("report_path")
        if value is None and isinstance(expression, str) and expression in PATH_TARGETS:
            value = _select(canonical, PATH_TARGETS[expression])
        typed = _typed(value, spec)
        best_effort = False
        if expression is not None and value is not None and typed is None:
            # keep a lossless fallback for object/array specs whose sub-shape we
            # cannot map; recorded as best_effort so echo is not over-claimed
            if spec.get("type") in ("object", "dict", "array", "list"):
                typed = value
                best_effort = True
        if typed is None:
            unresolved.append(key)
            if spec.get("required", True):
                required_missing.append(key)
        else:
            resolved[key] = expression if expression else "canonical"
            if best_effort:
                best_effort_keys.append(key)
        result.setdefault(key, typed)
    if (required_missing or any(fields[k].get("required",True) for k in best_effort_keys) or contract and not fields) and canonical.get("status")=="success":
        canonical["status"]="partial"
        result["status"]=_serialized_status("partial",fields.get("status",{}))
        canonical.setdefault("uncertainty",[]).append("有未满足的输出字段或类型约束，须核对原契约。")
    result["canonical"] = canonical
    result["output_contract_echo"] = {
        "fields": list(fields),
        "resolved": resolved,
        "unresolved": unresolved,
        "missing_required": required_missing,
        "best_effort": best_effort_keys,
        "schema_recognized": bool(fields) or not contract,
    }
    return result
