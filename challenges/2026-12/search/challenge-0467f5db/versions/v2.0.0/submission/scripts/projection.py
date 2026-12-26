"""Project audited facts into a case's original output contract."""

from itertools import islice, product

from evidence import pointer
from identity import evidence_locations
from verify import array_item_rule, case_metadata, contract_schema, verify_schema


def unique(items):
    return list(dict.fromkeys(value for value in items if isinstance(value, str) and value))


def candidate_view(audit):
    row_sources = {run["id"]: run for run in audit["runs"]}
    reference = {ref["ref_id"]: ref for ref in audit["reference_set"]["records"]}
    result = []
    for candidate in audit["candidates"]:
        records = candidate["records"]
        preferred = next((row for row in records if row["title"]), records[0])
        retrievals = [entry for row in records for entry in row["retrievals"]]
        edges = [edge for row in records for entry in row["retrievals"]
                 for edge in (row_sources[entry["run_id"]]["graph"] or {}).get("paths", {}).get(row["locator"], [])]
        edges = list({(edge["citing"], edge["cited"], edge["locator"]): edge for edge in edges}.values())
        matched_rows = [row for ref_id in candidate["matched_references"] for row in reference[ref_id]["members"]]
        reference_basis = unique(row["reason"] for row in matched_rows)
        explicit_basis = [loc for decision in candidate["screening_evidence"] for loc in (
            decision["evidence"] if isinstance(decision["evidence"], list) else [decision["evidence"]])]
        evidence = unique([location for row in records + matched_rows for location in evidence_locations(row)] +
                          [edge["locator"] for edge in edges] + explicit_basis)
        reason = candidate["relevance_reason"]
        if reference_basis and not candidate["screening_evidence"] and candidate["screening"] != "review":
            reason = f"{reason}. {' / '.join(reference_basis)}"
        result.append({"candidate_id": candidate["candidate_id"], "title": candidate["title"], "review_priority": candidate["review_priority"],
                       "rank": candidate["review_priority"], "ids": preferred["ids"], "doi": preferred["ids"].get("doi"),
                       "pmid": preferred["ids"].get("pmid"), "year": preferred["year"], "authors": preferred["authors"],
                       "venue": preferred["venue"], "source": preferred["source"], "url": preferred["url"],
                       "screening": candidate["screening"], "decision": candidate["screening"], "reason": reason,
                       "publication_status": preferred["publication_status"], "access": preferred["access"],
                       "reference_ids": candidate["matched_references"], "evidence": evidence, "retrievals": retrievals,
                       "citation_paths": edges})
    return result


def omission_view(items):
    return [{**item, "evidence": unique(item["reference_evidence"] +
             [loc for finding in item["findings"] for loc in finding["evidence"]]),
             "causes": unique(finding["code"] for finding in item["findings"])} for item in items]


def supplement_view(audit):
    runs = {run["id"]: run for run in audit["runs"]}
    result = []
    for step in audit["supplement"]["rounds"]:
        run = runs[step["run_id"]]
        graph = run["graph"] or {}
        edges = [edge["locator"] for paths in graph.get("paths", {}).values() for edge in paths]
        coordinates = [item for recovered in step.get("recovery_evidence", {}).values() for item in recovered["locations"]]
        evidence = unique([run["evidence_locator"], *coordinates, *edges, *(page["locator"] for page in run["retained_pages"])])
        result.append({**step, "query_id": run["id"], "query": run["operation"]["query"], "source": run["operation"]["source"],
                       "new_hit_refs": step["new_reference_hits"], "status": run["status"], "evidence": evidence,
                       "changes_from_parent": run["changes_from_parent"], "graph": run["graph"]})
    return result


def view(audit):
    metrics = audit["coverage"]
    baseline, final = metrics["baseline"], metrics["final"]
    candidates = candidate_view(audit)
    early = omission_view(audit["omissions"]["baseline"])
    later = omission_view(audit["omissions"]["residual"])
    supplements = supplement_view(audit)
    before_hits = sorted(row["ref_id"] for row in audit["matrix"] if row["baseline_state"] == "hit")
    final_hits = sorted(row["ref_id"] for row in audit["matrix"] if row["final_state"] == "hit")
    queries = [{**run, "query_id": run["id"], "query": run["operation"]["query"],
                "source": run["operation"]["source"], "evidence": unique([run["evidence_locator"], *run["row_locations"]])}
               for run in audit["runs"]]
    digest = audit["summary"]
    facts = {"audit": audit, "summary": digest, "source_contributions": digest["source_contributions"],
             "recovery_evidence": digest["recovery_evidence"], "residual_checks": digest["residual"],
             "baseline_hit_count": len(before_hits), "final_hit_count": len(final_hits),
             "baseline_miss_refs": digest["baseline"]["by_state"].get("miss", []),
             "residual_miss_refs": digest["final"]["by_state"].get("miss", []),
             "recovered_confirmed_omissions": digest["recovered_misses"],
             "resolved_unobserved_or_review": digest["resolved_unknowns"],
             "confirmed_gain_fraction": digest["change_in_confirmed_fraction"],
             "baseline_omission_rate": baseline["omission_rate"], "final_omission_rate": final["omission_rate"],
             "baseline_coverage_interval": baseline["coverage_interval"], "final_coverage_interval": final["coverage_interval"],
             "baseline_omission_interval": digest["baseline"]["omission_interval"],
             "final_omission_interval": digest["final"]["omission_interval"],
             "stop_reason": digest["budget"]["stop"], "no_gain_runs": digest["no_gain_runs"], "case_id": audit["case_id"], "status": audit["status"], "scope": audit["scope"],
             "sources": audit["sources"], "uncertainty": audit["uncertainty"], "measurement_scope": audit["measurement_scope"],
             "reference_set": audit["reference_set"], "reference_lock_sha256": audit["reference_set"]["sha256"],
             "eligible_reference_count": final["eligible"], "reference_records": audit["reference_set"]["records"],
             "coverage": metrics, "baseline_coverage": baseline["coverage"], "final_coverage": final["coverage"],
             "baseline_confirmed_fraction": baseline["confirmed_fraction"], "final_confirmed_fraction": final["confirmed_fraction"],
             "baseline_hit_refs": before_hits, "final_hit_refs": final_hits, "added_reference_hits": metrics["added_reference_hits"],
             "baseline_omissions": early, "residual_omissions": later, "coverage_omissions": later,
             "omissions": {"baseline": early, "residual": later}, "match_matrix": audit["matrix"],
             "candidates": candidates, "candidate_evidence": candidates, "retrieval_results": candidates,
             "query_log": queries, "queries": queries, "supplement": audit["supplement"], "supplementary_queries": supplements,
             "change_records": supplements, "supplement_queries_used": audit["supplement"]["queries_used"],
             "citation_graphs": [run["graph"] for run in audit["runs"] if run["graph"]],
             "artifact_paths": {"audit": "audit.json", "matrix": "match-matrix.csv", "report": "report.md", "reference_lock": "reference-lock.json", "summary": "summary.json"}}
    if len(supplements) == 1:
        facts["executed_supplement"] = supplements[0]
    if "local_import" in audit:
        facts.update(local_import=audit["local_import"], import_changes=audit["local_import"]["changes"])
    return facts


def mapped_value(mapping, data):
    if isinstance(mapping, str) and mapping.startswith("/"):
        return pointer(data, mapping)
    if isinstance(mapping, dict) and mapping:
        return {key: mapped_value(value, data) for key, value in mapping.items()}
    raise ValueError("projection maps use JSON pointers or objects of pointers")


def combine_options(left, right):
    return [first + second for first, second in islice(product(left, right), 24)]


def schema_options(rule, schema, seen=(), depth=0):
    if not isinstance(rule, dict) or depth > 16:
        return [()]
    options = [(rule,)]
    target = rule.get("$ref")
    if isinstance(target, str) and target.startswith("#/") and target not in seen:
        try:
            linked = pointer(schema, target[1:])
            options = combine_options(options, schema_options(linked, schema, seen + (target,), depth + 1))
        except (IndexError, KeyError, TypeError, ValueError):
            pass  # Contract verification reports unresolvable references.
    for item in rule.get("allOf", []) if isinstance(rule.get("allOf"), list) else []:
        options = combine_options(options, schema_options(item, schema, seen, depth + 1))
    for name in ("oneOf", "anyOf"):
        variants = rule.get(name)
        if isinstance(variants, list) and variants:
            choices = (option for item in variants for option in schema_options(item, schema, seen, depth + 1))
            options = combine_options(options, list(islice(choices, 24)))
    return options


def object_shape(option):
    fields, required = {}, set()
    for rule in option:
        names = rule.get("required")
        if isinstance(names, list):
            required.update(name for name in names if isinstance(name, str))
        properties = rule.get("properties")
        if isinstance(properties, dict):
            for name, declared in properties.items():
                fields[name] = {"allOf": [fields[name], declared]} if name in fields and fields[name] != declared else declared
    fields.update({name: {} for name in sorted(required - fields.keys())})
    return fields, required


def property_rules(option, name):
    rules = []
    for rule in option:
        properties = rule.get("properties")
        if isinstance(properties, dict) and name in properties:
            child = properties[name]
        elif "patternProperties" in rule:
            continue  # The validator asks for manual review of pattern-based schemas.
        else:
            child = rule.get("additionalProperties")
        if child is False:
            return None
        if isinstance(child, dict):
            rules.append(child)
    return rules


def project_child(value, rules, schema, depth):
    if not rules:
        return value
    combined = rules[0] if len(rules) == 1 else {"allOf": rules}
    return project_shape(value, combined, schema, depth + 1)


def project_option(value, option, schema, depth):
    if isinstance(value, dict):
        fields, _ = object_shape(option)
        result = {}
        for name in dict.fromkeys((*fields, *value)):
            if name in value and (rules := property_rules(option, name)) is not None:
                result[name] = project_child(value[name], rules, schema, depth)
        return result
    item_descriptors = [rule for rule in option if "items" in rule or "prefixItems" in rule]
    if not item_descriptors:
        return value
    result = []
    for index, item in enumerate(value):
        rules = [array_item_rule(rule, index) for rule in item_descriptors]
        result.append(project_child(item, [rule for rule in rules if isinstance(rule, dict)], schema, depth))
    return result


def project_shape(value, rule, schema, depth=0):
    if not isinstance(value, (dict, list)) or not isinstance(rule, dict) or depth > 32:
        return value
    options = schema_options(rule, schema)
    for option in options:
        projected = project_option(value, option, schema, depth)
        if len(options) == 1:
            return projected
        errors, warnings = [], []
        verify_schema(projected, rule, "$", errors, warnings, schema=schema)
        if not (errors or warnings):
            return projected
    return value


def render_fields(rules, required, metadata, data, mapping, contract, warnings):
    required = required | {"case_id"}
    warnings = list(warnings)
    fields = dict(rules)
    fields.update({name: {} for name in sorted(required - fields.keys())})
    output, issues = {}, []
    for name in sorted(mapping.keys() - fields.keys()):
        issues.append(f"{name}: field is outside the resolved contract")
    if "case_id" in metadata:
        output["case_id"] = metadata["case_id"]
    for name, rule in fields.items():
        if name == "case_id" or (name not in data and name not in mapping):
            continue
        try:
            value = mapped_value(mapping[name], data) if name in mapping else data[name]
        except (ValueError, KeyError, TypeError, IndexError) as error:
            issues.append(f"{name}: {error}")
            continue
        projected = project_shape(value, rule, contract)
        errors, notes = [], []
        verify_schema(projected, rule, f"$/{name}", errors, notes, schema=contract)
        if errors:
            issues.extend(errors)
        else:
            output[name] = projected
            warnings.extend(notes)
    pending = sorted(required - output.keys())
    return output, {"bound_fields": sorted(output), "unbound_required": pending, "mapping_issues": issues,
                    "contract_notes": list(dict.fromkeys(warnings))}


def make_projection(case, data, mapping=None):
    metadata = case_metadata(case)
    warnings = []
    contract = contract_schema(metadata.get("output_contract"), warnings)
    mapping = mapping or {}
    if not isinstance(mapping, dict):
        raise ValueError("projection map must be an object of requested fields")
    projections = []
    for option in schema_options(contract, contract):
        fields, required = object_shape(option)
        result, report = render_fields(fields, required, metadata, data, mapping, contract, warnings)
        errors, notes = [], []
        verify_schema(result, contract, "$", errors, notes)
        rank = (bool(errors or notes), len(report["unbound_required"]), len(report["mapping_issues"]), len(errors), -len(result))
        projections.append((rank, result, report))
    _, best, report = min(projections, key=lambda item: item[0])
    return best, report


def value_agrees(published, audited):
    if isinstance(audited, dict):
        return isinstance(published, dict) and all(key in published and value_agrees(published[key], value) for key, value in audited.items())
    if isinstance(audited, list):
        return isinstance(published, list) and len(published) == len(audited) and all(
            value_agrees(left, right) for left, right in zip(published, audited))
    return published == audited and (type(published) is bool) == (type(audited) is bool)


def check_claims(case, audit, result, mapping=None):
    expected, projection = make_projection(case, view(audit), mapping)
    errors = []
    for name, value in expected.items():
        if name not in result:
            continue
        observed = result[name]
        if name == "status" and value == "complete" and observed == "partial" and projection["unbound_required"]:
            continue
        if name == "uncertainty" and isinstance(value, list) and isinstance(observed, list):
            if all(note in observed for note in value):
                continue
        if not value_agrees(observed, value):
            errors.append(f"$/{name}: differs from evidence-backed projection")
    unbound = sorted(set(result) - expected.keys())
    return errors, projection | {"manual_fields": unbound, "checked_fields": sorted(set(result) & expected.keys())}
