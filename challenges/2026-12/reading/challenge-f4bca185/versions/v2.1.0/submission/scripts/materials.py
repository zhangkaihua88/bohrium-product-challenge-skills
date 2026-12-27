"""Read explicitly identified tables, transformations and row keys without restaging the observations."""
from collections import defaultdict
from pathlib import Path
from inputs import (FORMAT_FIELDS, INPUT_SUFFIXES, META_FIELDS, SOURCE_CONTAINERS, SOURCE_FIELDS,
                    Profile, Table, existing_input_paths, file_table, identity_key, label, nested_tables,
                    paper_key, present, read_json, sha, table_path, text_id)
from quantities import RuleError


KINDS = {
    "data": "input data table measurements observations records raw_records extracted_records raw_rows extracted_rows extraction_table extracted_data raw_data extractions input_data",
    "ids": "ids identity identities row_identity row_identities identity_map row_identity_map row_index source_index",
    "rules": "rules cleaning_rules normalization_rules standardization_rules cleaning_profile",
    "unit_rules": "unit_rules unit_conversions conversions",
    "locale_rules": "locale_rules number_rules numeric_rules number_formats numeric_locales locales numeric_locale_rules number_locale_rules",
}
NAMES = {name: kind for kind, names in KINDS.items() for name in names.split()}
OPTIONS = {"field_aliases","metric_aliases","column_aliases","entity_aliases","target_units",
           "missing_tokens","censored_tokens","locale_rules","unit_rules","number_rules","unit_conversions",
           "numeric_locale_rules","number_locale_rules"}


def kind_of(word):
    return NAMES.get(label(word).removesuffix("_file").removesuffix("_path"))


def discover(args, case, root):
    """A declared role outranks a file stem. Unspecified tables remain ambiguous."""
    plan = defaultdict(list)
    inline = []

    def add(kind, name):
        if not isinstance(name, str) or Path(name).suffix.lower() not in INPUT_SUFFIXES:
            return
        kind = kind or kind_of(Path(name).stem)
        if kind:
            path = table_path(root, name)
            if path not in plan[kind]:
                plan[kind].append(path)

    def visit(record, pointer="", owner=None):
        if not isinstance(record, dict):
            return
        for key, value in record.items():
            name, kind = label(key), kind_of(key)
            if isinstance(value, str) and kind:
                add(kind, value)
            elif isinstance(value, dict) and (kind or name in ("input","inputs")) and "path" in value:
                add(kind or "data", value["path"])
            elif kind == "ids" and isinstance(value, (dict,list)):
                inline.append((owner, pointer + "/" + key, value))
            elif name in ("inputs", "input", "input_data", "materials", "files", "resources", "dataset", "payload"):
                if isinstance(value, dict):
                    visit(value, pointer + "/" + key, owner)
                elif isinstance(value, list):
                    for item in value:
                        if isinstance(item, dict):
                            roles = [kind_of(item.get(k)) for k in ("role","kind","type","name")]
                            add(next((r for r in roles if r), None), item.get("path") or item.get("file"))
                        elif isinstance(item, str):
                            add(None, item)
            elif name in ("input","input_file","input_path") and isinstance(value,str):
                add("data",value)
    visit(case, owner=args.case.resolve() if args.case else None)
    if not args.input and not args.pointer and not plan["data"] and not nested_tables(case) and root:
        paths = existing_input_paths(args.case.resolve(), root)
        unknown = []
        for name in paths:
            if Path(name).suffix.lower() not in INPUT_SUFFIXES:
                continue
            path = table_path(root, name)
            if path in [p for group in plan.values() for p in group]:
                continue
            if kind_of(path.stem):
                add(None, name)
            else:
                unknown.append(path)
        if not plan["data"] and len(unknown) == 1:
            plan["data"] = unknown
    if not args.input and not args.pointer and plan["data"] and not nested_tables(case):
        args.input = plan["data"]
    embedded={}
    if root and args.input and len(args.input)==1 and args.input[0].suffix.lower()==".json":
        data_path=args.input[0].resolve()
        if data_path.is_relative_to(root) and data_path.is_file() and data_path!=args.case.resolve():
            data=read_json(data_path)
            if isinstance(data,dict) and nested_tables(data):
                embedded=data
                # Only inline metadata belongs to this child. Paths are selected from the case manifest.
                for key, obj in (("",data),("/input",data.get("input")),("/inputs",data.get("inputs"))):
                    if isinstance(obj,dict):
                        for k,v in obj.items():
                            if kind_of(k)=="ids" and isinstance(v,(dict,list)) and not (isinstance(v,dict) and "path" in v):
                                inline.append((data_path,key+"/"+k,v))
    if args.identities:
        plan["ids"], inline = [args.identities.resolve()], []
    if len(inline) > 1 or inline and plan["ids"]:
        raise RuleError("identity_source", "Multiple identity sources. Select one with --identities.")
    return plan, inline, embedded


def conversions(items, ref):
    if isinstance(items, dict):
        items = [{"from": src, **spec} if isinstance(spec, dict) else spec for src, spec in items.items()]
    if not isinstance(items, list):
        raise RuleError("invalid_rules", f"{ref} needs a unit rule array or mapping.")
    result = []
    for i, raw in enumerate(items):
        if not isinstance(raw, dict):
            raise RuleError("invalid_rules", f"Expected a unit rule at {ref} #{i+1}.")
        def pick(*names):
            return next((raw[k] for k in names if present(raw.get(k))), None)
        rule = {"id":pick("rule_id","id") or f"U-{i+1}", "from":pick("from","source_unit","raw_unit","input_unit"),
                "to":pick("to","target_unit","standard_unit","canonical_unit"),
                "factor":pick("factor","multiplier","scale"), "offset":pick("offset","add") or 0,
                "evidence":pick("evidence","basis") or f"{ref} #{i+1}"}
        if metric := pick("metric","canonical_field","field","property"):
            rule["metric"] = metric
        result.append(rule)
    return result


def configure(base, args, case, root, plan, embedded):
    options, files = {}, []
    def merge(source, ref):
        if not isinstance(source, dict):
            raise RuleError("invalid_rules", f"{ref} should contain a rule object.")
        for name, value in source.items():
            key = {"number_rules":"locale_rules","numeric_locale_rules":"locale_rules",
                   "number_locale_rules":"locale_rules","unit_conversions":"unit_rules"}.get(name, name)
            if key == "unit_rules":
                options.setdefault(key, []).extend(conversions(value, ref))
                continue
            if key == "locale_rules" and isinstance(value,list):
                locales = {}
                for entry in value:
                    code = entry.get("locale") or entry.get("id") or entry.get("name") if isinstance(entry,dict) else None
                    if not code or code in locales:
                        raise RuleError("invalid_rules", f"{ref} requires unique locale names.")
                    locales[code] = entry
                value = locales
            if key in options and isinstance(value,dict) and isinstance(options[key],dict):
                for k in options[key].keys() & value.keys():
                    if options[key][k] != value[k]:
                        raise RuleError("conflicting_rules", f"Contradictory {key} for {k} in {ref}.")
                value = {**options[key], **value}
            options[key] = value

    if args.profile:
        merge(read_json(args.profile), args.profile.name)
        files.append(Table(args.profile.name, [], [], sha(args.profile.read_bytes()), {}))
    else:
        for obj in (case, case.get("input"), case.get("inputs"), case.get("input_data"), case.get("payload"),
                    embedded,embedded.get("input"),embedded.get("inputs")):
            if not isinstance(obj,dict):
                continue
            for key in ("rules","cleaning_profile","cleaning_rules","normalization_rules"):
                if isinstance(obj.get(key),dict) and "path" not in obj[key]:
                    merge(obj[key],key)
            merge({k:v for k,v in obj.items() if k in OPTIONS and isinstance(v,(list,dict))
                   and not (isinstance(v,dict) and "path" in v)},
                  args.input[0].name if obj is embedded and args.input else "case.json")
        for key in ("rules","unit_rules","locale_rules"):
            for path in plan[key]:
                ref = path.relative_to(root).as_posix()
                original = read_json(path) if path.suffix.lower()==".json" else file_table(path,ref,{})[0].records
                if key!="rules" and (not isinstance(original,dict) or key not in original):
                    original={key:original}
                merge(original, ref)
                files.append(Table(ref, [], [], sha(path.read_bytes()), {}))

    if not args.profile and args.input:
        if present(case.get("locale")):
            options.setdefault("locale",case["locale"])
        source = case.get("source") if isinstance(case.get("source"),dict) else {}
        for k,v in {**source,**case}.items():
            if k in SOURCE_FIELDS and present(v) and not isinstance(v,(list,dict)):
                options.setdefault("default_source",{}).setdefault(k,v)
    destinations=defaultdict(set)
    for rule in options.get("unit_rules", []):
        if isinstance(rule.get("metric"),str) and isinstance(rule.get("to"),str):
            destinations[rule["metric"]].add(rule["to"])
    for name, units in destinations.items():
        if name not in options.get("target_units",{}) and name not in options.get("metrics",{}):
            if len(units)!=1:
                raise RuleError("conflicting_rules",f"Select one target unit for {name}.")
            options.setdefault("target_units",{})[name]=next(iter(units))
    profile = Profile(base, options)
    for key in ("field_aliases","metric_aliases","column_aliases"):
        aliases = options.get(key,{})
        if not isinstance(aliases,dict):
            raise RuleError("invalid_rules", f"{key} must map names to canonical names or to lists of variants.")
        for name, target in aliases.items():
            canonical, variants = (name,target) if isinstance(target,list) else (target,[name])
            if not isinstance(canonical,str) or not all(isinstance(x,str) for x in variants):
                raise RuleError("invalid_rules", f"Invalid alias in {key}.")
            columns = key=="column_aliases" or key=="field_aliases" and canonical in META_FIELDS
            mapping = profile.fields if columns else profile.metric_aliases
            for variant in variants:
                if label(variant) in mapping and mapping[label(variant)] != canonical:
                    raise RuleError("ambiguous_alias", f"{variant} names more than one field.")
                mapping[label(variant)] = canonical
    profile.missing = {label(item) for item in profile.data["missing_tokens"]}
    profile.censored = {label(item) for item in profile.data["censored_tokens"]}
    return profile, files


def identity_data(plan, inline, profile, case_path):
    tables = []
    for path in [*plan["ids"], *([inline[0][0]] if inline else [])]:
        root = case_path.parent if case_path else None
        name = path.relative_to(root).as_posix() if root and path.is_relative_to(root) else path.name
        if path.suffix.lower() != ".json":
            tables.extend(file_table(path,name,{"encoding":profile.data.get("encoding","utf-8-sig")}))
            continue
        pointer, raw = inline[0][1:] if inline else ("",read_json(path))
        if not inline and isinstance(raw,dict):
            keys = [k for k in raw if kind_of(k)=="ids" or k in ("rows","records")]
            if len(keys)==1:
                pointer,raw = "/"+keys[0],raw[keys[0]]
        if not isinstance(raw,(dict,list)):
            raise RuleError("invalid_identity", f"Expected a keyed object or array at {name}.")
        records, refs = [], []
        for key, item in (raw.items() if isinstance(raw,dict) else enumerate(raw)):
            if not isinstance(item,dict):
                raise RuleError("invalid_identity", f"Check {name}#{pointer}/{key}.")
            if isinstance(raw,dict):
                old = profile.read_field(item)[0].get("row_id")
                if present(old) and text_id(old)!=key:
                    raise RuleError("invalid_identity", f"{name}: contradictory extraction ID at {key}.")
                item = {**item,"row_id":key}
            records.append(item)
            refs.append(f"{name}#{pointer}/"+str(key).replace("~","~0").replace("/","~1"))
        tables.append(Table(name+"#"+pointer, refs, records,sha(path.read_bytes()),{}))
    return tables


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
            if key == "duplicate_of" and row["column"] and text_id(value):
                value = text_id(value) + ":" + row["column"]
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
