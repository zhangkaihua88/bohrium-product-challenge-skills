"""Input loading, provenance and explicit cleaning for a statistics case.

Reads /input/case.json (or a given case file) and the data it references:
CSV / TSV / JSON / JSONL / SQLite (table or read-only query) / inline records.
Never imputes, never deletes silently; every mutation is returned as a rule.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

# ---------------------------------------------------------------- constants
CSV_SUFFIXES = {".csv", ".tsv", ".txt", ".data", ".dat"}
DB_SUFFIXES = {".sqlite", ".sqlite3", ".db"}
JSON_SUFFIXES = {".json", ".jsonl", ".ndjson"}
TABLE_SUFFIXES = CSV_SUFFIXES | DB_SUFFIXES | JSON_SUFFIXES
SOURCE_KEYS = ("data", "source", "dataset", "datasets", "input", "inputs",
               "files", "resources", "database", "sqlite", "materials", "records")
NON_DATA_NAMES = {"case.json", "config.json", "challenge.json", "task.md",
                  "output_contract.json", "data_dictionary.json", "fields.json",
                  "schema.json", "resources.yaml"}
DATE_TYPES = {"date", "time", "datetime", "timestamp"}
ID_TYPES = {"id", "identifier", "key", "index", "record_id"}
GROUP_ROLES = {"group", "class", "category", "arm", "treatment", "condition",
               "species", "cultivar"}
DEFAULT_MISSING_TOKENS = ("na", "n/a", "nan", "null", "none", "missing", ".",
                          "", "-", "?", "not available", "nd", "n.d.")


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024*1024), b""):
            digest.update(chunk)
        return digest.hexdigest()


def json_safe(value):
    """Convert numpy/pandas scalars and non-finite floats to plain JSON values."""
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        try:
            return json_safe(value.item())
        except (ValueError, TypeError):
            pass
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    return value


def read_text(path: Path) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return path.read_text(encoding=encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return path.read_bytes().decode("utf-8", "replace")


def read_json(path: Path):
    return json.loads(read_text(path))


# ---------------------------------------------------------------- tables
class Table:
    """A loaded data table: header names + list-of-lists rows + provenance."""

    def __init__(self, columns, rows, source=None, query=None, table=None,
                 role="primary"):
        self.columns = list(columns)
        self.rows = [list(r) for r in rows]
        self.source = source
        self.query = query
        self.table = table
        self.role = role

    def __len__(self):
        return len(self.rows)

    def index_of(self, name):
        lowered = {str(c).strip().lower(): i for i, c in enumerate(self.columns)}
        return lowered.get(str(name).strip().lower())


def _split(text, delimiter):
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    return [row for row in reader if any(str(c).strip() != "" for c in row)]


def load_delimited(path: Path, spec=None) -> Table:
    spec = spec or {}
    delimiter = spec.get("delimiter")
    if not delimiter:
        delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    rows = _split(read_text(path), delimiter)
    if not rows:
        return Table(spec.get("columns", []), [], source=path)
    header = spec.get("header", True)
    if header is False:
        columns = spec.get("columns") or [f"col{i+1}" for i in range(len(rows[0]))]
        body = rows
    else:
        columns = spec.get("columns") or [str(c).strip() for c in rows[0]]
        body = rows[1:]
    width = len(columns)
    if any(len(r)>width for r in body):
        raise ValueError("more columns than expected, check delimiter and header")
    body = [r + [""]*(width-len(r)) for r in body]
    return Table(columns, body, source=path, table=path.stem)


def load_sqlite(path: Path, spec=None) -> Table:
    spec = spec or {}
    query = spec.get("query")
    table = spec.get("table")
    uri = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        if query and not re.match(r"^\s*(SELECT|WITH)\b", query, re.I):
            raise ValueError("supply a read-only SELECT query")
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        def quote(name):
            return '"' + str(name).replace('"', '""') + '"'
        def schema(name):
            return {r[1]: {"declared": r[2], "primary_key": bool(r[5])}
                    for r in conn.execute(f'PRAGMA table_info({quote(name)})')}
        if not query:
            if not table:
                if len(names) != 1:
                    raise ValueError(f"specify table or query. Available: {names}")
                table = names[0]
            query = f'SELECT * FROM {quote(table)}'
        cur = conn.execute(query)
        columns = [d[0] for d in cur.description] if cur.description else []
        rows = [[r[i] for i in range(len(columns))] for r in cur.fetchall()]
        result = Table(columns, rows, source=path, query=query, table=table)
        result.schema = {name: schema(name) for name in names
                         if name == table or name.lower() in query.lower()}
        return result


def load_json_table(path: Path, spec=None) -> Table:
    if path.suffix.lower() in (".jsonl", ".ndjson"):
        obj = [json.loads(d) for d in read_text(path).splitlines() if d.strip()]
    else:
        obj = read_json(path)
    return table_from_object(obj, source=path, spec=spec)


def table_from_object(obj, source=None, spec=None) -> Table:
    spec = spec or {}
    columns = spec.get("columns")
    records = obj
    if isinstance(obj, dict):
        for key in ("records", "rows", "data", "values", "items", "observations"):
            if isinstance(obj.get(key), list):
                records = obj[key]
                break
        else:
            if columns and all(k in obj for k in columns):
                records = [obj]
            else:
                # dict of equal-length columns
                lists = {k: v for k, v in obj.items() if isinstance(v, list)}
                if lists and len({len(v) for v in lists.values()}) == 1:
                    columns = columns or list(lists)
                    n = len(next(iter(lists.values())))
                    records = [[lists[c][i] for c in columns] for i in range(n)]
                    return Table(columns, records, source=source)
                records = []
    rows = []
    if records and isinstance(records[0], dict):
        columns = columns or list(dict.fromkeys(k for r in records for k in r))
        rows = [[r.get(c, "") for c in columns] for r in records]
    elif records and isinstance(records[0], (list, tuple)):
        columns = columns or [f"col{i+1}" for i in range(len(records[0]))]
        rows = [list(r) for r in records]
    return Table(columns or [], rows, source=source)


def inline_table(records, spec=None) -> Table:
    return table_from_object(records, source=None, spec=spec)


# ---------------------------------------------------------------- config
def load_case(case_path: Path):
    case = read_json(case_path)
    return case


def _iter_sources(case):
    """Yield (role, descriptor) pairs from any of the supported case shapes."""
    if not isinstance(case, dict):
        return
    for key in SOURCE_KEYS:
        if key not in case:
            continue
        value = case[key]
        if isinstance(value, list) and value and key in ("records", "data") and all(
                isinstance(r, dict) and not any(c in r for c in ("path", "file", "records", "source")) for r in value):
            yield "primary", {"records": value}
        elif key == "materials" and isinstance(value, list):
            for item in value:
                if isinstance(item,str):
                    yield "material", item
                elif isinstance(item, dict):
                    role = item.get("role", "material")
                    desc = item if item.get("path") or item.get("file") else item.get("source", item)
                    yield role, desc
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, (dict, str)):
                    yield "primary", item
        else:
            yield "primary", value


def normalize_dictionary(obj):
    """Accept flat dicts and JSON-schema-style wrappers ({schema:{properties:...}})."""
    if isinstance(obj, list):
        return _entries_from({d.get("name", d.get("column", d.get("field"))): d
                              for d in obj if isinstance(d, dict) and (d.get("name") or d.get("field") or d.get("column"))})
    if not isinstance(obj, dict):
        return {}
    for wrapper in ("data_dictionary", "columns", "properties", "fields", "definitions"):
        if isinstance(obj.get(wrapper), list):
            return normalize_dictionary(obj[wrapper])
        if isinstance(obj.get(wrapper), dict):
            return _entries_from(obj[wrapper])
    schema = obj.get("schema")
    if isinstance(schema, dict):
        for wrapper in ("properties", "fields", "columns"):
            if isinstance(schema.get(wrapper), dict):
                return _entries_from(schema[wrapper])
    return _entries_from(obj)


def _entries_from(mapping):
    out = {}
    for key, spec in mapping.items():
        if isinstance(spec, dict):
            entry = dict(spec)
            if "title" in entry and "label" not in entry:
                entry["label"] = entry["title"]
            out[key] = entry
        elif isinstance(spec, str):
            out[key] = {"type": spec}
        else:
            out[key] = {}
    return out


def data_dictionary(case, root: Path):
    dictionary = case.get("data_dictionary") if isinstance(case, dict) else None
    if not dictionary:
        candidates=[]
        for role,descriptor in _iter_sources(case):
            if isinstance(descriptor,str):
                ref=descriptor
            elif isinstance(descriptor,dict):
                ref=descriptor.get("path") or descriptor.get("file")
                role=descriptor.get("role",role)
            else:
                continue
            if isinstance(ref,str) and (role in ("dictionary","data_dictionary") or re.fullmatch(
                    r"(?i)(?:.*[_-])?(?:dict|dictionary|codebook|fields|数据字典|字段说明)",Path(ref).stem)):
                candidates.append(ref)
        if not candidates:
            candidates=[x.name for x in root.iterdir() if x.stem.lower() in ("dictionary","data_dictionary","codebook","fields","数据字典")
                        and x.suffix.lower() in (".csv",".tsv",".json")]
        if len(set(candidates))==1:
            dictionary=candidates[0]
    if isinstance(dictionary, str):
        dictionary = {"path": dictionary}
    if isinstance(dictionary, list):
        return normalize_dictionary(dictionary), None
    if isinstance(dictionary, dict) and isinstance(dictionary.get("path"), str):
        path = resolve_path(root, dictionary["path"])
        if path and path.exists():
            try:
                if path.suffix.lower() in (".csv", ".tsv"):
                    d = load_delimited(path)
                    columns=[{"column_name":"column","field_name":"field","字段名":"field","字段":"field","列名":"field",
                          "类型":"type","单位":"unit","名称":"name","解释":"description","说明":"description",
                          "含义":"description","缺失码":"missing","角色":"role"}.get(k.strip().lower(),k.strip().lower()) for k in d.columns]
                    return normalize_dictionary([dict(zip(columns,r)) for r in d.rows]), path
                return normalize_dictionary(read_json(path)), path
            except (ValueError, OSError):
                return {}, path
        return {}, path
    if isinstance(dictionary, dict):
        return normalize_dictionary(dictionary), None
    return {}, None


def resolve_path(root: Path, reference):
    if not isinstance(reference, str):
        return None
    candidate = Path(reference)
    if not candidate.is_absolute():
        candidate = root / reference
    return candidate


def load_tables(case, root: Path,dictionary_path=None,dictionary=None):
    """Load every referenced data table; return (tables, sources, notes)."""
    tables, sources, notes = [], [], []
    def load(path,role,desc):
        # Retain numeric first observations only when several typed positions match the dictionary.
        spec=dict(desc or {})
        if path.is_file() and path.suffix.lower() in CSV_SUFFIXES and dictionary and "header" not in spec and not spec.get("columns"):
            delimiter=spec.get("delimiter","\t" if path.suffix.lower()==".tsv" else ",")
            rows=_split(read_text(path),delimiter)
            fields=list(dictionary)
            numeric=[i for i,k in enumerate(fields) if str(dictionary[k].get("type","")).lower() in
                     ("numeric","number","float","integer","int","double","continuous","数值","整数","浮点")]
            if rows and len(rows[0])==len(fields) and len(numeric)>=2 and all(
                    looks_numeric(rows[0][i]) for i in numeric) and not set(fields).intersection(rows[0]):
                spec.update(header=False,columns=fields)
                notes.append(f"{path.name} 首行含数值，按字典顺序保留为观测。请核实列序。")
        if path.suffix.lower() in DB_SUFFIXES and not spec.get("query") and not spec.get("table") and dictionary and path.is_file():
            try:
                with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as conn:
                    names=[r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
                    candidates=[name for name in names if set(dictionary)<=set(
                        row[1] for row in conn.execute('PRAGMA table_info("'+name.replace('"','""')+'")'))]
                    if len(names)>1 and len(candidates)==1:
                        spec["table"]=candidates[0]
                        notes.append("多表数据库中仅一张表包含全部字典列。按此选择，须核对数据范围。")
            except sqlite3.Error:
                pass
        _try_load(path,role,spec,tables,sources,notes)
    for role, desc in _iter_sources(case):
        ref=desc if isinstance(desc,str) else (desc.get("path") or desc.get("file")) if isinstance(desc,dict) else None
        if ref and dictionary_path and resolve_path(root,ref)==dictionary_path:
            continue
        if isinstance(desc, dict) and not any(k in desc for k in ("path","file","records","values","rows","source")):
            for sub in desc.values():
                if isinstance(sub, str) and Path(sub).suffix.lower() in TABLE_SUFFIXES and Path(sub).name not in NON_DATA_NAMES:
                    path = resolve_path(root,sub)
                    if path and path.is_file():
                        load(path,role,None)
            continue
        if isinstance(desc, str):
            path = resolve_path(root, desc)
            if path and path.suffix.lower() in TABLE_SUFFIXES and path!=dictionary_path:
                load(path,role,None)
            continue
        if not isinstance(desc, dict):
            continue
        role = desc.get("role", role)
        if role in ("dictionary", "schema", "data_dictionary", "metadata", "instructions"):
            continue
        if any(isinstance(desc.get(k), list) for k in ("values", "records", "rows")):
            obj = desc
            table = table_from_object(obj, spec=desc)
            table.role = role
            tables.append(table)
            notes.append(f"inline data used for {desc.get('dataset_id', role)}")
            continue
        ref = desc.get("path") or desc.get("file") or desc.get("source")
        path = resolve_path(root, ref) if ref else None
        if path and path.suffix.lower() in TABLE_SUFFIXES and path!=dictionary_path:
            load(path,role,desc)
    if not tables and not sources:
        candidates = [f for f in root.iterdir() if f.is_file() and f.suffix.lower() in
                      (DB_SUFFIXES | {".csv",".tsv",".jsonl",".data"}) and f.name not in NON_DATA_NAMES and f!=dictionary_path]
        if len(candidates)==1:
            load(candidates[0],"inferred",None)
            notes.append("Only one candidate file found. Confirm it is the intended table.")
    return tables, sources, notes


def _try_load(path, role, spec, tables, sources, notes):
    """Load one source; a failure is recorded, not raised, so other sources
    and an honest partial result can still be produced."""
    try:
        tables.append(_load_path(path, role, spec, sources))
    except Exception as exc:
        sources.append({"path": path.name, "role": role, "error": str(exc),
                        "kind": "sqlite" if path.suffix.lower() in DB_SUFFIXES else "file"})
        notes.append(f"source '{path.name}' failed to load: {exc}")


def _load_path(path: Path, role, spec, sources):
    suffix = path.suffix.lower()
    if suffix in DB_SUFFIXES:
        table = load_sqlite(path, spec)
    elif suffix in JSON_SUFFIXES:
        table = load_json_table(path, spec)
    else:
        table = load_delimited(path, spec)
    if len({str(c).strip().lower() for c in table.columns}) != len(table.columns):
        raise ValueError("ambiguous duplicate column headers")
    table.role = role
    sources.append({
        "path": relative_source(path),
        "role": role,
        "sha256": sha256_file(path),
        "rows": len(table.rows),
        "columns": list(table.columns),
        "query": table.query,
        **({"sqlite_schema": table.schema} if hasattr(table, "schema") else {}),
        "table": table.table,
        "kind": "sqlite" if suffix in DB_SUFFIXES else "file",
    })
    return table


def relative_source(path: Path) -> str:
    """Machine-independent source label: the file name only."""
    return path.name


def choose_primary(tables):
    """Prefer a table the case marks primary; otherwise the largest non-trivial."""
    primary = [t for t in tables if t.role in ("primary", "data", "source") and len(t)]
    pool = primary or tables
    pool = [t for t in pool if len(t.columns) >= 1 and len(t) >= 1]
    if not pool:
        return tables[0] if tables else None
    return max(pool, key=lambda t: (len(t.columns) > 1, len(t)))


# ---------------------------------------------------------------- typing
def missing_tokens(case):
    tokens = set(DEFAULT_MISSING_TOKENS)
    cleaning = case.get("cleaning") if isinstance(case, dict) else None
    if isinstance(cleaning, dict):
        extra = cleaning.get("missing_tokens") or cleaning.get("missing")
        if isinstance(extra, list):
            tokens |= {str(t).strip().lower() for t in extra}
    return tokens


def looks_numeric(value):
    if value is None:
        return False
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return math.isfinite(float(value))
    text = str(value).strip()
    if text == "":
        return False
    try:
        float(text)
        return True
    except ValueError:
        return False


def to_number(value, tokens):
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if str(value).strip().lower() in tokens:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    text = str(value).strip()
    if text.lower() in tokens:
        return None
    # disambiguate thousands separators from a decimal comma:
    #   1,234,567.8  -> 1234567.8 ;  1234,5 -> 1234.5 ;  "abc" -> None
    if re.match(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$", text):
        text = text.replace(",", "")
    elif re.match(r"^[+-]?\d+,\d+$", text):
        text = text.replace(",", ".")
    text = text.strip()
    if not re.match(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$", text):
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def column_kind(column, table, dictionary, tokens):
    spec = dictionary.get(column) if isinstance(dictionary, dict) else None
    declared = ""
    role = ""
    if isinstance(spec, dict):
        declared = str(spec.get("type", "")).lower()
        role = str(spec.get("role", "")).lower()
    elif isinstance(spec, str):
        declared = spec.lower()
    idx = table.index_of(column)
    values = [row[idx] for row in table.rows] if idx is not None else []
    non_missing = [v for v in values if str(v).strip() != "" and str(v).strip().lower() not in tokens]
    numeric_hits = sum(1 for v in non_missing if looks_numeric(v))
    numeric_ratio = numeric_hits / len(non_missing) if non_missing else 0.0
    distinct = {str(v).strip().lower() for v in non_missing}
    if declared in DATE_TYPES or role in DATE_TYPES:
        return "date"
    if declared in ID_TYPES or role in ID_TYPES | {"experimental_unit", "subject", "unit", "sample"}:
        return "id"
    if role in GROUP_ROLES:
        return "category"
    if declared in ("数值","整数","浮点","连续","numeric", "number", "float", "integer", "int", "continuous", "double"):
        return "numeric" if numeric_ratio >= 0.5 else "text"
    if declared in ("category", "categorical", "label", "string", "text", "factor", "boolean", "bool"):
        # A declared category with only numeric-looking codes can still be a group.
        return "category"
    if numeric_ratio >= 0.9 and len(distinct) > 12:
        return "numeric"
    if numeric_ratio >= 0.9:
        return "numeric_or_category"
    return "category"


def numeric_columns(table, dictionary, tokens, exclude_ids=True):
    result = []
    for column in table.columns:
        kind = column_kind(column, table, dictionary, tokens)
        if kind in ("numeric", "numeric_or_category") and not (exclude_ids and _name_is_id(column)):
            result.append(column)
    return result


def _name_is_id(name):
    return bool(re.search(r"(^|[_\s])(id|index|no|code|key|unit)([_\s]|$)", str(name).lower()))


def group_columns(table, dictionary, tokens):
    candidates = []
    for column in table.columns:
        spec = dictionary.get(column) if isinstance(dictionary, dict) else None
        role = str(spec.get("role", "")).lower() if isinstance(spec, dict) else ""
        kind = column_kind(column, table, dictionary, tokens)
        idx = table.index_of(column)
        values = [str(row[idx]).strip() for row in table.rows if idx is not None]
        distinct = {v.lower() for v in values if v != "" and v.lower() not in tokens}
        if role in GROUP_ROLES:
            candidates.append((0, column, len(distinct)))
        elif kind == "category" and 2 <= len(distinct) <= 50 and not _name_is_id(column):
            candidates.append((1, column, len(distinct)))
        # Low-cardinality numeric columns are NOT treated as groups: a numeric
        # column is a measurement unless the data dictionary or case declares
        # it as a group. This prevents an association task from being routed
        # to a group comparison on the x variable.
    candidates.sort(key=lambda item: (item[0], item[2]))
    return [c for _, c, _ in candidates]
