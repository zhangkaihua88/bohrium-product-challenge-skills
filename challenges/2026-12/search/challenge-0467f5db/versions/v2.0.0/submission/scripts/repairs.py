"""Generate expressly permitted local-query repairs from measured blockers."""

from evidence import date_span, fingerprint
from retrieval import TEXT_FIELDS, query_shape, query_signature
from selection import clause_bounds


def validate_policy(policy, queries):
    if policy is None:
        return
    if not isinstance(policy, dict) or not isinstance(policy.get("parents"), list) or not policy["parents"]:
        raise ValueError("local_repair needs expressly authorized parent IDs")
    for parent in policy["parents"]:
        if not isinstance(parent, str) or parent not in queries or queries[parent]["phase"] != "baseline" or queries[parent].get("mode") != "filter":
            raise ValueError("local_repair parents must be declared baseline catalog filters")
    fields = policy.get("allow_fields", [])
    if not isinstance(fields, list) or any(field not in TEXT_FIELDS for field in fields):
        raise ValueError("local_repair allows only supported explicit fields")
    if "max_limit" in policy and (type(policy["max_limit"]) is not int or policy["max_limit"] < 1):
        raise ValueError("local_repair.max_limit must be a positive local row cap")
    for bound in ("earliest_published", "latest_published"):
        value = policy.get(bound)
        if value is not None and (not isinstance(value, str) or date_span(value) is None):
            raise ValueError(f"local_repair {bound} needs a valid date")


def allowed_change(operation, blockers, policy):
    updated = dict(operation)
    added = {field for item in blockers if item["code"] == "field_restriction" for field in item["other_field_matches"]}
    allowed = [field for field in policy.get("allow_fields", []) if field in added and field not in operation["fields"]]
    if allowed:
        updated["fields"] = operation["fields"] + allowed
    if operation["date_field"] == "published":
        for finding in blockers:
            if finding["code"] != "time_window":
                continue
            actual = date_span(finding["value"])
            for key, name, side in (("from", "earliest_published", 0), ("to", "latest_published", 1)):
                if key not in operation or not policy.get(name):
                    continue
                original = date_span(str(operation[key]))[side]
                allowed_bound = date_span(policy[name])[side]
                if (key == "from" and allowed_bound <= actual[0] <= actual[1] < original or
                        key == "to" and original < actual[0] <= actual[1] <= allowed_bound):
                    updated[key] = policy[name]
    if "limit" in operation and policy.get("max_limit", 0) > operation["limit"]:
        # Never remove a result cap without permission. Expansion can itself
        # push a record below the old boundary.
        if updated != operation or any(item["code"] == "result_limit" for item in blockers):
            updated["limit"] = policy["max_limit"]
    return updated


def local_plans(policy, runs, unresolved):
    if not policy:
        return []
    proposals = {}
    for parent in policy["parents"]:
        if parent not in runs:
            continue
        observed = runs[parent]
        operation = observed["ledger"]["operation"]
        if not observed["ledger"]["complete"] and not observed["ledger"]["truncated_rows"]:
            continue
        for ref_id in sorted(unresolved):
            for _, _, _, blockers in observed["diagnostics"].get(ref_id, []):
                updated = allowed_change(operation, blockers, policy)
                if updated == operation or clause_bounds(operation, query_shape(updated), blockers)[0]:
                    continue
                codes = sorted({blocker["code"] for blocker in blockers if blocker["code"] in {"field_restriction", "time_window", "result_limit"}})
                signature = query_signature(updated)
                key = parent, signature
                if key not in proposals:
                    plan_id = "local-repair-" + fingerprint({"parent": parent, "operation": signature})[:16]
                    proposals[key] = {**updated, "id": plan_id, "parent": parent, "phase": "supplement", "repairs": codes,
                                      "query": f"Authorized local variant of {parent}. Fields {', '.join(updated['fields'])}. Publication window {updated.get('from', 'open')} to {updated.get('to', 'open')}. Limit {updated.get('limit', 'uncapped')}.",
                                      "locator": observed["ledger"]["evidence_locator"], "target_refs": []}
                if ref_id not in proposals[key]["target_refs"]:
                    proposals[key]["target_refs"].append(ref_id)
                proposals[key]["repairs"] = sorted(set(proposals[key]["repairs"]) | set(codes))
    # A field and a time fix may each rescue different known works. Offer
    # their union only when both relaxations were explicitly authorized.
    combined = []
    for parent in policy["parents"]:
        variants = [plan for (origin, _), plan in proposals.items() if origin == parent]
        if len(variants) < 2:
            continue
        operation = runs[parent]["ledger"]["operation"]
        merged = dict(operation)
        merged["fields"] = list(dict.fromkeys(field for variant in variants for field in variant["fields"]))
        for key in ("from", "to", "limit"):
            for plan in variants:
                if key in plan and plan[key] != operation.get(key):
                    merged[key] = plan[key]
        signature = query_signature(merged)
        if (parent, signature) in proposals:
            joint = proposals[parent, signature]
        else:
            joint = {**merged, "parent": parent, "phase": "supplement",
                     "id": "local-repair-" + fingerprint({"parent": parent, "operation": signature})[:16],
                     "locator": variants[0]["locator"],
                     "query": (f"Authorized joint variant of {parent}. Fields {', '.join(merged['fields'])}. "
                               f"Publication window {merged.get('from', 'open')} to {merged.get('to', 'open')}. "
                               f"Limit {merged.get('limit', 'uncapped')}.")}
            combined.append(joint)
        joint["target_refs"] = sorted({ref for plan in variants for ref in plan["target_refs"]})
        joint["repairs"] = sorted({code for plan in variants for code in plan["repairs"]})
    return list(proposals.values()) + combined
