"""Input selection, source provenance and explicit cleaning for a visualization case."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import operator
import re
import sqlite3
from contextlib import closing
from io import StringIO
from pathlib import Path


TABLE_SUFFIXES = {".csv", ".tsv", ".txt", ".data", ".json", ".jsonl", ".sqlite", ".sqlite3", ".db", ".xls", ".xlsx"}
DB_SUFFIXES = {".sqlite", ".sqlite3", ".db"}
SOURCE_KEYS = ("source", "data", "dataset", "datasets", "input", "inputs", "files", "resources", "database", "sqlite", "materials")
SOURCE_OPTIONS = ("table", "query", "sql", "delimiter", "encoding", "header", "columns", "sheet", "records_key")
NON_DATA_ROLES = {"documentation", "readme", "license", "metadata", "dictionary", "data_dictionary", "schema", "contract"}
NON_DATA_NAMES = {"case.json", "config.json", "challenge.json", "output_contract.json", "data_dictionary.json", "schema.json"}
NUMERIC_TYPES = {"numeric", "number", "float", "integer", "continuous", "int"}
TEXT_TYPES = {"category", "categorical", "label", "string", "text", "identifier"}
TEXT_ROLES = {"id", "identifier", "group", "class", "label", "category", "experimental_unit", "analysis_unit"}
DATE_TYPES = {"date", "time", "datetime", "timestamp"}
ORDERED_FILTERS = {"ge": operator.ge, "gt": operator.gt, "le": operator.le, "lt": operator.lt}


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


def _source_references(node, options):
    if isinstance(node, str) and Path(node).suffix.lower() in TABLE_SUFFIXES:
        if Path(node).name.lower() not in NON_DATA_NAMES:
            yield Path(node).as_posix(), options
    elif isinstance(node, dict):
        role = str(node.get("role", "")).strip().lower().replace("-", "_").replace(" ", "_")
        if role in NON_DATA_ROLES:
            return
        declared = {key: node[key] for key in SOURCE_OPTIONS if key in node}
        if "sql" in declared:
            declared.setdefault("query", declared.pop("sql"))
        options = {**options, **declared}
        for key, value in node.items():
            if key not in SOURCE_OPTIONS and key not in {
                "data_dictionary", "dictionary", "output_contract", "schema", "description", "citation",
                "doi", "role", "records", "rows",
            }:
                yield from _source_references(value, options)
    elif isinstance(node, list):
        for value in node:
            if not isinstance(value, dict) or not {"records", "rows"}.intersection(value):
                yield from _source_references(value, options)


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
        if not isinstance(explicit, dict) or not isinstance(explicit.get("path"), str) or not explicit["path"].strip():
            raise CaseError("plan.source needs a path")
        explicit = dict(explicit)
        if "sql" in explicit:
            explicit.setdefault("query", explicit.pop("sql"))
    references = {}
    for key in SOURCE_KEYS:
        for path, options in _source_references(case.get(key), {}):
            references.setdefault(path, []).append(options)
    inline = next(
        (found for key in ("records", "rows", "data", "table")
         if (found := _records(case.get(key))) is not None),
        None,
    )
    if references or explicit is not None:
        if explicit is None and len(references) != 1:
            raise CaseError(f"Several referenced tables: {list(references)}. Select plan.source.path explicitly.")
        path = Path(explicit["path"]).as_posix() if explicit is not None else next(iter(references))
        selected = references.get(path, [])
        details = {}
        for declaration in selected:
            for key, value in declaration.items():
                if key in details and details[key] != value and key not in (explicit or {}):
                    raise CaseError(f"Conflicting source.{key} declarations for {path}. Set the value in plan.source.")
                details[key] = value
        if selected or not references:
            for key in ("table", "query", "sql"):
                name = "query" if key == "sql" else key
                if isinstance(case.get(key), str):
                    details.setdefault(name, case[key])
        if explicit and "table" in explicit and "query" not in explicit and details.get("query") and (
            details.get("table") != explicit["table"]
        ):
            raise CaseError("A new table needs an explicit query or query: null to replace the declared SQL")
        source = {**details, **(explicit or {}), "path": path}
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


def _has_header(source):
    value = source.get("header", True)
    if not isinstance(value, bool):
        raise CaseError("source.header is a boolean")
    return value


def _column_names(path, source, header, width):
    columns = source.get("columns")
    if columns is None:
        columns = header if header is not None else list(map(str, range(width)))
    if not isinstance(columns, list) or not all(isinstance(label, str) and label.strip() for label in columns):
        raise CaseError("Column names must be a list of non-empty strings")
    if len(columns) != width or len(set(columns)) != width:
        raise CaseError(f"Column names in {path.name} differ in number or are duplicated")
    return columns


def _load_text_table(path, source):
    import pandas as pd

    has_header = _has_header(source)
    encodings = [source["encoding"]] if source.get("encoding") else ["utf-8-sig", "gb18030"]
    for encoding in encodings:
        try:
            with path.open(encoding=encoding, newline="") as stream:
                text = stream.read()
        except UnicodeDecodeError:
            continue
        delimiter = source.get("delimiter")
        if delimiter is None:
            try:
                sample = "\n".join(text.splitlines()[:30])
                delimiter = csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
            except csv.Error:
                expected = {".tsv": "\t", ".csv": ","}.get(path.suffix.lower())
                if expected is None:
                    raise CaseError(f"Specify source.delimiter for {path.name}")
                delimiter = expected
        if not isinstance(delimiter, str) or len(delimiter) != 1:
            raise CaseError("source.delimiter must be a single character")
        reader = csv.reader(StringIO(text, newline=""), delimiter=delimiter, strict=True)
        records = [row for row in reader if row]
        if not records:
            raise CaseError(f"{path.name} has no tabular records")
        header = records.pop(0) if has_header else None
        width = len(header if has_header else records[0])
        columns = _column_names(path, source, header, width)
        wrong_width = next((idx for idx, row in enumerate(records, 1) if len(row) != width), None)
        if wrong_width is not None:
            raise CaseError(f"{path.name}: data record {wrong_width} has {len(records[wrong_width-1])} fields, expected {width}")
        frame = pd.DataFrame(([value if value != "" else None for value in row] for row in records), columns=columns)
        return frame, {"delimiter": delimiter, "encoding": encoding, "header": has_header}
    raise CaseError(f"Unable to decode {path.name}; specify source.encoding")


def _load_excel_table(path, source):
    import pandas as pd

    sheet, has_header = source.get("sheet", 0), _has_header(source)
    if type(sheet) not in {str, int}:
        raise CaseError("source.sheet must be a sheet name or index")
    engine = "xlrd" if path.suffix.lower() == ".xls" else "openpyxl"
    try:
        table = pd.read_excel(path, sheet_name=sheet, header=None, dtype=object,
                              keep_default_na=False, na_values=[""], engine=engine)
    except ImportError as error:
        raise CaseError(f"{path.suffix} input requires {engine}. See requirements-excel.txt.") from error
    if table.empty:
        raise CaseError(f"{path.name} has no tabular records in sheet {sheet!r}")
    header = ["" if pd.isna(value) else str(value) for value in table.iloc[0]] if has_header else None
    frame = table.iloc[1:].copy() if has_header else table
    frame.columns = _column_names(path, source, header, table.shape[1])
    return frame, {"sheet": sheet, "header": has_header}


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
            frame, excel_info = _load_excel_table(path, source)
            location.update(excel_info)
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
    reference = raw.get("path") if isinstance(raw, dict) and set(raw) <= {"path", "description"} else raw
    if isinstance(reference, str):
        path = input_path(root, reference)
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(raw, dict):
        schema = raw.get("schema")
        if isinstance(schema, dict) and ("properties" in schema or "columns" in schema):
            raw = schema
        if isinstance(raw.get("columns"), (list, dict)):
            raw = raw["columns"]
        elif isinstance(raw.get("properties"), dict):
            raw = raw["properties"]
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
            "label": str(detail.get("label") or detail.get("title") or name), "description": str(description), "unit": str(unit),
            "type": str(detail.get("type") or detail.get("dtype") or "").lower(),
            "role": str(detail.get("role") or "").lower(),
            "origin": "provided" if detail else "column header",
        }
    return lookup, path


def _filter_scope(frame, rules):
    import pandas as pd

    if not isinstance(rules, list):
        raise CaseError("cleaning.where must be a list of column predicates")
    selected = pd.Series(True, index=frame.index)
    for rule in rules:
        if not isinstance(rule, dict) or rule.get("column") not in frame or "value" not in rule:
            raise CaseError("Each cleaning.where predicate needs an available column, op and value")
        series = frame[rule["column"]]
        operation, value = rule.get("op"), rule["value"]
        if operation == "eq":
            condition = series.eq(value)
        elif operation == "in":
            if not isinstance(value, list) or not value:
                raise CaseError("The in predicate needs a non-empty list")
            condition = series.isin(value)
        elif operation in ORDERED_FILTERS:
            if not (pd.api.types.is_numeric_dtype(series) or pd.api.types.is_datetime64_any_dtype(series)):
                raise CaseError(f"Ordered predicates require a numeric or date column: {rule['column']!r}")
            if pd.api.types.is_datetime64_any_dtype(series):
                value = pd.to_datetime(value, utc=True).tz_localize(None)
            condition = ORDERED_FILTERS[operation](series, value)
        else:
            raise CaseError(f"Unsupported predicate operation {operation!r}")
        selected &= series.notna() & condition.fillna(False)
    return selected


def _date_values(series):
    import pandas as pd

    return pd.to_datetime(series, errors="coerce", format="mixed", utc=True).dt.tz_localize(None)


def prepare_table(raw, dictionary, cleaning, panels):
    import numpy as np
    import pandas as pd

    frame = raw.copy()
    extras = cleaning.get("missing_tokens", [])
    if not isinstance(extras, list) or not all(isinstance(value, (str, int, float)) for value in extras):
        raise CaseError("cleaning.missing_tokens must be a list of strings or numbers")
    declared_missing = []
    if extras:
        for column in frame:
            current = frame[column]
            matches = current.isin(extras) | current.isin([str(value) for value in extras])
            if matches.any():
                declared_missing.append({"column": column, "source_rows": current.index[matches].tolist()})
                frame[column] = current.mask(matches)
    requested_numbers = set(cleaning.get("numeric_columns", []))
    requested_groups = set()
    for panel in panels:
        kind = panel.get("type")
        if panel.get("y"):
            requested_numbers.add(panel["y"])
        if kind in {"box_strip", "bar_mean_err", "bar_count", "point_interval"}:
            requested_groups.add(panel.get("x"))
        if kind == "scatter" and panel.get("x"):
            requested_numbers.add(panel["x"])
        if panel.get("group"):
            requested_groups.add(panel["group"])
        if panel.get("unit"):
            requested_groups.add(panel["unit"])
        if kind == "corr_heatmap":
            requested_numbers.update(panel.get("columns", []))
    casts = []
    for column, info in dictionary.items():
        series = frame[column]
        dtype = info["type"]
        if column in requested_numbers or dtype in NUMERIC_TYPES:
            converted = pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan)
        elif dtype in DATE_TYPES:
            converted = _date_values(series)
        elif dtype in TEXT_TYPES or info["role"] in TEXT_ROLES or column in requested_groups:
            converted = series
        elif pd.api.types.is_numeric_dtype(series):
            converted = series.replace([np.inf, -np.inf], np.nan)
        else:
            numeric = pd.to_numeric(series, errors="coerce")
            nonempty = series.dropna()
            padded = nonempty.astype(str).str.fullmatch(r"[-+]?0\d+").any()
            all_numeric = len(nonempty) > 0 and int(numeric.notna().sum()) == len(nonempty)
            converted = numeric.replace([np.inf, -np.inf], np.nan) if all_numeric and not padded else series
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
    filters = cleaning.get("where", [])
    selected = _filter_scope(frame, filters)
    filtered = frame.index[~selected].tolist()
    frame = frame.loc[selected]
    report = {
        "rules": ["Raw values preserved in source snapshot", "Missing and non-finite cells excluded per analysis",
                  "No outlier removal", f"Exact duplicate policy: {duplicate_policy}"],
        "duplicate_policy": duplicate_policy, "duplicates_detected_raw": int(raw_duplicates.sum()),
        "duplicates_removed": len(removed), "removed_source_rows": removed,
        "missing_tokens": extras, "declared_missing": declared_missing, "conversion_issues": casts,
        "where": filters, "filtered_source_rows": filtered,
        "missing_raw": {column: int(raw[column].isna().sum()) for column in raw},
        "missing_cleaned": {column: int(frame[column].isna().sum()) for column in frame},
    }
    return frame, report
