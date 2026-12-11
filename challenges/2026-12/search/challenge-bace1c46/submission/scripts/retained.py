"""Extract and audit identifiers, citation edges and import states in supplied snapshots."""

import re
from urllib.parse import unquote


def doi(value):
    if not isinstance(value, str):
        return ""
    value = unquote(value.strip()).casefold()
    value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value)
    return value if re.fullmatch(r"10\.[0-9]{4,}/\S+", value) else ""


def identity(value):
    if not isinstance(value, str):
        return ""
    return doi(value) or value.strip()


def rows_with_pointer(items, prefix):
    if isinstance(items, list):
        for index, row in enumerate(items):
            if isinstance(row, dict):
                yield f"{prefix}/{index}", row


def ids(row):
    result = {}
    if value := doi(row.get("DOI") or row.get("doi")):
        result["doi"] = value
    for field in ("pmid", "pmcid"):
        value = row.get(field)
        if type(value) in (str, int) and str(value).strip():
            result[field] = str(value).strip()
    identifier = row.get("id") or row.get("paper_id")
    if isinstance(identifier, str) and identifier.strip():
        result["id"] = identity(identifier)
    return result


def snapshot_kind(value):
    if bibliographic_rows(value):
        return "bibliographic_api_snapshot"
    if not isinstance(value, dict):
        return None
    if value.get("message-type") in ("work", "work-list") or isinstance(value.get("resultList"), dict):
        return "bibliographic_api_snapshot"
    items = value.get("items")
    if isinstance(items, list) and (items or value.get("kind") == "local_import_snapshot") and all(
        isinstance(item, dict) and ids(item) and any(key in item for key in ("before", "after", "status", "commit_id", "commit"))
        for item in items
    ):
        return "local_import_snapshot"
    return None


def bibliographic_rows(value):
    # General record lists still require positive identity/title indicators and no article body.
    wrappers = ("records", "results", "data", "items")
    shapes = [("", value)] if isinstance(value, list) else [(f"/{key}", value.get(key)) for key in wrappers] if isinstance(value, dict) else []
    for pointer, items in shapes:
        if not isinstance(items, list) or not items:
            continue
        if all(isinstance(row, dict) and ids(row) and row.get("title") and not any(
            field in row for field in ("body", "content", "text", "article", "articleText", "fullText", "full_text", "sections", "methods", "results")
        ) for row in items):
            return list(rows_with_pointer(items, pointer))
    return []


def records_from(path, value):
    """Expose observed fields and JSON pointers, with no inferred merges or live status."""
    kind = snapshot_kind(value)
    if not kind:
        return []
    message = value.get("message") if isinstance(value, dict) else None
    if isinstance(message, dict) and value.get("message-type") == "work":
        records = [("/message", message)]
    elif isinstance(message, dict) and value.get("message-type") == "work-list":
        records = rows_with_pointer(message.get("items"), "/message/items")
    elif isinstance(value, dict) and isinstance(value.get("resultList"), dict):
        records = rows_with_pointer(value["resultList"].get("result"), "/resultList/result")
    elif kind == "local_import_snapshot":
        records = rows_with_pointer(value.get("items"), "/items")
    else:
        records = bibliographic_rows(value)
    result = []
    for pointer, row in records:
        record = {"path": path, "pointer": pointer, "kind": kind, "identifiers": ids(row)}
        if kind == "local_import_snapshot":
            for key in ("before", "after", "status", "commit_id", "commit", "error"):
                if key in row:
                    record[key] = row[key]
        else:
            title = row.get("title")
            if isinstance(title, list):
                title = next((item for item in title if isinstance(item, str)), "")
            if isinstance(title, str):
                record["title"] = title
            for key in ("type", "pubType", "version", "source", "pubYear"):
                if key in row:
                    record[key] = row[key]
            record["references"] = [
                {"pointer": ref_pointer, "doi": target, "key": ref.get("key")}
                for ref_pointer, ref in rows_with_pointer(row.get("reference"), pointer + "/reference")
                if (target := doi(ref.get("DOI") or ref.get("doi")))
            ]
        result.append(record)
    return result


def provenance(record):
    return {key: record[key] for key in ("path", "pointer")}


def paths_for(item):
    paths = item.get("source_paths")
    result = [path for path in paths if isinstance(path, str)] if isinstance(paths, list) else []
    for key in ("source_path", "before_source", "after_source"):
        if isinstance(item.get(key), str):
            result.append(item[key])
    evidence = item.get("source_ref")
    if isinstance(evidence, dict) and isinstance(evidence.get("path"), str):
        result.append(evidence["path"])
    return list(dict.fromkeys(result))


def has_identity(record, key):
    return any(key == identity(value) for value in record["identifiers"].values())


def source_identifies(index, path, key):
    source = index.files.get(path, {})
    if source.get("status") != "indexed" or source.get("kind") in {"case_instruction", "bibliographic_api_snapshot", "local_import_snapshot"}:
        return False
    pages = index.pages(source)
    # Inspect the article's first page (or first part of a text file), not the reference list.
    if not pages:
        return False
    front = pages[0][1][:6500].casefold()
    repaired = re.sub(r"(?<=\d\.)[ \t]*\r?\n[ \t]*(?=\d)", "", front)
    doi_pattern = r"(?:https?://(?:dx\.)?doi\.org/|doi\s*:\s*)" + re.escape(key) + r"""(?=$|[\s<>"'),;]|\.(?=\s|$))"""
    return bool(re.search(doi_pattern, repaired))


def review_edges(edges, records, index):
    warnings = []
    results = []
    for edge in edges:
        paths = paths_for(edge)
        owner, cited = doi(edge.get("from_doi")), doi(edge.get("to_doi"))
        direction = edge.get("direction")
        if direction in ("cited_by", "incoming"):
            owner, cited = cited, owner
        evidence = None
        supplied_ref = edge.get("source_ref")
        for record in records:
            if not owner or not cited or record["path"] not in paths or record["identifiers"].get("doi") != owner:
                continue
            for ref in record.get("references", []):
                observed = {"path": record["path"], "pointer": ref["pointer"]}
                if ref["doi"] == cited and (not supplied_ref or supplied_ref == observed):
                    evidence = observed
                    break
            if evidence:
                break
        if evidence and direction in ("cites", "outgoing", "cited_by", "incoming"):
            results.append({**edge, "verification": "retained_edge_matched", "source_ref": evidence})
            continue
        path = edge.get("source_path")
        quote = edge.get("quote")
        if owner and cited and direction in ("cites", "outgoing", "cited_by", "incoming") and isinstance(path, str) and isinstance(quote, str) and quote.strip():
            anchor = index.anchor({
                "path": path, "page": edge.get("page"), "line_start": edge.get("line_start"), "line_end": edge.get("line_end"),
                "role": "graph", "stance": "supports", "quote": quote, "locator": edge.get("locator"),
            })
            if anchor["verification"] == "matched" and cited in quote.casefold():
                source_owner = source_identifies(index, path, owner)
                verification = "citation_text_replayed" if source_owner else "citation_text_owner_unconfirmed"
                if not source_owner:
                    warnings.append("Citation text was located, but the source document's cited-by identity requires review.")
                results.append({**edge, "verification": verification, "evidence_anchor": anchor})
                continue
        warnings.append("Citation edge needs a matching owner, direction and source location.")
        results.append({**edge, "verification": "unresolved"})
    return results, warnings


def review_states(states, records):
    warnings = []
    results = []
    for state in states:
        key = identity(state.get("doi") or state.get("paper_id") or state.get("id"))
        paths = paths_for(state)
        after_path = state.get("after_source") or state.get("source_path")
        before_path = state.get("before_source")
        matches = [record for record in records if record["kind"] == "local_import_snapshot" and record["path"] in paths and has_identity(record, key)]
        after_records = [record for record in matches if not after_path or after_path == record["path"]]
        after = state.get("reported_after") if state.get("verification") == "unresolved" else state.get("after", state.get("status"))
        actual = [record for record in after_records if after and after == record.get("after", record.get("status"))]
        allowed = []
        for record in actual:
            receipt = record.get("commit_id") or record.get("commit")
            provided = state.get("commit_id") or state.get("commit")
            if provided and provided != receipt:
                continue
            if after in ("committed", "imported") or state.get("committed") is True:
                if after not in ("committed", "imported") or not isinstance(receipt, str) or not receipt.strip():
                    continue
            if state.get("error") and state["error"] != record.get("error"):
                continue
            if before_path:
                prior = [row for row in matches if row["path"] == before_path]
                before = next((row for row in prior if row.get("status", row.get("after")) == state.get("before")), None)
                if not before and not prior and state.get("before") == "absent" and any(
                    row["kind"] == "local_import_snapshot" and row["path"] == before_path for row in records
                ):
                    before = {"path": before_path, "pointer": "/items"}
                if not before:
                    continue
            else:
                before = None
                if state.get("before") not in (None, "unknown") and state["before"] != record.get("before"):
                    continue
            allowed.append((record, before))
        if len(allowed) == 1:
            record, before = allowed[0]
            result = {**state, "verification": "local_state_matched", "source_ref": provenance(record)}
            if before:
                result["before_ref"] = provenance(before)
                result["before_basis"] = "absent_from_supplied_snapshot" if before["pointer"] == "/items" else "observed_record"
            for field in ("commit_id", "commit", "error"):
                if record.get(field) is not None:
                    result[field] = record[field]
            results.append(result)
            continue
        # Preserve the claimed transition for review without presenting it as a verified import.
        results.append({
            **{k: v for k, v in state.items() if k not in {"committed", "commit", "commit_id", "after", "status"}},
            "after": "unknown", "reported_after": after, "verification": "unresolved",
        })
        warnings.append(f"Import transition for {key or '?'} needs a matching local snapshot or receipt.")
    return results, warnings


def review_iterations(rounds):
    result = []
    warnings = []
    for item in rounds:
        before, after = item.get("before_ids"), item.get("after_ids")
        if not all(isinstance(group, list) and all(isinstance(key, str) for key in group) for group in (before, after)):
            result.append(item)
            continue
        before_set = {identity(key) for key in before if identity(key)}
        after_set = {identity(key) for key in after if identity(key)}
        added, removed = sorted(after_set - before_set), sorted(before_set - after_set)
        row = {**item, "added_ids": added, "removed_ids": removed, "verification": "set_delta_recomputed"}
        for key in ("added_ids", "removed_ids"):
            claimed = item.get(key)
            if isinstance(claimed, list) and (not all(isinstance(x, str) for x in claimed) or {identity(x) for x in claimed} != set(row[key])):
                warnings.append(f"Iteration {key} disagreed with the supplied before/after record ids and was recalculated.")
        result.append(row)
    return result, warnings
