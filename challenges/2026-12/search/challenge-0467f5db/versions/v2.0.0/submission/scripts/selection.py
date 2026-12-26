"""Plan from observed parent diagnostics. No trial searches, graph traversal or response reads."""

from evidence import date_span, normalized
from retrieval import query_shape, query_signature


def implies(left, right):
    """Sufficient condition: every row passing left also passes right.

    Local concept groups are ANDs of ORs. Adding a field can also activate
    a NOT clause, so widening a field list is not always a relaxation.
    """
    left_fields, right_fields = set(left["fields"]), set(right["fields"])
    if right["all"] and not left_fields <= right_fields:
        return False
    groups = [{normalized(term) for term in group} for group in left["all"]]
    for group in right["all"]:
        terms = {normalized(term) for term in group}
        if not any(existing <= terms for existing in groups):
            return False
    if right["none"]:
        if not right_fields <= left_fields:
            return False
        if not set(map(normalized, right["none"])) <= set(map(normalized, left["none"])):
            return False
    for name, side in (("from", 0), ("to", 1)):
        if name in right:
            if left["date_field"] != right["date_field"] or name not in left:
                return False
            a, b = (date_span(str(query[name]))[side] for query in (left, right))
            if (name == "from" and a < b) or (name == "to" and a > b):
                return False
    return True


def clause_bounds(parent, child, blockers):
    """Prove only what follows from parent predicates and recorded witnesses."""
    remaining = set()
    known = implies(parent, child)
    terms = lambda values: frozenset(normalized(term) for term in values)
    failed = {terms(b["alternatives"]): b for b in blockers if "alternatives" in b}
    passed = [terms(g) for g in parent["all"] if terms(g) not in failed]
    fields = set(child["fields"])
    for group in map(terms, child["all"]):
        if any(other <= group for other in passed) and set(parent["fields"]) <= fields:
            continue
        if any(set(witnesses) & group for item in failed.values()
               for field, witnesses in item["other_field_matches"].items() if field in fields):
            continue
        # Parent checked these particular terms across every field.
        blocker = next((item for excluded, item in failed.items() if group <= excluded), None)
        if blocker:
            remaining.add(blocker["code"])
        known = False
    for item in blockers:
        if "exclude_term" in item:
            if (normalized(item["exclude_term"]) in terms(child["none"])
                    and fields.intersection(item["field_values"])):
                remaining.add("query_terms")
        if "field" in item and ("from" in child or "to" in child):
            if child["date_field"] != item["field"]:
                known = False
                continue
            date = date_span(item["value"] or "")
            if (not date or ("from" in child and date[0] < date_span(str(child["from"]))[0])
                    or ("to" in child and date[1] > date_span(str(child["to"]))[1])):
                remaining.add(item["code"])
    return sorted(remaining), known


def diagnose(observed, proposed, targets):
    """Bound rank for known blocked rows only. Opaque plans stay untested."""
    parent = observed["ledger"]["operation"]
    child = query_shape(proposed)
    rank_evidence, certain, possible = [], [], []
    if (parent["mode"] != "filter" or child["mode"] != "filter" or
            parent["source"] != child["source"] or not observed["diagnostics"]):
        return [], list(targets), []
    expands, narrows = implies(parent, child), implies(child, parent)
    limit = child.get("limit")
    for ref_id in targets:
        observations = []
        for location, position, before, blockers in observed["diagnostics"].get(ref_id, []):
            remaining, known = clause_bounds(parent, child, blockers)
            entry = {"location": location, "source_position": position, "matching_predecessors": before}
            if remaining:
                entry.update(verdict="clause_blocked", remaining=remaining)
            else:
                # If P => Q, all P predecessors still match Q. If Q => P,
                # Q can have at most that many predecessors. No other row is searched.
                lo = before + 1 if expands else 1
                hi = before + 1 if narrows else position
                verdict = ("limit_blocked" if limit and lo > limit else
                           "clause_uncertain" if not known else
                           "rank_uncertain" if limit and hi > limit else "within_bound")
                entry.update(verdict=verdict, rank_bounds=[lo, hi], limit=limit)
            observations.append(entry)
        if observations:
            rank_evidence.append({"ref_id": ref_id, "checks": observations})
        verdicts = {entry["verdict"] for entry in observations}
        if "within_bound" in verdicts:
            certain.append(ref_id)
        elif verdicts.intersection({"rank_uncertain", "clause_uncertain"}) or not observations:
            # Includes retries on a timeout: lack of per-row blockers is inconclusive.
            possible.append(ref_id)
    return certain, possible, rank_evidence


def required_chain(pending, all_specs):
    """Do not spend an available slot ahead of a required query's prerequisite."""
    chain = set()
    for item in pending:
        if item.get("required"):
            while item["phase"] == "supplement" and item["id"] not in chain:
                chain.add(item["id"])
                if not item.get("parent"):
                    break
                item = all_specs[item["parent"]]
    return chain


def select(audit, pending, omissions, policy):
    required = required_chain(pending, audit.run_specs)
    eligible, entries = [], []
    for spec in pending:
        parent = spec.get("parent")
        if parent and parent not in audit.executions:
            continue
        mandatory = spec["id"] in required
        if policy == "targeted" and not mandatory:
            if spec.get("seeds") == "parent_new_hits" and not audit.observed_seeds(spec):
                audit.rejected_plans.append({"id": spec["id"], "reason": "no_confirmed_parent_seeds"})
                continue
            signature = query_signature(spec, audit.observed_seeds(spec))
            if any(done["operation_signature"] == signature and done["ledger"]["status"] in {"ok", "empty"}
                   for done in audit.executions.values()):
                audit.rejected_plans.append({"id": spec["id"], "reason": "duplicate_operation"})
                continue
        codes = set(spec.get("repairs", []))
        targets = spec.get("target_refs")
        predicted = [item["ref_id"] for item in omissions if (targets is None or item["ref_id"] in targets)
                     and any(finding["run_id"] == parent and finding["code"] in codes and
                             finding["strength"] != "reference_metadata_only" for finding in item["findings"])]
        if policy == "declared":
            return spec, predicted
        certain, possible, rows = [], predicted, []
        if predicted and parent:
            certain, possible, rows = diagnose(audit.executions[parent], spec, predicted)
        supported = sorted(certain + possible)
        cap = spec.get("limit") or len(supported)
        potential = min(cap, len(supported))
        record = {"round": len(audit.rounds) + 1, "id": spec["id"], "parent": parent,
                  "required_chain": mandatory, "predicted_from_causes": predicted, "within_bound": certain,
                  "untested_or_uncertain": possible, "capacity_bound": potential, "checks": rows,
                  "reason": ("required_or_prerequisite" if mandatory else "plausible" if supported else
                             "still_blocked" if predicted else "no_matching_omission")}
        entries.append(record)
        if mandatory or supported:
            # Prefer verified local opportunities. No numerical gain is credited here.
            eligible.append(((mandatory, len(certain), potential), spec, supported))
    choice = max(eligible, key=lambda entry: entry[0]) if eligible else None
    for entry in entries:
        entry["selected"] = bool(choice and choice[1]["id"] == entry["id"])
    audit.plan_evidence.extend(entries)
    return choice[1:] if choice else (None, [])
