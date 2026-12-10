"""Isolated, offline delivery of an already-authored native v1.3 result.

The caller owns semantic selection.  This module only resolves explicitly
declared result links, validates a private draft, and publishes generated
CSV/TSV files before ``result.json``.  It deliberately does not infer a table
from a filename, column name, or prose description.
"""

import csv
import hashlib
import io
import json
import os
import re
import tempfile
from pathlib import Path

from contract import (
    LINK_KEYS,
    _artifact_declarations,
    _at,
    _cell,
    _declared_header,
    _format_of,
    _relative_name,
    _safe_relative,
    check_anchors,
    check_artifacts,
    check_result,
    get_contract,
)
from provenance import check_record_bindings
from sources import load_json, write_json


def _json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2,
                       allow_nan=False) + "\n").encode("utf-8")


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _name_key(name):
    return name.replace("\\", "/").casefold()


def _safe_name(name):
    """Return (normalized relative name, error), stricter than contract paths."""
    if not isinstance(name, str) or not name.strip():
        return None, "artifact has no non-empty path/file name"
    normalized = name.strip().replace("\\", "/")
    problem = _safe_relative(normalized)
    if problem:
        return None, problem
    parts = normalized.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        return None, "empty, current-directory, or parent path component"
    if re.match(r"^[A-Za-z]:", normalized) or normalized.startswith("//"):
        return None, "absolute or drive path"
    if parts[-1].casefold() == "result.json" and normalized != "result.json":
        return None, "result.json is reserved for the root native result"
    # Windows device names are unsafe even when they do not escape the root.
    stem = parts[-1].split(".", 1)[0].casefold()
    if stem in {"con", "prn", "aux", "nul"} or re.fullmatch(r"(com|lpt)[1-9]", stem):
        return None, "Windows device basename"
    return normalized, None


def _explicit_artifacts(case):
    """Use case declarations for generation, excluding result-authored claims.

    Returns (descriptors, errors).  Ambiguous or malformed declarations are
    errors, not an invitation to search the rest of the case or result object.
    """
    _, notes = get_contract(case) if isinstance(case, (dict, list)) else (None, [])
    if any(note.startswith("multiple different candidate output contracts") for note in notes):
        return [], ["multiple different candidate output contracts make artifact generation ambiguous"]
    return _artifact_declarations(case, {}), []


def _columns(descriptor, header):
    columns = descriptor.get("columns")
    if isinstance(columns, list) and columns and all(isinstance(item, dict) for item in columns):
        names, mapping = [], {}
        for column in columns:
            name = column.get("name")
            field = column.get("field", column.get("key", name))
            if not isinstance(name, str) or not name or not isinstance(field, str) or not field:
                return None, "columns require non-empty name and field/key strings"
            if name in names:
                return None, f"duplicate output column {name!r}"
            names.append(name)
            mapping[name] = field
        if header is not None and names != header:
            return None, "column names differ from the declared header/order"
        return names, mapping
    names = header
    if names is not None and len(set(names)) != len(names):
        return None, "declared header contains duplicate columns"
    # Match contract._column_mapping: a plain header maps same-named fields.
    return names, ({name: name for name in names} if names is not None else None)


def _linked_table(descriptor, result):
    """Return (header, rows, error) for an explicitly linked CSV/TSV.

    No filename/header heuristics are used: a format and a result pointer are
    both mandatory.  Array rows are positional; object rows use the declared
    column mapping.  True empty arrays produce a header-only table.
    """
    name, problem = _safe_name(_relative_name(descriptor))
    if problem:
        return None, None, problem
    # _relative_name has already stripped surrounding whitespace.
    fmt = _format_of(descriptor, Path(name))
    if fmt not in {"csv", "tsv"}:
        return None, None, None
    pointers = [descriptor[key] for key in LINK_KEYS
                if key in descriptor and descriptor[key] is not None]
    if not pointers:
        return None, None, None
    if any(not isinstance(pointer, str) or not pointer.strip() for pointer in pointers):
        return None, None, f"{name}: result linkage must be a non-empty JSON pointer"
    pointers = [pointer.strip() for pointer in pointers]
    if len(set(pointers)) != 1:
        return None, None, f"{name}: conflicting result linkage declarations"
    pointer = pointers[0]
    header = _declared_header(descriptor)
    names, mapping = _columns(descriptor, header)
    if names is None:
        return None, None, f"{name}: {mapping}"
    try:
        values = _at(result, pointer)
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        return None, None, f"{name}: result pointer {pointer!r} does not resolve ({exc})"
    if not isinstance(values, list):
        return None, None, f"{name}: result pointer {pointer!r} is not an array"
    rows = []
    for index, row in enumerate(values):
        if isinstance(row, dict):
            if mapping is None:
                return None, None, f"{name}: object rows require columns with field/key mappings"
            missing = [field for field in mapping.values() if field not in row]
            if missing:
                return None, None, f"{name}: result row {index} lacks mapped field(s) {missing}"
            rows.append([_cell(row[mapping[column]]) for column in names])
        elif isinstance(row, list):
            if len(row) != len(names):
                return None, None, f"{name}: result row {index} has {len(row)} values, expected {len(names)}"
            rows.append([_cell(value) for value in row])
        else:
            return None, None, f"{name}: result row {index} is neither an object nor an array"
    return names, rows, None


def _table_bytes(header, rows, descriptor, name):
    fmt = _format_of(descriptor, Path(name))
    delimiter = descriptor.get("delimiter", descriptor.get("sep", "\t" if fmt == "tsv" else ","))
    if not isinstance(delimiter, str) or len(delimiter) != 1:
        raise ValueError(f"{name}: delimiter must be one character")
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, delimiter=delimiter, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8")


def _target(root, name):
    target = root / name
    resolved = target.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(f"{name}: path resolves outside the output directory")
    return target, resolved


def _copy_existing(descriptor, output_root, stage_root, seen):
    """Validate actual existing required files via a read-only stage copy."""
    name = _relative_name(descriptor)
    safe, problem = _safe_name(name)
    if problem:
        raise ValueError(f"{name!r}: {problem}")
    key = _name_key(safe)
    if key in seen:
        raise ValueError(f"{safe}: duplicate/case-colliding artifact declaration")
    seen.add(key)
    if safe == "result.json":
        return None
    target, resolved = _target(output_root, safe)
    if not resolved.exists():
        return None
    if not resolved.is_file():
        raise ValueError(f"{safe}: existing artifact is not a regular file")
    if target.is_symlink():
        raise ValueError(f"{safe}: existing linked artifact is a symlink; refusing to replace it")
    staged = stage_root / safe
    if staged.is_file():
        return safe
    staged.parent.mkdir(parents=True, exist_ok=True)
    staged.write_bytes(resolved.read_bytes())
    return safe


def _atomic_write(target, data):
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=".delivery-", dir=target.parent)
    temporary = Path(temporary)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def _relative_to(path, root):
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return str(path)


def _last_generated(receipt_file, output_root):
    try:
        prior = load_json(receipt_file)
        if prior.get("output_dir") == str(output_root) and isinstance(prior.get("generated"), dict):
            return prior["generated"]
    except (OSError, ValueError, AttributeError):
        pass
    return {}


def finalize(case, result, input_root, output_dir, work_dir, *, ledger=None) -> dict:
    """Validate and publish a native result plus explicitly linked tables.

    Returns exactly ``final_written``, ``errors``, ``manual``, ``files``, and
    ``receipt``.  ``files`` contains published names relative to ``output_dir``
    (empty on failure).  The receipt identifies the private draft and hashes;
    drafts are never presented as a previous or current verified result.
    """
    errors, manual = [], []
    output_root = Path(output_dir)
    work_root = Path(work_dir)
    receipt = {
        "scope": ["result_shape", "evidence_anchors", "declared_artifacts",
                  "linked_csv_tsv_values"],
        "result_sha256": None,
        "case_sha256": None,
        "artifacts": {},
        "draft": None,
        "published": False,
    }
    stage_root = None
    changes = {}
    try:
        receipt["case_sha256"] = _sha256(_json_bytes(case))
        result_bytes = _json_bytes(result)
        receipt["result_sha256"] = _sha256(result_bytes)
    except (TypeError, ValueError, RecursionError) as exc:
        errors.append(f"result/case cannot be serialized as JSON ({exc})")
        return {"final_written": False, "errors": errors, "manual": manual,
                "files": [], "receipt": receipt}

    # Fail closed on malformed native data, but retain a private draft when
    # possible so the caller can inspect exactly what was rejected.
    shape_errors, shape_manual = check_result(case, result)
    errors.extend(shape_errors)
    manual.extend(shape_manual)
    anchor_errors, anchor_manual = check_anchors(result, input_root)
    errors.extend(anchor_errors)
    manual.extend(anchor_manual)
    if ledger is not None:
        binding_errors, binding_manual = check_record_bindings(result, ledger)
        errors.extend(binding_errors)
        manual.extend(binding_manual)
        receipt["scope"].append("recognized_edition_bindings")

    descriptors, declaration_errors = _explicit_artifacts(case)
    errors.extend(declaration_errors)
    generated = {}
    seen = set()
    for descriptor in descriptors:
        name = _relative_name(descriptor)
        safe, problem = _safe_name(name)
        if problem:
            errors.append(f"artifact {name!r}: {problem}")
            continue
        key = _name_key(safe)
        if key in seen:
            errors.append(f"{safe}: duplicate/case-colliding artifact declaration")
            continue
        seen.add(key)
        if safe == "result.json":
            if _format_of(descriptor, Path(safe)) != "json" or any(
                    key in descriptor for key in (*LINK_KEYS, "header", "headers", "columns")):
                errors.append("result.json: the primary result declaration conflicts with a secondary table")
            continue
        header, rows, problem = _linked_table(descriptor, result)
        if problem:
            errors.append(problem)
        elif header is not None:
            try:
                generated[safe] = _table_bytes(header, rows, descriptor, safe)
            except (TypeError, ValueError, csv.Error) as exc:
                errors.append(f"{safe}: linked table cannot be written ({exc})")

    try:
        output_root = output_root.resolve()
        work_root = work_root.resolve()
        if work_root.is_relative_to(output_root):
            raise ValueError("work_dir must be outside output_dir")
        if any(path.is_relative_to(Path(input_root).resolve()) for path in (output_root, work_root)):
            raise ValueError("work and output directories must be outside the evidence root")
        output_root.mkdir(parents=True, exist_ok=True)
        work_root.mkdir(parents=True, exist_ok=True)
        ownership_file = work_root / ".delivery-ownership.json"
        owned = _last_generated(ownership_file, output_root)
        stage_root = Path(tempfile.mkdtemp(prefix="delivery-draft-", dir=work_root))
        (stage_root / "result.json").write_bytes(result_bytes)
        for name, data in generated.items():
            target, _ = _target(output_root, name)
            previous = None
            if target.is_symlink() or target.exists():
                if target.is_symlink() or not target.is_file() or name not in owned:
                    continue
                previous = target.read_bytes()
                if _sha256(previous) != owned[name] or previous == data:
                    continue
            staged = stage_root / name
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_bytes(data)
            changes[name] = previous

        # Build a complete private validation view.  Existing required files
        # are copied byte-for-byte from output; publication never writes them.
        copied = set()
        for descriptor in _artifact_declarations(case, result):
            if _relative_name(descriptor) is None:
                continue  # check_artifacts reports unverifiable descriptors as manual
            try:
                _copy_existing(descriptor, output_root, stage_root, copied)
            except (OSError, ValueError) as exc:
                errors.append(str(exc))

        artifact_errors, artifact_manual = check_artifacts(case, result, stage_root)
        errors.extend(artifact_errors)
        manual.extend(artifact_manual)
        for item in stage_root.rglob("*"):
            if item.is_file() and item != stage_root / "result.json":
                receipt["artifacts"][item.relative_to(stage_root).as_posix()] = _sha256(item.read_bytes())
        receipt["draft"] = _relative_to(stage_root, work_root)
    except (OSError, ValueError, TypeError) as exc:
        errors.append(f"private delivery draft could not be prepared ({exc})")
        if stage_root is not None:
            receipt["draft"] = _relative_to(stage_root, work_root)

    errors = sorted(set(errors))
    manual = sorted(set(manual))
    if errors:
        return {"final_written": False, "errors": errors, "manual": manual,
                "files": [], "receipt": receipt}

    # Only new or unchanged tool-owned tables can be replaced. Write the main
    # result last and restore previous output bytes on ordinary I/O failure.
    backups = {}
    wrote = []
    try:
        for name, previous in changes.items():
            target, _ = _target(output_root, name)
            if target.is_symlink() or (target.read_bytes() if target.exists() else None) != previous:
                raise ValueError(f"{name}: file changed after preflight")
            if previous is not None:
                backups[name] = previous
            _atomic_write(target, generated[name])
            wrote.append(name)
        final = output_root / "result.json"
        if final.exists() or final.is_symlink():
            if final.is_symlink() or not final.is_file():
                raise ValueError("result.json exists but is not a regular non-symlink file")
            backups["result.json"] = final.read_bytes()
        _atomic_write(final, result_bytes)
        wrote.append("result.json")
    except (OSError, ValueError, TypeError) as exc:
        errors.append(f"publication failed; previous output restored ({exc})")
        for name in reversed(wrote):
            target = output_root / name
            try:
                if name in backups:
                    _atomic_write(target, backups[name])
                else:
                    target.unlink(missing_ok=True)
            except OSError as rollback_error:
                errors.append(f"rollback could not restore {name}: {rollback_error}")
        receipt["published"] = False
        return {"final_written": False, "errors": sorted(set(errors)), "manual": manual,
                "files": [], "receipt": receipt}

    generated_hashes = {name: digest for name, digest in receipt["artifacts"].items()
                        if name in changes or owned.get(name) == digest}
    try:
        write_json(ownership_file, {"output_dir": str(output_root), "generated": generated_hashes})
    except OSError as exc:
        manual.append(f"Linked table ownership could not be recorded: {exc}")
    receipt["published"] = True
    return {"final_written": True, "errors": [], "manual": manual,
            "files": wrote, "receipt": receipt}
