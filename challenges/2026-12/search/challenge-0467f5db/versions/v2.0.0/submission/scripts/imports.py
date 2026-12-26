"""Compare explicitly supplied collection snapshots within their local scope."""

from identity import cluster, evidence_locations


def compare_imports(spec, store):
    states, rows, issues = {}, [], []
    collection = spec.get("collection")
    if not isinstance(collection, str) or not collection.strip():
        issues.append({"location": "manifest.json#/local_import_snapshots", "issue": "local collection needs an explicit name"})
    for side in ("before", "after"):
        snapshot = spec.get(side) or {}
        pages = snapshot.get("pages", [])
        side_rows, errors = store.pages(pages, side)
        if not pages or not snapshot.get("locator"):
            errors.append({"location": snapshot.get("locator"), "issue": f"local {side} source is unavailable"})
        states[side] = {"locator": snapshot.get("locator"), "captured_at": snapshot.get("captured_at"),
                        "row_count": len(side_rows), "complete": bool(snapshot.get("complete") is True and not errors)}
        rows.extend(side_rows)
        issues.extend(errors)
    groups, ambiguous = cluster(rows)
    disputed = {location for group in ambiguous for location in group["locations"]}
    changes, unresolved = [], []
    for group in groups:
        members = [rows[index] for index in group]
        ids = {name: value for row in members for name, value in row["ids"].items()}
        evidence = list(dict.fromkeys(location for row in members for location in evidence_locations(row)))
        if not ids or any(row["locator"] in disputed for row in members):
            unresolved.append({"title": members[0]["title"], "evidence": evidence, "reason": "local identity requires review"})
            continue
        before = [row for row in members if row["source"] == "before"]
        after = [row for row in members if row["source"] == "after"]
        change, differences = None, {}
        conflicts = {}
        if before and after:
            for field in ("title", "publication_status", "access"):
                left = {row[field] for row in before if row[field] not in {"", "unknown"}}
                right = {row[field] for row in after if row[field] not in {"", "unknown"}}
                if len(left) > 1 or len(right) > 1:
                    conflicts[field] = {"before": sorted(left), "after": sorted(right)}
                if len(left) == len(right) == 1 and left != right:
                    differences[field] = {"before": next(iter(left)), "after": next(iter(right))}
            if conflicts:
                unresolved.append({"ids": ids, "title": members[0]["title"], "evidence": evidence,
                                   "reason": "retained rows disagree within a local snapshot", "fields": conflicts})
            if differences:
                change = "local_metadata_changed"
        elif after and states["before"]["complete"] and collection:
            change = "added_to_local_collection"
        elif before and states["after"]["complete"] and collection:
            change = "removed_from_local_collection"
        elif before or after:
            unresolved.append({"ids": ids, "title": members[0]["title"], "evidence": evidence,
                               "reason": "absent side lacks a closed local snapshot"})
        if change:
            changes.append({"ids": ids, "title": (after or before)[0]["title"], "change": change, "differences": differences,
                            "evidence": list(dict.fromkeys(evidence + [value["locator"] for value in states.values() if value["locator"]]))})
    return {"scope": "organizer_local_collection", "collection": collection, "states": states, "changes": changes,
            "unresolved": unresolved, "issues": issues, "status": "complete" if all(side["complete"] for side in states.values())
            and not issues and not unresolved else "partial"}
