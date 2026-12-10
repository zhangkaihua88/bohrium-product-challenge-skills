"""Check explicitly bound bibliographic evidence against replayed occurrences."""

from collections import defaultdict

from assemble import RECORD_ALIASES, norm
from contract import _anchor_file, _is_anchor, _json_pointers, _pointer_like
from identity import Resolver, signature
from sources import escape, normalized


FIELDS = {"doi", "pmid", "pmcid", "title", "year", "venue"}
FIELD_NAMES = {norm(name): field for field in FIELDS for name in RECORD_ALIASES[field]}
IDENTITY_NAMES = {norm(name): field for field in ("doi", "pmid", "pmcid", "id")
                  for name in RECORD_ALIASES[field]}
PUBLICATION_DATES = {"publication_date", "online_date", "print_date", "issued_date", "posted_date"}
RECORD_SOURCES = ("source_records", "provenance")


def _bound_records(value, path=""):
    if isinstance(value, dict):
        if any(key in value for key in ("field_sources", "field_provenance", *RECORD_SOURCES)):
            yield path, value
        for key, child in value.items():
            yield from _bound_records(child, f"{path}/{escape(key)}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _bound_records(child, f"{path}/{index}")


def _overlap(left, right):
    return left == right or left.startswith(right + "/")


def _located_rows(anchor, index):
    file = _anchor_file(anchor)
    pointers = _json_pointers(anchor)
    if not file or not pointers:
        return [], None
    file, location = file.replace("\\", "/").removeprefix("./"), pointers[0]
    prefix = location
    while True:
        if (file, prefix) in index:
            return index[file, prefix], location[len(prefix):]
        if not prefix:
            return [], None
        prefix = prefix.rsplit("/", 1)[0]


def _matches_field(rows, field, where, claimed):
    observations = []
    for row in rows:
        for key, values in row["observations"].items():
            if key != field and not (field == "year" and key in PUBLICATION_DATES):
                continue
            for observation in values:
                if observation["state"] == "present" and _overlap(where, observation["pointer"]):
                    value = normalized(field, observation["raw"], row["adapter"])
                    given = normalized(field, claimed, row["adapter"])
                    observations.append(value is not None and given is not None
                                        and signature(field, given) == signature(field, value))
    return any(observations) if observations else None


def check_record_bindings(result, ledger):
    """Verify explicit field and occurrence attributions for recognized editions.

    General evidence arrays and relation claims may legitimately cite another
    work, so these checks apply only to declared bibliographic bindings.
    """
    if ledger is None:
        return [], []
    membership = ledger["membership"]
    resolver = Resolver(ledger["occurrences"], membership)
    index = defaultdict(list)
    for row in ledger["occurrences"]:
        if _pointer_like(row["locator"]) and row["id"] in membership:
            index[row["file"], row["locator"]].append(row)
    errors, manual = [], []
    for path, record in _bound_records(result):
        identity = {IDENTITY_NAMES[norm(key)]: value for key, value in record.items()
                    if norm(key) in IDENTITY_NAMES and type(value) in (str, int)}
        if not identity:
            continue
        resolved = resolver.resolve(identity)
        work = resolved["work"]
        if work is None:
            manual.append(f"{path or '/'}: bibliography binding has {resolved['state']} identity")
            continue
        for label in RECORD_SOURCES:
            source_records = record.get(label)
            if not isinstance(source_records, list):
                continue
            for i, anchor in enumerate(source_records):
                if not _is_anchor(anchor):
                    continue
                rows, field = _located_rows(anchor, index)
                if label == "provenance" and field and not any(key in anchor for key in ("occurrence", "batch")):
                    continue
                if rows and all(membership[row["id"]] != work for row in rows):
                    errors.append(f"{path}/{label}/{i}: occurrence belongs to another edition")
        claims = {FIELD_NAMES[norm(key)]: value for key, value in record.items() if norm(key) in FIELD_NAMES}
        for binding in ("field_sources", "field_provenance"):
            fields = record.get(binding)
            if not isinstance(fields, dict):
                continue
            for label, entry in fields.items():
                field = FIELD_NAMES.get(norm(label))
                if not field or not isinstance(entry, dict):
                    continue
                anchor = entry.get("selected", entry)
                if not _is_anchor(anchor):
                    continue
                where = f"{path}/{binding}/{escape(label)}"
                rows, pointer = _located_rows(anchor, index)
                matching = [row for row in rows if membership[row["id"]] == work]
                if rows and not matching:
                    errors.append(f"{where}: field evidence belongs to another edition")
                    continue
                claimed = claims.get(field, entry.get("value"))
                if claimed is None:
                    continue
                matched = _matches_field(matching, field, pointer, claimed)
                if matched is False:
                    errors.append(f"{where}: value disagrees with the bound source field")
                elif matched is None:
                    if field == "year" and any(
                            _overlap(pointer, obs["pointer"]) for row in matching
                            for obs in row["observations"].get("indexed_date", [])):
                        errors.append(f"{where}: source field is an index date")
                    else:
                        manual.append(f"{where}: no recognized replay field at this locator")
    return errors, manual
