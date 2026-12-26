"""Replay searches and citation steps over supplied, retained evidence."""

from collections import defaultdict

from evidence import date_span, fingerprint, identifier, normalized, phrase_in, plain
from identity import cluster


TEXT_FIELDS = ("title", "abstract", "keywords", "venue", "authors")
DATE_FIELDS = ("published", "online", "print", "indexed", "imported")
FAILURES = {"failed", "timeout", "permission_denied", "missing", "partial"}
CAUSES = {"field_restriction", "query_terms", "time_window", "source_snapshot_gap", "identifier_conflict",
          "identifier_anomaly", "access_or_execution", "insufficient_metadata", "result_limit", "graph_gap", "unresolved"}
CAUSES.update({"import_boundary", "mapping_error", "material_unavailable", "reference_reuse", "publication_version"})


def endpoint(value):
    value = plain(value)
    namespace, sep, body = value.partition(":")
    if not sep:
        return ""
    parsed = plain(body) if namespace == "rec" else identifier(namespace, body)
    return f"{namespace}:{parsed}" if parsed else ""


def row_endpoints(row):
    keys = {f"{namespace}:{value}" for namespace, value in row["ids"].items()}
    if row["record_id"]:
        keys.add(f"rec:{row['record_id']}")
    return keys


def query_shape(spec):
    names = ("source", "mode", "query", "fields", "all", "none", "from", "to", "date_field", "limit", "match_all",
             "keys", "titles", "direction", "seeds", "pages")
    shape = {key: spec[key] for key in names if key in spec}
    shape.setdefault("mode", "retained")
    if shape["mode"] == "filter":
        shape.setdefault("fields", ["title"])
        shape.setdefault("date_field", "published")
        shape.setdefault("all", [])
        shape.setdefault("none", [])
    return shape


def query_delta(before, after):
    return {name: {"before": before.get(name), "after": after.get(name)}
            for name in sorted(before.keys() | after.keys()) if before.get(name) != after.get(name)}


def query_signature(spec, observed_seeds=None):
    shape = query_shape(spec)
    if shape["mode"] != "retained":
        shape.pop("query", None)
    else:
        # An unselected response is not evidence. Do not inspect its records.
        shape["pages"] = [{k: page[k] for k in ("path", "at", "locator", "page") if k in page}
                          for page in shape.get("pages", [])]
    canonicalizers = {"none": normalized, "titles": normalized, "seeds": endpoint, "keys": endpoint}
    for key in ("fields", "none", "seeds", "keys", "titles"):
        if isinstance(shape.get(key), list):
            canon = canonicalizers.get(key, str)
            shape[key] = sorted({canon(value) for value in shape[key]})
    if "all" in shape:
        shape["all"] = sorted({tuple(sorted({normalized(value) for value in group})) for group in shape["all"]})
    if shape["mode"] == "citations" and isinstance(shape.get("seeds"), str):
        if observed_seeds is not None:
            shape["seeds"] = sorted(observed_seeds)
        elif shape["seeds"] == "parent_new_hits":
            shape["seed_parent"] = spec.get("parent")
    return fingerprint(shape)


def valid_groups(groups):
    return (isinstance(groups, list) and all(isinstance(group, list) and group and
            all(isinstance(term, str) and normalized(term) for term in group) for group in groups))


def validate_query(spec):
    shape = query_shape(spec)
    if not isinstance(spec.get("query"), str) or not spec["query"].strip():
        raise ValueError(f"{spec['id']}: exact query text or local operation description required")
    if spec.get("status", "ok") not in FAILURES | {"ok"}:
        raise ValueError(f"{spec['id']}: unknown query status")
    if not isinstance(spec.get("complete", False), bool):
        raise ValueError(f"{spec['id']}: query completion must be a boolean")
    if shape["mode"] not in {"filter", "retained", "lookup", "citations"}:
        raise ValueError(f"{spec['id']}: unknown replay mode")
    if shape["mode"] == "retained" and not isinstance(spec.get("pages", []), list):
        raise ValueError(f"{spec['id']}: retained pages must be a list")
    if "diagnostic_filter" in spec:
        probe = spec["diagnostic_filter"]
        if shape["mode"] != "retained" or not isinstance(probe, dict) or "diagnostic_filter" in probe:
            raise ValueError(f"{spec['id']}: diagnostic_filter requires a retained query and local clause descriptor")
        validate_query({**probe, "mode": "filter", "query": spec["query"], "id": spec["id"]})
    if spec.get("completion_boundary", "retained_scope") not in {"retained_scope", "all_results"}:
        raise ValueError(f"{spec['id']}: invalid completion boundary")
    if shape["mode"] == "filter":
        if not isinstance(shape["fields"], list) or not shape["fields"] or any(field not in TEXT_FIELDS for field in shape["fields"]):
            raise ValueError(f"{spec['id']}: invalid search fields")
        if shape["date_field"] not in DATE_FIELDS:
            raise ValueError(f"{spec['id']}: invalid date field")
        if not valid_groups(shape["all"]) or not valid_groups([[term] for term in shape["none"]] if isinstance(shape["none"], list) else None):
            raise ValueError(f"{spec['id']}: invalid term groups")
        if type(shape.get("match_all", False)) is not bool:
            raise ValueError(f"{spec['id']}: match_all must be a boolean")
        if not shape["all"] and not shape["none"] and "from" not in shape and "to" not in shape and not shape.get("match_all"):
            raise ValueError(f"{spec['id']}: empty filter requires explicit match_all for catalog inventory")
        bounds = {name: date_span(plain(shape[name])) for name in ("from", "to") if name in shape}
        if not all(bounds.values()) or ("from" in bounds and "to" in bounds and bounds["from"][0] > bounds["to"][1]):
            raise ValueError(f"{spec['id']}: invalid date window")
    if shape["mode"] == "lookup":
        keys, titles = shape.get("keys", []), shape.get("titles", [])
        if not isinstance(keys, list) or not isinstance(titles, list) or not (keys or titles):
            raise ValueError(f"{spec['id']}: lookup needs keys or titles")
        if any(not endpoint(key) for key in keys) or any(not normalized(title) for title in titles):
            raise ValueError(f"{spec['id']}: invalid lookup key or title")
    if shape["mode"] == "citations":
        seeds = shape.get("seeds")
        if shape.get("direction") not in {"backward", "forward"}:
            raise ValueError(f"{spec['id']}: specify cited or citing direction")
        if seeds == "parent_new_hits" and (spec.get("phase") != "supplement" or not spec.get("parent")):
            raise ValueError(f"{spec['id']}: parent_new_hits needs a parent query and supplement phase")
        if seeds not in ("baseline_hits", "parent_new_hits") and (not isinstance(seeds, list) or not seeds or any(not endpoint(key) for key in seeds)):
            raise ValueError(f"{spec['id']}: supply retained citation seeds")
    limit = shape.get("limit")
    if limit is not None and (type(limit) is not int or limit < 1 or shape["mode"] == "retained"):
        raise ValueError(f"{spec['id']}: invalid local result limit")


def evaluate_filter(row, shape):
    fields = {key: normalized(row[key]) for key in TEXT_FIELDS}
    selected = shape["fields"]
    checks = []
    for alternatives in shape["all"]:
        terms = [normalized(term) for term in alternatives]
        found = {key: [term for term in terms if phrase_in(term, value)] for key, value in fields.items()}
        if any(found[key] for key in selected):
            continue
        other_fields = {key: found[key] for key in TEXT_FIELDS if key not in selected and found[key]}
        if other_fields:
            code = "field_restriction"
        elif not all(fields[key] for key in selected):
            code = "insufficient_metadata"
        else:
            code = "query_terms"
        checks.append({"code": code, "alternatives": alternatives, "searched_fields": selected,
                       "field_values": {key: row[key] for key in selected}, "other_field_matches": other_fields})
    for text in shape["none"]:
        matches = [key for key in selected if phrase_in(normalized(text), fields[key])]
        if matches:
            checks.append({"code": "query_terms", "exclude_term": text, "field_values": {key: row[key] for key in matches}})
    if "from" not in shape and "to" not in shape:
        return checks
    field = shape["date_field"]
    actual = row["dates"].get(field, "")
    span = date_span(actual)
    start = date_span(plain(shape["from"]))[0] if "from" in shape else None
    end = date_span(plain(shape["to"]))[1] if "to" in shape else None
    facts = {"field": field, "value": actual or None, "from": shape.get("from"), "to": shape.get("to")}
    if span is None:
        checks.append({"code": "insufficient_metadata", **facts})
    elif (start and span[1] < start) or (end and span[0] > end):
        checks.append({"code": "import_boundary" if field == "imported" else "time_window", **facts})
    elif (start and span[0] < start) or (end and span[1] > end):
        checks.append({"code": "insufficient_metadata", "issue": "date precision overlaps window boundary", **facts})
    return checks


class Replay:
    def __init__(self, store, source_specs, graph_spec, matcher, reference_coordinates=()):
        self.store, self.matcher = store, matcher
        self.reference_coordinates = set(reference_coordinates)
        self.sources = {}
        for spec in source_specs:
            source_id = spec["id"]
            status = spec.get("status", "ok")
            rows, errors = store.pages(spec.get("pages", []), source_id)
            rows = self.exclude_reference_rows(rows, errors)
            if status == "ok" and errors:
                status = "partial"
            closed = status == "ok" and spec.get("complete") is True and (bool(spec.get("pages")) or spec.get("closed_empty") is True)
            aligned = defaultdict(list)
            for row in rows:
                for match in matcher.evaluate(row):
                    if match["state"] != "rejected":
                        aligned[match["ref_id"]].append((row, match))
            self.sources[source_id] = {"id": source_id, "status": status, "complete": closed, "rows": rows,
                                       "issues": errors, "aligned": aligned, "locator": spec["locator"],
                                       "scope": spec.get("scope", "retained source slice"), "captured_at": spec.get("captured_at"),
                                       "access_detail": spec.get("detail"), "endpoint": spec.get("endpoint")}
        self.graph = self.load_graph(graph_spec)

    def exclude_reference_rows(self, rows, issues):
        kept = []
        for row in rows:
            if row["locator"] in self.reference_coordinates:
                issues.append({"location": row["locator"], "issue": "same evidence row assigned to reference and retrieval roles",
                               "kind": "reference_reuse"})
            else:
                kept.append(row)
        return kept

    def load_graph(self, spec):
        if not isinstance(spec, dict):
            return {"edges": [], "unresolved_references": [], "issues": [{"location": "manifest.json#/graph", "issue": "invalid graph descriptor"}],
                    "complete": False, "locator": "manifest.json#/graph"}
        pages = spec.get("pages", [])
        if isinstance(pages, list):
            rows, errors = self.store.pages(pages, "graph", normalize=False)
        else:
            rows, errors = [], [{"location": "manifest.json#/graph/pages", "issue": "graph pages must be a list"}]
        edges, unresolved = [], []
        for row in rows:
            citing, cited = endpoint(row.get("citing")), endpoint(row.get("cited"))
            if not citing or not cited or citing == cited:
                errors.append({"location": row["row_locator"], "issue": "invalid directed citation endpoint"})
                continue
            edges.append({"citing": citing, "cited": cited, "locator": row["row_locator"], "origin_locator": row.get("locator")})
        for source_id in spec.get("crossref_sources", []):
            if not isinstance(source_id, str) or source_id not in self.sources:
                errors.append({"location": spec.get("locator", "manifest.json#/graph"), "issue": "unknown graph source"})
                continue
            for row in self.sources[source_id]["rows"]:
                if not row["ids"].get("doi"):
                    continue
                for reference in row["references"]:
                    citing = f"doi:{row['ids']['doi']}"
                    location = f"{row['locator']}/reference/{reference['index']}"
                    if not reference["target"]:
                        unresolved.append({"citing": citing, "locator": location, "label": reference["label"]})
                    elif citing != reference["target"]:
                        edges.append({"citing": citing, "cited": reference["target"],
                                      "locator": location})
        complete = spec.get("complete") is True and bool(spec.get("locator")) and not errors
        return {"edges": edges, "unresolved_references": unresolved, "issues": errors,
                "complete": complete, "locator": spec.get("locator")}

    def citations(self, shape, rows, observed_seeds):
        seeds = observed_seeds if isinstance(shape["seeds"], str) else {endpoint(seed) for seed in shape["seeds"]}
        seed_key, target_key = ("citing", "cited") if shape["direction"] == "backward" else ("cited", "citing")
        by_target = defaultdict(list)
        for edge in self.graph["edges"]:
            if edge[seed_key] in seeds:
                by_target[edge[target_key]].append(edge)
        paths, hits, found = {}, [], set()
        rows_by_endpoint = defaultdict(list)
        for row in rows:
            for key in row_endpoints(row) & by_target.keys():
                rows_by_endpoint[key].append(row)
        ambiguous = {}
        for key, candidates in rows_by_endpoint.items():
            groups, conflicts = cluster(candidates)
            if len(groups) > 1 or conflicts:
                ambiguous[key] = {"edges": by_target[key], "locations": [row["locator"] for row in candidates]}
        for row in rows:
            keys = (row_endpoints(row) & by_target.keys()) - ambiguous.keys()
            if keys:
                found.update(keys)
                hits.append(row)
                paths[row["locator"]] = [edge for key in sorted(keys) for edge in by_target[key]]
        missing = {key: by_target[key] for key in sorted(by_target.keys() - found - ambiguous.keys())}
        unresolved = [item for item in self.graph["unresolved_references"] if shape["direction"] == "forward" or item["citing"] in seeds]
        return hits, {"direction": shape["direction"], "seeds": sorted(seeds), "paths": paths,
                      "unresolved_endpoints": missing, "ambiguous_endpoints": ambiguous, "unresolved_references": unresolved}

    def execute(self, spec, baseline_seeds):
        shape = query_shape(spec)
        source = self.sources[spec["source"]]
        mode = shape["mode"]
        status = spec.get("status", "ok")
        checks, graph, page_details, truncated = {}, None, [], 0
        # Keep only the parent scan's order and prefix counts for diagnosis.
        prefix = {}
        if mode == "retained":
            pages = spec.get("pages", [])
            rows, errors = self.store.pages(pages, source["id"])
            rows = self.exclude_reference_rows(rows, errors)
            page_details = self.store.page_details(pages)
            reported = {item["reported_total"] for item in page_details if type(item.get("reported_total")) is int}
            numbered = [item["page"] for item in page_details if item["page"] is not None]
            if numbered and spec.get("completion_boundary") == "all_results" and numbered != list(range(1, len(pages) + 1)):
                errors.append({"location": spec.get("locator"), "issue": "declared page sequence must start at 1 and be consecutive"})
            if spec.get("completion_boundary") == "all_results" and (len(reported) > 1 or (reported and max(reported) != len(rows))):
                errors.append({"location": spec.get("locator"), "issue": "recorded pages do not account for the source result total"})
            if spec.get("completion_boundary") == "all_results" and page_details and page_details[-1].get("next_page_token_present") and not reported:
                errors.append({"location": page_details[-1]["locator"], "issue": "unresolved pagination with a continuation token and no result total"})
            if not pages and status == "ok":
                errors.append({"location": spec.get("locator"), "issue": "retained result page missing"})
            complete = spec.get("complete") is True and not errors
            keys = ["path", "at", "locator", "format", "singleton", "page", "fields"]
            shape = {**shape, "pages": [{k: page[k] for k in keys if k in page} for page in pages]}
        else:
            rows = source["rows"] if status in {"ok", "partial"} and source["status"] in {"ok", "partial"} else []
            errors = list(source["issues"])
            complete = source["complete"]
            if status == "ok":
                status = source["status"]
            if not rows and not complete and not errors:
                errors.append({"location": source["locator"], "issue": "local search catalog unavailable or incomplete"})
            if mode == "filter":
                selected = []
                for position, row in enumerate(rows, 1):
                    prefix[row["locator"]] = (position, len(selected))
                    blockers = evaluate_filter(row, shape)
                    if blockers:
                        checks[row["locator"]] = blockers
                    else:
                        selected.append(row)
                rows = selected
            elif mode == "lookup":
                keys = {endpoint(key) for key in shape.get("keys", [])}
                titles = {normalized(title) for title in shape.get("titles", [])}
                rows = [row for row in rows if row_endpoints(row) & keys or normalized(row["title"]) in titles]
            else:
                rows, graph = self.citations(shape, rows, baseline_seeds)
                complete = (complete and self.graph["complete"] and bool(graph["seeds"]) and
                            not graph["unresolved_endpoints"] and not graph["ambiguous_endpoints"] and not graph["unresolved_references"])
                errors.extend(self.graph["issues"])
            if shape.get("limit") and len(rows) > shape["limit"]:
                dropped = rows[shape["limit"]:]
                truncated = len(dropped)
                for rank, row in enumerate(dropped, shape["limit"] + 1):
                    checks[row["locator"]] = [{"code": "result_limit", "limit": shape["limit"], "match_rank": rank,
                                               "order": "local input order before deduplication"}]
                rows = rows[:shape["limit"]]
                if graph:
                    graph["paths_beyond_limit"] = {row["locator"]: graph["paths"].pop(row["locator"], []) for row in dropped}
                if spec.get("completion_boundary") == "all_results":
                    complete = False
        if status == "ok" and (errors or not complete):
            status = "partial"
        if status == "ok" and not rows:
            status = "empty"
        ledger = {"id": spec["id"], "phase": spec["phase"], "parent": spec.get("parent"), "operation": shape,
                  "status": status, "complete": status in {"ok", "empty"}, "evidence_locator": spec.get("locator") or source["locator"],
                  "captured_at": spec.get("captured_at", source["captured_at"]), "detail": spec.get("detail"),
                  "source_scope": source["scope"], "source_endpoint": source["endpoint"], "issues": errors, "row_count": len(rows),
                  "row_locations": [row["locator"] for row in rows], "graph": graph, "retained_pages": page_details,
                  "truncated_rows": truncated,
                  "completion_boundary": spec.get("completion_boundary", "retained_scope")}
        return {"ledger": ledger, "rows": rows, "blockers": checks, "prefix": prefix}
