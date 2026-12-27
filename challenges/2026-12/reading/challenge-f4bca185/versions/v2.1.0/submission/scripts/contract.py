from decimal import Decimal

from inputs import label, parse_pointer
from quantities import RuleError


ALIASES = {
    "case_id": ("case", "input_case_id"),
    "status": ("run_status", "execution_status", "result_status"),
    "status_reason": ("status_detail", "reason"),
    "records": ("cleaned_records", "standardized_rows", "normalized_rows", "cleaned_rows",
                "cleaned_data", "standardized_records", "normalized_records", "cleaned_table", "observations",
                "standardized_table","normalized_table","normalized_data","standardized_data"),
    "statistical_records": ("analysis_ready_rows", "usable_rows", "analysis_table"),
    "review": ("issues", "exceptions", "review_queue", "review_items", "review_rows",
               "uncertain_rows", "anomalies", "uncertainty", "quarantine", "uncertainties", "unresolved", "needs_review",
               "pending_review","manual_review","manual_review_queue","unresolved_items"),
    "changes": ("change_log", "changes_log", "transformations", "transform_log", "change_records", "audit_log", "conversion_history"),
    "sources": ("provenance", "evidence", "source_locations", "provenance_records", "source_trace", "source_ledger"),
    "duplicates": ("duplicate_groups", "duplicate_report", "deduplication", "merge_log", "duplicate_decisions","merges","merged_duplicates"),
    "row_audit": ("input_audit", "lineage", "row_lineage", "source_rows","row_decisions","row_mapping","row_ledger"),
    "summary": ("report", "summary_stats", "quality_report", "validation_report", "cleaning_report", "counts", "rollup"),
    "artifacts": ("deliverables", "output_files"),
    "unmapped_fields": ("unmapped_columns",),
    "reproducibility": ("run_manifest",),
}
STATUS_VALUES = {
    "success": ("complete", "completed", "ok", "成功"),
    "partial": ("partially_complete", "partial_success", "partially_completed", "部分完成"),
    "unable": ("unavailable", "unable_to_determine", "insufficient_material", "无法判断"),
    "failed": ("error", "failure", "运行失败"),
}
SCHEMA_METADATA = {"description", "title", "type", "required", "optional", "notes",
                   "filename", "path", "$schema", "additionalProperties", "examples"}


def fields_of(contract):
    if contract is None:
        return None
    if isinstance(contract, dict):
        if "properties" in contract:
            return fields_of(contract["properties"])
        if "fields" in contract:
            return fields_of(contract["fields"])
        if "result_json" in contract:
            return fields_of(contract["result_json"])
        if "result.json" in contract:
            return fields_of(contract["result.json"])
        if isinstance(contract.get("required_fields"), (dict, list)):
            return fields_of(contract["required_fields"])
        if isinstance(contract.get("required"), list) and set(contract).issubset(SCHEMA_METADATA):
            return fields_of(contract["required"])
        return {name: spec for name, spec in contract.items() if name not in SCHEMA_METADATA}
    if isinstance(contract, list):
        result = {}
        for item in contract:
            if isinstance(item, str):
                result[item] = {}
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key")
                if isinstance(name, str):
                    result[name] = item
                elif len(item) == 1:
                    result.update(item)
                else:
                    raise RuleError("contract_shape", "A contract field descriptor needs a name.")
            else:
                raise RuleError("contract_shape", "Each contract field needs a name.")
        return result
    raise RuleError("contract_shape", "Read this contract text and stage an explicit JSON field map.")


TYPE_ALIASES = {"str": "string", "list": "array", "dict": "object", "bool": "boolean",
                "int": "integer", "float": "number", "json": "object"}
ITEM_FIELDS = {
    "row_id": "id", "record_id": "id", "input_row_id": "input_id", "input_location": "input_ref",
    "quantity": "metric", "property": "metric", "number": "value", "normalized_value": "value",
    "standardized_value": "value", "target_unit": "unit", "ready": "analysis_ready",
    "original_value": "raw_value", "raw": "raw_value", "original_unit": "raw_unit",
    "provenance": "source", "evidence": "source", "standardized_unit": "unit", "normalized_unit": "unit",
    "converted_value": "value", "converted_unit": "unit", "canonical_field": "metric", "canonical_metric": "metric",
    "canonical_entity": "entity", "canonical_unit": "unit", "canonical_value": "value", "lower_bound": "lower",
    "upper_bound": "upper", "conversion_formula": "formula", "number_locale": "locale",
    "source_id": "paper_id", "source_locator": "locator", "input_row_ids": "input_members",
    "merged_row_ids": "input_members", "review_reason": "message", "reason": "message", "issue": "code",
    "condition": "condition", "conditions": "condition", "action": "decision", "rules_applied": "rule_ids",
}


def value_type(value, expected):
    if isinstance(expected, list):
        return any(value_type(value, option) for option in expected)
    if not isinstance(expected, str):
        return True
    kind = TYPE_ALIASES.get(expected, expected)
    if kind == "null":
        return value is None
    if kind == "boolean":
        return type(value) is bool
    if kind == "object":
        return isinstance(value, dict)
    if kind == "array":
        return isinstance(value, list)
    if kind == "string":
        return isinstance(value, str)
    if kind == "number":
        return type(value) in (Decimal, int, float)
    if kind == "integer":
        return type(value) is int or type(value) in (Decimal, float) and value % 1 == 0
    # Prose descriptors have no machine-readable type.
    return True


def validate(value, spec, path):
    expected = spec if isinstance(spec, str) else spec.get("type") if isinstance(spec, dict) else None
    if isinstance(spec, dict) and spec.get("nullable") is True and value is None:
        return
    if not value_type(value, expected):
        raise RuleError("contract_type", f"{path} requires {expected}.")
    if not isinstance(spec, dict):
        return
    if isinstance(spec.get("enum"), list) and value not in spec["enum"]:
        raise RuleError("contract_enum", f"{path} does not match the required enumeration.")
    if isinstance(value, list):
        if isinstance(spec.get("minItems"), int) and len(value) < spec["minItems"]:
            raise RuleError("contract_length", f"{path} has fewer entries than allowed.")
        if "items" in spec:
            for i, item in enumerate(value):
                validate(item, spec["items"], f"{path}/{i}")
    if isinstance(value, dict):
        properties = spec.get("properties", {})
        required = spec.get("required", [])
        if isinstance(required, list):
            missing = [key for key in required if key not in value]
            if missing:
                raise RuleError("contract_fields", f"{path} is missing {', '.join(missing)}.")
        if isinstance(properties, dict):
            if properties and spec.get("additionalProperties") is False and value.keys() - properties.keys():
                raise RuleError("contract_fields", f"{path} has undefined properties.")
            for key, inner in properties.items():
                if key in value:
                    validate(value[key], inner, f"{path}/{key}")


def project_item(value, spec):
    if not isinstance(spec, dict):
        return value
    if isinstance(value, list) and "items" in spec:
        return [project_item(item, spec["items"]) for item in value]
    fields = spec.get("properties")
    if isinstance(value, dict) and isinstance(fields, dict) and fields:
        projected = {}
        for field, inner in fields.items():
            source = field if field in value else ITEM_FIELDS.get(label(field), label(field))
            if source in value:
                projected[field] = project_item(value[source], inner)
            elif isinstance(value.get("source"), dict) and source in value["source"]:
                projected[field] = project_item(value["source"][source], inner)
            elif isinstance(value.get("context"), dict) and source in value["context"]:
                projected[field] = project_item(value["context"][source], inner)
        return projected
    return value


def bind(spec, root):
    if isinstance(spec, str):
        return parse_pointer(root, spec)
    if not isinstance(spec, dict):
        raise RuleError("binding_shape", "Use a JSON pointer or a binding object.")
    if "literal" in spec:
        return spec["literal"]
    if "object" in spec:
        return {k: bind(v, root) for k, v in spec["object"].items()}
    if "from" not in spec:
        raise RuleError("binding_shape", "A binding object needs from, object or literal.")
    found = parse_pointer(root, spec["from"])
    if "items" in spec:
        if not isinstance(found, list):
            raise RuleError("binding_shape", f"Binding {spec['from']} requires an array.")
        return [{k: bind(v, item) for k, v in spec["items"].items()} for item in found]
    if "map" in spec:
        return spec["map"].get(found, found)
    return found


def projection(result, contract, binding, draft=False):
    if draft and binding:
        raise RuleError("binding_shape", "Draft output retains the full canonical record. Remove --binding for drafts.")
    if draft:
        return result
    fields = fields_of(contract)
    if binding is not None and (not isinstance(binding, dict) or not isinstance(binding.get("fields"), dict)):
        raise RuleError("binding_shape", "The binding file needs a fields object.")
    explicit = binding["fields"] if binding else {}
    if not fields and not explicit:
        return result
    fields = fields if fields else {key: {} for key in explicit}
    aliased = {label(other): key for key, options in ALIASES.items() for other in (key, *options)}
    final = {}
    missing = []
    for field, schema in fields.items():
        source = field if field in result else aliased.get(label(field))
        as_type = schema if isinstance(schema, str) else schema.get("type") if isinstance(schema, dict) else None
        if field in explicit:
            value = bind(explicit[field], result)
        elif label(field) in ("conclusion","summary_text") or (label(field) in ("summary","cleaning_summary") and as_type in ("str","string")):
            value = result["summary"]["conclusion"]
        elif label(field) in ("rule_counts","rule_hits"):
            value = result["summary"]["rule_hits"]
        elif label(field) in ("issue_counts","anomaly_counts"):
            value = result["summary"]["issue_counts"]
        elif source in result:
            value = result[source]
            artifacts = {"records": "cleaned_table", "changes": "changes", "review": "review", "row_audit": "row_audit", "summary": "report"}
            if source in artifacts and as_type in ("string", "str"):
                value = result["artifacts"][artifacts[source]]
            if source == "status" and isinstance(schema, dict) and schema.get("enum") and value not in schema["enum"]:
                value = next((setting for setting in STATUS_VALUES.get(value, ()) if setting in schema["enum"]), value)
            value = project_item(value, schema)
        else:
            missing.append(field)
            continue
        validate(value, schema, field)
        final[field] = value
    if missing:
        raise RuleError("unbound_contract", "Bind contract fields to actual evidence or status: " + ", ".join(missing))
    final.setdefault("case_id", result["case_id"])
    if final["case_id"] != result["case_id"]:
        raise RuleError("contract_case_id", "result.case_id differs from the original case identity.")
    return final
