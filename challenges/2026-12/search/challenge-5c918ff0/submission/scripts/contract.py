"""JSON Schema subset checks and evidence gates shared by the runner and assembler.

The module deliberately separates three questions:

* ``check_result``  - does the delivered object have the declared shape and the
  input ``case_id`` (mechanical, never invents literature)?
* ``check_artifacts`` - do the named secondary files exist, live at a safe
  relative path, and match the header/count/rows they honestly declare?
* ``check_anchors`` - does each file + pointer / line anchor resolve to the
  literal quote a record claims?

A machine-readable contract may be nested anywhere in the case object, or it may
arrive as a serialized JSON string. ``get_contract`` normalises both and reports
ambiguity conservatively rather than guessing silently.  Nothing here treats an
arbitrary native JSON document as scientific proof: only the declared mechanics
are enforced, and unsupported shapes are returned as manual checks.
"""

import csv
import io
import json
import re
from pathlib import Path


TYPES = {"object": lambda item: isinstance(item, dict), "array": lambda item: isinstance(item, list),
         "string": lambda item: isinstance(item, str), "integer": lambda item: type(item) is int,
         "number": lambda item: type(item) in (int, float), "boolean": lambda item: type(item) is bool,
         "null": lambda item: item is None}

CONTRACT_KEYS = ("output_contract", "result_contract", "contract")
EXAMPLE_KEYS = {"example", "examples", "output_example", "output_examples"}
FILE_KEYS = ("file", "path", "filename")
POINTER_KEYS = ("pointer", "json_pointer")
PLURAL_POINTER_KEYS = ("edge_pointers", "pointers")
LOCATOR_KEYS = ("locator",)
LINE_KEYS = ("lines", "line")
QUOTE_KEYS = ("quote",)
LINK_KEYS = ("rows_from", "result_pointer", "values_from")
HEADER_KEYS = ("header", "headers")
COUNT_KEYS = ("rows", "row_count", "count")


def basic_schema(value, schema, path, errors, unchecked):
    if not isinstance(schema, dict):
        unchecked.add(path + " schema syntax")
        return
    known = {"type", "required", "properties", "items", "enum", "const", "additionalProperties",
             "$schema", "title", "description", "default", "examples", "$comment",
             "minItems", "maxItems", "minLength", "maxLength", "pattern", "minimum", "maximum",
             "exclusiveMinimum", "exclusiveMaximum", "uniqueItems", "minProperties", "maxProperties"}
    unchecked.update(f"{path} {key}" for key in schema.keys() - known)
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if any(kind not in TYPES for kind in types):
            unchecked.add(f"{path} type declaration {types}")
        elif not any(TYPES[kind](value) for kind in types):
            errors.append(f"{path}: expected type {types}")
            return
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: value outside the allowed enum")
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: value differs from const")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(f"{path}: string is shorter than minLength")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{path}: string is longer than maxLength")
        if "pattern" in schema:
            try:
                if re.search(schema["pattern"], value) is None:
                    errors.append(f"{path}: string does not match the declared pattern")
            except re.error:
                unchecked.add(f"{path} pattern syntax")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: value is below minimum")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: value is above maximum")
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            errors.append(f"{path}: value is not above exclusiveMinimum")
        if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
            errors.append(f"{path}: value is not below exclusiveMaximum")
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{path}: fewer items than minItems")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{path}: more items than maxItems")
        if schema.get("uniqueItems"):
            try:
                if len({json.dumps(item, ensure_ascii=False, sort_keys=True) for item in value}) != len(value):
                    errors.append(f"{path}: items are not unique")
            except (TypeError, ValueError):
                unchecked.add(f"{path} uniqueItems comparison")
    if isinstance(value, dict):
        if "minProperties" in schema and len(value) < schema["minProperties"]:
            errors.append(f"{path}: fewer properties than minProperties")
        if "maxProperties" in schema and len(value) > schema["maxProperties"]:
            errors.append(f"{path}: more properties than maxProperties")
    if isinstance(value, dict):
        for field in schema.get("required", []):
            if field not in value:
                errors.append(f"{path}/{field}: required field is missing")
        properties = schema.get("properties", {})
        for key, item in value.items():
            if key in properties:
                basic_schema(item, properties[key], f"{path}/{key}", errors, unchecked)
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}/{key}: unexpected extra field")
            elif isinstance(schema.get("additionalProperties"), dict):
                basic_schema(item, schema["additionalProperties"], f"{path}/{key}", errors, unchecked)
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            basic_schema(item, schema["items"], f"{path}/{index}", errors, unchecked)


def field_contract(contract):
    """Return the declaration map that check_result will validate."""
    if isinstance(contract, list):
        return contract
    if not isinstance(contract, dict):
        return None
    if "properties" in contract or contract.get("type") == "object":
        return contract
    return next((contract[key] for key in ("fields", "required_fields", "required") if key in contract), contract)


# ---------------------------------------------------------------------------
# Contract discovery
# ---------------------------------------------------------------------------

def _looks_like_contract(value):
    if isinstance(value, list):
        return True
    return isinstance(value, dict) and ("properties" in value or value.get("type") == "object"
                                       or bool(set(value) & {"fields", "required_fields"}))


def _normalize_contract(value):
    """Return (contract, problem).  A serialized JSON string is parsed only when
    it decodes to an object or array; anything else is reported, not coerced."""
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None, "empty serialized contract"
        try:
            value = json.loads(text)
        except ValueError as exc:
            return None, f"serialized contract is not valid JSON ({exc})"
    if isinstance(value, (dict, list)):
        return value, None
    return None, f"contract value has unsupported type {type(value).__name__}"


def _walk_contract_candidates(value, path="", depth=0):
    stack = [(path, value, depth)]
    seen = set()
    while stack:
        current_path, item, level = stack.pop()
        if isinstance(item, (dict, list)):
            if id(item) in seen:
                continue
            seen.add(id(item))
        if isinstance(item, dict):
            for key, child in item.items():
                if key in CONTRACT_KEYS:
                    yield level, f"{current_path}/{key}", child
            for key, child in reversed(list(item.items())):
                if key.casefold() not in EXAMPLE_KEYS:
                    stack.append((f"{current_path}/{key}", child, level + 1))
        elif isinstance(item, list):
            for index in range(len(item) - 1, -1, -1):
                stack.append((f"{current_path}/{index}", item[index], level + 1))


def get_contract(case):
    """Return ``(contract, notes)`` for a case object.

    The contract is the shallowest nested ``output_contract``/``result_contract``
    (or schema-like fallback) that can be normalised.  ``notes`` carries any
    conservative manual-review messages, including a warning when several
    unequal contracts are present so the caller never silently picks a guess.
    """
    notes = []
    if case is None:
        return None, ["case is empty; no machine-readable output contract found"]
    if not isinstance(case, (dict, list)):
        return None, [f"case has unsupported type {type(case).__name__}; no contract read"]
    candidates = []
    for depth, path, value in _walk_contract_candidates(case):
        contract, problem = _normalize_contract(value)
        if problem is not None:
            notes.append(f"{path}: {problem}; the contract at that location was not used")
            continue
        if not isinstance(contract, (dict, list)):
            continue
        candidates.append((depth, path, contract))
    if not candidates:
        if _looks_like_contract(case):
            return case, notes
        return None, notes
    distinct = {json.dumps(item[2], ensure_ascii=False, sort_keys=True) for item in candidates}
    if len(distinct) > 1:
        listed = ", ".join(item[1] for item in candidates)
        notes.append("multiple different candidate output contracts found "
                     f"({listed}); validated against the shallowest only - confirm the intended one")
    chosen = min(candidates, key=lambda item: (item[0], CONTRACT_KEYS.index(item[1].rsplit("/", 1)[-1])
                                              if item[1].rsplit("/", 1)[-1] in CONTRACT_KEYS else 99))
    return chosen[2], notes


# ---------------------------------------------------------------------------
# Result shape
# ---------------------------------------------------------------------------

def check_result(case, output):
    errors, unchecked = [], set()
    case_id = next((case[key] for key in ("case_id", "id", "task_id") if isinstance(case, dict) and key in case), None)
    if case_id is None:
        unchecked.add("case identity is absent from input")
    if not isinstance(output, dict):
        return ["result.json must be an object"], []
    if "case_id" not in output or (case_id is not None and (output["case_id"] != case_id or type(output["case_id"]) is not type(case_id))):
        errors.append("result.json case_id differs from input or is absent")
    contract, notes = get_contract(case)
    unchecked.update(notes)
    if isinstance(contract, dict) and ("properties" in contract or contract.get("type") == "object"):
        basic_schema(output, contract, "result", errors, unchecked)
    elif isinstance(contract, (dict, list)):
        fields = field_contract(contract)
        if isinstance(contract, dict):
            unchecked.update(f"contract/{key} requires manual review" for key in contract if key in {
                "artifacts", "files", "notes", "additional_requirements", "deliverables", "format", "description",
            })
        if isinstance(fields, list):
            fields = {(item if isinstance(item, str) else (item.get("name") or item.get("field") or item.get("key"))): item
                      for item in fields if isinstance(item, (str, dict))}
        if isinstance(fields, dict):
            for key, declaration in fields.items():
                if key in {"files", "artifacts", "deliverables", "notes", "description", "format", "additional_requirements"} or not key:
                    unchecked.add(f"contract entry {key!r} requires manual review")
                elif key not in output and not (isinstance(declaration, dict) and declaration.get("required") is False):
                    errors.append(f"result/{key}: declared field is missing")
                elif key in output and isinstance(declaration, dict):
                    schema = {name: item for name, item in declaration.items() if name not in {"name", "field", "key"}
                              and (name != "required" or isinstance(item, list))}
                    basic_schema(output[key], schema, f"result/{key}", errors, unchecked)
        else:
            unchecked.add("field declaration format")
    else:
        unchecked.add("No machine-readable output_contract found")
    return errors, sorted(unchecked)


# ---------------------------------------------------------------------------
# Secondary artifacts
# ---------------------------------------------------------------------------

def _relative_name(descriptor):
    for key in FILE_KEYS:
        value = descriptor.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    name = descriptor.get("name")
    if isinstance(name, str) and re.search(r"\.[A-Za-z0-9]{1,8}$", name.strip()):
        return name.strip()
    return None


def _safe_relative(name):
    text = name.replace("\\", "/").strip()
    if not text:
        return "empty file name"
    if text.startswith("/") or text.startswith("//") or re.match(r"^[A-Za-z]:", text):
        return "absolute or drive path"
    if ".." in text.split("/"):
        return "parent-directory traversal"
    return None


def _format_of(descriptor, path):
    raw = None
    for key in ("format", "type", "kind"):
        value = descriptor.get(key)
        if isinstance(value, str) and value.strip():
            raw = value.strip().casefold().lstrip(".")
            break
    if raw:
        aliases = {"text/csv": "csv", "text/tab-separated-values": "tsv", "application/json": "json"}
        raw = aliases.get(raw, raw)
        return raw
    suffix = path.suffix.casefold().lstrip(".")
    return {"md": "markdown", "htm": "html"}.get(suffix, suffix)


def _declared_header(descriptor):
    for key in HEADER_KEYS:
        value = descriptor.get(key)
        if isinstance(value, list) and value and all(isinstance(item, str) for item in value):
            return list(value)
    columns = descriptor.get("columns")
    if isinstance(columns, list) and columns and all(isinstance(item, str) for item in columns):
        return list(columns)
    return None


def _declared_count(descriptor):
    for key in COUNT_KEYS:
        value = descriptor.get(key)
        if type(value) is int and value >= 0:
            return value
    return None


def _declared_link(descriptor):
    links = []
    for key in LINK_KEYS:
        if key not in descriptor:
            continue
        value = descriptor[key]
        if not isinstance(value, str) or not value.strip():
            return None, f"declared {key} {value!r} is not a non-empty JSON pointer string"
        links.append(value.strip())
    if len(set(links)) > 1:
        return None, f"conflicting result row pointers {links!r}"
    return (links[0] if links else None), None


def _linked_pointer(pointer, descriptor):
    """Resolve a relative row-field pointer against an explicit row locator.

    An absolute pointer already identifies its target and must not be replaced
    or supplemented by a merely valid row locator.  This prevents a bad field
    or quote from being masked by a different, valid row value.
    """
    locator = descriptor.get("locator")
    if pointer.startswith("/") or pointer == "" or not isinstance(locator, str) or not _pointer_like(locator):
        return pointer
    return locator.rstrip("/") + "/" + pointer.lstrip("/")


def _is_input_descriptor(descriptor):
    """Source observations are not generated output declarations."""
    role = descriptor.get("role")
    return descriptor.get("input") is True or (isinstance(role, str) and role.casefold() in {
        "input", "source", "search", "metadata", "reference", "snapshot"})


def _is_optional(descriptor):
    return descriptor.get("required") is False or descriptor.get("optional") is True


def _is_output_declaration(descriptor):
    # Only structurally selected outputs are eligible for generation.
    return (_relative_name(descriptor) is not None
            and not _is_input_descriptor(descriptor)
            and _format_of(descriptor, Path(_relative_name(descriptor))) in {"csv", "tsv"}
            and _declared_header(descriptor) is not None
            and any(key in descriptor for key in LINK_KEYS))


def _column_mapping(descriptor, header):
    columns = descriptor.get("columns")
    if isinstance(columns, list) and columns and all(isinstance(item, dict) for item in columns):
        names, mapping = [], {}
        for item in columns:
            name = item.get("name")
            if not isinstance(name, str):
                return None, None
            names.append(name)
            field = item.get("field") or item.get("key") or name
            if not isinstance(field, str):
                return None, None
            mapping[name] = field
        return names, mapping
    if isinstance(columns, list) and columns and all(isinstance(item, str) for item in columns):
        return list(columns), {item: item for item in columns}
    if header:
        return list(header), {item: item for item in header}
    return None, None


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        return str(value)


def _at(value, pointer):
    if pointer == "":
        return value
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        raise ValueError("not an absolute JSON pointer")
    for part in pointer[1:].split("/"):
        if re.search(r"~(?![01])", part):
            raise ValueError("invalid JSON pointer escape")
        key = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list):
            if not re.fullmatch(r"0|[1-9][0-9]*", key):
                raise KeyError(key)
            value = value[int(key)]
        elif isinstance(value, dict):
            value = value[key]
        else:
            raise TypeError(pointer)
    return value


def _table_matches_result(header, data, result, pointer, descriptor):
    names, mapping = _column_mapping(descriptor, header)
    if not names or mapping is None:
        return None, "CSV/TSV rows are declared to mirror result values but no column mapping is given"
    try:
        values = _at(result, _linked_pointer(pointer, descriptor))
    except (KeyError, IndexError, TypeError, ValueError):
        return False, f"declared result pointer {pointer!r} does not resolve in result.json"
    if not isinstance(values, list):
        return None, f"declared result pointer {pointer!r} is not an array"
    expected = []
    for row in values:
        if isinstance(row, dict):
            missing = [mapping[name] for name in names if mapping[name] not in row]
            if missing:
                return None, f"declared result rows lack mapped field(s) {missing}"
            expected.append([_cell(row.get(mapping[name])) for name in names])
        elif isinstance(row, list):
            expected.append([_cell(item) for item in row])
        else:
            return None, "declared result rows are neither objects nor arrays"
    index = {name: position for position, name in enumerate(header)}
    absent = [name for name in names if name not in index]
    if absent:
        return None, f"mapped column(s) {absent} are absent from the artifact header"
    actual = []
    for row in data:
        actual.append([row[index[name]] if index[name] < len(row) else "" for name in names])
    if actual == expected:
        return True, None
    return False, "CSV/TSV rows differ from the declared result values"


def _read_table(path, delimiter):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = [row for row in csv.reader(stream, delimiter=delimiter, strict=True)]
    if not rows:
        return [], []
    return rows[0], rows[1:]


_DESCRIPTOR_MARKERS = set(FILE_KEYS + HEADER_KEYS + COUNT_KEYS + LINK_KEYS + (
    "format", "type", "kind", "columns", "delimiter", "description", "required", "name"))


def _is_descriptor_dict(value):
    return bool(set(value) & _DESCRIPTOR_MARKERS)


def _iter_descriptors(value):
    if isinstance(value, str):
        yield {"file": value}
    elif isinstance(value, list):
        for item in value:
            yield from _iter_descriptors(item)
    elif isinstance(value, dict):
        if _is_descriptor_dict(value):
            yield value
        else:
            for key, item in value.items():
                if isinstance(item, dict):
                    merged = {"file": key}
                    merged.update(item)
                    yield merged
                elif isinstance(item, str):
                    yield {"file": key, "format": item}


def _artifact_declaration_layers(case, result, include_result=True):
    """Return selected output declarations, lowest priority first.

    Input source declarations are excluded.  Result claims remain a fallback
    for compatibility, but can never override an explicit case/contract output.
    """
    layers = []
    if include_result and isinstance(result, dict):
        for key in ("artifacts", "deliverables"):
            if key in result:
                layers.append(result[key])
    if isinstance(case, dict):
        for key in ("artifacts", "deliverables", "required_artifacts"):
            if key in case:
                layers.append(case[key])
    contract, _ = get_contract(case) if isinstance(case, (dict, list)) else (None, [])
    if isinstance(contract, dict):
        for key in ("artifacts", "files", "deliverables", "required_artifacts"):
            if key in contract:
                layers.append(contract[key])
    return [[descriptor for descriptor in _iter_descriptors(value)
             if isinstance(descriptor, dict) and not _is_input_descriptor(descriptor)]
            for value in layers]


def _artifact_declarations(case, result, include_result=True):
    """Collect verifiable descriptors without letting result claims win."""
    merged = {}
    order = []
    layers = _artifact_declaration_layers(case, result, include_result=include_result)
    for descriptors in layers:
        for descriptor in descriptors:
            name = _relative_name(descriptor)
            key = name.replace("\\", "/") if isinstance(name, str) else None
            if key is None:
                order.append((None, dict(descriptor)))
            elif key in merged:
                if any(descriptor.get(alias) is not None for alias in LINK_KEYS):
                    for alias in LINK_KEYS:
                        merged[key].pop(alias, None)
                merged[key].update({k: v for k, v in descriptor.items() if v is not None})
            else:
                merged[key] = dict(descriptor)
                order.append((key, merged[key]))
    return [item for _, item in order]


def _pending_names(pending_result):
    if pending_result in (None, False):
        return set()
    if pending_result is True:
        return {"result.json"}
    if isinstance(pending_result, (str, Path)):
        return {Path(str(pending_result)).as_posix()}
    if isinstance(pending_result, (list, tuple, set)):
        return {Path(str(item)).as_posix() for item in pending_result}
    return set()


def check_artifacts(case, result, output_dir, pending_result=False):
    """Verify structurally declared secondary files.

    Returns ``(errors, manual)``.  Absolute/traversing paths, missing files,
    empty files, wrong CSV/TSV headers, wrong declared row counts, and rows that
    contradict an explicit result linkage are errors.  Descriptors this function
    cannot interpret stay manual instead of being guessed at.

    ``pending_result=True`` accepts the root ``result.json`` that an assemble
    preflight already holds in memory, so a stale on-disk copy is not required.
    A relative name or list of names may instead name the pending artifact(s).
    """
    errors, manual = [], []
    try:
        root = Path(output_dir).resolve()
    except (TypeError, OSError):
        return ["artifacts: output directory is not usable"], []
    if not root.is_dir():
        return [f"artifacts: output directory does not exist: {output_dir}"], []
    pending = _pending_names(pending_result)
    for descriptor in _artifact_declarations(case, result):
        name = _relative_name(descriptor)
        if name is None:
            manual.append(f"artifact descriptor has no verifiable file path: {json.dumps(descriptor, ensure_ascii=False)}")
            continue
        problem = _safe_relative(name)
        if problem:
            errors.append(f"artifact {name!r}: unsafe path ({problem})")
            continue
        if name.replace("\\", "/") in pending:
            manual.append(f"artifact {name!r}: pending in-memory result accepted without a disk file")
            continue
        target = (root / name.replace("\\", "/")).resolve()
        if not target.is_relative_to(root):
            errors.append(f"artifact {name!r}: resolves outside the output directory")
            continue
        if not target.exists():
            if _is_optional(descriptor):
                manual.append(f"artifact {name!r}: optional declared file is missing")
            else:
                errors.append(f"artifact {name!r}: declared file is missing")
            continue
        if not target.is_file():
            errors.append(f"artifact {name!r}: is not a regular file")
            continue
        if target.stat().st_size == 0:
            errors.append(f"artifact {name!r}: declared file is empty")
            continue
        fmt = _format_of(descriptor, target)
        header = _declared_header(descriptor)
        count = _declared_count(descriptor)
        link, link_problem = _declared_link(descriptor)
        if link_problem:
            manual.append(f"artifact {name!r}: {link_problem}")
        for key in HEADER_KEYS:
            if key in descriptor and header is None:
                manual.append(f"artifact {name!r}: declared header is not a non-empty list of strings")
        for key in COUNT_KEYS:
            if key in descriptor and count is None:
                manual.append(f"artifact {name!r}: declared row count {descriptor[key]!r} is not a non-negative integer")
        if fmt in {"csv", "tsv"}:
            delimiter = descriptor.get("delimiter") or descriptor.get("sep")
            if not isinstance(delimiter, str) or len(delimiter) != 1:
                delimiter = "\t" if fmt == "tsv" else ","
            try:
                actual_header, data = _read_table(target, delimiter)
            except (OSError, UnicodeError, csv.Error) as exc:
                errors.append(f"artifact {name!r}: table cannot be read ({exc})")
                continue
            if header is not None and actual_header != header:
                errors.append(f"artifact {name!r}: header {actual_header!r} differs from declared {header!r}")
                continue
            if count is not None and len(data) != count:
                errors.append(f"artifact {name!r}: has {len(data)} data row(s), declared {count}")
                continue
            if link is not None:
                matched, reason = _table_matches_result(header or actual_header, data, result, link, descriptor)
                if matched is False:
                    errors.append(f"artifact {name!r}: {reason}")
                elif matched is None:
                    manual.append(f"artifact {name!r}: {reason}")
            if header is None and count is None and link is None:
                manual.append(f"artifact {name!r}: CSV/TSV has no declared header, row count, or result linkage")
        elif fmt == "json":
            try:
                json.loads(target.read_text(encoding="utf-8-sig"))
            except (OSError, UnicodeError, ValueError) as exc:
                errors.append(f"artifact {name!r}: declared JSON cannot be parsed ({exc})")
                continue
            manual.append(f"artifact {name!r}: JSON artifact content is not compared against result values")
        elif fmt in {"markdown", "text", "html", "txt"}:
            pass
        else:
            manual.append(f"artifact {name!r}: unknown declared format {fmt!r}; only existence and size checked")
    return sorted(set(errors)), sorted(set(manual))


def materialize_linked_tables(case, result, output_dir):
    """Create missing CSV/TSV tables explicitly linked to result JSON rows.

    This is an optional post-result helper, never a finish gate.  Existing files
    and ``result.json`` are left untouched; unsupported content is reported for
    manual audit.  Each descriptor is isolated so one bad table cannot suppress
    other valid tables.  Returns ``(created_relative_paths, diagnostics)``.
    """
    created, diagnostics = [], []
    try:
        root = Path(output_dir).resolve()
    except (TypeError, OSError):
        return [], ["linked tables: output directory is not usable"]
    if not root.is_dir():
        return [], [f"linked tables: output directory does not exist: {output_dir}"]
    if not (root / "result.json").is_file():
        return [], ["linked tables: result.json is not present; no tables created"]
    for descriptor in _artifact_declarations(case, result, include_result=False):
        name = _relative_name(descriptor)
        if name is None:
            diagnostics.append(f"artifact descriptor has no verifiable file path: {json.dumps(descriptor, ensure_ascii=False)}")
            continue
        problem = _safe_relative(name)
        if problem:
            diagnostics.append(f"artifact {name!r}: unsafe path ({problem})")
            continue
        if name.replace("\\", "/").casefold() == "result.json":
            continue
        if _is_optional(descriptor):
            # An optional table can be supplied manually, but is never demanded.
            target = root / name.replace("\\", "/")
            if not target.exists():
                diagnostics.append(f"artifact {name!r}: optional declared table left for manual delivery")
                continue
        try:
            declared_path = root / name.replace("\\", "/")
            if declared_path.is_symlink():
                diagnostics.append(f"artifact {name!r}: existing link left untouched")
                continue
            target = declared_path.resolve()
        except OSError as exc:
            diagnostics.append(f"artifact {name!r}: path cannot be resolved ({exc})")
            continue
        if not target.is_relative_to(root):
            diagnostics.append(f"artifact {name!r}: resolves outside the output directory")
            continue
        if target.exists() or target.is_symlink():
            diagnostics.append(f"artifact {name!r}: existing file left untouched")
            continue
        if not _is_output_declaration(descriptor):
            diagnostics.append(f"artifact {name!r}: not an explicitly linked CSV/TSV with ordered headers; left for manual audit")
            continue
        header = _declared_header(descriptor)
        supplied_headers = [descriptor[key] for key in HEADER_KEYS if key in descriptor]
        if any(not isinstance(value, list) or not value or
               not all(isinstance(item, str) for item in value) for value in supplied_headers):
            diagnostics.append(f"artifact {name!r}: declared headers must be non-empty lists of strings")
            continue
        if any(value != supplied_headers[0] for value in supplied_headers[1:]):
            diagnostics.append(f"artifact {name!r}: conflicting ordered headers {supplied_headers!r}")
            continue
        if len(set(header)) != len(header):
            diagnostics.append(f"artifact {name!r}: duplicate ordered headers {header!r}")
            continue
        columns = descriptor.get("columns")
        if isinstance(columns, list) and columns and all(isinstance(item, str) for item in columns) and columns != header:
            diagnostics.append(f"artifact {name!r}: columns {columns!r} conflict with headers {header!r}")
            continue
        counts = [descriptor[key] for key in COUNT_KEYS if key in descriptor]
        if any(type(value) is not int or value < 0 for value in counts) or len(set(counts)) > 1:
            diagnostics.append(f"artifact {name!r}: invalid or conflicting row counts {counts!r}")
            continue
        pointer, link_problem = _declared_link(descriptor)
        if link_problem:
            diagnostics.append(f"artifact {name!r}: {link_problem}")
            continue
        pointer = _linked_pointer(pointer, descriptor)
        try:
            values = _at(result, pointer)
        except (KeyError, IndexError, TypeError, ValueError):
            diagnostics.append(f"artifact {name!r}: declared result pointer {pointer!r} does not resolve in result.json")
            continue
        if not isinstance(values, list):
            diagnostics.append(f"artifact {name!r}: declared result pointer {pointer!r} is not an array")
            continue
        if counts and len(values) != counts[0]:
            diagnostics.append(f"artifact {name!r}: result has {len(values)} rows, declared {counts[0]}")
            continue
        names, mapping = _column_mapping(descriptor, header)
        if names != header or mapping is None:
            diagnostics.append(f"artifact {name!r}: ordered column mapping does not match headers")
            continue
        rendered, bad_row = [], None
        for index, row in enumerate(values):
            if isinstance(row, dict):
                missing = [mapping[column] for column in header if mapping[column] not in row]
                if missing:
                    bad_row = f"result row {index} lacks mapped field(s) {missing}"
                    break
                rendered.append([_cell(row[mapping[column]]) for column in header])
            elif isinstance(row, list):
                if len(row) != len(header):
                    bad_row = f"result row {index} has {len(row)} values for {len(header)} headers"
                    break
                rendered.append([_cell(item) for item in row])
            else:
                bad_row = f"result row {index} is neither an object nor an array"
                break
        if bad_row:
            diagnostics.append(f"artifact {name!r}: {bad_row}; no file created")
            continue
        fmt = _format_of(descriptor, target)
        delimiter = descriptor.get("delimiter") or descriptor.get("sep")
        if not isinstance(delimiter, str) or len(delimiter) != 1:
            delimiter = "\t" if fmt == "tsv" else ","
        opened = False
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("x", encoding="utf-8", newline="") as stream:
                opened = True
                writer = csv.writer(stream, delimiter=delimiter, lineterminator="\n")
                writer.writerow(header)
                writer.writerows(rendered)
        except (OSError, UnicodeError, csv.Error) as exc:
            if opened:
                try:
                    target.unlink()
                except OSError:
                    pass
            diagnostics.append(f"artifact {name!r}: table could not be written ({exc})")
            continue
        created.append(target.relative_to(root).as_posix())
        diagnostics.append(f"artifact {name!r}: created from {pointer!r} ({len(rendered)} data rows)")
    return created, diagnostics


# ---------------------------------------------------------------------------
# Evidence anchors
# ---------------------------------------------------------------------------

def _anchor_file(anchor):
    for key in ("file", "source_file", "path"):
        value = anchor.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _is_anchor(value):
    if not isinstance(value, dict):
        return False
    if _anchor_file(value) is None:
        return False
    has_pointer = any(key in value for key in POINTER_KEYS + PLURAL_POINTER_KEYS + LOCATOR_KEYS + LINE_KEYS)
    has_quote = any(key in value and isinstance(value[key], str) for key in QUOTE_KEYS)
    return has_pointer or has_quote


def _walk_anchors(value, path=""):
    if isinstance(value, dict):
        if _is_anchor(value):
            yield path or "/", value
        for key, item in value.items():
            yield from _walk_anchors(item, f"{path}/{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _walk_anchors(item, f"{path}/{index}")


def _pointer_like(value):
    return isinstance(value, str) and (value == "" or value.startswith("/"))


def _line_numbers(anchor):
    numbers = []
    for key in LINE_KEYS:
        value = anchor.get(key)
        if type(value) is int:
            numbers.append(value)
        elif isinstance(value, list):
            numbers.extend(item for item in value if type(item) is int)
    locator = anchor.get("locator")
    if isinstance(locator, str):
        for match in re.findall(r"(?:line|L)\s*[:=#]?\s*(\d+)|[:#]\s*(\d+)", locator):
            numbers.append(int(match[0] or match[1]))
    return [number for number in numbers if number >= 1]


def _quote(anchor):
    for key in QUOTE_KEYS:
        value = anchor.get(key)
        if isinstance(value, str):
            return value
    return None


def _json_pointers(anchor):
    absolute = anchor.get("json_pointer")
    if _pointer_like(absolute):
        return [absolute]
    pointer = anchor.get("pointer")
    locator = next((anchor[key] for key in LOCATOR_KEYS if isinstance(anchor.get(key), str)), None)
    if _pointer_like(locator):
        if pointer is None or pointer == "":
            return [locator]
        if isinstance(pointer, str) and pointer:
            if locator and (pointer == locator or pointer.startswith(locator + "/")):
                return [pointer]
            joined = locator + "/" + pointer.lstrip("/")
            return list(dict.fromkeys([joined, pointer])) if _pointer_like(pointer) else [joined]
    return [pointer] if _pointer_like(pointer) else []


def _plural_pointers(anchor):
    """Return (valid, invalid) members of declared pointer arrays.

    Every member of an ``edge_pointers`` array must resolve, so the caller checks
    each one rather than accepting the first match.
    """
    valid, invalid = [], []
    for key in PLURAL_POINTER_KEYS:
        value = anchor.get(key)
        if isinstance(value, list):
            for item in value:
                (valid if _pointer_like(item) else invalid).append(item)
        elif value is not None:
            invalid.append(value)
    return valid, invalid


def _unsupported_anchor_shape(anchor):
    """Return a reason when a supplied pointer/locator cannot be interpreted."""
    pointer_keys = [key for key in POINTER_KEYS + PLURAL_POINTER_KEYS if key in anchor]
    locator_present = any(key in anchor for key in LOCATOR_KEYS)
    plural, invalid_plural = _plural_pointers(anchor)
    if invalid_plural:
        return f"pointer array member(s) {invalid_plural!r} are not absolute JSON pointers"
    if pointer_keys and not (_json_pointers(anchor) or plural):
        return "supplied pointer is not an absolute JSON pointer or a row locator + field pointer"
    if locator_present:
        locator = next((anchor[key] for key in LOCATOR_KEYS if isinstance(anchor.get(key), str)), None)
        if not _pointer_like(locator) and not _line_numbers(anchor) and not _json_pointers(anchor):
            return f"unsupported locator dialect {locator!r}"
    return None


def _check_anchor(anchor, where, root, errors, manual):
    name = _anchor_file(anchor)
    problem = _safe_relative(name)
    if problem:
        errors.append(f"anchor {where}: unsafe file path {name!r} ({problem})")
        return
    target = (root / name.replace("\\", "/")).resolve()
    if not target.is_relative_to(root):
        errors.append(f"anchor {where}: file resolves outside the input directory")
        return
    if not target.exists():
        errors.append(f"anchor {where}: named evidence file is missing: {name}")
        return
    if not target.is_file():
        errors.append(f"anchor {where}: named evidence path is not a file: {name}")
        return
    try:
        text = target.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        manual.append(f"anchor {where}: file could not be decoded as UTF-8 ({exc})")
        return
    quoted = _quote(anchor)
    pointers = _json_pointers(anchor)
    lines = _line_numbers(anchor)
    is_json = target.suffix.casefold() in {".json", ".jsonl", ".ndjson"}
    document = None
    if is_json and target.suffix.casefold() == ".json":
        try:
            document = json.loads(text)
        except ValueError:
            errors.append(f"anchor {where}: named JSON file cannot be parsed")
            return
    unsupported = _unsupported_anchor_shape(anchor)
    if unsupported:
        manual.append(f"anchor {where}: {unsupported} in {name}")
        return
    plural_pointers, _ = _plural_pointers(anchor)
    if plural_pointers:
        if document is None:
            manual.append(f"anchor {where}: pointer array names a non-JSON file; "
                          f"use named line evidence in {name}")
            return
        failed, resolved_values = [], []
        for pointer in plural_pointers:
            try:
                resolved_values.append(_at(document, pointer))
            except (KeyError, IndexError, TypeError, ValueError):
                failed.append(pointer)
        if failed:
            errors.append(f"anchor {where}: pointer(s) {failed!r} do not resolve in {name}")
            return
        if quoted is not None:
            strings = [value for value in resolved_values if isinstance(value, str)]
            if strings and not any(quoted in value for value in strings):
                errors.append(f"anchor {where}: quote is absent from every value named by the pointer array in {name}")
            elif not strings:
                manual.append(f"anchor {where}: quote cannot be checked against non-string array values in {name}")
        return
    if document is not None and pointers:
        missing = object()
        resolved = missing
        fallback = missing
        for pointer in pointers:
            try:
                value = _at(document, pointer)
            except (KeyError, IndexError, TypeError, ValueError):
                continue
            if quoted is None or isinstance(value, str):
                resolved = value
                break
            if fallback is missing:
                fallback = value
        if resolved is missing and fallback is not missing:
            resolved = fallback
        if resolved is missing:
            errors.append(f"anchor {where}: pointer(s) {pointers!r} do not resolve in {name}")
            return
        if quoted is not None:
            if isinstance(resolved, str):
                if quoted not in resolved:
                    errors.append(f"anchor {where}: quote is not a literal substring at {name}")
            elif isinstance(resolved, list) and all(isinstance(item, str) for item in resolved):
                if not any(quoted in item for item in resolved):
                    errors.append(f"anchor {where}: quote is absent from the string array at {name}")
            elif isinstance(resolved, (int, float)) and not isinstance(resolved, bool):
                if quoted.strip() != str(resolved):
                    errors.append(f"anchor {where}: quote differs from the scalar value at {name}")
            else:
                manual.append(f"anchor {where}: quote cannot be checked against a non-string JSON value at {name}")
        return
    if lines:
        split = text.splitlines()
        selected = []
        for number in lines:
            if number > len(split):
                errors.append(f"anchor {where}: line {number} is outside {name} ({len(split)} line(s))")
                return
            selected.append(split[number - 1])
        if quoted is not None and quoted not in "\n".join(selected):
            errors.append(f"anchor {where}: quote is not on the named line(s) of {name}")
        return
    if pointers:
        manual.append(f"anchor {where}: pointer evidence names a non-JSON file; "
                      f"use named line evidence in {name}")
        return
    if quoted is not None:
        manual.append(f"anchor {where}: quote has no absolute pointer or named line; "
                      f"unsupported evidence shape in {name}")
        return
    manual.append(f"anchor {where}: unsupported evidence shape (needs an absolute pointer, "
                  f"known line, or literal quote) in {name}")


def check_anchors(result, input_dir):
    """Verify file + pointer / line / literal-quote evidence anchors in a result.

    Returns ``(errors, manual)``.  Only shapes that can be checked directly are
    enforced; arbitrary prose or unknown locator dialects stay manual.  Nothing
    assumes a particular DOI, topic, or that the native JSON is scientifically
    correct - it only checks that the quoted locus exists.
    """
    errors, manual = [], []
    try:
        root = Path(input_dir).resolve()
    except (TypeError, OSError):
        return ["anchors: input directory is not usable"], []
    for where, anchor in _walk_anchors(result):
        _check_anchor(anchor, where, root, errors, manual)
    return sorted(set(errors)), sorted(set(manual))
