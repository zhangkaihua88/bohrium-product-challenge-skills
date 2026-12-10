"""Discover organizer-supplied responses and build a conservative replay plan.

The evaluator injects an input root whose concrete file names are not known in
advance.  This module recognises the response shapes the task actually uses
(Crossref works and DOI detail, Europe PMC search results and reference pages,
publisher citation metadata, retained graphs and before/after snapshots) and
turns them into the same plan structure `federate.py run` already replays.
Nothing is fetched and no query is invented: a query is emitted only for a
response whose request evidence shows it was executed.
"""

import hashlib
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from sources import error_only, escape, get, load_json, response_http_status


SKIP_NAMES = {"case.json", "task.md", "plan.json", "result.json", "ledger.json",
              "submission.md", "skill.md", "readme.md",
              "github_url.txt", "resources.yaml", "discovery.json", "judgments.json",
              "assemble-report.json", "plan.final.json", "ledger.final.json",
              "result.canonical.json", "input-index.json"}
SKIP_DIRS = {"work", "output", "outputs", "results", ".git", "__pycache__", ".cache", "node_modules"}
SKIP_SUFFIXES = {".md", ".txt", ".yaml", ".yml", ".png", ".jpg", ".pdf", ".zip"}
BIB_KEYS = {"doi", "title", "pmid", "pmcid", "author", "authors", "pubyear", "year"}


def _rel(root, path):
    return path.relative_to(root).as_posix()


def _norm_rel(name):
    name = str(name).replace("\\", "/")
    while name.startswith("./"):
        name = name[2:]
    return name.lstrip("/")


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _clean_id(value):
    text = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(value)).strip("-._")
    return text[:48] or "source"


def _normalise_json_shape(payload):
    """Return (adapter, pointer, kind) for the fixed organizer response shapes."""
    if not isinstance(payload, dict):
        return None
    message = payload.get("message")
    if isinstance(message, dict):
        if isinstance(message.get("items"), list):
            return "crossref", "/message/items", "works_list"
        if any(key in message for key in ("DOI", "title", "author", "container-title")):
            return "crossref", "/message", "work_detail"
    results = payload.get("resultList")
    if isinstance(results, dict) and isinstance(results.get("result"), list):
        return "europe_pmc", "/resultList/result", "search_list"
    references = payload.get("referenceList")
    if isinstance(references, dict) and isinstance(references.get("reference"), list):
        return "europe_pmc", "/referenceList/reference", "reference_list"
    return None


def _find_edge_array(value, path="", depth=0):
    if isinstance(value, list) and value and all(isinstance(row, dict) for row in value[:5]):
        for start, end in (("from", "to"), ("citing_id", "cited_id"), ("citing", "cited")):
            if all(start in row and end in row for row in value[:5]):
                return path, f"/{start}", f"/{end}"
    elif isinstance(value, dict) and depth < 3:
        for key, item in value.items():
            found = _find_edge_array(item, f"{path}/{escape(key)}", depth + 1)
            if found:
                return found
    return None


def _first_record_array(value, path="", depth=0):
    if isinstance(value, dict) and depth < 3:
        for key, item in value.items():
            found = _first_record_array(item, f"{path}/{escape(key)}", depth + 1)
            if found:
                return found
    if isinstance(value, list) and value and all(isinstance(row, dict) for row in value[:5]):
        keys = {str(key).casefold() for row in value[:5] for key in row}
        if keys & BIB_KEYS:
            return path or "", value
    return None


def _looks_like_manifest(payload):
    rows = payload if isinstance(payload, list) else payload.get("requests") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) for row in rows):
        return False
    return all(("file" in row or "path" in row) and ("url" in row or "sha256" in row or "request" in row)
               for row in rows)


def _find_manifest(value, pointer="", depth=0):
    """Return (JSON-pointer, entries) for the first manifest-shaped array."""
    if isinstance(value, list):
        if _looks_like_manifest(value):
            return pointer, value
        if depth < 3:
            for index, item in enumerate(value):
                found = _find_manifest(item, f"{pointer}/{index}", depth + 1)
                if found is not None:
                    return found
    elif isinstance(value, dict):
        if _looks_like_manifest(value):
            return f"{pointer}/requests", _manifest_entries(value)
        if depth < 3:
            for key, item in value.items():
                found = _find_manifest(item, f"{pointer}/{escape(key)}", depth + 1)
                if found is not None:
                    return found
    return None


def _manifest_entries(payload):
    return payload if isinstance(payload, list) else payload["requests"]


def _parse_url(url):
    try:
        parsed = urlparse(str(url))
    except ValueError:
        return {"url": str(url)}
    params = {key: values[-1] if len(values) == 1 else values
              for key, values in parse_qs(parsed.query, keep_blank_values=True).items()}
    return {"url": str(url), "endpoint": f"{parsed.scheme}://{parsed.netloc}{parsed.path}", "params": params}


def _search_request(url):
    if not url:
        return None
    parsed = _parse_url(url)
    params = parsed.get("params", {})

    def supplied(value):
        values = value if isinstance(value, list) else [value]
        return any(isinstance(item, str) and item.strip() for item in values)

    return parsed if any(supplied(params[key]) for key in ("query", "query.bibliographic", "query.title")
                         if key in params) else None


def _embedded_search(payload, adapter):
    """Read a query the provider actually recorded inside its response body.

    A saved response can carry the executed request when no manifest does.  The
    returned pointer is the original locator of that receipt so the ledger can
    cite it; unknown identifiers, single-work details and reference pages are
    deliberately excluded by the caller's shape check.
    """
    if not isinstance(payload, dict):
        return None, None
    if adapter == "crossref":
        terms = get(payload, "/message/query/search-terms")
        if isinstance(terms, str) and terms.strip():
            return {"query": terms}, "/message/query"
        return None, None
    if adapter == "europe_pmc":
        for pointer in ("/request/queryString", "/searchRequest/queryString"):
            query = get(payload, pointer)
            if isinstance(query, str) and query.strip():
                return {"query": query}, pointer
    return None, None


def _publisher_name(url):
    host = (urlparse(str(url or "")).hostname or "").casefold()
    known = {
        "link.springer.com": "Springer Nature", "www.springer.com": "Springer Nature",
        "www.nature.com": "Nature", "www.sciencedirect.com": "Elsevier",
        "onlinelibrary.wiley.com": "Wiley", "academic.oup.com": "Oxford University Press",
        "www.tandfonline.com": "Taylor & Francis", "journals.plos.org": "PLOS",
        "www.mdpi.com": "MDPI", "www.biorxiv.org": "bioRxiv",
    }
    return known.get(host) or (host.removeprefix("www.") if host else "Publisher")


def _graph_seed(payload, reference_file):
    request = payload.get("request") if isinstance(payload, dict) else None
    if isinstance(request, dict):
        source, ident = request.get("source"), request.get("id")
        if source and ident:
            return f"{source}:{ident}"
    match = re.search(r"/([A-Za-z]+)/([A-Za-z0-9]+)/references", str(reference_file))
    return f"{match.group(1)}:{match.group(2)}" if match else None


def _skipped_rel(rel):
    return any(part.casefold() in SKIP_DIRS for part in Path(rel).parts[:-1])


def find_case(root):
    """Locate the case declaration by content, not only by file name."""
    candidates = []
    for path in sorted(Path(root).rglob("*.json")):
        if not path.is_file() or not path.resolve().is_relative_to(root) or _skipped_rel(path.relative_to(root).as_posix()):
            continue
        try:
            payload = load_json(path)
        except (OSError, ValueError):
            continue
        if isinstance(payload, dict) and isinstance(payload.get("output_contract"), (dict, list)):
            candidates.append((path.name.casefold() != "case.json", path, payload))
        elif isinstance(payload, dict) and "case_id" in payload and not _normalise_json_shape(payload):
            candidates.append((path.name.casefold() != "case.json", path, payload))
    if not candidates:
        return None, None
    _, path, payload = sorted(candidates, key=lambda item: item[0])[0]
    return path, payload


def _find_nested(value, key, depth=0):
    if isinstance(value, dict):
        if key in value:
            return value[key]
        if depth < 3:
            for item in value.values():
                found = _find_nested(item, key, depth + 1)
                if found is not None:
                    return found
    elif isinstance(value, list) and depth < 3:
        for item in value:
            found = _find_nested(item, key, depth + 1)
            if found is not None:
                return found
    return None


def _case_id(case, root):
    if isinstance(case, dict):
        for key in ("case_id", "id", "task_id"):
            value = _find_nested(case, key) if key == "case_id" else case.get(key)
            if isinstance(value, str) and value.strip():
                return value
    return _clean_id(Path(root).name)


def _declared_sources(case):
    declared = {}
    unavailable = []

    def walk(value, pointer="", depth=0):
        if isinstance(value, dict):
            for key, item in value.items():
                where = f"{pointer}/{escape(key)}"
                if key in {"sources", "materials", "responses", "files", "inputs"} and isinstance(item, list):
                    for index, row in enumerate(item):
                        if isinstance(row, dict):
                            name = row.get("file") if isinstance(row.get("file"), str) else row.get("path")
                            state = row.get("state") or row.get("status")
                            row_pointer = f"{where}/{index}"
                            if isinstance(name, str) and name.strip():
                                declared[_norm_rel(name)] = {**row, "file": name, "state": state,
                                                             "_pointer": row_pointer}
                            elif isinstance(row.get("source"), str) and isinstance(state, str):
                                unavailable.append({**row, "state": state, "_pointer": row_pointer})
                if depth < 3:
                    walk(item, where, depth + 1)
        elif isinstance(value, list) and depth < 3:
            for index, item in enumerate(value):
                walk(item, f"{pointer}/{index}", depth + 1)

    walk(case)
    return declared, unavailable


def _collection_files(case, payloads, root):
    declaration = _find_nested(case, "local_membership")
    if not isinstance(declaration, dict):
        return None
    sides = {}
    for side in ("previous", "current"):
        value = declaration.get(side)
        spec = {"file": value} if isinstance(value, str) else dict(value) if isinstance(value, dict) else {}
        name = spec.get("file", spec.get("path"))
        if not isinstance(name, str) or not name:
            return None
        spec["file"] = name
        target = (root / name).resolve()
        if not target.is_relative_to(root):
            return None
        payload = payloads.get(target)
        if "pointer" not in spec and isinstance(payload, dict) and isinstance(payload.get("members"), list):
            spec["pointer"] = "/members"
        sides[side] = spec
    return sides


def _snapshot_role(path):
    name = path.stem.casefold()
    if re.search(r"(^|[-_.])(previous|prior|before|old|prev)($|[-_.])", name):
        return "previous"
    if re.search(r"(^|[-_.])(current|after|new|now)($|[-_.])", name):
        return "current"
    return None


def _declared_for(declared, rel, basename, basename_counts):
    """Match a declaration by exact relative path, then by a unique basename."""
    row = declared.get(rel)
    if row is not None:
        return row
    bare = declared.get(basename)
    if bare is not None and basename_counts.get(basename) == 1:
        return bare
    return None


def discover(root, case_path=None):
    root = Path(root).resolve()
    if not root.is_dir():
        raise ValueError("The input root must be a directory")
    case_file, case = (find_case(root) if case_path is None
                       else (Path(case_path).resolve(), load_json(case_path)))
    declared, unavailable = _declared_sources(case)
    warnings, unclassified = [], []
    manifests = []

    payloads = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file() or not path.resolve().is_relative_to(root):
            continue
        rel = _rel(root, path)
        suffix = path.suffix.casefold()
        if _skipped_rel(rel):
            continue
        if suffix in SKIP_SUFFIXES:
            continue
        if path.name.casefold() in SKIP_NAMES and path != case_file:
            continue
        if suffix == ".json":
            try:
                payloads[path] = load_json(path)
            except (OSError, ValueError) as exc:
                unclassified.append({"file": rel, "reason": f"unreadable JSON: {exc}"})
                continue
            found = _find_manifest(payloads[path]) if path != case_file else None
            if found is not None:
                manifests.append((path, *found))
        elif suffix in {".html", ".htm"}:
            try:
                text = path.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeError) as exc:
                unclassified.append({"file": rel, "reason": f"unreadable HTML: {exc}"})
                continue
            if re.search(r"""\b(?:name|property)\s*=\s*["']?citation_""", text, flags=re.IGNORECASE):
                payloads[path] = {"__html__": True}
            else:
                unclassified.append({"file": rel, "reason": "HTML without citation_ metadata"})
        elif suffix in {".jsonl", ".ndjson", ".csv", ".tsv"}:
            payloads[path] = {"__tabular__": suffix.lstrip(".")}
        else:
            unclassified.append({"file": rel, "reason": "unsupported extension"})

    request_index, basename_index = {}, {}
    basename_counts = {}
    for path in payloads:
        basename_counts[path.name] = basename_counts.get(path.name, 0) + 1
    manifest_paths = {path for path, _pointer, _entries in manifests}
    for manifest_path, manifest_pointer, entries in manifests:
        manifest_dir = manifest_path.parent
        for index, entry in enumerate(entries):
            name = _norm_rel(entry.get("file") or entry.get("path") or "")
            if not name:
                continue
            nested = manifest_dir / name
            target = (nested if nested.exists() else root / name).resolve()
            if not target.is_relative_to(root):
                warnings.append({"file": name, "issue": "manifest path resolves outside the input root"})
                continue
            rel = target.relative_to(root).as_posix()
            request_index.setdefault(rel, []).append((manifest_path, manifest_pointer, index, entry))
            if "/" not in name and "\\" not in name:
                basename_index.setdefault(Path(rel).name, []).append(
                    (manifest_path, manifest_pointer, index, entry, rel))
            if target.is_file() and entry.get("sha256"):
                actual = _sha(target)
                if str(entry["sha256"]).casefold() != actual:
                    warnings.append({"file": rel, "issue": "declared sha256 does not match the supplied file",
                                     "declared": entry["sha256"], "actual": actual})

    specs, graphs, snapshots, used_ids = [], [], {"previous": [], "current": []}, set()
    collection = _collection_files(case, payloads, root)
    if collection is None and isinstance(_find_nested(case, "local_membership"), dict):
        warnings.append({"file": "case", "issue": "local_membership paths are missing or resolve outside the input root"})
    member_files = {_norm_rel(spec["file"]) for spec in collection.values()} if collection else set()
    declared_graph = _find_nested(case, "reference_graph")
    graph_file = (declared_graph.get("file") or declared_graph.get("path")) if isinstance(declared_graph, dict) else None
    seen_files = set()

    def unique(base):
        base = _clean_id(base)
        candidate, number = base, 2
        while candidate.casefold() in used_ids:
            candidate = f"{base}-{number}"
            number += 1
        used_ids.add(candidate.casefold())
        return candidate

    for path, payload in sorted(payloads.items(), key=lambda item: _rel(root, item[0])):
        rel = _rel(root, path)
        if path == case_file or path in manifest_paths or rel in member_files:
            continue
        declared_row = _declared_for(declared, rel, path.name, basename_counts)
        seen_files.add(rel)
        seen_files.add(_norm_rel(rel))
        seen_files.add(path.name)
        shape = None if "__html__" in payload or "__tabular__" in payload else _normalise_json_shape(payload)
        suffix = path.suffix.casefold()
        adapter, pointer, kind = shape if shape else (
            ("publisher", "", "html") if "__html__" in payload else ("generic", "", "table") if "__tabular__" in payload else (None, None, None))
        if adapter is None and isinstance(payload, dict) and (
                response_http_status(payload) is not None or error_only(payload)):
            adapter, pointer, kind = "generic", "", "error_response"
        if adapter is None and declared_row and isinstance(declared_row.get("pointer"), str):
            adapter, pointer, kind = "generic", declared_row["pointer"], "record_list"
        if adapter is None:
            edge = _find_edge_array(payload)
            if isinstance(graph_file, str) and rel == _norm_rel(graph_file):
                if declared_graph.get("from") and declared_graph.get("to"):
                    edge = (declared_graph.get("pointer", ""), declared_graph["from"], declared_graph["to"])
                elif edge and "pointer" in declared_graph:
                    edge = (declared_graph["pointer"], edge[1], edge[2])
            if edge:
                pointer, start, end = edge
                graph = {"id": unique("edges-" + path.stem), "file": rel, "pointer": pointer,
                         "from": start, "to": end, "relation": "/relation"}
                if isinstance(graph_file, str) and rel == _norm_rel(graph_file):
                    graph.update({key: declared_graph[key] for key in ("relation", "reverse") if key in declared_graph})
                graphs.append(graph)
                continue
            elif isinstance(payload, dict):
                found = _first_record_array(payload)
                if not found:
                    unclassified.append({"file": rel, "reason": "JSON does not match a known response shape"})
                    continue
                pointer, _rows = found
                adapter, kind = "generic", "record_list"
            elif isinstance(payload, list):
                adapter, kind, pointer = "generic", "record_list", ""
            else:
                unclassified.append({"file": rel, "reason": "JSON does not match a known response shape"})
                continue

        refs = request_index.get(rel, [])
        if not refs and basename_counts.get(path.name) == 1:
            candidates = basename_index.get(path.name, [])
            if len({item[4] for item in candidates}) > 1:
                warnings.append({"file": rel, "issue": "multiple request receipts share this basename; check the manifest path"})
                candidates = []
            refs = [(item[0], item[1], item[2], item[3]) for item in candidates]
        if len(refs) > 1:
            warnings.append({"file": rel, "issue": "multiple request receipts match the file; review request attribution"})
        manifest_path, manifest_pointer, manifest_index, entry = (refs[0] if len(refs) == 1
                                                                 else (None, None, None, {}))
        url = entry.get("url") or entry.get("path")
        entry_request = entry.get("request") if isinstance(entry.get("request"), dict) else None
        request = entry_request or _search_request(url)
        if request is None and isinstance(entry.get("query"), str) and entry["query"].strip():
            request = {"query": entry["query"]}
        embedded_evidence = None
        if request is None and kind in {"works_list", "search_list"}:
            request, embedded_evidence = _embedded_search(payload, adapter)
        if declared_row and declared_row.get("request"):
            request = declared_row["request"]
        role = "search" if request else "metadata"
        if kind in {"reference_list", "work_detail"}:
            role = "metadata"
        if declared_row:
            role = declared_row.get("role", role)
            adapter = declared_row.get("adapter", adapter)
            pointer = declared_row.get("pointer", pointer)
        if role not in {"search", "metadata"}:
            warnings.append({"file": rel, "issue": f"unknown role {role!r}; treated as metadata"})
            role = "metadata"
        if adapter not in {"generic", "crossref", "europe_pmc", "publisher"}:
            warnings.append({"file": rel, "issue": f"unknown adapter {adapter!r}; treated as generic"})
            adapter, pointer, kind = "generic", declared_row.get("pointer", "") if declared_row else "", "record_list"

        base = {"crossref": "crossref", "europe_pmc": "europepmc-refs" if kind == "reference_list" else "europepmc",
                "publisher": "publisher", "generic": path.stem}[adapter]
        declared_id = declared_row.get("id") if declared_row else None
        spec = {"id": unique(declared_id if isinstance(declared_id, str) and re.fullmatch(r"[A-Za-z0-9_.-]+", declared_id) else base),
                "source": (declared_row or {}).get("source") or {
                    "crossref": "Crossref", "europe_pmc": "Europe PMC",
                    "publisher": _publisher_name(url), "generic": path.stem}[adapter],
                "file": rel, "role": role}
        if adapter != "generic" or (declared_row and declared_row.get("adapter") == "generic"):
            spec["adapter"] = adapter
        if pointer or (declared_row and declared_row.get("pointer") == ""):
            spec["pointer"] = pointer
        if request:
            spec["request"] = request
        if declared_row and isinstance(declared_row.get("fields"), dict):
            spec["fields"] = declared_row["fields"]
        if declared_row and declared_row.get("state"):
            spec["state"] = declared_row["state"]
        if declared_row and declared_row.get("request_evidence"):
            # An explicit receipt always wins over an inferred manifest pointer.
            spec["request_evidence"] = declared_row["request_evidence"]
        elif declared_row and declared_row.get("request"):
            # A case declaration overrides the manifest request, so its evidence
            # must point at the declaration, not at the manifest's #/0.
            if case_file is not None and declared_row.get("_pointer"):
                try:
                    spec["request_evidence"] = f"{_rel(root, case_file.resolve())}#{declared_row['_pointer']}"
                except ValueError:
                    pass
            elif manifest_path is not None:
                spec["request_evidence"] = f"{_rel(root, manifest_path)}#{manifest_pointer}/{manifest_index}"
        elif manifest_path is not None:
            spec["request_evidence"] = f"{_rel(root, manifest_path)}#{manifest_pointer}/{manifest_index}"
        elif embedded_evidence:
            spec["request_evidence"] = f"{rel}#{embedded_evidence}"
        if entry.get("retrieved_at"):
            spec["snapshot"] = entry["retrieved_at"]
        specs.append(spec)

        if kind == "reference_list":
            graph = {"id": unique("refs-" + path.stem), "file": rel, "pointer": pointer,
                     "context": {"source": "/request/source", "id": "/request/id"},
                     "from_context": {"source": "source", "id": "id"},
                     "to": {"source": "/source", "id": "/id"}}
            if isinstance(payload, dict) and isinstance(payload.get("request"), dict):
                graph["seed_hint"] = _graph_seed(payload, path)
            graphs.append(graph)
        side = _snapshot_role(path)
        if side and kind in {"works_list", "search_list", "record_list"}:
            snapshots[side].append(spec["id"])

    missing = [(rel, row) for rel, row in sorted(declared.items()) if rel not in seen_files]
    missing.extend((row["source"], row) for row in unavailable)
    for rel, row in missing:
        spec = {"id": unique(row.get("id") or Path(rel).stem), "source": row.get("source") or Path(rel).stem,
                "role": row.get("role", "metadata")}
        for key in ("adapter", "state", "reason", "request", "request_evidence", "snapshot", "fields"):
            if row.get(key) is not None:
                spec[key] = row[key]
        if spec.get("adapter") not in {None, "generic", "crossref", "europe_pmc", "publisher"}:
            spec.pop("adapter", None)
        if spec["role"] not in {"search", "metadata"}:
            spec["role"] = "metadata"
        if "state" not in spec:
            spec["state"] = "not_provided"
            spec.setdefault("reason", "Declared material was not found in the supplied input.")
        specs.append(spec)

    search_ids = [spec["id"] for spec in specs if spec["role"] == "search"]
    queries = [{"id": f"{spec['id']}-captured", "mode": "captured", "batches": [spec["id"]]}
               for spec in specs if spec["role"] == "search" and spec.get("file")]
    joint = None
    if queries:
        joint = {"id": "joint-captured", "mode": "captured", "batches": search_ids}
        queries.append(joint)

    expand = []
    for graph in graphs:
        seed = graph.pop("seed_hint", None)
        if seed:
            item = {"id": unique("expand-" + graph["id"]), "seeds": [seed], "direction": "backward", "depth": 1}
            if joint:
                item["compare_to_query"] = joint["id"]
            expand.append(item)

    imports = []
    if isinstance(case, dict) and isinstance(case.get("imports"), list):
        imports = case["imports"]
    elif collection:
        imports = [{"id": unique("local-membership"), **collection}]
    elif snapshots["previous"] and snapshots["current"]:
        for index, previous in enumerate(snapshots["previous"], 1):
            for current in snapshots["current"]:
                imports.append({"id": unique(f"import-{index}"), "previous": {"batches": [previous]},
                                "current": {"batches": [current]}})

    plan = {"case_id": _case_id(case, root), "sources": specs, "queries": queries,
            "references": graphs, "expand": expand, "imports": imports, "screening": []}
    if isinstance(case, dict):
        for key in ("field_priority", "allow_title_match"):
            if key in case:
                plan[key] = case[key]
        existing = {spec["id"] for spec in specs}
        if isinstance(case.get("queries"), list) and case["queries"] and all(
                isinstance(item, dict) and isinstance(item.get("batches"), list)
                and all(batch in existing for batch in item["batches"]) for item in case["queries"]):
            plan["queries"] = case["queries"]
        elif isinstance(case.get("queries"), list) and case["queries"]:
            warnings.append({"file": _rel(root, case_file) if case_file else "case",
                             "issue": "declared queries reference batches absent from the discovered sources; kept discovered queries"})
        for section in ("references", "expand", "imports"):
            if isinstance(case.get(section), list) and case[section] and all(isinstance(item, dict) for item in case[section]):
                plan[section] = case[section]

    pending = []
    if isinstance(case, dict) and isinstance(case.get("queries"), list):
        for item in case["queries"]:
            if not isinstance(item, dict):
                continue
            if not item.get("mode") or (item.get("mode") == "local" and not item.get("all")):
                pending.append({"kind": "query", "id": item.get("id"),
                                "reason": "declared query lacks a mode or hit conditions",
                                "declared": item})
            elif isinstance(item.get("batches"), list) and any(batch not in {spec["id"] for spec in specs}
                                                               for batch in item["batches"]):
                pending.append({"kind": "query", "id": item.get("id"),
                                "reason": "declared query references batches not present in the input",
                                "declared": item})
    report = {
        "case_file": _rel(root, case_file) if case_file else None,
        "case_id": plan["case_id"],
        "has_output_contract": isinstance(case, dict) and isinstance(case.get("output_contract"), (dict, list)),
        "requests_manifest": [_rel(root, path) for path, _pointer, _entries in manifests],
        "batches": [{"id": spec["id"], "source": spec["source"], "file": spec.get("file"), "role": spec["role"],
                     "adapter": spec.get("adapter", "generic"), "request": spec.get("request"),
                     "request_evidence": spec.get("request_evidence")} for spec in specs],
        "queries": [item["id"] for item in queries],
        "graphs": [item["id"] for item in graphs],
        "expansions": [item["id"] for item in expand],
        "imports": [item["id"] for item in imports],
        "unclassified": unclassified,
        "pending": pending,
        "warnings": warnings,
        "search_batches": search_ids,
        "notes": [
            "A batch is a search only when its recorded request carries a query parameter.",
            "No query is authored here; absent receipts stay visible as declared states in the ledger.",
        ],
    }
    return plan, report


def write_plan(path, plan):
    from sources import write_json
    write_json(path, plan)
