"""Generate expressly permitted local-query repairs from measured blockers."""

from evidence import date_span, fingerprint
from retrieval import TEXT_FIELDS, evaluate_filter, query_shape, query_signature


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
    return updated


def local_plans(policy, runs, replay, unresolved):
    if not policy:
        return []
    proposals = {}
    for parent in policy["parents"]:
        if parent not in runs:
            continue
        observed = runs[parent]
        operation = observed["ledger"]["operation"]
        catalog = replay.sources[operation["source"]]
        if not catalog["complete"] or not observed["ledger"]["complete"]:
            continue
        for ref_id in sorted(unresolved):
            for row, alignment in catalog["aligned"][ref_id]:
                blockers = observed["blockers"].get(row["locator"], [])
                if alignment["state"] != "hit" or not blockers:
                    continue
                updated = allowed_change(operation, blockers, policy)
                if updated == operation or evaluate_filter(row, query_shape(updated)):
                    continue
                codes = sorted({blocker["code"] for blocker in blockers if blocker["code"] in {"field_restriction", "time_window"}})
                signature = query_signature(updated)
                key = parent, signature
                if key not in proposals:
                    plan_id = "local-repair-" + fingerprint({"parent": parent, "operation": signature})[:16]
                    proposals[key] = {**updated, "id": plan_id, "parent": parent, "phase": "supplement", "repairs": codes,
                                      "query": f"Authorized local variant of {parent}. Fields {', '.join(updated['fields'])}. Publication window {updated.get('from', 'open')} to {updated.get('to', 'open')}.",
                                      "locator": observed["ledger"]["evidence_locator"], "target_refs": []}
                if ref_id not in proposals[key]["target_refs"]:
                    proposals[key]["target_refs"].append(ref_id)
                proposals[key]["repairs"] = sorted(set(proposals[key]["repairs"]) | set(codes))
    return list(proposals.values())
