"""Replay query, retained reference and local collection workflows."""

from collections import defaultdict, deque

from identity import merge_fields, pointer, signature
from sources import get, read_rows, search_key, value_at


USABLE = {"captured", "observed_empty", "partial"}


def batch_scope(keys, batches):
    if not isinstance(keys, list) or not keys:
        raise ValueError("Specify a nonempty list of batch ids for the evidence scope")
    if len(set(keys)) != len(keys):
        raise ValueError("Repeated batch ids in the same scope")
    return [batches[key] for key in keys]


def observed_terms(row, fields, terms):
    hits, missing = [], []
    for field in fields:
        text = value_at(row, field)
        if text is None:
            missing.append(field)
            continue
        if isinstance(text, list):
            text = " ".join(text)
        key = f" {search_key(text)} "
        for term in terms:
            target = search_key(term)
            if target and (f" {target} " in key or (any("\u3400" <= ch <= "\u9fff" for ch in target) and target in key)):
                field_observation = next(item for item in row["observations"][field] if item["state"] == "present")
                hits.append({"term": term, "field": field, "pointer": field_observation["pointer"]})
    return hits, missing


def local_test(row, spec):
    fields = spec.get("fields", ["title", "abstract"])
    groups, exclude = spec.get("all", []), spec.get("exclude", [])
    states, evidence = [], []
    for group in groups:
        hits, missing = observed_terms(row, fields, group)
        if hits:
            evidence.extend(hits)
        states.append(("match" if hits else "unknown" if missing else "no_match", {"any_of": group, "missing": missing}))
    if exclude:
        hits, missing = observed_terms(row, fields, exclude)
        evidence.extend(hits)
        states.append(("no_match" if hits else "unknown" if missing else "match", {"exclude": exclude, "missing": missing}))
    year = value_at(row, "year")
    for key, test in (("from_year", lambda bound: year >= bound), ("to_year", lambda bound: year <= bound)):
        if key in spec:
            states.append(("unknown" if year is None else "match" if test(spec[key]) else "no_match",
                           {"filter": key, "bound": spec[key], "year": year}))
    state = next((value for value in ("no_match", "unknown") if any(item[0] == value for item in states)), "match")
    return {"state": state, "matched_terms": evidence, "conditions": [reason | {"state": key} for key, reason in states]}


def queries(specs, batches, rows, membership):
    rows_by_batch = defaultdict(list)
    for row in rows:
        rows_by_batch[row["batch"]].append(row)
    results = {}
    for spec in specs:
        key = spec["id"]
        result = {"id": key, "mode": spec.get("mode"), "batches": spec.get("batches"), "hits": [], "outcomes": []}
        try:
            scope = batch_scope(spec.get("batches"), batches)
            mode = spec["mode"]
            if mode not in {"captured", "local"}:
                raise ValueError("The supported query modes are captured and local")
            if mode == "captured" and any(batch["role"] != "search" for batch in scope):
                raise ValueError("Captured searches require response batches with role=search")
            if mode == "local":
                fields = spec.get("fields", ["title", "abstract"])
                groups, exclude = spec.get("all", []), spec.get("exclude", [])
                if not isinstance(fields, list) or not fields or any(field not in {"title", "abstract", "venue", "type"} for field in fields):
                    raise ValueError("Local query fields must be title, abstract, venue or type")
                if not isinstance(groups, list) or any(not isinstance(group, list) or not group for group in groups):
                    raise ValueError("Local query all must contain nonempty arrays of alternative terms")
                if not isinstance(exclude, list) or any(not search_key(term) for terms in [*groups, exclude] for term in terms):
                    raise ValueError("Query terms must be nonempty text")
                if any(type(spec[bound]) is not int for bound in ("from_year", "to_year") if bound in spec):
                    raise ValueError("Date bounds must be publication years expressed as integers")
                if spec.get("from_year", 1000) > spec.get("to_year", 2999):
                    raise ValueError("The publication year bounds are reversed")
                result["predicate"] = {field: spec[field] for field in ("fields", "all", "exclude", "from_year", "to_year") if field in spec}
            scope_ids = [batch["id"] for batch in scope if batch["state"] in USABLE]
            selected = (row for batch_id in scope_ids for row in rows_by_batch[batch_id])
            hits = defaultdict(list)
            for row in selected:
                work = membership.get(row["id"])
                outcome = local_test(row, spec) if mode == "local" else {"state": "captured_return"}
                if work is None:
                    outcome = {"state": "unresolved_record", "issues": row["issues"]}
                result["outcomes"].append({"occurrence": row["id"], "work": work, **outcome})
                if work and outcome["state"] in {"match", "captured_return"}:
                    hits[work].append(row["id"])
            result["hits"] = [{"work": work, "occurrences": occurrences} for work, occurrences in sorted(hits.items())]
            result["works_in_response_order"] = list(hits)
            result["scope_states"] = {batch["id"]: batch["state"] for batch in scope}
            result["bounded_batches"] = [batch["id"] for batch in scope
                                         if batch.get("pagination", {}).get("more_reported_than_selected")]
            result["request_receipts"] = [{key: batch.get(key) for key in
                                           ("id", "source_label", "file", "request", "request_evidence", "pagination")}
                                          for batch in scope]
            incomplete = [batch["id"] for batch in scope if batch["state"] not in {"captured", "observed_empty"}]
            unknowns = sum(item["state"] in {"unknown", "unresolved_record"} for item in result["outcomes"])
            result["incomplete_batches"] = incomplete
            result["unresolved_outcomes"] = unknowns
            result["state"] = "blocked" if not scope_ids else "partial" if incomplete or unknowns else "evaluated"
        except (KeyError, TypeError, ValueError) as exc:
            result.update(state="blocked", error=str(exc))
        results[key] = result

    for spec in specs:
        if "compare_to" not in spec:
            continue
        item = results[spec["id"]]
        prior = results.get(spec["compare_to"])
        if prior is None or item["state"] == "blocked" or prior["state"] == "blocked":
            item["iteration"] = {"previous": spec["compare_to"], "state": "comparison_unavailable"}
            continue
        before = {hit["work"] for hit in prior["hits"]}
        after = {hit["work"] for hit in item["hits"]}
        same_scope = set(item["batches"]) == set(prior["batches"]) and item["mode"] == prior["mode"]
        item["iteration"] = {"previous": spec["compare_to"], "added_hits": sorted(after - before),
                             "no_longer_hits": sorted(before - after), "retained_hits": sorted(before & after),
                             "same_batches_and_mode": same_scope,
                             "predicate_changed": item.get("predicate") != prior.get("predicate")
                             if item["mode"] == prior["mode"] == "local" else None,
                             "scope": "observed_hits_only", "states": [prior["state"], item["state"]]}
    return results


def endpoint(row, selector):
    if isinstance(selector, dict):
        return {key: get(row, pointer) for key, pointer in selector.items()}
    return get(row, selector)


def read_graph(root, specs, resolver):
    edges, graphs = [], {}
    for spec in specs:
        key = spec["id"]
        try:
            rows, source, issues = read_rows(root, spec)
            if source.get("response_unavailable"):
                graphs[key] = source | {"state": "unavailable", "rows": None, "issues": issues}
                continue
            graphs[key] = source | {"state": "partial" if issues else "read", "rows": len(rows), "issues": issues}
            for index, (locator, row, _) in enumerate(rows, 1):
                left_path, right_path = spec.get("from", "/from"), spec.get("to", "/to")
                left, right = endpoint(row, left_path), endpoint(row, right_path)
                if "from_context" in spec:
                    left_path = {key: source["context"][name]["pointer"] for key, name in spec["from_context"].items()}
                    left = {key: source["context"][name]["value"] for key, name in spec["from_context"].items()}
                relation_path = spec.get("relation", "/relation")
                relation = get(row, relation_path)
                # A configured edge list is understood as a citation list unless it declares another relation.
                kind = search_key(relation) if relation is not None else "cites"
                reversed_edge = kind == "cited by" if "reverse" not in spec else spec["reverse"]
                origin, target = (right, left) if reversed_edge else (left, right)
                edge = {"id": f"{key}:{index}", "graph": key, "file": source["file"], "locator": locator,
                        "source_edge_id": get(row, "/edge_id", get(row, "/id")),
                        "endpoint_fields": [left_path, right_path], "from_input_context": "from_context" in spec,
                        "endpoint_values": [left, right],
                        "relation_pointer": relation_path, "observed_relation": relation, "reversed": reversed_edge,
                        "from": resolver.resolve(origin), "to": resolver.resolve(target),
                        "is_citation": kind in {"cites", "references", "citation", "cited by"}}
                edges.append(edge)
        except (OSError, KeyError, IndexError, TypeError, ValueError) as exc:
            graphs[key] = {"file": spec.get("file"), "state": "unavailable", "error": str(exc)}
    return edges, graphs


def walk_direction(seeds, edges, direction, depth):
    origin, destination = ("from", "to") if direction == "backward" else ("to", "from")
    neighbors = defaultdict(list)
    for edge in edges:
        source = edge[origin]["work"]
        if source and edge[destination]["work"] != source:
            neighbors[source].append(edge)
    seen = {seed["work"]: [] for seed in seeds if seed["work"]}
    queue = deque(sorted(seen))
    unresolved = []
    while queue:
        current = queue.popleft()
        path = seen[current]
        if len(path) >= depth:
            continue
        for edge in sorted(neighbors[current], key=lambda item: (item[destination]["work"] or "", item["id"])):
            target = edge[destination]["work"]
            anchor = {field: edge[field] for field in ("file", "locator", "source_edge_id")}
            if not target:
                unresolved.append({"edge": edge["id"], "direction": direction, "from_work": current,
                                   "endpoint": edge[destination], **anchor})
            elif target not in seen:
                seen[target] = [*path, {"edge": edge["id"], "step": direction, "from_work": current,
                                       "to_work": target, **anchor}]
                queue.append(target)
    reached = [{"work": work, "hops": len(path), "path": path} for work, path in sorted(seen.items()) if path]
    return reached, unresolved


def expand(specs, edges, graphs, resolver, query_results):
    results = []
    for spec in specs:
        result = {"id": spec["id"], "scope": "retained_graph_only"}
        try:
            direction, depth = spec.get("direction", "backward"), spec.get("depth", 1)
            if direction not in {"backward", "forward", "both"} or type(depth) is not int or depth < 0:
                raise ValueError("Expected a supported direction and nonnegative integer depth")
            graph_ids = spec.get("graphs", list(graphs))
            if not isinstance(graph_ids, list) or not graph_ids:
                raise ValueError("No retained graph was selected")
            graph_status = {key: graphs[key]["state"] for key in graph_ids}
            if not isinstance(spec.get("seeds"), list) or not spec["seeds"]:
                raise ValueError("Reference expansion needs a nonempty array of saved seed identifiers")
            seeds = [resolver.resolve(value) for value in spec["seeds"]]
            selected_edges = [edge for edge in edges if edge["graph"] in graph_status and edge["is_citation"]]
            by_direction, unresolved, shortest = {}, [], {}
            for side in ("backward", "forward") if direction == "both" else (direction,):
                found, gaps = walk_direction(seeds, selected_edges, side, depth)
                by_direction[side] = found
                unresolved.extend(gaps)
                for item in found:
                    work = item["work"]
                    if work not in shortest or item["hops"] < shortest[work]["hops"]:
                        shortest[work] = item
            reached = [shortest[work] for work in sorted(shortest)]
            state = "blocked" if not any(seed["work"] for seed in seeds) or all(s == "unavailable" for s in graph_status.values()) else "evaluated"
            if state != "blocked" and (unresolved or any(not seed["work"] for seed in seeds) or any(s != "read" for s in graph_status.values())):
                state = "partial"
            result.update(state=state, seeds=seeds, direction=direction, max_depth=depth, graph_states=graph_status,
                          reached=reached, paths_by_direction=by_direction,
                          unresolved_edges=list(dict.fromkeys(item["edge"] for item in unresolved)),
                          unresolved_edge_evidence=unresolved)
            if key := spec.get("compare_to_query"):
                query = query_results[key]
                before = {hit["work"] for hit in query["hits"]}
                result["comparison"] = {"query": key, "query_state": query["state"],
                                        "additional_in_retained_graph": sorted({item["work"] for item in reached} - before)
                                        if query["state"] != "blocked" else None}
        except (KeyError, TypeError, ValueError) as exc:
            result.update(state="blocked", error=str(exc))
        results.append(result)
    return results


def quality(rows, membership, resolver):
    claims = []
    for row in rows:
        if not (work := membership.get(row["id"])):
            continue
        for field in ("type", "publication_status", "access_status", "full_text_links"):
            for obs in row["observations"].get(field, []):
                if obs["state"] != "present":
                    continue
                values = obs["value"] if isinstance(obs["value"], list) else [obs["value"]]
                if field in {"access_status", "full_text_links", "publication_status"} or any(
                    any(term in search_key(value) for term in ("retract", "correction", "erratum", "expression of concern", "withdraw", "preprint"))
                    for value in values
                ):
                    claims.append({"work": work, "claim": field, "evidence": pointer(row, obs)})
        for assertion in row["assertions"]:
            raw = assertion["raw"]
            item = {"doi": raw.get("DOI") or raw.get("doi")} if assertion["kind"] == "update" else {"id": raw.get("id")}
            claims.append({"work": work, "claim": assertion["kind"], "target": resolver.resolve(item),
                           "update_type": raw.get("type") if assertion["kind"] == "update" else None,
                           "evidence": pointer(row, assertion)})
    return {"observed_claims": claims, "scope": "recorded_metadata_and_links", "full_text_observed": False,
            "unreported_status": "unknown"}


def collect(root, spec, batches, rows, membership, resolver):
    selected = defaultdict(list)
    unresolved, provenance, observed_entries = [], [], []
    scope = batch_scope(spec["batches"], batches) if "batches" in spec else []
    ids = {batch["id"] for batch in scope if batch["state"] in USABLE}
    gaps = [batch["id"] for batch in scope if batch["state"] not in {"captured", "observed_empty"}]
    for row in rows:
        if row["batch"] in ids:
            work = membership.get(row["id"])
            observed_entries.append({"work": work, "occurrence": row["id"], "file": row["file"],
                                     "locator": row["locator"], "pointer": "",
                                     "state": "resolved" if work else "unmatched"})
            if work:
                selected[work].append(row)
            else:
                unresolved.append({"occurrence": row["id"], "issues": row["issues"]})
    read_file = False
    if "file" in spec:
        try:
            entries, source, issues = read_rows(root, spec)
            provenance.append(source)
            unresolved.extend(issues)
            read_file = not source.get("response_unavailable")
            if not read_file:
                unresolved.append({"file": source["file"], "reason": "Membership capture unavailable",
                                   "observed_response": source.get("observed_response", {})})
            for locator, entry, _ in entries:
                raw = get(entry, spec["field"]) if "field" in spec else entry
                match = resolver.resolve(raw)
                evidence = {"file": source["file"], "locator": locator, "pointer": spec.get("field", ""), **match}
                observed_entries.append(evidence)
                if match["work"]:
                    selected.setdefault(match["work"], [])
                    provenance.append(evidence)
                else:
                    unresolved.append(evidence)
        except (OSError, KeyError, IndexError, TypeError, ValueError) as exc:
            unresolved.append({"file": spec["file"], "reason": str(exc)})
    if not scope and "file" not in spec:
        raise ValueError("Collection membership needs batches or a supplied membership file")
    state = "unavailable" if not read_file and not ids else "partial" if unresolved or gaps else "observed"
    return selected, {"batches": {batch["id"]: batch["state"] for batch in scope}, "membership_evidence": provenance,
                      "unresolved": unresolved, "unavailable_or_partial_batches": gaps,
                      "observed_members": sorted(selected), "observed_entries": observed_entries, "state": state}


def compare_imports(root, specs, batches, rows, membership, resolver, priorities):
    results = []
    for spec in specs:
        result = {"id": spec["id"], "scope": "organizer_local_collection"}
        try:
            previous, prior_state = collect(root, spec["previous"], batches, rows, membership, resolver)
            current, current_state = collect(root, spec["current"], batches, rows, membership, resolver)
            if "unavailable" in {prior_state["state"], current_state["state"]}:
                result.update(previous=prior_state, current=current_state, state="blocked",
                              reason="Membership must be observable on both sides to calculate a delta.")
                results.append(result)
                continue
            common = sorted(previous.keys() & current.keys())
            changes = []
            for work in common:
                if not previous[work] or not current[work]:
                    continue
                before, after = merge_fields(previous[work], priorities), merge_fields(current[work], priorities)
                for field in sorted(before.keys() | after.keys()):
                    left = before.get(field, {"state": "missing"})
                    right = after.get(field, {"state": "missing"})
                    if left["state"] == right["state"] == "present":
                        if signature(field, left["value"]) != signature(field, right["value"]):
                            changes.append({"work": work, "field": field, "before": left["selected"], "after": right["selected"]})
                    elif (left["state"] == "present") != (right["state"] == "present"):
                        changes.append({"work": work, "field": field, "before": left, "after": right, "kind": "availability_difference"})
            result.update(previous=prior_state, current=current_state, present_in_both=common,
                          only_observed_in_current=sorted(current.keys() - previous.keys()),
                          only_observed_in_previous=sorted(previous.keys() - current.keys()), observed_field_differences=changes,
                          state="evaluated" if prior_state["state"] == current_state["state"] == "observed" else "partial")
        except (OSError, KeyError, IndexError, TypeError, ValueError) as exc:
            result.update(state="blocked", error=str(exc))
        results.append(result)
    return results


def scalars(item):
    if isinstance(item, dict):
        for value in item.values():
            yield from scalars(value)
    elif isinstance(item, list):
        for value in item:
            yield from scalars(value)
    elif isinstance(item, str):
        yield item


def screen(specs, works, rows, membership, resolver):
    decisions, rejected = {}, []
    by_id = {row["id"]: row for row in rows}
    for item in specs:
        resolved = resolver.resolve(item.get("work"))
        try:
            work = resolved["work"]
            if not work or work in decisions:
                raise ValueError("Assessment does not identify one previously unassessed edition")
            decision, reason = item["decision"], item["reason"]
            if decision not in {"include", "exclude", "review"} or not isinstance(reason, str) or not reason.strip():
                raise ValueError("Assessment needs an allowed decision and a specific reason")
            evidence = []
            for anchor in item.get("evidence", []):
                row, field, quote = by_id[anchor["occurrence"]], anchor["field"], anchor["quote"]
                if membership.get(row["id"]) != work or not isinstance(quote, str) or not quote.strip():
                    raise ValueError("Evidence must quote a source field from the asserted edition")
                observed = next((obs for obs in row["observations"].get(field, [])
                                 if any(quote in raw for raw in scalars(obs["raw"]))), None)
                if observed is None:
                    raise ValueError("Quote is absent in the mapped source field")
                evidence.append({"field": field, "quote": quote, **pointer(row, observed)})
            if not evidence and decision != "review":
                raise ValueError("Include/exclude decisions need a verifiable source-field quote")
            priority = item.get("priority")
            if priority is not None and (type(priority) is not int or priority < 1):
                raise ValueError("Priority must be a positive integer with 1 representing the first priority")
            decisions[work] = {"work": work, "decision": decision, "reason": reason, "evidence": evidence, "priority": priority}
        except (KeyError, TypeError, ValueError) as exc:
            rejected.append({"work": item.get("work"), "resolution": resolved, "error": str(exc)})
    return {"decisions": [decisions.get(work["id"], {"work": work["id"], "decision": "unassessed"}) for work in works],
            "ranked_includes": [item["work"] for item in sorted(decisions.values(), key=lambda item: (
                item["priority"] is None, item["priority"] or 0, item["work"])) if item["decision"] == "include"],
            "rejected_assessments": rejected}
