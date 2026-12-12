"""Check runtime field requirements and optionally read back evidence from the index."""
import re
from fractions import Fraction
from pathlib import PurePosixPath

from evidence import quote_matches
from mathml import compact
from numbers_check import parse_unit, replay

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
    if "properties" in contract or "$schema" in contract or (
            contract.get("type") == "object" and not {"fields","required_fields"}.intersection(contract)):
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
        if type(schema.get("maxItems")) is int and len(value) > schema["maxItems"]:
            errors.append(f"{at}: too many items")
    if isinstance(value,str) and type(schema.get("minLength")) is int and len(value)<schema["minLength"]:
        errors.append(f"{at}: string too short")
    if type(value) in (int,float):
        if type(schema.get("minimum")) in (int,float) and value < schema["minimum"]:
            errors.append(f"{at}: below minimum")
        if type(schema.get("maximum")) in (int,float) and value > schema["maximum"]:
            errors.append(f"{at}: above maximum")
    return errors


def check(case, result, index=None, records=None, ledger=None, plan=None, at="/calculation"):
    warnings = []
    if not isinstance(result, dict):
        return {"status": "check_failed", "errors": ["result.json must be a JSON object"], "warnings": warnings}
    errors = []
    case_id = case.get("case_id")
    if index is not None and index.get("case_id") != case_id:
        errors.append("index.case_id differs from case.json")
    if "case_id" not in result or (case_id is not None and result["case_id"] != case_id):
        errors.append("$.case_id: missing or different from the input")
    schema = contract_schema(case.get("output_contract"))
    if schema:
        errors.extend(schema_issues(result, schema))
    else:
        warnings.append("No recognized machine-readable contract shape; compare fields to the original task manually.")
    if ledger is not None:
        errors.extend(check_ledger(ledger, index or {}, records or {}, result))
    elif index is None:
        warnings.append("For formula and quote readback, pass the indexed work directory and a ledger.")
    means = ["contract_shape"]
    if records:
        count = check_located_quotes(result,records,errors,warnings)
        means.append(f"located_short_quotes={count}")
    if index is not None and ledger is None:
        checked = 0
        for row in result_formula_rows(result):
            node = row.get("formula_id",row.get("node_id",row.get("id")))
            if not isinstance(node,str) or not node:
                continue
            found = [f for f in index["formulas"] if node in
                     (f["source"]["node_id"], f["source"].get("math_id"),f["key"])]
            if len(found)!=1 or not found[0]["latex"]:
                warnings.append(f"Unresolved formula {node!r}; verify manually.")
                continue
            f = found[0]
            if not identity_matches(row,f):
                errors.append(f"Formula {node!r}: source ID, file or fingerprint changed")
            if not latex_matches(row, f["latex"]):
                warnings.append(f"Formula {node!r}: wording differs from transcription; inspect equivalence.")
            else:
                checked += 1
        if checked:
            means.append(f"exact_indexed_formula_matches={checked}")
        warnings.append("Automatic ID lookup covers recognized fields only. Use ledger for strict formula and quote checks.")
    if plan is not None:
        if index is None or not isinstance(at,str) or not at.startswith("/"):
            errors.append("Numeric audit requires work and a result pointer")
        else:
            errors.extend(check_calculation(json_pointer(result,at),replay(plan,index,records),at))
            means.append("replayed_numeric_readback")
    if ledger is not None:
        means.append("indexed_formula_and_quote_readback")
        if isinstance(ledger, dict) and ledger.get("formulas"):
            means.append("final_formula_readback")
    return {"status": "check_failed" if errors else "checks_passed", "checks": means,
            "errors": errors, "warnings": warnings}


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


def check_located_quotes(value,records,errors,warnings):
    """Verify literal quotes where a unique element or line can be resolved."""
    by_locator = {}
    for row in records.values():
        for key in {row.get("node_id"),row.get("locator")} - {None,""}:
            by_locator.setdefault(key,[]).append(row)
    count = 0
    def visit(obj,path):
        nonlocal count
        if isinstance(obj,list):
            for i,member in enumerate(obj):
                visit(member,f"{path}/{i}")
        if not isinstance(obj,dict):
            return
        for k,member in obj.items():
            if isinstance(member,(dict,list)):
                visit(member,f"{path}/{k}")
        for field in ("quote","reported_quote"):
            quote = obj.get(field)
            if not isinstance(quote,str) or not quote.strip():
                continue
            raw = obj.get("locator") or obj.get("id") or obj.get("source")
            if field=="reported_quote":
                raw = obj.get("reported_source") or raw
            if not isinstance(raw,str):
                continue
            source = obj.get("file") or obj.get("source","")
            if "#" in raw:
                source,raw = raw.split("#",1)
            location = re.split(r"[;；|\s]",raw.strip(),maxsplit=1)[0]
            node_id = re.search(r"""@(?:xml:)?id=['"]([^'"]+)['"]""",location)
            if node_id:
                location=node_id[1]
            rows = by_locator.get(location,[])
            if isinstance(source,str) and re.search(r"\.[A-Za-z0-9]+$",source):
                rows=[r for r in rows if source in {r["file"],"/input/"+r["file"],"input/"+r["file"],PurePosixPath(r["file"]).name}]
            if len(rows)!=1:
                warnings.append(f"{path}/{field}: quote locator not uniquely resolved, verify against source")
                continue
            row = rows[0]
            if "⟦formula:" in quote or not quote_matches({"id":row["id"],"quote":quote},records):
                errors.append(f"{path}/{field}: not a continuous original excerpt at {row['id']}; see evidence.jsonl")
            else:
                count+=1
    visit(value,"")
    return count


def check_calculation(row, proof, at):
    if not isinstance(row, dict) or not {"value","unit"} <= row.keys():
        return [f"{at}: select a calculation object with value and unit"]
    if "exact" not in proof or proof["status"] not in {
            "matched","computed","within_stated_tolerance","arithmetic_only","deviation"}:
        return [f"{at}: no validated calculation ({proof['status']})"]
    errors = []
    def number(value):
        if type(value) not in (int,float,str) or len(str(value))>100 or re.search(r"[eE][+-]?\d{4}",str(value)):
            raise ValueError("invalid number")
        return Fraction(str(value))
    def si_pair(entry, where):
        if not isinstance(entry,dict):
            return
        for name in ("exact_si","value_si_exact"):
            if name in entry and "value" in entry and "unit" in entry:
                if number(entry[name])!=number(entry["value"])*parse_unit(entry["unit"]).value:
                    errors.append(f"{where}.{name}: incorrect SI conversion")
    try:
        if parse_unit(row["unit"]) != parse_unit(proof["unit"]):
            errors.append(f"{at}.unit: incompatible dimension or scale")
        if number(row["value"]) not in {number(proof["value"]),number(proof["exact"])}:
            errors.append(f"{at}.value: differs from replay in result_unit")
        for key in ("exact","exact_si","value_si_exact"):
            if key in row and number(row[key]) != number(proof["exact" if key=="exact" else "value_si_exact"]):
                errors.append(f"{at}.{key}: differs from exact replay")
        for i, step in enumerate(row.get("intermediates") or []):
            try:
                si_pair(step,f"{at}.intermediates[{i}]")
            except (ValueError,TypeError,ArithmeticError):
                errors.append(f"{at}.intermediates[{i}]: use numeric exact_si in SI and a single unit")
        if "reported" in proof:
            if "reported_value" in row and number(row["reported_value"])!=number(proof["reported"]["value"]):
                errors.append(f"{at}.reported_value: changed")
            if "reported_unit" in row and parse_unit(row["reported_unit"])!=parse_unit(proof["reported"]["unit"]):
                errors.append(f"{at}.reported_unit: changed")
            if row.get("comparison") in ("matched","within_stated_tolerance","deviation") and row["comparison"]!=proof["comparison_verdict"]:
                errors.append(f"{at}.comparison: disagrees with replay")
        aggregate = proof.get("summation")
        if aggregate and not aggregate["dimensions_si"]:
            if "terms" in row and [number(t) for t in row["terms"]] != [number(t["value_si_exact"]) for t in aggregate["terms"]]:
                errors.append(f"{at}.terms: altered summands in SI")
            if "sum" in row and number(row["sum"]) != number(aggregate["sum_si_exact"]):
                errors.append(f"{at}.sum: altered sum in SI")
    except (ValueError,TypeError,ArithmeticError):
        errors.append(f"{at}: check exact fractions and simple unit strings")
    return errors


def identity_matches(row, formula):
    if not isinstance(row,dict):
        return True
    source = formula["source"]
    ids = {value for value in (source["node_id"],source.get("math_id"),formula["key"]) if value}
    for k in ("fingerprint","formula_fingerprint"):
        if k in row and row[k] != formula["fingerprint"]:
            return False
    origin = row.get("source",{})
    filename = origin.get("file") if isinstance(origin,dict) else origin
    if isinstance(filename,str) and filename.lower().endswith((".xml",".nxml",".mml",".jats",".mathml",".xhtml")):
        supplied = PurePosixPath(filename.replace("\\","/")).as_posix()
        original = source["file"]
        if "/" in supplied:
            if supplied not in {original, "input/"+original, "/input/"+original}:
                return False
        elif PurePosixPath(original).name != supplied:
            return False
    for obj in (row,origin):
        if isinstance(obj,dict) and any(k in obj and (not isinstance(obj[k],str) or obj[k] not in ids)
                                        for k in ("formula_id","node_id","math_id","formula_key","key")):
            return False
    if "id" in row and "formula_id" not in row and (not isinstance(row["id"],str) or row["id"] not in ids):
        return False
    return True


def formula_in_result(result, item, formula):
    source = formula["source"]
    ids = {v for v in (source.get("node_id"), source.get("math_id"), formula.get("key")) if v}

    def matches(value):
        if isinstance(value, dict) and any(key in value and value[key] != formula["fingerprint"]
                                           for key in ("fingerprint", "formula_fingerprint")):
            return False
        return identity_matches(value,formula) and latex_matches(value, formula["latex"])

    if "result_pointer" in item:
        selected = json_pointer(result, item["result_pointer"])
        if isinstance(selected,str):
            parent = json_pointer(result,item["result_pointer"].rsplit("/",1)[0])
            if not identity_matches(parent,formula):
                return False
        return matches(selected)
    rows = list(result_formula_rows(result))
    linked = [row for row in rows if any(isinstance(row.get(field), str) and row[field] in ids
                                        for field in ("formula_id", "node_id", "id", "key"))]
    if linked:
        return all(matches(row) for row in linked)
    return len(rows) == 1 and matches(rows[0]) and not any(
        name in rows[0] for name in ("id","formula_id","node_id","key"))


def check_ledger(ledger, index, records, result=None):
    if not isinstance(ledger, dict):
        return ["ledger must be a JSON object"]
    if not any(ledger.get(k) for k in ("formulas","claims")):
        return ["ledger contains no formulas or claims"]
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
                if any(link["derived_key"] == key and link["status"] != "same_structure"
                       for link in index.get("crosswalk", [])):
                    errors.append(f"{path}: derived formula origin has an unresolved conflict")
                continue
            basis = item.get("basis")
            refs = item.get("evidence")
            if basis == "reported" and not refs:
                errors.append(f"{path}: reported claim needs an indexed quote")
            if basis=="reported" and isinstance(refs,list) and any(
                isinstance(ref,dict) and str(ref.get("id","")).split("#")[0] in {"task.md","case.json"}
                for ref in refs):
                errors.append(f"{path}: reported claim points to an instruction rather than a material")
            if refs is not None:
                if not isinstance(refs, list) or any(not quote_matches(ref, records) for ref in refs):
                    errors.append(f"{path}: quote is absent from its exact evidence locator")
                elif result is not None and "result_pointer" in item:
                    target = json_pointer(result, item["result_pointer"])
                    if not isinstance(target, str) or any(compact(ref["quote"]) not in compact(target) for ref in refs):
                        errors.append(f"{path}: final quote does not match the indexed evidence")
    return errors
