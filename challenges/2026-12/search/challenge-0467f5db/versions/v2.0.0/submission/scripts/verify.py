"""Read back coverage evidence and check the case's result contract."""

import hashlib
import re
from collections import Counter
from math import isclose

from evidence import fingerprint, pointer
from retrieval import CAUSES


def verify_audit(audit, store=None):
    errors = []
    reference = audit["reference_set"]
    if fingerprint({key: value for key, value in reference.items() if key != "sha256"}) != reference["sha256"]:
        errors.append("reference set fingerprint mismatch")
    matrix = audit["matrix"]
    matrix_refs = [row["ref_id"] for row in matrix]
    if matrix_refs != [row["ref_id"] for row in reference["records"]] or len(set(matrix_refs)) != len(matrix_refs):
        errors.append("matrix does not mirror the frozen reference set")
    runs = {run["id"]: run for run in audit["runs"]}
    if len(runs) != len(audit["runs"]):
        errors.append("duplicate executed query IDs")
    locked_eligibility = {row["ref_id"]: row["eligibility"] for row in reference["records"]}
    if any(row["eligibility"] != locked_eligibility.get(row["ref_id"]) for row in matrix):
        errors.append("matrix eligibility differs from the reference lock")
    hit_by_run = {run_id: set() for run_id in runs}
    for row in matrix:
        if [cell["run_id"] for cell in row["runs"]] != list(runs):
            errors.append(f"{row['ref_id']}: invalid run grid")
            continue
        for cell in row["runs"]:
            run_id = cell["run_id"]
            observed = set(runs[run_id]["row_locations"])
            for match in cell["matches"]:
                if match["location"] not in observed or match["ref_id"] != row["ref_id"]:
                    errors.append(f"{row['ref_id']}/{run_id}: match location absent from recorded output")
            match_hit = any(match["state"] == "hit" for match in cell["matches"])
            if match_hit != (cell["state"] == "hit"):
                errors.append(f"{row['ref_id']}/{run_id}: cell state disagrees with match evidence")
            if match_hit and row["eligibility"] == "include":
                hit_by_run[run_id].add(row["ref_id"])
    for run_id, run in runs.items():
        if run["row_count"] != len(run["row_locations"]) or sorted(hit_by_run[run_id]) != run["confirmed_reference_hits"]:
            errors.append(f"{run_id}: run totals disagree with the grid")
    baseline = set().union(*(hit_by_run[run_id] for run_id in runs if runs[run_id]["phase"] == "baseline"))
    accumulated = baseline.copy()
    supplement = audit["supplement"]
    rounds = supplement["rounds"]
    supp_ids = [run_id for run_id in runs if runs[run_id]["phase"] == "supplement"]
    if len(rounds) != supplement["queries_used"] or len(rounds) > supplement["query_budget"]:
        errors.append("supplement exceeds its recorded budget or count")
    if supplement.get("charged_ids", supp_ids) != supp_ids:
        errors.append("supplement debit ledger disagrees with executed queries")
    if [step["run_id"] for step in rounds] != supp_ids:
        errors.append("supplement rounds do not match the run order")
    for number, step in enumerate(rounds, 1):
        observed = hit_by_run.get(step["run_id"], set())
        checks = {"round": number, "prior_hits": sorted(accumulated), "observed_hits": sorted(observed),
                  "new_reference_hits": sorted(observed - accumulated), "repeat_reference_hits": sorted(observed & accumulated),
                  "cumulative_hits": sorted(accumulated | observed)}
        if any(step.get(key) != value for key, value in checks.items()):
            errors.append(f"{step['run_id']}: incorrect marginal gain")
        accumulated.update(observed)
    total = sum(row["eligibility"] == "include" for row in matrix)
    for phase, hit_ids in (("baseline", baseline), ("final", accumulated)):
        stats = audit["coverage"][phase]
        states = Counter(row[f"{phase}_state"] for row in matrix)
        grid_hits = {row["ref_id"] for row in matrix if row[f"{phase}_state"] == "hit"}
        unknown = states["review"] + states["unobserved"]
        expected = [len(hit_ids) / total, (len(hit_ids) + unknown) / total] if total else [None, None]
        omission = [(total - len(hit_ids) - unknown) / total, (total - len(hit_ids)) / total] if total else [None, None]
        point = expected[0] if not unknown and not states["eligibility_review"] and not stats["reference_provisional"] else None
        pending = states["eligibility_review"]
        pending_n = total + pending
        sensitivity = [len(hit_ids) / pending_n, (len(hit_ids) + unknown + pending) / pending_n] if pending else None
        if (stats["eligible"] != total or grid_hits != hit_ids or len(hit_ids) + unknown + states["miss"] != total
                or any(value != states[key] for key, value in stats["counts"].items())
                or set(stats["counts"]) != {"hit", "miss", "unobserved", "review", "excluded", "eligibility_review"}
                or stats["coverage_interval"] != expected or stats["confirmed_fraction"] != expected[0] or stats["coverage"] != point
                or ("omission_rate" in stats and stats["omission_rate"] != (omission[0] if point is not None else None))
                or stats["pending_inclusion_sensitivity"] != sensitivity
                or not all(close(a, b) for a, b in zip(stats["observed_omission_interval"], omission, strict=True))):
            errors.append(f"{phase}: invalid coverage arithmetic")
        expected_omissions = {row["ref_id"] for row in matrix if row[f"{phase}_state"] in {"miss", "review", "unobserved"}}
        reported = audit["omissions"]["baseline" if phase == "baseline" else "residual"]
        if len(reported) != len(expected_omissions) or {entry["ref_id"] for entry in reported} != expected_omissions:
            errors.append(f"{phase}: omission list disagrees with the matrix")
        for item in reported:
            if not item["findings"] and (item["state"] == "miss" or item.get("cause_status") not in {"no_in_scope_query", "no_query_executed"}):
                errors.append(f"{phase}/{item['ref_id']}: missing attribution or an explicit observation limit")
            for finding in item["findings"]:
                query = runs.get(finding["run_id"])
                if (not query or query["operation"]["source"] != finding["source"] or not finding["evidence"]
                        or finding["code"] not in CAUSES):
                    errors.append(f"{phase}/{item['ref_id']}: omission evidence is unbound")
    added = sorted(accumulated - baseline)
    if (audit["coverage"]["added_reference_hits"] != added or
            audit["coverage"]["confirmed_gain_fraction"] != (len(added) / total if total else None)):
        errors.append("final gain disagrees with observed hit sets")
    if "recovered_confirmed_omissions" in audit["coverage"]:
        before_states = {row["ref_id"]: row["baseline_state"] for row in matrix}
        confirmed_misses = sorted(ref_id for ref_id in added if before_states[ref_id] == "miss")
        resolved_unknown = sorted(set(added) - set(confirmed_misses))
        if (audit["coverage"]["recovered_confirmed_omissions"] != confirmed_misses or
                audit["coverage"].get("resolved_unobserved_or_review") != resolved_unknown):
            errors.append("gain breakdown disagrees with baseline omission states")
    if "summary" in audit and not errors:
        from digest import derive
        if derive(audit) != audit["summary"]:
            errors.append("compact summary disagrees with runs or matrix")
    if store is not None:
        for location, record in audit["evidence_files"].items():
            try:
                raw = store.path(location).read_bytes()
                if len(raw) != record["bytes"] or hashlib.sha256(raw).hexdigest() != record["sha256"]:
                    errors.append(f"evidence file changed: {location}")
            except (OSError, ValueError):
                errors.append(f"evidence file unavailable: {location}")
    return errors


def close(a, b):
    if a is None or b is None:
        return a is b
    return isclose(a, b, abs_tol=1e-12)


TYPES = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float),
         "boolean": bool, "null": type(None)}


def matches_type(value, expected):
    if expected in {"integer", "number"} and isinstance(value, bool):
        return False
    return isinstance(value, TYPES[expected])


def array_item_rule(rule, index):
    prefix = rule.get("prefixItems")
    if isinstance(prefix, list) and index < len(prefix):
        return prefix[index]
    items = rule.get("items")
    if isinstance(items, list):
        return items[index] if index < len(items) else rule.get("additionalItems")
    return items


def verify_schema(value, rule, path, errors, warnings, schema=None, depth=0):
    if schema is None:
        schema = rule
    if depth > 48:
        warnings.append(f"{path}: schema depth exceeded")
        return
    if rule is False:
        errors.append(f"{path}: schema rejects the value")
        return
    if isinstance(rule, str):
        if rule in TYPES and not matches_type(value, rule):
            errors.append(f"{path}: expected {rule}")
        return
    if not isinstance(rule, dict):
        return
    def check(child, subrule, child_path=path, error_list=errors, warning_list=warnings):
        verify_schema(child, subrule, child_path, error_list, warning_list, schema, depth + 1)

    if "$ref" in rule:
        ref = rule["$ref"]
        if isinstance(ref, str) and ref.startswith("#/"):
            try:
                check(value, pointer(schema, ref[1:]))
            except (TypeError, IndexError, KeyError, ValueError):
                warnings.append(f"{path}: schema reference cannot be resolved")
        else:
            warnings.append(f"{path}: external or unsupported schema reference")
    for name in ("allOf", "anyOf", "oneOf"):
        if name not in rule:
            continue
        parts = rule[name]
        if not isinstance(parts, list) or not parts:
            warnings.append(f"{path}: invalid {name} descriptor")
            continue
        if name == "allOf":
            for part in parts:
                check(value, part)
            continue
        accepted, unresolved = 0, 0
        for part in parts:
            sub_errors, sub_warnings = [], []
            check(value, part, error_list=sub_errors, warning_list=sub_warnings)
            if not sub_errors:
                if sub_warnings:
                    unresolved += 1
                else:
                    accepted += 1
        if (name == "oneOf" and accepted > 1) or not (accepted or unresolved):
            errors.append(f"{path}: fails {name} alternatives")
        elif unresolved and (name == "oneOf" or not accepted):
            warnings.append(f"{path}: manually verify {name} alternatives")
    if "if" in rule:
        sub_errors, sub_warnings = [], []
        check(value, rule["if"], error_list=sub_errors, warning_list=sub_warnings)
        if sub_warnings:
            warnings.append(f"{path}: manually verify conditional schema")
        else:
            check(value, rule.get("else" if sub_errors else "then"))
    for keyword in ("not", "patternProperties", "dependentSchemas", "unevaluatedProperties", "contains"):
        if keyword in rule:
            warnings.append(f"{path}: manually verify {keyword} constraint")
    expected = rule.get("type", [])
    options = expected if isinstance(expected, list) else [expected]
    known = [item for item in options if isinstance(item, str) and item in TYPES]
    if options and len(known) != len(options):
        warnings.append(f"{path}: manually verify the described type")
    if known and len(known) == len(options) and not any(matches_type(value, item) for item in known):
        errors.append(f"{path}: expected {' or '.join(known)}")
        return
    if isinstance(rule.get("enum"), list) and value not in rule["enum"]:
        errors.append(f"{path}: not in allowed enum")
    if "const" in rule and value != rule["const"]:
        errors.append(f"{path}: differs from const")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        for bound, operator in (("minimum", value.__lt__), ("maximum", value.__gt__),
                                ("exclusiveMinimum", value.__le__), ("exclusiveMaximum", value.__ge__)):
            if type(rule.get(bound)) in {int, float} and operator(rule[bound]):
                errors.append(f"{path}: violates {bound}")
    if isinstance(value, str):
        if isinstance(rule.get("pattern"), str):
            try:
                if not re.search(rule["pattern"], value):
                    errors.append(f"{path}: does not match required pattern")
            except re.error:
                warnings.append(f"{path}: manually verify pattern")
        if isinstance(rule.get("minLength"), int) and len(value) < rule["minLength"]:
            errors.append(f"{path}: string too short")
    if isinstance(value, list):
        if isinstance(rule.get("minItems"), int) and len(value) < rule["minItems"]:
            errors.append(f"{path}: too few items")
        if "items" in rule or "prefixItems" in rule:
            for i, item in enumerate(value):
                check(item, array_item_rule(rule, i), f"{path}/{i}")
    if isinstance(value, dict):
        properties = rule.get("properties", {})
        required = rule.get("required", [])
        if not isinstance(properties, dict) or not isinstance(required, list):
            warnings.append(f"{path}: manually verify property and required-field syntax")
            return
        for key in required:
            if isinstance(key, str) and key not in value:
                errors.append(f"{path}/{key}: required field missing")
            elif not isinstance(key, str):
                warnings.append(f"{path}: required field name is invalid")
        for key, item in value.items():
            if key in properties:
                check(item, properties[key], f"{path}/{key}")
            elif key == "case_id" and path == "$":
                continue
            elif "patternProperties" not in rule:
                check(item, rule.get("additionalProperties"), f"{path}/{key}")


def field_map(fields, warnings):
    if isinstance(fields, dict):
        return fields
    if isinstance(fields, list):
        rules = {}
        for field in fields:
            if isinstance(field, str):
                rules[field] = {}
            elif isinstance(field, dict) and isinstance(field.get("name") or field.get("field") or field.get("key"), str):
                rules[field.get("name") or field.get("field") or field["key"]] = field
            else:
                warnings.append("manually verify an unrecognized field descriptor")
        return rules
    warnings.append("output_contract format requires manual inspection")
    return {}


def case_metadata(case):
    """Find public contract metadata in the envelope, without searching material rows."""
    metadata = {}
    nodes = [case]
    for _ in range(4):
        next_nodes = []
        for node in nodes:
            if not isinstance(node, dict):
                continue
            for key in ("case_id", "output_contract", "budget", "constraints", "supplement_queries", "supplement_query_budget", "total_queries"):
                if key in node and node[key] is not None:
                    metadata.setdefault(key, node[key])
            # An outer metadata envelope must not mask a stricter nested cap.
            for block in (node, node.get("budget"), node.get("constraints")):
                if not isinstance(block, dict):
                    continue
                for key in ("supplement_queries", "supplement_query_budget", "total_queries"):
                    if type(block.get(key)) is int:
                        prior = metadata.get(key)
                        metadata[key] = min(prior, block[key]) if type(prior) is int else block[key]
            next_nodes.extend(node[name] for name in ("case", "task", "metadata", "meta", "spec", "input", "inputs", "coverage_audit", "search_audit") if name in node)
        nodes = next_nodes
    return metadata


def contract_schema(contract, warnings):
    if isinstance(contract, dict):
        wrappers = [contract[key] for key in ("result.json", "result_json", "schema") if isinstance(contract.get(key), (dict, list))]
        if len(wrappers) == 1 and not any(name in contract for name in ("properties", "fields", "required")):
            contract = wrappers[0]
    if isinstance(contract, dict) and any(key in contract for key in ("properties", "required", "$ref", "oneOf", "anyOf", "allOf")):
        rule = {**contract}
        if rule.get("additionalProperties") is False:
            rule["properties"] = {"case_id": {}, **rule.get("properties", {})}
        return rule
    fields = contract.get("fields", contract.get("required_fields", contract)) if isinstance(contract, dict) else contract
    rules = field_map(fields, warnings)
    required = [key for key, value in rules.items() if not isinstance(value, dict) or (
        value.get("required") is not False and value.get("optional") is not True)]
    if not rules:
        warnings.append("No case-specific output field could be checked. Inspect the original output contract.")
    return {"properties": rules, "required": required}


def verify_result(case, result):
    errors, warnings = [], []
    if not isinstance(result, dict):
        return ["result.json must be an object"], warnings
    metadata = case_metadata(case)
    if "case_id" not in metadata:
        warnings.append("Could not resolve the original case ID. Check the actual case identifier.")
        if not result.get("case_id"):
            errors.append("case_id missing from result")
    elif "case_id" not in result or result["case_id"] != metadata["case_id"]:
        errors.append("result case_id differs from case.json")
    rule = contract_schema(metadata.get("output_contract"), warnings)
    verify_schema(result, rule, "$", errors, warnings)
    return errors, list(dict.fromkeys(warnings))
