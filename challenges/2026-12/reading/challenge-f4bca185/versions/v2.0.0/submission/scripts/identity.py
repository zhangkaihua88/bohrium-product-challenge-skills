"""Join evidence envelopes by extraction ID. Never import a measurement from an identity file."""
from collections import defaultdict
from inputs import (FORMAT_FIELDS, SOURCE_CONTAINERS, SOURCE_FIELDS, Table, file_table, identity_key,
                    label, paper_key, present, read_json, sha, text_id)
from quantities import RuleError


def identity_tables(path, case, case_path, profile):
    if path:
        name = path.name
        if case_path and path.resolve().is_relative_to(case_path.parent):
            name = path.resolve().relative_to(case_path.parent).as_posix()
        if path.suffix.lower() != ".json":
            spec = {k: v for k, v in profile.data.items() if k != "delimiter"}
            if "identity_delimiter" in spec:
                spec["delimiter"] = spec["identity_delimiter"]
            return file_table(path, name, spec)
        raw, digest, pointer = read_json(path), sha(path.read_bytes()), ""
        if isinstance(raw, dict):
            keys = [k for k in ("row_identities", "identities", "rows", "records") if k in raw]
            if len(keys) == 1:
                raw, pointer = raw[keys[0]], "/" + keys[0]
    elif case_path and "row_identities" in case:
        raw, digest = case["row_identities"], sha(case_path.read_bytes())
        name, pointer = case_path.name, "/row_identities"
    else:
        return []
    if isinstance(raw, dict):
        if not all(isinstance(v, dict) for v in raw.values()):
            raise RuleError("invalid_identities", "A keyed identity sheet must map each extraction ID to an object.")
        samples, refs = [], []
        for key, value in raw.items():
            token = key.replace("~", "~0").replace("/", "~1")
            ref = f"{name}#{pointer}/{token}"
            existing = profile.read_field(value)[0].get("row_id")
            if present(existing) and text_id(existing) != key:
                raise RuleError("invalid_identities", f"Conflicting identity key and row ID at {ref}.")
            samples.append({**value, "row_id": key})
            refs.append(ref)
    elif isinstance(raw, list):
        samples, refs = raw, [f"{name}#{pointer}/{i}" for i in range(len(raw))]
    else:
        raise RuleError("invalid_identities", "Supply a row_id array or keyed identity sheet.")
    return [Table(f"{name}#{pointer}", refs, samples, digest, {})]


def join_identities(rows, tables, profile):
    if not tables:
        return []
    permitted = set((*SOURCE_FIELDS, *FORMAT_FIELDS, "entity", "condition", "duplicate_of"))
    index, parents = defaultdict(list), defaultdict(set)
    for table in tables:
        for ref, item in zip(table.locators, table.records):
            if not isinstance(item, dict):
                raise RuleError("invalid_identities", f"Expected an identity object at {ref}.")
            fields, _, conflicts, extra = profile.read_field(item)
            row_id = text_id(fields.get("row_id"))
            if row_id is None or "row_id" in conflicts:
                raise RuleError("invalid_identities", f"A unique extraction ID is required at {ref}.")
            index[row_id].append((ref, item, fields, conflicts, extra))
    for row in rows:
        parents[row["parent_input_id"]].add(row["physical_ref"])
    for row in rows:
        rid = row["parent_input_id"]
        options = index.get(rid, [])
        if len(options) != 1 or len(parents[rid]) != 1:
            row["identity_issue"] = "ambiguous_identity" if options else "missing_identity"
            row["identity_refs"] = [o[0] for o in options]
            continue
        ref, raw, fields, conflicts, extra = options[0]
        row.update(identity_ref=ref, identity_raw=raw, identity_fields=[])
        for key in sorted(permitted.intersection(conflicts)):
            row["field_conflicts"][key] = conflicts[key]
        for key, value in fields.items():
            if key not in permitted or not present(value):
                continue
            old = row["mapped"].get(key)
            normalize = paper_key if key == "paper_id" else identity_key
            if present(old) and normalize(value) != normalize(old):
                row["field_conflicts"][key] = {"extraction": old, "identity": value}
            elif not present(old):
                row["mapped"][key] = value
                row["identity_fields"].append(key)
        excluded = set(profile.data["ignore_for_identity"])
        for key, value in extra.items():
            if label(key) not in SOURCE_CONTAINERS and key not in excluded and present(value):
                row["extra"]["identity." + key] = value
    return [{"code": "orphan_identity", "input_id": rid, "input_ref": ref, "rule_id": "I02",
             "id": None, "severity": "review", "source": {}, "blocks_statistics": False,
             "message": "Identity sheet refers to no observed extraction row."}
            for rid, items in index.items() if rid not in parents for ref, *_ in items]
