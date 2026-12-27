from dataclasses import dataclass
from decimal import Decimal
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import unicodedata

from quantities import RuleError, json_number


CASE_ROWS = {"rows", "records", "data_rows", "extracted_rows", "extracted_records", "raw_records",
             "raw_rows", "observations", "measurements", "table_rows", "entries", "extractions", "data",
             "extraction_records", "paper_records", "extracted_data_rows", "literature_records"}
TABLE_KEYS = {"tables", "table", "inputs", "materials", "input", "payload", "data", "dataset",
              "datasets", "records", "input_data", "extracted_data"}
INPUT_SUFFIXES = {".csv", ".tsv", ".json", ".jsonl", ".ndjson"}
SOURCE_FIELDS = ("paper_id", "url", "locator", "page", "table", "figure", "section",
                 "source_row", "source_column", "cell", "observation_id", "source_context", "replicate_id")
FORMAT_FIELDS = ("locale", "decimal_separator", "group_separator")
META_FIELDS = ("row_id", "metric", "entity", "value", "unit", *FORMAT_FIELDS, "lower","upper","qualifier","duplicate_of",
               "condition", "uncertainty", "uncertainty_type", *SOURCE_FIELDS)
SOURCE_CONTAINERS = ("source", "provenance", "origin", "evidence")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def object_pairs(pairs):
    item = {}
    for key, value in pairs:
        if key in item:
            raise RuleError("duplicate_json_key", f"Duplicate JSON key {key!r}; preserving both requires a corrected export.")
        item[key] = value
    return item


def read_json_text(text):
    def invalid(value):
        raise RuleError("nonfinite_input", f"JSON contains a nonfinite literal: {value}")
    return json.loads(text, parse_float=Decimal, object_pairs_hook=object_pairs, parse_constant=invalid)


def read_json(path):
    return read_json_text(path.read_text(encoding="utf-8-sig"))


def wire(value):
    if isinstance(value, Decimal):
        if abs(value.adjusted()) > 290:
            return str(value)
        return json_number(format(value, "f"))
    if isinstance(value, dict):
        return {key: wire(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [wire(item) for item in value]
    return value


def json_bytes(payload):
    return (json.dumps(wire(payload), indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def decimal_literals(raw, path=""):
    if isinstance(raw, Decimal):
        return {path: str(raw)}
    values = raw.items() if isinstance(raw, dict) else enumerate(raw) if isinstance(raw, list) else ()
    found = {}
    for label, child in values:
        field = str(label).replace("~", "~0").replace("/", "~1")
        found.update(decimal_literals(child, f"{path}/{field}"))
    return found


def key(value):
    return json.dumps(wire(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def identity_key(value):
    # Canonicalize numeric values without routing experimental context through binary float.
    def exact(item):
        if isinstance(item, dict):
            return ["object", sorted((name, exact(entry)) for name, entry in item.items())]
        if isinstance(item, list):
            return ["array", [exact(entry) for entry in item]]
        if isinstance(item, Decimal):
            return ["number", item.as_integer_ratio()]
        if type(item) is int:
            return ["number", (item, 1)]
        return ["literal", item]
    return key(exact(value))


def label(text):
    text = unicodedata.normalize("NFKC", str(text)).strip().casefold()
    return re.sub(r"[\s_-]+", "_", text)


def present(value):
    return value is not None and (not isinstance(value, str) or bool(value.strip()))


def first(*values):
    return next((value for value in values if present(value)), None)


def text_id(value):
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    return str(value).strip() or None


def paper_key(value):
    value = text_id(value)
    if value:
        doi = re.sub(r"(?i)^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value)
        return doi.casefold() if re.fullmatch(r"10\.\d{4,9}/\S+", doi) else value
    return None


def lookup_aliases(items, description):
    index = {}
    for canonical, aliases in items.items():
        if not isinstance(aliases, list) or any(not isinstance(alias, str) for alias in aliases):
            raise RuleError("invalid_profile", f"{description} aliases for {canonical} must be a string list.")
        for alias in [canonical, *aliases]:
            normalized = label(alias)
            if normalized in index and index[normalized] != canonical:
                raise RuleError("ambiguous_alias", f"The alias {alias!r} names two {description}s.")
            index[normalized] = canonical
    return index


@dataclass(frozen=True)
class Table:
    name: str
    locators: list
    records: list
    digest: str
    source: dict


def parse_pointer(root, pointer):
    if pointer in ("", "#", "/"):
        return root
    if pointer.startswith("#"):
        pointer = pointer[1:]
    if not pointer.startswith("/"):
        raise RuleError("invalid_pointer", f"Use a JSON pointer (for example /inputs/table/rows): {pointer}")
    current = root
    for token in pointer[1:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        try:
            if isinstance(current, list):
                if not token.isascii() or not token.isdigit():
                    raise ValueError(token)
                current = current[int(token)]
            else:
                current = current[token]
        except (IndexError, KeyError, ValueError, TypeError) as exc:
            raise RuleError("bad_pointer", f"Input or output field not found at {pointer}") from exc
    return current


def nested_tables(data, path="", inherited=None, depth=0, container=False, fields=None):
    if depth > 8:
        return []
    if isinstance(data, list):
        branch_name = label(path.rsplit("/", 1)[-1])
        if branch_name in TABLE_KEYS - CASE_ROWS:
            result = []
            for index, item in enumerate(data):
                if isinstance(item, dict):
                    result.extend(nested_tables(item, f"{path}/{index}", inherited, depth + 1, True, fields))
            return result
        return [(path, data, inherited or {})] if not path or branch_name in CASE_ROWS else []
    if not isinstance(data, dict):
        return []
    source = dict(inherited or {})
    local = {}
    for scope in (*[data[k] for k in SOURCE_CONTAINERS if isinstance(data.get(k), dict)], data):
        for name, value in scope.items():
            field = (fields or {}).get(label(name), label(name))
            if field not in (*SOURCE_FIELDS, *FORMAT_FIELDS, "condition") or not present(value):
                continue
            if field == "table" and isinstance(value, (dict, list)):
                continue
            local[field] = value
    prior = paper_key(first(source.get("paper_id"), source.get("url")))
    current = paper_key(first(local.get("paper_id"), local.get("url")))
    if current and prior and prior != current:
        # Clear old paper locations before descending into a new paper's child table.
        source.clear()
    source.update(local)
    matches = []
    for name, value in data.items():
        branch = path + "/" + name.replace("~", "~0").replace("/", "~1")
        wrapped_table = container and isinstance(value, dict) and any(label(k) in CASE_ROWS | TABLE_KEYS for k in value)
        if label(name) in CASE_ROWS | TABLE_KEYS or wrapped_table:
            matches.extend(nested_tables(value, branch, source, depth + 1, label(name) in TABLE_KEYS or wrapped_table, fields))
    return matches


def existing_input_paths(case_path, root):
    # Only preview files in the dedicated input directory, not siblings of a loose standalone table.
    if case_path.name != "case.json" or root is None:
        return []
    found = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and path != case_path and path.resolve().is_relative_to(root):
            found.append(str(path.relative_to(root)).replace("\\", "/"))
        if len(found) >= 150:
            break
    return found


def table_path(root, name):
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise RuleError("unsafe_input_path", "A case-supplied table path must remain in the case directory.")
    return path


def file_table(path, visible_name, profile, pointer=None):
    content = path.read_bytes()
    suffix = path.suffix.casefold()
    encoding = profile.get("encoding", "utf-8-sig")
    try:
        data = content.decode(encoding, errors="strict")
    except (UnicodeDecodeError, LookupError) as exc:
        raise RuleError("encoding_error", f"{visible_name} failed decoding as {encoding}. Supply the verified encoding.") from exc
    digest = sha(content)
    if suffix in (".jsonl", ".ndjson"):
        rows, locators = [], []
        for line, text in enumerate(data.splitlines(), 1):
            if text.strip():
                try:
                    rows.append(read_json_text(text))
                except (json.JSONDecodeError, RuleError) as exc:
                    raise RuleError("invalid_jsonl", f"{visible_name}, line {line}: {exc}") from exc
                locators.append(f"{visible_name}:{line}")
        return [Table(visible_name, locators, rows, digest, {})]
    if suffix == ".json":
        return json_tables(read_json_text(data), visible_name, digest, pointer, lookup_aliases(profile["fields"], "field"))
    if suffix not in (".csv", ".tsv"):
        raise RuleError("unsupported_input", f"Unsupported table format: {visible_name}")
    delimiter = profile.get("delimiter")
    if delimiter is None:
        if suffix == ".tsv":
            delimiter = "\t"
        else:
            try:
                delimiter = csv.Sniffer().sniff(data[:65536], delimiters=",;\t").delimiter
            except csv.Error:
                delimiter = ","
    if not isinstance(delimiter, str) or len(delimiter) != 1:
        raise RuleError("invalid_profile", "The delimiter must be exactly one character.")
    try:
        reader = csv.reader(io.StringIO(data, newline=""), delimiter=delimiter, strict=True)
        headers = next(reader, [])
        if len(set(headers)) != len(headers) or any(not h.strip() for h in headers):
            raise RuleError("duplicate_or_blank_header", f"{visible_name} has duplicate or empty header labels.")
        rows, locators = [], []
        while headers:
            start = reader.line_num + 1
            try:
                cells = next(reader)
            except StopIteration:
                break
            if not cells:
                continue
            locators.append(f"{visible_name}:{start}" + (f"-{reader.line_num}" if reader.line_num != start else ""))
            if len(cells) != len(headers):
                rows.append({"__malformed_cells__": cells, "__header__": headers})
            else:
                rows.append(dict(zip(headers, cells)))
    except csv.Error as exc:
        raise RuleError("invalid_delimited_table", f"{visible_name}, near physical line {reader.line_num}: {exc}") from exc
    return [Table(visible_name, locators, rows, digest, {})]


def json_tables(data, name, digest, pointer=None, fields=None):
    options = nested_tables(data, fields=fields)
    if pointer is not None:
        pointer = pointer.removeprefix("#")
        rows = parse_pointer(data, pointer)
        source = next((s for p, _, s in options if p == pointer), {})
        options = [(pointer, rows, source)]
    if not options:
        raise RuleError("missing_records", f"No identified row array in {name}; specify a JSON pointer or an input table.")
    result = []
    for path, rows, source in options:
        if not isinstance(rows, list):
            raise RuleError("invalid_records", f"{name}#{path} must be a row array.")
        result.append(Table(name + "#" + path, [f"{name}#{path}/{i}" for i in range(len(rows))], rows, digest, source))
    return result


def schema_case(args):
    if not args.case:
        return {}, None, None
    path = args.case.resolve()
    obj = read_json(path)
    if not isinstance(obj, dict):
        raise RuleError("invalid_case", "case.json must be an object.")
    return obj, path, path.parent


def case_tables(args, case, case_path, root, profile):
    inputs = args.input or []
    if args.pointer and len(inputs) > 1:
        raise RuleError("ambiguous_pointer", "A JSON pointer applies to a single input.")
    if inputs:
        sources = []
        for path in inputs:
            name = str(path)
            if path.is_absolute():
                name = path.relative_to(root).as_posix() if root and path.is_relative_to(root) else path.name
            sources.extend(file_table(path, name.replace("\\", "/"), profile, args.pointer))
        return sources
    if case_path is None:
        raise RuleError("missing_input", "Pass --case or --input.")
    if args.pointer is not None or nested_tables(case):
        candidates = json_tables(case, case_path.name, sha(case_path.read_bytes()), args.pointer,
                                 lookup_aliases(profile["fields"], "field"))
        if len(candidates) > 1 and args.pointer is None:
            # Multiple explicit tables use stable identities. Other competing arrays require selection.
            if all(re.search(r"/tables/\d+/", table.name) for table in candidates):
                prefixes = [table.name.rsplit("/", 1)[0] for table in candidates]
                if len(set(prefixes)) == len(prefixes):
                    return candidates
            names = ", ".join(table.name for table in candidates)
            raise RuleError("ambiguous_tables", f"Multiple plausible row arrays: {names}. Use --pointer or explicit table inputs.")
        return candidates
    paths = [name for name in existing_input_paths(case_path, root) if Path(name).suffix.casefold() in INPUT_SUFFIXES]
    if len(paths) == 1:
        return file_table(table_path(root, paths[0]), paths[0], profile)
    if paths:
        raise RuleError("ambiguous_tables", "Select relevant raw table(s) with repeated --input. Candidate paths: " + ", ".join(paths))
    raise RuleError("missing_records", "No extractable row array or supported table found. Inspect case materials and stage located rows.")


class Profile:
    def __init__(self, base_path, supplied=None):
        self.base_path = base_path
        base = read_json(base_path)
        custom = supplied if supplied is not None else {}
        if not isinstance(custom, dict):
            raise RuleError("invalid_profile", "The cleaning profile must be an object.")
        self.data = {**base, **custom}
        for name in ("fields", "metrics", "entity_aliases", "wide", "default_source", "locale_rules"):
            default = base.get(name, {})
            value = custom.get(name, {})
            if not isinstance(value, dict):
                raise RuleError("invalid_profile", f"{name} must be an object.")
            self.data[name] = {**default, **value}
        for name in ("unit_rules", "ignore_for_identity", "missing_tokens", "censored_tokens"):
            if not isinstance(self.data[name], list):
                raise RuleError("invalid_profile", f"{name} must be an array.")
        for k in ("ignore_for_identity", "missing_tokens", "censored_tokens"):
            if any(not isinstance(item, str) for item in self.data[k]):
                raise RuleError("invalid_profile", f"{k} must contain strings.")
        self.fields = lookup_aliases(self.data["fields"], "field")
        if not isinstance(self.data.get("target_units", {}), dict):
            raise RuleError("invalid_profile", "target_units must map metric names to unit strings.")
        for metric, target in self.data.get("target_units", {}).items():
            values = self.data["metrics"].get(metric, {})
            if metric in custom.get("metrics", {}) and values.get("unit") and values["unit"] != target:
                raise RuleError("invalid_profile", f"Contradictory target units for {metric}.")
            self.data["metrics"][metric] = {**values, "unit": target}
        self.metrics = self.data["metrics"]
        self.metric_aliases = {}
        for metric, rule in self.metrics.items():
            if not isinstance(rule, dict) or not isinstance(rule.get("unit"), str) or not rule["unit"].strip():
                raise RuleError("invalid_profile", f"Metric {metric!r} needs a target unit.")
            if "assumed_input_unit" in rule and (not isinstance(rule.get("unit_basis"), str) or not rule["unit_basis"].strip()):
                raise RuleError("invalid_profile", f"Declare the source of the inherited input unit for {metric}.")
            for name in ("decimal_places", "significant_figures"):
                value = rule.get(name)
                if value is not None and (type(value) is not int or value > 50 or value < (0 if name == "decimal_places" else 1)):
                    raise RuleError("invalid_profile", f"Metric precision {name} out of range: {metric}")
            if rule.get("decimal_places") is not None and rule.get("significant_figures") is not None:
                raise RuleError("invalid_profile", f"Choose one rounding precision for {metric}.")
            if rule.get("rounding", "half_even") not in ("half_even", "half_up"):
                raise RuleError("invalid_profile", f"Unrecognized rounding policy for {metric}.")
        self.metric_aliases = lookup_aliases({name: spec.get("aliases", []) for name, spec in self.metrics.items()}, "metric")
        for entry in self.data["unit_rules"]:
            if isinstance(entry, dict) and type(entry.get("factor")) in (int, Decimal):
                entry["factor"] = str(entry["factor"])
            if not isinstance(entry, dict) or any(not isinstance(entry.get(k), str) or not entry[k].strip() for k in ("id", "from", "to", "factor")):
                raise RuleError("invalid_profile", "Every U override needs string id/from/to/factor fields.")
        rule_ids = [entry["id"] for entry in self.data["unit_rules"]]
        if len(set(rule_ids)) != len(rule_ids):
            raise RuleError("invalid_profile", "Unit override IDs must identify a single conversion rule.")
        for header, specification in self.data["wide"].items():
            if not isinstance(specification, dict) or not isinstance(specification.get("metric"), str):
                raise RuleError("invalid_profile", f"Wide column {header} needs a metric.")
            if "uncertainty_column" in specification and not isinstance(specification["uncertainty_column"], str):
                raise RuleError("invalid_profile", f"Wide column {header} has an invalid uncertainty column.")
        if any(not isinstance(alias, str) or not alias.strip() for alias in self.data["entity_aliases"].values()):
            raise RuleError("invalid_profile", "Entity alias targets must be nonempty strings.")
        if set(label(x) for x in self.data["missing_tokens"]) & set(label(x) for x in self.data["censored_tokens"]):
            raise RuleError("invalid_profile", "Missing and censored token sets overlap.")

    def read_field(self, row):
        groups = {}
        extras = {}
        for raw_header, value in row.items():
            field = self.fields.get(label(raw_header))
            if field is None:
                extras[raw_header] = value
            else:
                groups.setdefault(field, []).append((raw_header, value))
        fields, headers, conflicts = {}, {}, {}
        for field, values in groups.items():
            nonempty = [(header, value) for header, value in values if present(value)]
            headers[field] = [f for f, _ in values]
            if len({identity_key(value) for _, value in nonempty}) > 1:
                conflicts[field] = dict(nonempty)
            else:
                fields[field] = (nonempty or values)[0][1]
        return fields, headers, conflicts, extras

    def source_fields(self, source):
        mapped, _, conflicts, _ = self.read_field(source)
        mapped = {field: mapped[field] for field in SOURCE_FIELDS if field in mapped and present(mapped[field])}
        return mapped, {field: raw for field, raw in conflicts.items() if field in SOURCE_FIELDS}
