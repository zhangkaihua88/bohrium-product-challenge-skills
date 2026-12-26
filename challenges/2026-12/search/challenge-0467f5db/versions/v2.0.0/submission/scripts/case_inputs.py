"""Bind declared case roles to the coverage manifest without inferring a corpus."""

import csv
import json
from collections import deque
from pathlib import Path

from audit import bind_case_budget
from evidence import EvidenceStore, fingerprint
from verify import case_metadata


ENVELOPES = ("case", "task", "metadata", "meta", "spec", "input", "inputs", "coverage_audit", "search_audit")
LOCATOR_KEYS = ("format", "singleton", "page", "fields")


class BindingRequired(ValueError):
    """A declared role needs evidence or an explicit mapping."""


def child(location, key):
    return location + "/" + str(key).replace("~", "~0").replace("/", "~1")


def envelopes(case):
    pending = deque([(case, "", 0)])
    while pending:
        item, at, depth = pending.popleft()
        if not isinstance(item, dict):
            continue
        yield item, at
        if depth < 4:
            pending.extend((item[key], child(at, key), depth + 1) for key in ENVELOPES if key in item)


def role(nodes, *names, default=None):
    found = [(item[name], child(at, name)) for item, at in nodes for name in names if name in item and item[name] is not None]
    if len(found) > 1 and any(value != found[0][0] for value, _ in found[1:]):
        raise BindingRequired(f"ambiguous {names[0]} declarations: {', '.join(at for _, at in found)}")
    return found[0] if found else (default, "")


def confined_path(value, root):
    if not isinstance(value, str) or not value.strip() or "://" in value:
        raise BindingRequired("expected a local evidence file path")
    if value.startswith("/input/"):
        value = value[len("/input/"):]
    return EvidenceStore(root).path(value).relative_to(Path(root).resolve()).as_posix()


def locate_pages(data, at, filename, root):
    if isinstance(data, str):
        return [{"path": confined_path(data, root)}]
    if isinstance(data, list):
        return [{"path": filename, "at": at, "format": "json"}]
    if not isinstance(data, dict):
        raise BindingRequired(f"unsupported evidence descriptor at {filename}#{at}")
    inherited_fields = data.get("field_map")
    if inherited_fields is None and isinstance(data.get("fields"), dict):
        inherited_fields = data["fields"]
    if "pages" in data:
        if not isinstance(data["pages"], list):
            raise BindingRequired(f"pages must be a list at {filename}#{at}")
        pages = [page for i, item in enumerate(data["pages"])
                 for page in locate_pages(item, child(child(at, "pages"), i), filename, root)]
    elif data.get("path") or data.get("file") or data.get("response_path"):
        path = data.get("path") or data.get("file") or data["response_path"]
        mapped = {"path": confined_path(path, root)}
        mapped.update({key: data[key] for key in LOCATOR_KEYS if key in data and (key != "fields" or isinstance(data[key], dict))})
        if "at" in data or "json_pointer" in data:
            mapped["at"] = data.get("at", data.get("json_pointer"))
        pages = [mapped]
    else:
        keys = [key for key in ("records", "rows", "edges", "members", "results") if isinstance(data.get(key), list)]
        if len(keys) > 1:
            raise BindingRequired(f"multiple record arrays at {filename}#{at}")
        pages = [{"path": filename, "at": child(at, keys[0]), "format": "json"}] if keys else []
    if inherited_fields:
        if not isinstance(inherited_fields, dict):
            raise BindingRequired(f"field_map must be an object at {filename}#{at}")
        pages = [{"fields": inherited_fields, **page} for page in pages]
    return pages


def named_descriptors(data, at, label):
    if isinstance(data, list):
        entries = [(None, item, child(at, i)) for i, item in enumerate(data)]
    elif isinstance(data, dict):
        entries = [(key, item, child(at, key)) for key, item in data.items()]
    else:
        raise BindingRequired(f"{label} must be a list or keyed object")
    if any(not isinstance(item, dict) for _, item, _ in entries):
        raise BindingRequired(f"{label} entries need explicit role descriptors")
    return entries


def reference_descriptor(reference, at, filename, root):
    spec = reference if isinstance(reference, dict) else {}
    if spec.get("independent") is False or spec.get("basis") in {"search_results", "retrieved", "hits"}:
        raise BindingRequired("reference declaration conflicts with the independence requirement")
    locations = locate_pages(reference, at, filename, root)
    if not locations:
        raise BindingRequired("the case reference declaration has no record source")
    locator = f"{filename}#{at}"
    resolved = {key: spec[key] for key in ("basis", "version", "description", "default_eligibility", "default_reason") if key in spec}
    resolved.setdefault("basis", "provided")
    resolved.setdefault("version", "case-" + fingerprint({"location": locator, "descriptor": reference})[:12])
    resolved.setdefault("description", f"Independent reference role declared at {locator}")
    if resolved.get("default_eligibility") == "include":
        resolved.setdefault("default_reason", f"Case declares default eligibility at {locator}")
    return {**resolved, "locator": locator, "pages": locations}


def query_descriptors(nodes):
    all_runs, at = role(nodes, "query_runs", "runs", "search_runs")
    if all_runs is not None:
        return [(key, item, location, None) for key, item, location in named_descriptors(all_runs, at, "queries")]
    baseline, baseline_at = role(nodes, "baseline_queries", "initial_queries", default=[])
    supplement, supplement_at = role(nodes, "supplementary_queries", "followup_queries", default=[])
    return [(key, item, location, phase) for data, pos, phase in ((baseline, baseline_at, "baseline"),
                                                                 (supplement, supplement_at, "supplement"))
            for key, item, location in named_descriptors(data, pos, "queries")]


def adapt_case(case, filename, root):
    nodes = list(envelopes(case))
    metadata = case_metadata(case)
    embedded, _ = role(nodes, "coverage_manifest")
    if embedded is not None:
        if isinstance(embedded, str):
            with (Path(root) / confined_path(embedded, root)).open(encoding="utf-8-sig") as stream:
                embedded = json.load(stream)
        bind_case_budget(embedded, metadata)
        return embedded
    if case.get("schema_version") == "coverage-audit/v1":
        bind_case_budget(case, metadata)
        return case

    reference, ref_at = role(nodes, "reference_set", "known_reference_set", "reference")
    if reference is None or (ref_at.endswith("/reference") and (not isinstance(reference, dict) or "basis" not in reference)):
        raise BindingRequired("bind the independent reference set from the actual case instruction or material")
    ref = reference_descriptor(reference, ref_at, filename, root)
    sources, src_at = role(nodes, "source_catalogs", "sources", default=[])
    source_specs = []
    for key, item, at in named_descriptors(sources, src_at, "source catalogs"):
        source_id = item.get("id") or item.get("source_id") or key
        if not source_id:
            raise BindingRequired(f"source at {filename}#{at} needs an ID")
        properties = {name: item[name] for name in ("scope", "complete", "closed_empty", "status", "detail", "endpoint", "captured_at") if name in item}
        source_specs.append({**properties, "id": source_id, "locator": f"{filename}#{at}",
                             "pages": locate_pages(item, at, filename, root)})

    runs = []
    for key, item, at, default_phase in query_descriptors(nodes):
        spec = {name: item[name] for name in ("mode", "complete", "status", "detail", "completion_boundary", "fields", "all", "none",
                                              "from", "to", "date_field", "limit", "match_all", "keys", "titles", "direction", "seeds",
                                              "captured_at", "parent", "required", "repairs", "target_refs", "diagnostic_filter") if name in item}
        phase = item.get("phase", default_phase)
        spec.update(id=item.get("id") or item.get("run_id") or item.get("query_id") or key, phase=phase,
                    source=item.get("source") or item.get("source_id"), query=item.get("query") or item.get("query_text"),
                    locator=f"{filename}#{at}")
        if spec.get("mode", "retained") == "retained":
            for name in ("responses", "response"):
                if name in item:
                    data = item[name]
                    position = child(at, name)
                    if isinstance(data, list) and data and all(isinstance(value, str) or (
                            isinstance(value, dict) and any(key in value for key in ("path", "file", "response_path"))) for value in data):
                        spec["pages"] = [page for i, value in enumerate(data)
                                         for page in locate_pages(value, child(position, i), filename, root)]
                    else:
                        spec["pages"] = locate_pages(data, position, filename, root)
                    break
            else:
                spec["pages"] = locate_pages(item, at, filename, root)
            if spec["source"] and not any(source["id"] == spec["source"] for source in source_specs):
                source_specs.append({"id": spec["source"], "locator": spec["locator"], "scope": "retained query response only"})
        runs.append(spec)
    if not any(run["phase"] == "baseline" for run in runs):
        raise BindingRequired("bind at least one actual baseline query or retained query result")

    scope, _ = role(nodes, "scope")
    if isinstance(scope, str):
        scope = {"question": scope}
    if not isinstance(scope, dict) or not scope.get("question"):
        question, _ = role(nodes, "research_question", "question")
        if not question:
            raise BindingRequired("bind the research question and its actual limits")
        scope = {**(scope if isinstance(scope, dict) else {}), "question": question}
    constraints = [metadata.get("budget"), metadata.get("constraints"), metadata]
    supplement_caps = [value for entry in constraints if isinstance(entry, dict) for name in ("supplement_queries", "supplement_query_budget")
                       if type(value := entry.get(name)) is int]
    total_caps = [entry["total_queries"] for entry in constraints if isinstance(entry, dict) and type(entry.get("total_queries")) is int]
    if total_caps:
        supplement_caps.append(min(total_caps) - sum(run["phase"] == "baseline" for run in runs))
    if not supplement_caps and any(run["phase"] == "supplement" for run in runs):
        raise BindingRequired("bind the case's authorized supplement budget")
    stitched = {"schema_version": "coverage-audit/v1", "case_id": metadata.get("case_id"), "scope": scope,
                "reference": ref, "sources": source_specs, "runs": runs,
                "budget": {"supplement_queries": min(supplement_caps) if supplement_caps else 0}}

    graph, graph_at = role(nodes, "citation_graph", "graph")
    if graph is not None:
        settings = graph if isinstance(graph, dict) else {}
        stitched["graph"] = {key: settings[key] for key in ("complete", "crossref_sources") if key in settings} | {
            "locator": f"{filename}#{graph_at}", "pages": locate_pages(graph, graph_at, filename, root)}
    for name in ("observations", "adjudications", "screening", "local_repair", "local_import_snapshots"):
        values, pos = role(nodes, name)
        if values is not None:
            if name == "local_import_snapshots":
                if not isinstance(values, dict):
                    raise BindingRequired("local_import_snapshots needs before and after descriptors")
                snapshots = {key: values[key] for key in ("collection", "scope") if key in values}
                for side in ("before", "after"):
                    if side in values:
                        location = child(pos, side)
                        settings = values[side] if isinstance(values[side], dict) else {}
                        snapshots[side] = {key: settings[key] for key in ("complete", "captured_at") if key in settings} | {
                            "locator": f"{filename}#{location}", "pages": locate_pages(values[side], location, filename, root)}
                stitched[name] = snapshots
            else:
                stitched[name] = values
    bind_case_budget(stitched, metadata)
    return stitched


def describe_files(root, paths):
    store = EvidenceStore(root)
    result = []
    for item in paths[:36]:
        name = item["path"]
        kind = item["extension"]
        if item["bytes"] > 3_000_000 or kind not in {".json", ".jsonl", ".ndjson", ".csv", ".tsv"}:
            continue
        try:
            _, text = store.read(name)
            if kind == ".json":
                arrays = []
                pending = deque([(json.loads(text), "", 0)])
                while pending and len(arrays) < 10:
                    value, at, depth = pending.popleft()
                    if isinstance(value, list):
                        example = next((row for row in value[:5] if isinstance(row, dict)), {})
                        arrays.append({"at": at, "rows": len(value), "row_fields": list(example)[:16]})
                    elif isinstance(value, dict) and depth < 6:
                        pending.extend((child_value, child(at, key), depth + 1) for key, child_value in list(value.items())[:50]
                                       if isinstance(child_value, (dict, list)))
                result.append({"path": name, "arrays": arrays})
            elif kind in {".jsonl", ".ndjson"}:
                first = json.loads(next(line for line in text.splitlines() if line.strip()))
                result.append({"path": name, "row_fields": list(first)[:16] if isinstance(first, dict) else []})
            else:
                header = next(csv.reader(text.splitlines(), delimiter="\t" if kind == ".tsv" else ","))
                result.append({"path": name, "columns": header[:24]})
        except (OSError, ValueError, StopIteration, TypeError) as error:
            result.append({"path": name, "issue": str(error)})
    return result
