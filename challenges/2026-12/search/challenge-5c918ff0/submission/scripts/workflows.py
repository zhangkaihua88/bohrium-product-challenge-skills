"""Replay query, retained reference and local collection workflows."""

import json
from collections import defaultdict, deque
from urllib.parse import parse_qsl, urlsplit, urlunsplit

from identity import merge_fields, pointer, signature
from sources import get, read_rows, search_key, value_at


USABLE = {"captured", "observed_empty", "partial"}
PAGINATION_KEYS = {"page", "pageno", "page_no", "page-number", "offset", "start", "start-index", "skip",
                   "rows", "per_page", "page_size", "pagesize", "cursor", "cursormark", "nextcursormark"}


def request_scope(request):
    """Stored request parameters with pagination-only controls removed."""
    if not isinstance(request, dict):
        return request
    scope = {key: value for key, value in request.items() if key not in {"url", "endpoint", "params"}}
    params = request.get("params")
    parts = [params] if isinstance(params, dict) else []
    endpoint = request.get("endpoint")
    if isinstance(url := request.get("url"), str):
        try:
            parsed = urlsplit(url)
            url_params = defaultdict(list)
            for key, value in parse_qsl(parsed.query, keep_blank_values=True):
                url_params[key].append(value)
            parts.append({key: items[0] if len(items) == 1 else items for key, items in url_params.items()})
            address = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
            endpoint = endpoint or address
            if endpoint != address:
                scope["observed_url_endpoint"] = address
        except ValueError:
            scope["url"] = url
    if endpoint:
        scope["endpoint"] = endpoint
    for part in parts:
        for key, value in part.items():
            if key.casefold() in PAGINATION_KEYS:
                continue
            if key in scope and scope[key] != value:
                scope.setdefault("parameter_disagreements", []).append({"key": key, "value": value})
            else:
                scope[key] = value
    scope = {key: value for key, value in scope.items() if key.casefold() not in PAGINATION_KEYS}
    return scope


def page_groups(batches):
    """Group equivalent recorded parameters, preserving different known endpoints."""
    by_parameters = defaultdict(list)
    for batch in batches:
        request = request_scope(batch.get("request"))
        if isinstance(request, dict):
            endpoint = request.get("endpoint")
            parameters = {key: value for key, value in request.items() if key != "endpoint"}
        else:
            endpoint, parameters = None, request
        key = json.dumps(parameters, sort_keys=True, ensure_ascii=False) if parameters else f"batch:{batch['id']}"
        by_parameters[key].append((batch, endpoint))
    for key, pages in by_parameters.items():
        endpoints = {endpoint for _, endpoint in pages if isinstance(endpoint, str)}
        if len(endpoints) <= 1:
            yield key, [batch for batch, _ in pages]
        else:
            by_endpoint = defaultdict(list)
            for batch, endpoint in pages:
                by_endpoint[endpoint if isinstance(endpoint, str) else None].append(batch)
            for endpoint, grouped in by_endpoint.items():
                yield json.dumps([key, endpoint], ensure_ascii=False), grouped


def term_matches(text, term):
    if isinstance(text, list):
        text = " ".join(str(item) for item in text)
    key = f" {search_key(text)} "
    target = search_key(term)
    return bool(target and (f" {target} " in key
                            or (any("\u3400" <= ch <= "\u9fff" for ch in target) and target in key)))


def present_observations(rows, field):
    return [(row, item) for row in rows for item in row["observations"].get(field, [])
            if item["state"] == "present"]


def observation_anchor(row, field, item, term=None):
    anchor = {"field": field, "occurrence": row["id"], "batch": row["batch"], "source": row["source"],
              "file": row["file"], "locator": row["locator"], "pointer": item["pointer"],
              "quote": item.get("raw"), "value": item.get("value")}
    if term is not None:
        anchor["term"] = term
    return anchor


def edition_terms(rows, fields, terms):
    """Collect matching field observations across all rows of one edition."""
    hits, missing = [], []
    for field in fields:
        present = present_observations(rows, field)
        if not present:
            missing.append(field)
            continue
        for row, item in present:
            for term in terms:
                if term_matches(item.get("value"), term):
                    anchor = observation_anchor(row, field, item, term)
                    anchor["alternatives"] = [
                        {"occurrence": other_row["id"], "file": other_row["file"],
                         "locator": other_row["locator"], "pointer": other_item["pointer"],
                         "quote": other_item.get("raw"), "value": other_item.get("value")}
                        for other_row, other_item in present
                        if not (other_row is row and other_item is item)]
                    hits.append(anchor)
    return hits, missing


def edition_types(rows, types):
    eligible = {search_key(label) for label in types}
    hits, observed = [], []
    for row in rows:
        for item in row["observations"].get("type", []):
            if item["state"] != "present":
                continue
            values = item["value"] if isinstance(item["value"], list) else [item["value"]]
            keys = [search_key(value) for value in values]
            observed.extend(keys)
            if any(key in eligible for key in keys):
                hits.append(observation_anchor(row, "type", item))
    return hits, ([] if observed else ["type"]), sorted(set(observed))


def edition_years(rows):
    return [observation_anchor(row, "year", item) for row, item in present_observations(rows, "year")]


def local_test_edition(rows, spec):
    """Evaluate one resolved edition using only its selected in-scope rows."""
    fields = spec.get("fields", ["title", "abstract"])
    groups, exclude, types = spec.get("all", []), spec.get("exclude", []), spec.get("types", [])
    states, evidence, date_evidence, type_evidence, hard = [], [], [], [], []
    for group in groups:
        hits, missing = edition_terms(rows, fields, group)
        if hits:
            evidence.extend(hits)
        states.append(("match" if hits else "unknown" if missing else "no_match",
                       {"any_of": group, "missing": missing}))
    if exclude:
        hits, missing = edition_terms(rows, fields, exclude)
        evidence.extend(hits)
        state = "no_match" if hits else "unknown" if missing else "match"
        states.append((state, {"exclude": exclude, "missing": missing}))
        if hits:
            hard.append({"exclude": exclude})
    if types:
        hits, missing, observed = edition_types(rows, types)
        type_evidence.extend(hits)
        state = "match" if hits else "unknown" if missing else "no_match"
        states.append((state, {"types": types, "observed_types": observed, "missing": missing}))
        if state == "no_match":
            hard.append({"types": types, "observed_types": observed})
    years = edition_years(rows)
    date_evidence.extend(years)
    if "from_year" in spec or "to_year" in spec:
        lower, upper = spec.get("from_year"), spec.get("to_year")
        hits = [item for item in years if (lower is None or item["value"] >= lower)
                and (upper is None or item["value"] <= upper)]
        states.append(("match" if hits else "no_match" if years else "unknown",
                       {"from_year": lower, "to_year": upper, "evidence": years}))
    state = next((value for value in ("no_match", "unknown") if any(item[0] == value for item in states)), "match")
    return {"state": state, "matched_terms": evidence, "date_evidence": date_evidence,
            "type_evidence": type_evidence, "conditions": [reason | {"state": key} for key, reason in states],
            "hard_exclusion": bool(hard), "hard_exclusion_reasons": hard}


def captured_source_stats(scope, rows_by_batch, membership):
    """Per-source retained evidence for one captured query, without global claims."""
    by_source = defaultdict(list)
    for batch in scope:
        by_source[batch.get("source") or batch.get("source_label") or batch["id"]].append(batch)
    stats = []
    for source, items in by_source.items():
        group_stats, source_occurrences, source_editions = [], set(), set()
        for key, pages in page_groups(items):
            occurrences, editions, totals, page_states = set(), set(), set(), {}
            for batch in pages:
                page_states[batch["id"]] = batch["state"]
                for row in rows_by_batch.get(batch["id"], []):
                    occurrences.add(row["id"])
                    source_occurrences.add(row["id"])
                    work = membership.get(row["id"])
                    if work:
                        editions.add(work)
                        source_editions.add(work)
                pagination = batch.get("pagination") if isinstance(batch.get("pagination"), dict) else {}
                total = pagination.get("reported_total")
                if type(total) is int and total >= 0:
                    totals.add(total)
            known_rows = bool(occurrences) or any(batch["state"] == "observed_empty" for batch in pages)
            group_stats.append({
                "request": request_scope(pages[0].get("request")), "request_key": key,
                "retained_rows": len(occurrences) if known_rows else None,
                "reported_total": next(iter(totals)) if len(totals) == 1 else None,
                "observed_totals": sorted(totals),
                "edition_ids": sorted(editions), "states": page_states, "page_count": len(pages),
                "batch_receipts": [{field: batch.get(field) for field in
                                    ("id", "source_label", "source", "file", "request", "request_evidence",
                                     "pagination", "state", "retained_rows")}
                                   for batch in pages]})
        states = {batch["state"] for batch in items}
        status = ("failed" if not states & USABLE else "partial"
                  if states - {"captured", "observed_empty"} else "captured")
        state = next(iter(states)) if len(states) == 1 else status
        stats.append({
            "source": items[0].get("source_label") or source, "provider": source, "status": status, "state": state,
            "retained_rows": len(source_occurrences) if any(group["retained_rows"] is not None for group in group_stats) else None,
            "reported_total": group_stats[0]["reported_total"] if len(group_stats) == 1 else None,
            "unique_editions": len(source_editions), "edition_ids": sorted(source_editions),
            "states": {batch["id"]: batch["state"] for batch in items},
            "request_groups": group_stats,
            "batch_receipts": [{field: batch.get(field) for field in
                                ("id", "source_label", "source", "file", "request", "request_evidence",
                                 "pagination", "state", "retained_rows", "reason")}
                               for batch in items]})
    return stats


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
    if spec.get("types"):
        eligible = {search_key(label) for label in spec["types"]}
        observations = [item for item in row["observations"].get("type", []) if item["state"] == "present"]
        values, type_hits = [], []
        for item in observations:
            item_values = item["value"] if isinstance(item["value"], list) else [item["value"]]
            values.extend(item_values)
            if any(search_key(value) in eligible for value in item_values):
                type_hits.append(observation_anchor(row, "type", item))
        evidence.extend(type_hits)
        states.append(("match" if type_hits else "unknown" if not values else "no_match",
                       {"types": spec["types"], "observed_types": sorted({search_key(value) for value in values}),
                        "missing": [] if values else ["type"]}))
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
            match_unit = "occurrence"
            if mode == "local":
                fields = spec.get("fields", ["title", "abstract"])
                groups, exclude = spec.get("all", []), spec.get("exclude", [])
                match_unit = spec.get("match_unit", "occurrence")
                types = spec.get("types", [])
                if not isinstance(fields, list) or not fields or any(field not in {"title", "abstract", "venue", "type"} for field in fields):
                    raise ValueError("Local query fields must be title, abstract, venue or type")
                if not isinstance(groups, list) or any(not isinstance(group, list) or not group for group in groups):
                    raise ValueError("Local query all must contain nonempty arrays of alternative terms")
                if not isinstance(exclude, list) or any(not search_key(term) for terms in [*groups, exclude] for term in terms):
                    raise ValueError("Query terms must be nonempty text")
                if match_unit not in {"occurrence", "edition"}:
                    raise ValueError("Local query match_unit must be occurrence or edition")
                if not isinstance(types, list) or any(not isinstance(label, str) or not search_key(label) for label in types):
                    raise ValueError("Local query types must be nonempty normalized publication type labels")
                if any(type(spec[bound]) is not int for bound in ("from_year", "to_year") if bound in spec):
                    raise ValueError("Date bounds must be publication years expressed as integers")
                if spec.get("from_year", 1000) > spec.get("to_year", 2999):
                    raise ValueError("The publication year bounds are reversed")
                result["predicate"] = {field: spec[field] for field in
                                       ("fields", "all", "exclude", "from_year", "to_year", "types", "match_unit")
                                       if field in spec}
                if "match_unit" in spec:
                    result["match_unit"] = match_unit
            scope_ids = [batch["id"] for batch in scope if batch["state"] in USABLE]
            hits = defaultdict(list)
            if mode == "local" and match_unit == "edition":
                selected_by_work = defaultdict(list)
                for batch_id in scope_ids:
                    for row in rows_by_batch[batch_id]:
                        work = membership.get(row["id"])
                        if work is None:
                            result["outcomes"].append({"work": None, "occurrences": [row["id"]],
                                                       "state": "unresolved_record", "issues": row["issues"]})
                        else:
                            selected_by_work[work].append(row)
                hard_exclusions = []
                for work, items in selected_by_work.items():
                    outcome = local_test_edition(items, spec)
                    occurrences = sorted(row["id"] for row in items)
                    result["outcomes"].append({"work": work, "occurrences": occurrences, **outcome})
                    if outcome["state"] == "match":
                        hits[work].extend(occurrences)
                    if outcome["hard_exclusion"]:
                        hard_exclusions.append({"work": work, "reasons": outcome["hard_exclusion_reasons"]})
                result["hard_exclusions"] = hard_exclusions
            else:
                selected = (row for batch_id in scope_ids for row in rows_by_batch[batch_id])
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
            if mode == "captured":
                captured_rows = [row for batch_id in scope_ids for row in rows_by_batch[batch_id]]
                captured_editions = {membership[row["id"]] for row in captured_rows if row["id"] in membership}
                result["source_stats"] = captured_source_stats(scope, rows_by_batch, membership)
                result["raw_occurrences"] = len(captured_rows) if captured_rows or any(
                    batch["state"] == "observed_empty" for batch in scope) else None
                result["unique_editions"] = len(captured_editions)
                result["unique_edition_ids"] = sorted(captured_editions)
                result["coverage_scope"] = "supplied_batches_only"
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
        old_order, new_order = prior["works_in_response_order"], item["works_in_response_order"]
        item["iteration"] = {"previous": spec["compare_to"], "added_hits": [work for work in new_order if work not in before],
                             "no_longer_hits": [work for work in old_order if work not in after],
                             "retained_hits": [work for work in new_order if work in before],
                             "observed_union": list(dict.fromkeys([*old_order, *new_order])), "same_batches_and_mode": same_scope,
                             "predicate_changed": item.get("predicate") != prior.get("predicate")
                             if item["mode"] == prior["mode"] == "local" else None,
                             "scope": "observed_hits_only", "interpretation": "observed_unions_not_absence_or_novelty",
                             "states": [prior["state"], item["state"]]}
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
            non_citation = [edge for edge in edges if edge["graph"] in graph_status and not edge["is_citation"]]
            sides = ("backward", "forward") if direction == "both" else (direction,)
            by_direction, unresolved, shortest = {}, [], {}
            for side in sides:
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
            paths_by_seed, unresolved_by_seed = {}, {}
            for index, seed in enumerate(seeds):
                seed_key = seed["work"] or f"unresolved:{index}"
                while seed_key in paths_by_seed:
                    seed_key += "#"
                per_direction, per_unresolved, per_shortest = {}, [], {}
                for side in sides:
                    found, gaps = walk_direction([seed], selected_edges, side, depth) if seed["work"] else ([], [])
                    per_direction[side] = found
                    per_unresolved.extend(gaps)
                    for item in found:
                        work = item["work"]
                        if work not in per_shortest or item["hops"] < per_shortest[work]["hops"]:
                            per_shortest[work] = item
                seed_reached = [per_shortest[work] for work in sorted(per_shortest)]
                seed_state = ("blocked" if not seed["work"]
                              or all(value == "unavailable" for value in graph_status.values()) else "evaluated")
                if seed_state != "blocked" and (per_unresolved
                                                or any(value != "read" for value in graph_status.values())):
                    seed_state = "partial"
                paths_by_seed[seed_key] = {"seed": seed, "state": seed_state,
                                           "paths_by_direction": per_direction,
                                           "reached": seed_reached, "unresolved": per_unresolved}
                unresolved_by_seed[seed_key] = per_unresolved
            result.update(state=state, seeds=seeds, direction=direction, max_depth=depth, graph_states=graph_status,
                          reached=reached, paths_by_direction=by_direction, paths_by_seed=paths_by_seed,
                          unresolved_edges=list(dict.fromkeys(item["edge"] for item in unresolved)),
                          unresolved_edge_evidence=unresolved, unresolved_by_seed=unresolved_by_seed,
                          edge_scope="citation_edges_only",
                          non_citation_edges=sorted({edge["id"] for edge in non_citation}))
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
    unresolved, provenance, ordered = [], [], []
    scope = batch_scope(spec["batches"], batches) if "batches" in spec else []
    ids = {batch["id"] for batch in scope if batch["state"] in USABLE}
    gaps = [batch["id"] for batch in scope if batch["state"] not in {"captured", "observed_empty"}]
    for row in rows:
        if row["batch"] in ids:
            ordered.append({"work": membership.get(row["id"]), "occurrence": row["id"],
                            "file": row["file"], "locator": row["locator"], "pointer": ""})
            if work := membership.get(row["id"]):
                selected[work].append(row)
            else:
                unresolved.append({"occurrence": row["id"], "issues": row["issues"]})
    read_file = False
    if "file" in spec:
        try:
            entries, source, issues = read_rows(root, spec)
            read_file = True
            provenance.append(source)
            unresolved.extend(issues)
            for locator, entry, _ in entries:
                raw = get(entry, spec["field"]) if "field" in spec else entry
                match = resolver.resolve(raw)
                evidence = {"file": source["file"], "locator": locator, "pointer": spec.get("field", ""), **match}
                ordered.append(evidence)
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
                      "unresolved": unresolved, "observed_entries": ordered, "unavailable_or_partial_batches": gaps,
                      "observed_members": sorted(selected), "state": state}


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
            raw_before = {(type(item["input"]), item["input"]) for item in prior_state["observed_entries"]
                          if not item["work"] and type(item.get("input")) in (str, int)}
            raw_in_both = list(dict.fromkeys(item["input"] for item in current_state["observed_entries"]
                                             if not item["work"] and type(item.get("input")) in (str, int)
                                             and (type(item["input"]), item["input"]) in raw_before))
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
                          unresolved_raw_ids_observed_in_both=raw_in_both,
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
