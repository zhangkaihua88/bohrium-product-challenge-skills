"""Check runtime field requirements and optionally read back evidence from the index."""
import re

from evidence import quote_matches
from mathml import compact

LATEX_FIELDS = ("latex", "formula_latex", "expression_latex", "latex_transcription")

JSON_TYPES = {
    "object": lambda x: isinstance(x, dict), "array": lambda x: isinstance(x, list),
    "string": lambda x: isinstance(x, str), "boolean": lambda x: type(x) is bool,
    "null": lambda x: x is None, "integer": lambda x: type(x) is int,
    "number": lambda x: type(x) in (int, float),
}
TYPE_ALIASES = {"dict": "object", "list": "array", "str": "string", "bool": "boolean",
                "int": "integer", "float": "number", "text": "string"}
DESCRIPTOR = re.compile(r"^\s*(object|array|string|integer|number|boolean|null|dict|list|str|bool|int|float)\b")


def field_schema(description):
    if isinstance(description, dict):
        return description
    if isinstance(description, str) and (match := DESCRIPTOR.match(description.lower())):
        category = TYPE_ALIASES.get(match[1], match[1])
        schema = {"type": category}
        tail = description[match.end():].strip()
        if category in {"object", "array"} and tail.startswith((":", "：")):
            keys = [word.strip() for word in re.split(r"[,，]", tail[1:])]
            if len(keys) > 1 and all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", word) for word in keys):
                fields = {"type": "object", "required": keys}
                if category == "array":
                    schema["items"] = fields
                else:
                    schema.update(fields)
        return schema
    return {}


def declared_fields(fields):
    if isinstance(fields, dict):
        return {key: field_schema(value) for key, value in fields.items()}, [
            key for key, value in fields.items() if not isinstance(value, dict) or value.get("required") is not False]
    if isinstance(fields, list):
        properties = {}
        required = []
        for field in fields:
            if isinstance(field, str) and field:
                properties[field] = {}
                required.append(field)
            elif isinstance(field, dict):
                name = field.get("name") or field.get("field") or field.get("key")
                if isinstance(name, str) and name:
                    properties[name] = field
                    if field.get("required") is not False:
                        required.append(name)
        return properties, required
    return {}, []


def contract_schema(contract):
    if not isinstance(contract, (dict, list)):
        return None
    if isinstance(contract, list):
        properties, required = declared_fields(contract)
        return {"type": "object", "properties": properties, "required": required} if properties else None
    if "properties" in contract or contract.get("type") == "object" or "$schema" in contract:
        return contract
    fields = contract.get("fields")
    required = contract.get("required_fields")
    if fields is not None or required is not None or "required" in contract:
        properties, implicit_required = declared_fields(fields)
        explicit = required if isinstance(required, list) else contract.get("required")
        names = [f for f in explicit if isinstance(f, str)] if isinstance(explicit, list) else implicit_required
        return {"type": "object", "properties": properties, "required": names}
    properties, implicit_required = declared_fields(contract)
    return {"type": "object", "properties": properties, "required": implicit_required} if properties else None


def schema_issues(value, schema, at="$"):
    if not isinstance(schema, dict):
        return []
    raw_types = schema.get("type", [])
    raw_types = [raw_types] if isinstance(raw_types, str) else raw_types
    types = [TYPE_ALIASES.get(t, t) for t in raw_types if isinstance(t, str)] if isinstance(raw_types, list) else []
    relevant = [JSON_TYPES[t] for t in types if t in JSON_TYPES]
    if relevant and not any(predicate(value) for predicate in relevant):
        return [f"{at}: expected {' or '.join(types)}"]
    allowed = schema.get("enum")
    if isinstance(allowed, list) and not any(type(x) is type(value) and x == value for x in allowed):
        return [f"{at}: value outside the declared enum"]
    if "const" in schema and not (type(schema["const"]) is type(value) and schema["const"] == value):
        return [f"{at}: value differs from the declared constant"]
    errors = []
    for mode in ("allOf", "anyOf", "oneOf"):
        variants = schema.get(mode)
        if not isinstance(variants, list) or not variants or not all(isinstance(s, dict) for s in variants):
            continue
        outcomes = [schema_issues(value, variant, at) for variant in variants]
        valid = sum(not problems for problems in outcomes)
        if mode == "allOf":
            errors.extend(issue for problems in outcomes for issue in problems)
        elif (mode == "anyOf" and not valid) or (mode == "oneOf" and valid != 1):
            errors.append(f"{at}: fails declared {mode} constraint")
    if isinstance(value, dict):
        required = schema.get("required")
        if isinstance(required, list):
            errors.extend(f"{at}.{key}: required field absent" for key in required if isinstance(key, str) and key not in value)
        properties = schema.get("properties")
        if isinstance(properties, dict):
            errors.extend(issue for key, spec in properties.items() if key in value
                          for issue in schema_issues(value[key], spec, f"{at}.{key}"))
            if schema.get("additionalProperties") is False:
                legal = set(properties) | ({"case_id"} if at == "$" else set())
                errors.extend(f"{at}.{key}: extra field disallowed" for key in value if key not in legal)
    if isinstance(value, list):
        minimum = schema.get("minItems")
        if type(minimum) is int and len(value) < minimum:
            errors.append(f"{at}: fewer than {minimum} items")
        if isinstance(schema.get("items"), dict):
            errors.extend(issue for i, item in enumerate(value) for issue in schema_issues(item, schema["items"], f"{at}[{i}]"))
    return errors


def check(case, result, index=None, records=None, ledger=None):
    warnings = []
    if not isinstance(result, dict):
        return {"status": "check_failed", "errors": ["result.json must be a JSON object"], "warnings": warnings}
    errors = []
    case_id = case.get("case_id")
    if "case_id" not in result or (case_id is not None and result["case_id"] != case_id):
        errors.append("$.case_id: missing or different from the input")
    schema = contract_schema(case.get("output_contract"))
    if schema:
        errors.extend(schema_issues(result, schema))
    else:
        warnings.append("No recognized machine-readable contract shape; compare fields to the original task manually.")
    means = ["contract_shape"]
    covered = {}
    if ledger is not None:
        errors.extend(check_ledger(ledger, index or {}, records or {}, result))
        means.append("indexed_formula_and_quote_readback")
        if isinstance(ledger, dict) and ledger.get("formulas"):
            means.append("final_formula_readback")
    elif index is not None and records is not None:
        if index.get("case_id")!=case_id:
            errors.append("case_id differs from index; rerun index with the current files")
        else:
            covered = inspect_sources(result, index, records, errors, warnings)
            means.append("recognized_sources")
    else:
        warnings.append("For source comparisons use --work pointing to the case index.")
    return {"status": "check_failed" if errors else "checks_passed", "checks": means, "verified":covered,
            "errors": errors, "warnings": warnings}


def inspect_sources(result, index, records, errors, warnings):
    """Check the native fields directly, only where there is a unique source."""
    verified = {"latex":0, "quote":0}
    unknown = 0
    def visit(obj, path):
        nonlocal unknown
        if isinstance(obj, list):
            for i, item in enumerate(obj):
                visit(item, f"{path}[{i}]")
        if not isinstance(obj, dict):
            return
        file = obj.get("file") or obj.get("source")
        loc = obj.get("locator") or obj.get("xpath")
        name = obj.get("formula_id") or obj.get("node_id") or obj.get("id")
        if any(isinstance(obj.get(k),str) for k in LATEX_FIELDS):
            found = [f for f in index["formulas"] if f.get("latex")
                     and (not file or file in (f["source"]["file"], f["key"]))
                     and ((name and name in (f["source"]["node_id"], f["source"].get("math_id"), f["key"]))
                          or (loc and loc in (f["key"],f["source"]["xpath"])))]
            if len(found)!=1:
                unknown += 1
            elif latex_matches(obj, found[0]["latex"]):
                verified["latex"] += 1
            else:
                warnings.append(path+": differs from original transcription; inspect signs and indices or label the transformation")
        if isinstance(obj.get("quote"),str) and obj["quote"].strip():
            hits = [r for r in records.values() if (not file or file==r["file"]) and
                    ((loc and loc in (r["locator"],r["id"],r.get("node_id"))) or
                     (not loc and name and name in (r.get("node_id"),r["id"])))]
            quote = obj["quote"]
            if len(hits)!=1:
                unknown += 1
            elif quote_matches({"id":hits[0]["id"],"quote":quote},records):
                verified["quote"] += 1
            else:
                errors.append(path+".quote: not continuous prose at this locator; separate the inline math and cite the actual words")
        for k,v in obj.items():
            visit(v, path+"."+k)
    visit(result, "$")
    if unknown:
        warnings.append(f"{unknown} field(s) with ambiguous or unfamiliar locations need manual checks")
    if not any(verified.values()):
        warnings.append("No formula or quote matched automatically; check the original source")
    return verified


def json_pointer(value, pointer):
    if pointer == "":
        return value
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        return None
    for part in pointer[1:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list) and re.fullmatch(r"0|[1-9][0-9]*", part) and len(part) <= 12 and int(part) < len(value):
            value = value[int(part)]
        else:
            return None
    return value


def result_formula_rows(value):
    if isinstance(value, dict):
        if any(isinstance(value.get(field), str) for field in LATEX_FIELDS):
            yield value
        for child in value.values():
            yield from result_formula_rows(child)
    elif isinstance(value, list):
        for child in value:
            yield from result_formula_rows(child)


def latex_matches(value, latex):
    if isinstance(value, dict):
        return any(latex_matches(value.get(field), latex) for field in LATEX_FIELDS)
    return isinstance(value, str) and compact(value) == compact(latex)


def formula_in_result(result, item, formula):
    source = formula["source"]
    ids = {v for v in (source.get("node_id"), source.get("math_id"), formula.get("key")) if v}

    def matches(value):
        if isinstance(value, dict) and any(key in value and value[key] != formula["fingerprint"]
                                           for key in ("fingerprint", "formula_fingerprint")):
            return False
        return latex_matches(value, formula["latex"])

    if "result_pointer" in item:
        selected = json_pointer(result, item["result_pointer"])
        return matches(selected)
    rows = list(result_formula_rows(result))
    linked = [row for row in rows if any(isinstance(row.get(field), str) and row[field] in ids
                                        for field in ("formula_id", "node_id", "id", "key"))]
    if linked:
        return all(matches(row) for row in linked)
    return len(rows) == 1 and matches(rows[0])


def check_ledger(ledger, index, records, result=None):
    if not isinstance(ledger, dict):
        return ["ledger must be a JSON object"]
    errors = []
    by_key = {f["key"]: f for f in index.get("formulas", [])}
    for category in ("formulas", "claims"):
        items = ledger.get(category, [])
        if not isinstance(items, list):
            errors.append(f"ledger.{category}: expected array")
            continue
        for i, item in enumerate(items):
            path = f"ledger.{category}[{i}]"
            if not isinstance(item, dict):
                errors.append(f"{path}: expected object")
                continue
            if category == "formulas":
                key = item.get("key")
                formula = by_key.get(key) if isinstance(key, str) else None
                if formula is None or not formula["fingerprint"] or not formula["latex"]:
                    errors.append(f"{path}: no structured formula with this key")
                    continue
                if item.get("fingerprint") != formula["fingerprint"]:
                    errors.append(f"{path}: formula structure fingerprint changed")
                if item.get("latex") != formula["latex"]:
                    errors.append(f"{path}: stored LaTeX differs from indexed transcription")
                if result is not None and not formula_in_result(result, item, formula):
                    errors.append(f"{path}: final result LaTeX does not match; check formula ID or result_pointer")
                if any(link["derived_key"] == key and link["status"] in {"different_structure", "ambiguous_origin"}
                       for link in index.get("crosswalk", [])):
                    errors.append(f"{path}: derived formula origin has an unresolved conflict")
                continue
            basis = item.get("basis")
            refs = item.get("evidence")
            if basis == "reported" and not refs:
                errors.append(f"{path}: reported claim needs an indexed quote")
            if refs is not None:
                if not isinstance(refs, list) or any(not quote_matches(ref, records) for ref in refs):
                    errors.append(f"{path}: quote is absent from its exact evidence locator")
                elif result is not None and "result_pointer" in item:
                    target = json_pointer(result, item["result_pointer"])
                    if not isinstance(target, str) or any(compact(ref["quote"]) not in compact(target) for ref in refs):
                        errors.append(f"{path}: final quote does not match the indexed evidence")
    return errors
