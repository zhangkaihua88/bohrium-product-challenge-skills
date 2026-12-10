"""Input selection, source provenance and explicit cleaning for a visualization case."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import sqlite3
from contextlib import closing
from pathlib import Path


TABLE_SUFFIXES = {".csv", ".tsv", ".txt", ".data", ".json", ".jsonl", ".sqlite", ".sqlite3", ".db", ".xls", ".xlsx"}
DB_SUFFIXES = {".sqlite", ".sqlite3", ".db"}
SOURCE_KEYS = ("source", "data", "dataset", "datasets", "input", "inputs", "files", "resources", "database", "sqlite", "materials")
NON_DATA_NAMES = {"case.json", "config.json", "challenge.json", "output_contract.json", "data_dictionary.json", "schema.json"}


class CaseError(ValueError):
    """A case or plan needs correction before analysis can continue."""


def sha256_file(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def json_value(value):
    if hasattr(value, "item"):
        return json_value(value.item())
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {str(key): json_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [json_value(item) for item in value]
    return value


def read_object(path):
    value = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise CaseError(f"Expected a JSON object in {path}")
    return value


def input_path(root, value):
    path = (root / str(value)).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise CaseError(f"Input file must exist under the case input directory: {value}")
    return path


def _quote_identifier(name):
    return '"' + str(name).replace('"', '""') + '"'


def _readonly_connection(path):
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)


def sqlite_tables(path):
    with closing(_readonly_connection(path)) as db:
        names = db.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view') "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        return {
            name: [row[1] for row in db.execute(f"PRAGMA table_info({_quote_identifier(name)})")]
            for (name,) in names
        }


def inventory(root):
    entries = []
    for path in sorted(root.rglob("*")):
        if (not path.is_file() or path.suffix.lower() not in TABLE_SUFFIXES
                or path.name.lower() in NON_DATA_NAMES or not path.resolve().is_relative_to(root)):
            continue
        if path.suffix.lower() == ".txt" and re.search(r"(read.?me|license|dictionary|schema)", path.stem, re.I):
            continue
        if any(part.startswith(".") for part in path.relative_to(root).parts):
            continue
        item = {"path": path.relative_to(root).as_posix(), "bytes": path.stat().st_size}
        if path.suffix.lower() in DB_SUFFIXES:
            try:
                item["tables"] = sqlite_tables(path)
            except sqlite3.Error as error:
                item["error"] = str(error)
        entries.append(item)
    return entries


def _file_references(node):
    if isinstance(node, str) and Path(node).suffix.lower() in TABLE_SUFFIXES:
        if Path(node).name.lower() not in NON_DATA_NAMES:
            yield node
    elif isinstance(node, dict):
        for key, value in node.items():
            if key not in {"data_dictionary", "dictionary", "output_contract", "schema", "description", "citation", "doi"}:
                yield from _file_references(value)
    elif isinstance(node, list):
        for value in node:
            if not isinstance(value, dict) or not {"records", "rows"}.intersection(value):
                yield from _file_references(value)


def _records(node):
    if isinstance(node, list) and node and all(isinstance(row, dict) for row in node):
        return node
    if isinstance(node, dict):
        for key in ("records", "rows", "items", "data"):
            result = _records(node.get(key))
            if result is not None:
                return result
    return None


def select_source(case, plan, root):
    explicit = plan.get("source")
    if explicit is not None:
        explicit = {"path": explicit} if isinstance(explicit, str) else explicit
        if not isinstance(explicit, dict) or "path" not in explicit:
            raise CaseError("plan.source needs a path")
        return dict(explicit), None

    references = dict.fromkeys(
        filename for key in SOURCE_KEYS if key in case for filename in _file_references(case[key])
    )
    inline = next(
        (found for key in ("records", "rows", "data", "table")
         if (found := _records(case.get(key))) is not None),
        None,
    )
    if references:
        if len(references) != 1:
            raise CaseError(f"Several referenced tables: {list(references)}. Select plan.source.path explicitly.")
        path = next(iter(references))
        details = next(
            (case[key] for key in SOURCE_KEYS
             if isinstance(case.get(key), dict) and path in list(_file_references(case[key]))),
            {},
        )
        source = {"path": path}
        for key in ("table", "query", "sql", "delimiter", "encoding", "header", "columns", "sheet", "records_key"):
            if key in details:
                source[key] = details[key]
        for key in ("table", "query", "sql"):
            if isinstance(case.get(key), str) and key not in source:
                source[key] = case[key]
        return source, None
    if inline is not None:
        return None, inline
    candidates = inventory(root)
    if len(candidates) == 1:
        return {"path": candidates[0]["path"]}, None
    raise CaseError(f"Select a source. Discovered tables: {[entry['path'] for entry in candidates]}")


def _load_sqlite(path, source):
    import pandas as pd

    tables = sqlite_tables(path)
    table = source.get("table")
    query = source.get("query") or source.get("sql")
    if table is not None and table not in tables:
        raise CaseError(f"Table {table!r} absent. Available tables: {list(tables)}")
    if query is None:
        if table is None:
            if len(tables) != 1:
                raise CaseError(f"Select plan.source.table or query. SQLite tables: {list(tables)}")
            table = next(iter(tables))
        query = f"SELECT * FROM {_quote_identifier(table)}"
    if not isinstance(query, str) or not re.match(r"\s*(?:SELECT|WITH)\b", query, re.IGNORECASE):
        raise CaseError("SQLite query must be a read-only SELECT or WITH … SELECT")

    def authorize(action, _first, _second, _database, _trigger):
        allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}
        return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY

    with closing(_readonly_connection(path)) as db:
        db.set_authorizer(authorize)
        frame = pd.read_sql_query(query, db, coerce_float=False)
    return frame, {"table": table, "query": query, "tables_available": list(tables)}


def _load_text_table(path, source):
    import pandas as pd

    encodings = [source["encoding"]] if source.get("encoding") else ["utf-8-sig", "gb18030"]
    for encoding in encodings:
        try:
            with path.open(encoding=encoding, newline="") as stream:
                sample = stream.read(30000)
        except UnicodeDecodeError:
            continue
        delimiter = source.get("delimiter")
        if delimiter is None:
            try:
                delimiter = csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
            except csv.Error:
                delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
        has_header = source.get("header", True)
        if not isinstance(has_header, bool):
            raise CaseError("source.header is a boolean")
        with path.open(encoding=encoding, newline="") as stream:
            first = next(csv.reader(stream, delimiter=delimiter), [])
        if has_header and not source.get("columns") and len(first) != len(set(first)):
            raise CaseError(f"Column labels in {path.name} are duplicated; provide source.columns")
        frame = pd.read_csv(
            path, sep=delimiter, encoding=encoding, header=0 if has_header else None,
            names=source.get("columns"), keep_default_na=False, na_values=[""],
        )
        return frame, {"delimiter": delimiter, "encoding": encoding, "header": has_header}
    raise CaseError(f"Unable to decode {path.name}; specify source.encoding")


def load_table(case, plan, root, case_path):
    import pandas as pd

    source, records = select_source(case, plan, root)
    if records is not None:
        frame = pd.DataFrame.from_records(records)
        path = case_path
        location = {"kind": "inline", "path": path.relative_to(root).as_posix()}
    else:
        path = input_path(root, source["path"])
        extension = path.suffix.lower()
        location = {"kind": "file", "path": path.relative_to(root).as_posix()}
        if extension in DB_SUFFIXES:
            frame, sql_info = _load_sqlite(path, source)
            location.update({"kind": "sqlite", **sql_info})
        elif extension in {".json", ".jsonl"}:
            if extension == ".jsonl":
                records = [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
            else:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                if source.get("records_key"):
                    data = data[source["records_key"]]
                records = _records(data)
            if not records or not all(isinstance(row, dict) for row in records):
                raise CaseError("JSON input must contain a list of record objects")
            frame = pd.DataFrame.from_records(records)
        elif extension in {".xlsx", ".xls"}:
            frame = pd.read_excel(path, sheet_name=source.get("sheet", 0), keep_default_na=False, na_values=[""])
            location["sheet"] = source.get("sheet", 0)
        elif extension in TABLE_SUFFIXES:
            frame, text_info = _load_text_table(path, source)
            location.update(text_info)
        else:
            raise CaseError(f"Unsupported table extension {extension!r}")
        source["path"] = location["path"]
    frame.columns = frame.columns.map(str)
    if frame.empty or frame.columns.has_duplicates:
        raise CaseError("Source is empty or column names are ambiguous")
    row_key = "source_row"
    while row_key in frame.columns:
        row_key = "_" + row_key
    frame.index = pd.RangeIndex(1, len(frame) + 1, name=row_key)
    location.update({
        "sha256": sha256_file(path), "rows": len(frame), "columns": list(frame.columns),
        "row_key": row_key, "row_key_definition": "1-based record position in the selected table or query result",
        "rows_ordered_by_query": bool(re.search(r"\bORDER\s+BY\b", location.get("query", ""), re.I)),
    })
    return frame, location, source


def data_dictionary(case, plan, root, frame):
    raw = plan.get("dictionary", case.get("data_dictionary", case.get("dataDictionary", case.get("columns", {}))))
    path = None
    if isinstance(raw, str):
        path = input_path(root, raw)
        raw = read_object(path)
    if isinstance(raw, dict) and isinstance(raw.get("columns"), (list, dict)):
        raw = raw["columns"]
    if isinstance(raw, list):
        raw = {(item.get("name") or item.get("column") or item.get("field")): item
               for item in raw if isinstance(item, dict)}
    raw = raw if isinstance(raw, dict) else {}
    lookup = {}
    for name in frame.columns:
        detail = raw.get(name)
        if isinstance(detail, str):
            detail = {"description": detail}
        detail = detail if isinstance(detail, dict) else {}
        unit = detail.get("unit", detail.get("units")) or ""
        description = detail.get("description") or detail.get("meaning") or ""
        lookup[name] = {
            "label": str(detail.get("label") or name), "description": str(description), "unit": str(unit),
            "type": str(detail.get("type") or detail.get("dtype") or "").lower(),
            "role": str(detail.get("role") or "").lower(),
            "origin": "provided" if detail else "column header",
        }
    return lookup, path


def prepare_table(raw, dictionary, cleaning, panels):
    import numpy as np
    import pandas as pd

    frame = raw.copy()
    extras = cleaning.get("missing_tokens", [])
    if isinstance(extras, str) or not isinstance(extras, list):
        raise CaseError("cleaning.missing_tokens must be a list")
    if extras:
        frame = frame.replace(extras, np.nan)
    requested_numbers = set(cleaning.get("numeric_columns", []))
    requested_groups = set()
    for panel in panels:
        kind = panel.get("type")
        if panel.get("y"):
            requested_numbers.add(panel["y"])
        if kind in {"box_strip", "bar_mean_err", "bar_count"}:
            requested_groups.add(panel.get("x"))
        if kind == "scatter" and panel.get("x"):
            requested_numbers.add(panel["x"])
        if panel.get("group"):
            requested_groups.add(panel["group"])
        if kind == "corr_heatmap":
            requested_numbers.update(panel.get("columns", []))
    casts = []
    for column, info in dictionary.items():
        series = frame[column]
        dtype = info["type"]
        if column in requested_numbers or dtype in {"numeric", "number", "float", "integer", "continuous", "int"}:
            converted = pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan)
        elif dtype in {"date", "time", "datetime", "timestamp"}:
            converted = pd.to_datetime(series, errors="coerce", format="mixed")
        elif dtype in {"category", "categorical", "label", "string"} or column in requested_groups:
            converted = series
        elif pd.api.types.is_numeric_dtype(series):
            converted = series.replace([np.inf, -np.inf], np.nan)
        else:
            numeric = pd.to_numeric(series, errors="coerce")
            converted = numeric if series.notna().any() and int(numeric.notna().sum()) == int(series.notna().sum()) else series
        lost = converted.isna() & series.notna()
        if lost.any():
            casts.append({"column": column, "n": int(lost.sum()), "source_rows": frame.index[lost].tolist()})
        frame[column] = converted
    raw_duplicates = raw.duplicated()
    duplicate_policy = cleaning.get("duplicates", "keep")
    if duplicate_policy not in {"keep", "drop_exact"}:
        raise CaseError("cleaning.duplicates is keep or drop_exact")
    removed = raw.index[raw_duplicates].tolist() if duplicate_policy == "drop_exact" else []
    if removed:
        frame = frame.drop(index=removed)
    report = {
        "rules": ["Raw values preserved in source snapshot", "Missing and non-finite cells excluded per analysis",
                  "No outlier removal", f"Exact duplicate policy: {duplicate_policy}"],
        "duplicate_policy": duplicate_policy, "duplicates_detected_raw": int(raw_duplicates.sum()),
        "duplicates_removed": len(removed), "removed_source_rows": removed,
        "missing_tokens": extras, "conversion_issues": casts,
        "missing_raw": {column: int(raw[column].isna().sum()) for column in raw},
        "missing_cleaned": {column: int(frame[column].isna().sum()) for column in frame},
    }
    return frame, report
