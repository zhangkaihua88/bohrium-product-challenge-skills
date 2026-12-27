from collections import Counter, defaultdict
from fractions import Fraction
from math import isfinite
import re

from inputs import SOURCE_CONTAINERS, SOURCE_FIELDS, decimal_literals, first, identity_key, label, paper_key, present, text_id
from quantities import RuleError, convert_amount, format_measurement, json_number, parse_amount, scales, unit_text


def issue(row, code, rule, message, *, field=None, details=None, block=True, severity="review"):
    item = {"id": row["id"], "input_id": row["input_id"], "input_ref": row["input_ref"],
            "source": row["source"], "code": code, "rule_id": rule, "severity": severity,
            "blocks_statistics": block, "message": message}
    if field is not None:
        item["field"] = field
    if details is not None:
        item["details"] = details
    row["issues"].append(item)


def change(row, rule, field, before, after, **details):
    row["changes"].append({
        "id": row["id"], "input_id": row["input_id"], "input_ref": row["input_ref"],
        "source": row["source"], "rule_id": rule, "field": field,
        "before": before, "after": after, **details
    })


def row_source(fields, raw, inherited, profile):
    source, disagreements = profile.source_fields(profile.data["default_source"])
    base, inherited_conflicts = profile.source_fields(inherited)
    source.update(base)
    layers_used = {field: "table" if field in base else "profile" for field in source}
    disagreements.update(inherited_conflicts)
    layers = defaultdict(list)
    for name, nested in raw.items():
        if label(name) not in SOURCE_CONTAINERS:
            continue
        if isinstance(nested, dict):
            normalized, conflicts = profile.source_fields(nested)
            if not normalized.get("paper_id") and text_id(nested.get("id")):
                normalized["paper_id"] = nested["id"]
            layers[name].extend(normalized.items())
            disagreements.update(conflicts)
            if isinstance(nested.get("locator"), dict):
                pointer, detail_conflicts = profile.source_fields(nested["locator"])
                layers[name].extend(pointer.items())
                disagreements.update(detail_conflicts)
        elif label(name) == "source" and text_id(nested):
            layers[name].append(("paper_id", nested))
    direct, direct_conflicts = profile.source_fields(fields)
    if isinstance(direct.get("locator"), dict):
        pointer, detail_conflicts = profile.source_fields(direct["locator"])
        layers["locator"].extend(pointer.items())
        disagreements.update(detail_conflicts)
    layers["row"].extend(direct.items())
    disagreements.update(direct_conflicts)
    by_field = defaultdict(list)
    for name, items in layers.items():
        for field, value in items:
            by_field[field].append((name, value))
    overrides = []
    prior_paper = paper_key(first(source.get("paper_id"), source.get("url")))
    row_paper = paper_key(first(*(entry[1] for entry in by_field["paper_id"]),
                                *(entry[1] for entry in by_field["url"])))
    if prior_paper and row_paper and prior_paper != row_paper:
        # A separate source cannot inherit a previous paper's locator or URL.
        overrides.append(("paper_scope", dict(source), row_paper, "row"))
        source.clear()
        layers_used.clear()
    for field, values in by_field.items():
        if not values:
            continue
        identity = paper_key if field == "paper_id" else identity_key
        variants = {identity(v) or identity_key(v) for _, v in values}
        if len(variants) > 1:
            disagreements[field] = values
        name, value = values[-1]
        if field in source and identity(source[field]) != identity(value):
            overrides.append((field, source[field], value, name))
        source[field] = value
        layers_used[field] = name
    return source, disagreements, layers_used, overrides


def detect_columns(table, profile):
    """Recognize only named quantities with an explicit unit in the column heading."""
    if profile.data["wide"]:
        return profile.data["wide"]
    headers=dict.fromkeys(k for row in table.records if isinstance(row,dict) for k in row)
    if any(profile.fields.get(label(k)) in ("metric","value") for k in headers):
        return {}
    means, errors={},defaultdict(list)
    for k in headers:
        match=re.fullmatch(r"(.+?)\s*(?:\[([^\]]+)\]|\((.+)\)|（(.+)）)\s*",k)
        if not match:
            continue
        stem=label(match[1])
        unit=next(v.strip() for v in match.groups()[1:] if v)
        spread=re.fullmatch(r"(.+?)_?(sd|se|standard_deviation|standard_error|标准差|标准误)",stem) if (
            "_" in stem or stem.endswith(("标准差","标准误"))) else None
        base=spread[1] if spread else stem.removesuffix("_mean")
        metric=profile.metric_aliases.get(base)
        if metric is None:
            continue
        if spread:
            errors[base].append((k,unit,SPREAD_NAMES[spread[2]]))
        elif base in means:
            raise RuleError("ambiguous_columns",f"Multiple columns for {base}. Specify their conditions in a wide profile.")
        else:
            means[base]={"column":k,"unit":unit,"metric":metric}
    wide={}
    for base,spec in means.items():
        if len(errors[base])>1:
            raise RuleError("ambiguous_spread",f"Select the appropriate SD or SE column for {base}.")
        if errors[base]:
            col,unit,kind=errors[base][0]
            spec.update(uncertainty_column=col,uncertainty_unit=unit,uncertainty_type=kind)
        wide[spec.pop("column")]=spec
    return wide


def expand_rows(tables, profile, identities=()):
    seen_refs = set()
    rows = []
    identity=defaultdict(list)
    used=set()
    for sheet in identities:
        for ref,item in zip(sheet.locators,sheet.records):
            if not isinstance(item,dict):
                raise RuleError("identity_shape",f"Expected identity columns at {ref}.")
            data,_,bad,extra=profile.read_field(item)
            rid=text_id(data.get("row_id"))
            if not rid or bad:
                raise RuleError("identity_key",f"Missing ID or contradictory fields at {ref}.")
            identity[rid].append((ref,data,extra))
    for table in tables:
        wide=detect_columns(table,profile)
        wide_columns = {*wide, *(layout.get("uncertainty_column") for layout in wide.values())}
        for ref, raw in zip(table.locators, table.records):
            if ref in seen_refs:
                raise RuleError("duplicate_input_ref", f"Repeated input locator: {ref}")
            seen_refs.add(ref)
            data = raw if isinstance(raw, dict) else {}
            fields, headers, collisions, extra = profile.read_field(data)
            rid=text_id(fields.get("row_id"))
            link,joined=None,[]
            if identities:
                used.add(rid)
                matches=identity.get(rid,[])
                if len(matches)!=1:
                    collisions["row_identity"]={"matches":[m[0] for m in matches]}
                else:
                    link,metadata,other=matches[0]
                    for key,value in metadata.items():
                        if not present(value) or key not in (*SOURCE_FIELDS,"condition","duplicate_of","locale","entity"):
                            continue
                        if present(fields.get(key)) and identity_key(fields[key])!=identity_key(value):
                            collisions[key]={"input":fields[key],"identity":value}
                        elif not present(fields.get(key)):
                            fields[key]=value
                            joined.append(key)
                    extra.update({"identity."+k:v for k,v in other.items() if present(v)})
            columns = [(name, config) for name, config in wide.items() if name in data]
            if not columns:
                columns = [(None, {})]
            for column, spec in columns:
                identified = text_id(fields.get("row_id"))
                if column and identified:
                    identified += ":" + column
                input_ref = ref if column is None else ref + " [column " + column + "]"
                current = dict(fields)
                unused = {k: v for k, v in extra.items() if k not in wide_columns}
                if column is not None:
                    current.update(metric=spec["metric"], value=data[column], unit=spec.get("unit", current.get("unit")))
                    if not present(current.get("source_column")):
                        current["source_column"]=column
                    if text_id(current.get("duplicate_of")):
                        current["duplicate_of"]=text_id(current["duplicate_of"])+":"+column
                    if spec.get("uncertainty_column") in data:
                        error_column = spec["uncertainty_column"]
                        current["uncertainty"] = data[error_column]
                        unused.pop(error_column, None)
                    if "uncertainty_type" in spec:
                        current["uncertainty_type"] = spec["uncertainty_type"]
                    if "uncertainty_unit" in spec:
                        current["uncertainty_unit"] = spec["uncertainty_unit"]
                    if spec.get("locale") is not None:
                        current["locale"] = spec["locale"]
                rows.append({
                    "raw": raw, "input_id": identified, "parent_input_id": text_id(fields.get("row_id")), "input_ref": input_ref,
                    "identity_ref":link, "joined":joined, "uncertainty_column":spec.get("uncertainty_column"),
                    "physical_ref": ref, "column": column, "mapped": current, "mapped_headers": headers,
                    "field_conflicts": collisions, "extra": unused, "inherited_source": table.source
                })
    counts = Counter(row["input_id"] for row in rows if row["input_id"])
    used_ids = set(counts)
    for row in rows:
        candidate = row["input_id"]
        repeated = bool(candidate and counts[candidate] > 1)
        if not candidate or repeated:
            candidate = row["input_ref"]
            while candidate in used_ids:
                candidate = "ref:" + candidate
            used_ids.add(candidate)
        row.update(id=candidate, repeated_input_id=repeated)
    unmatched=[{"id":None,"input_id":rid,"input_ref":ref,"rule_id":"I02","source":{},"severity":"review",
                "blocks_statistics":False,"code":"orphan_identity","message":"身份表引用的抽取行不存在。"}
               for rid,items in identity.items() if rid not in used for ref,_,_ in items]
    return rows, len(seen_refs), unmatched


def exact_affine(profile, model, metric, source, target, *, spread=False):
    rules = [
        rule for rule in profile.data["unit_rules"]
        if rule.get("metric") in (None, metric)
        and unit_text(rule["from"]) == unit_text(source)
        and unit_text(rule["to"]) == unit_text(target)
    ]
    if rules:
        scoped = [rule for rule in rules if rule.get("metric") == metric]
        winners = scoped or rules
        if len(winners) != 1:
            raise RuleError("conflicting_unit_rules", f"More than one applicable conversion: {source} → {target}.")
        rule = winners[0]
        try:
            factor, offset = Fraction(rule["factor"]), Fraction(str(rule.get("offset", "0")))
        except (ValueError, ZeroDivisionError) as exc:
            raise RuleError("invalid_unit_rule", f"Invalid conversion coefficients for {rule['id']}.") from exc
        if factor <= 0 or max(factor.numerator.bit_length(), factor.denominator.bit_length(),
                              offset.numerator.bit_length(), offset.denominator.bit_length()) > 1900:
            raise RuleError("invalid_unit_rule", f"Invalid scale or coefficient magnitude for {rule['id']}.")
        return rule["id"], factor, offset
    if not spread and metric == "temperature" and any(
        model.aliases.get(unit_text(symbol), unit_text(symbol)).startswith("delta_") for symbol in (source, target)
    ):
        raise RuleError("temperature_basis_conflict", "A temperature difference has no absolute temperature origin.")
    factor, offset = model.conversion(source, target, difference=spread or metric == "temperature_difference")
    return ("U01" if factor != 1 or offset else "U00"), factor, offset


def fraction_bound(raw, metric, name):
    try:
        return Fraction(str(raw))
    except (ValueError, ZeroDivisionError) as exc:
        raise RuleError("invalid_metric_bound", f"Invalid {name} in {metric} rules.") from exc


SPREAD_NAMES = {"sd":"SD", "standard_deviation":"SD", "标准差":"SD",
                "se":"SE", "standard_error":"SE", "标准误":"SE"}


def convert_spread(row, profile, model, amount, converted, locale, factor):
    """A reported spread has a scale, never a temperature origin."""
    raw, declared = row["raw_uncertainty"], row["raw_uncertainty_unit"]
    if not present(raw) and amount.uncertainty is None:
        return None
    if amount.kind not in ("scalar","uncertainty") or amount.qualifier:
        raise RuleError("unsupported_uncertainty", "Check the uncertainty attached to this bound or qualifier.")
    if present(raw):
        error_locale = first(row["mapped"].get("uncertainty_locale"), locale)
        if isinstance(error_locale,str):
            error_locale = profile.data["locale_rules"].get(error_locale,error_locale)
        spread = parse_amount(raw, error_locale)
        if spread.kind != "scalar" or spread.qualifier or spread.value < 0:
            raise RuleError("invalid_uncertainty", "An absolute spread must be a nonnegative scalar.")
        if present(declared) and spread.inline_unit and unit_text(declared)!=unit_text(spread.inline_unit):
            raise RuleError("conflicting_uncertainty_units", "The error column and its unit label disagree.")
        reported, source = spread.value, first(declared, spread.inline_unit, row["source_unit"])
    else:
        reported, source = amount.uncertainty, first(declared, row["source_unit"])
    row["raw_uncertainty_unit"] = source
    if row["raw_uncertainty"] is None:
        row["raw_uncertainty"] = str(reported)
    row["original_decimal"]["uncertainty"] = str(reported)
    if unit_text(source)==unit_text(row["source_unit"]):
        scale = factor
    else:
        _, scale, _ = exact_affine(profile, model, row["metric"], source, row["unit"], spread=True)
    result = Fraction(reported)*scale
    if present(raw) and amount.uncertainty is not None and converted["uncertainty"] != result:
        raise RuleError("conflicting_uncertainty","Inline and separate spreads disagree after unit conversion.")
    converted.update(kind="uncertainty", uncertainty=result)
    row["value_kind"]="uncertainty"
    if present(declared) or source != row["source_unit"]:
        change(row,"U03","uncertainty", {"value": str(reported), "unit": source},
               {"exact": str(result), "unit": row["unit"]}, factor=str(scale), offset="0",
               formula=f"u_y = ({scale}) * u_x")
    return scale


def clean_measurement(row, profile, model):
    fields = row["mapped"]
    raw_value = fields.get("value")
    raw_unit = fields.get("unit")
    nested = raw_value if isinstance(raw_value,dict) else {}
    row.update(raw_value=raw_value, raw_unit=raw_unit, value=None, lower=None, upper=None,
               uncertainty=None, value_kind=None, qualifier=None, source_unit=raw_unit,
               unit=None, decimal={}, original_decimal={}, exact={}, payload_key=None,
               raw_uncertainty=first(fields.get("uncertainty")),
               raw_uncertainty_unit=first(fields.get("uncertainty_unit"),nested.get("uncertainty_unit")),
               uncertainty_type=first(fields.get("uncertainty_type"),nested.get("uncertainty_type")))
    named = {SPREAD_NAMES[label(k)] for k in row["mapped_headers"].get("uncertainty",[])
             if label(k) in SPREAD_NAMES and present(row["raw"].get(k))}
    if present(row["uncertainty_type"]):
        named.add(SPREAD_NAMES.get(label(row["uncertainty_type"]),str(row["uncertainty_type"])))
    if len(named)>1:
        issue(row,"conflicting_uncertainty_types","F03","Verify SD versus SE in the column headers.",field="uncertainty_type")
        return
    if named:
        row["uncertainty_type"]=next(iter(named))
    if isinstance(row["raw"], dict) and "__malformed_cells__" in row["raw"]:
        issue(row, "ragged_row", "I01", "Column count differs from the header; raw cells were retained.")
        return
    if not isinstance(row["raw"], dict):
        issue(row, "unsupported_row", "I01", "The input row is not a field-to-value object.")
        return
    if set(row["field_conflicts"]).intersection({"metric", "value", "unit", "locale", "uncertainty", "uncertainty_type",
                                                "uncertainty_unit","uncertainty_locale","qualifier","lower","upper"}):
        return
    metric = row["metric"]
    policy = profile.metrics.get(metric, {})
    target = policy.get("unit")
    row["unit"] = target
    missing = not present(raw_value) or isinstance(raw_value, str) and label(raw_value) in profile.missing
    if present(fields.get("lower")) or present(fields.get("upper")):
        if not missing:
            issue(row,"ambiguous_bounds","N01","Point and bounds coexist. Check whether these are confidence limits.")
            return
        raw_value = {"lower":first(fields.get("lower")), "upper":first(fields.get("upper"))}
        row["raw_value"] = raw_value
    elif missing:
        row["value_kind"] = "missing"
        change(row, "N02", "value", raw_value, None)
        issue(row, "missing_value", "N02", "Value is unreported or missing. Confirm against the source before filling.", field="value")
        return
    if isinstance(raw_value, str) and label(raw_value) in profile.censored:
        row["value_kind"] = "censored"
        change(row, "N03", "value", raw_value, None)
        issue(row, "unquantified_censoring", "N03", "Reported as censored without a numeric threshold. Preserve the marker.", field="value")
        return
    locale = first(fields.get("locale"),row.get("table_locale"),profile.data["locale"])
    if isinstance(locale,str):
        locale=profile.data["locale_rules"].get(locale,locale)
    try:
        qualifier=first(fields.get("qualifier"))
        # In "1.2 g ± 5 mg" the two sides have independent unit labels.
        parts = re.split(r"\s*(?:±|\+/-)\s*",raw_value) if isinstance(raw_value,str) else []
        if len(parts)==2 and not present(row["raw_uncertainty"]) and re.search(r"[a-zA-Z°µμ%]$",parts[0]):
            raw_value,row["raw_uncertainty"]=parts
        amount = parse_amount(raw_value, locale, qualifier=qualifier)
    except RuleError as exc:
        issue(row, exc.code, "N01", str(exc), field="value")
        return
    row["original_decimal"] = scales(amount)
    row.update(value_kind=amount.kind, qualifier=amount.qualifier)
    change(row, "N01", "value", row["raw_value"], dict(row["original_decimal"]), locale=locale,
           value_kind=amount.kind, qualifier=amount.qualifier)
    unit = first(raw_unit, amount.inline_unit)
    row["source_unit"] = unit
    if not target:
        if not metric:
            issue(row, "missing_metric", "F02", "A reported metric is needed to bind a target unit.", field="metric")
        else:
            issue(row, "unmapped_metric", "F02", "Bind a target unit using the metric dictionary and source rules.", field="metric")
        return
    if not present(unit):
        unit = policy.get("assumed_input_unit")
        if not present(unit):
            issue(row, "missing_unit", "U01", "No reported unit or documented input-unit rule.", field="unit")
            return
        row["source_unit"] = unit
        change(row, "U02", "unit", None, unit, basis=policy.get("unit_basis"))
    try:
        if present(raw_unit) and amount.inline_unit and unit_text(raw_unit) != unit_text(amount.inline_unit):
            try:
                _, equivalent_factor, equivalent_offset = exact_affine(profile, model, metric, amount.inline_unit, raw_unit)
            except RuleError as exc:
                if exc.code != "incompatible_unit":
                    raise
                raise RuleError("conflicting_units", "The unit column and value suffix disagree.") from exc
            if equivalent_factor != 1 or equivalent_offset:
                raise RuleError("conflicting_units", "The unit column and value suffix disagree.")
        rule, factor, offset = exact_affine(profile, model, metric, unit, target)
        converted = convert_amount(amount, factor, offset)
        try:
            error_scale = convert_spread(row,profile,model,amount,converted,locale,factor)
        except RuleError as exc:
            error_scale = converted["uncertainty"] = None
            issue(row, "unresolved_uncertainty", "U03",
                  "保留已核实的中心值。请回查误差列的数值、口径和单位，复核前暂停统计。",
                  field="uncertainty",details={"cause":exc.code,"error":str(exc),"raw":row["raw_uncertainty"],
                                                "unit":row["raw_uncertainty_unit"]})
        formatted = {k: format_measurement(converted[k], policy) for k in ("value", "lower", "upper", "uncertainty")}
    except RuleError as exc:
        issue(row, exc.code, "U01", str(exc), field="unit")
        return
    row["decimal"] = {k: v for k, v in formatted.items() if v is not None}
    row["exact"] = {k: str(converted[k]) for k in row["decimal"]}
    row.update({k: json_number(v) for k, v in formatted.items()})
    change(row, rule, "measurement", {"value": row["original_decimal"], "unit": unit},
           {"value": row["decimal"], "unit": target}, factor=str(factor), offset=str(offset),
           formula=f"y = ({factor}) * x + ({offset})",
           uncertainty_unit=row["raw_uncertainty_unit"],
           uncertainty_formula=f"u_y = ({error_scale}) * u_x" if error_scale is not None else None,
           precision={k: policy[k] for k in ("decimal_places", "significant_figures", "rounding") if k in policy},
           exact=row["exact"], rule_evidence=next((r.get("evidence") for r in profile.data["unit_rules"] if r["id"] == rule), None))
    normalized = [converted[k] for k in ("value", "lower", "upper") if converted[k] is not None]
    if normalized and (("min" in policy and min(normalized) < fraction_bound(policy["min"], metric, "min"))
                       or ("max" in policy and max(normalized) > fraction_bound(policy["max"], metric, "max"))):
        # Thresholds on censored values are not themselves observations.
        issue(row, "bound_outside_domain" if amount.kind == "limit" else "outside_domain", "B01",
              "Converted value or bound lies outside the configured range; confirm condition and units.", field="value",
              details={k: policy[k] for k in ("min", "max") if k in policy})
    if any(i["code"]=="unresolved_uncertainty" for i in row["issues"]):
        return
    row["payload_key"] = (converted["kind"], converted["qualifier"], target,
                          *(converted[k] for k in ("value", "lower", "upper", "uncertainty")),
                          identity_key(row["uncertainty_type"]))


def enough_locator(source):
    return any(present(source.get(k)) for k in ("locator", "page", "table", "figure", "section",
                                                 "source_row", "cell", "observation_id"))


def prepare_row(row, profile, model):
    raw = row["raw"] if isinstance(row["raw"], dict) else {}
    fields = row["mapped"]
    source, source_conflicts, source_layers, overrides = row_source(fields, raw, row["inherited_source"], profile)
    row.update(source=source, changes=[], issues=[], disposition="retained", canonical_id=row["id"], members=[],
               source_conflicted=bool(source_conflicts), source_layers=source_layers)
    for k in row["joined"]:
        if k in source_layers:
            source_layers[k]="identity"
    if row["column"] and not row["mapped_headers"].get("source_column") and "source_column" not in row["joined"]:
        source_layers["source_column"]="measurement_header"
    if row["mapped_headers"] or row["column"]:
        change(row, "F01", "columns", row["mapped_headers"], sorted(fields), extracted_column=row["column"],
               uncertainty_column=row["uncertainty_column"],identity_ref=row["identity_ref"],identity_fields=row["joined"])
    for field, variants in {**row["field_conflicts"], **source_conflicts}.items():
        if field=="row_identity":
            issue(row,"ambiguous_identity" if variants["matches"] else "missing_identity","I02",
                  "按抽取行 ID 未找到唯一来源，保留原行，补齐身份后再用。",details=variants)
            continue
        issue(row, "conflicting_fields", "F03", f"Aliases supplied conflicting values for {field}.", field=field, details=variants)
    for field, before, after, layer in overrides:
        change(row, "S02", field, before, after, source_layer=layer)
        if field == "paper_scope" and not enough_locator(source):
            issue(row, "unverified_source_override", "S02", "The row supplied an independent source but lacks its own locator.",
                  field=field, details={"previous_source": before, "reported_paper": after})
    if row["repeated_input_id"]:
        issue(row, "repeated_input_id", "I01", "Input ID occurs multiple times. Each occurrence has its own location.",
              field="row_id")
    metric_raw = fields.get("metric")
    row["metric"] = profile.metric_aliases.get(label(metric_raw), text_id(metric_raw)) if present(metric_raw) else None
    if present(metric_raw) and metric_raw != row["metric"]:
        change(row, "F02", "metric", metric_raw, row["metric"])
    entity_raw = fields.get("entity")
    entity = text_id(entity_raw)
    row["entity"] = profile.data["entity_aliases"].get(entity, entity)
    if present(entity_raw) and entity_raw != row["entity"]:
        change(row, "E01", "entity", entity_raw, row["entity"])
    if metric_raw is not None and not isinstance(metric_raw, str):
        issue(row, "invalid_metric_label", "F02", "Metric label must be text.", field="metric")
    if present(entity_raw) and entity is None:
        issue(row, "invalid_entity_label", "E01", "Entity must have a scalar identity.", field="entity")
    if not (paper_key(source.get("paper_id")) or text_id(source.get("url"))):
        issue(row, "missing_source_id", "S01", "Paper ID or stable source URL is absent.")
    if not enough_locator(source):
        issue(row, "missing_source_locator", "S01", "Original page, section, table, cell or observation ID is absent.")
    source_keys = {name for name in raw if label(name) in SOURCE_CONTAINERS}
    ignored = set(profile.data["ignore_for_identity"]) | source_keys
    inherited = {} if any(k=="paper_scope" for k,*_ in overrides) else row["inherited_source"]
    row["table_locale"]=inherited.get("locale")
    row["context"] = {"condition": first(fields.get("condition"),inherited.get("condition")),
                      "extra": {k: v for k, v in row["extra"].items() if k not in ignored and present(v)}}
    if row["column"]:
        row["context"]["column"]=row["column"]
    # Nested source metadata can encode distinct preparations or runs.
    for k,v in raw.items():
        if k in source_keys and isinstance(v,dict):
            _,_,_,extras = profile.read_field(v)
            details={n:x for n,x in v.items() if present(x) and n not in ignored and
                     (n in extras or profile.fields.get(label(n)) in ("condition","entity"))}
            if details:
                row["context"][k]=details
    clean_measurement(row, profile, model)


def scope(row):
    source = row["source"]
    return paper_key(first(source.get("paper_id"), source.get("url")))


def anchor(row):
    source = row["source"]
    if observation := text_id(source.get("observation_id")):
        return ("observation", observation)
    cell_id = text_id(source.get("cell"))
    location = {k: source[k] for k in ("page", "table", "figure", "section") if present(source.get(k))}
    if location and cell_id:
        return ("cell", identity_key(location), cell_id)
    if location and text_id(source.get("source_row")) and text_id(source.get("source_column")):
        return ("coordinates", identity_key(location), text_id(source["source_row"]), text_id(source["source_column"]))
    return None


def context_key(row):
    return (row["entity"], row["metric"], identity_key(row["context"]))


def same_precision(a, b):
    return a["original_decimal"] == b["original_decimal"] and a["source_unit"] == b["source_unit"]


def comparable(row):
    return (row["payload_key"] is not None and row["entity"] is not None and row["metric"] is not None
            and not row["source_conflicted"] and not row["field_conflicts"] and not row["repeated_input_id"]
            and not any(item["blocks_statistics"] for item in row["issues"]))


COORDINATES = ("page", "table", "figure", "section", "source_row", "source_column", "cell", "observation_id", "locator", "url")


def anchors_compatible(left, right):
    a, b = left["source"], right["source"]
    # Page labels and table/figure coordinates can disambiguate even a shared observation ID.
    return all(not present(a.get(k)) or not present(b.get(k)) or identity_key(a[k]) == identity_key(b[k]) for k in COORDINATES)


def merge(kept, dropped, rule, key_details, groups):
    dropped["disposition"], dropped["canonical_id"] = "merged", kept["id"]
    kept["members"].append(dropped["id"])
    change(dropped, rule, "duplicate", dropped["id"], kept["id"], basis=key_details,
           source_precision_preserved=True, same_reported_precision=same_precision(kept, dropped))
    groups.append({"kept_id": kept["id"], "merged_id": dropped["id"], "rule_id": rule, "basis": key_details})


def reconcile(rows):
    id_index = defaultdict(list)
    exact = defaultdict(list)
    weak = defaultdict(list)
    pinned = set()
    groups = []
    for row in rows:
        if row["input_id"]:
            id_index[row["input_id"]].append(row)
        if scope(row) and row["metric"] and anchor(row):
            exact[(scope(row), anchor(row), row["metric"])].append(row)

    # First classify exact identity disagreements before permitting any merge.
    for group in exact.values():
        if len(group) < 2:
            continue
        values = {row["payload_key"] for row in group if row["payload_key"] is not None}
        contexts = {context_key(row) for row in group}
        locators = {
            field: {identity_key(row["source"][field]) for row in group if present(row["source"].get(field))}
            for field in COORDINATES
        }
        source_conflict = any(len(items) > 1 for items in locators.values())
        censored_disagreement = bool(values) and any(row["value_kind"] == "censored" for row in group)
        if len(values) > 1 or len(contexts) > 1 or source_conflict or censored_disagreement:
            code = "identity_context_conflict" if len(contexts) > 1 or source_conflict else "source_value_conflict"
            # Show the unrounded comparison, even if the display precision hides it.
            variants = [{"id":item["id"],"exact":item["exact"],"unit":item["unit"],"qualifier":item["qualifier"],
                         "error_type":item["uncertainty_type"]} for item in group[:4]]
            for row in group:
                issue(row, code, "D03", "同一观测的条件或定位不一致，请回查原文语境。" if code=="identity_context_conflict"
                      else "换算后数值、界限或误差口径仍不一致，回查原单元格，不按舍入显示值合并。",
                      details={"related_count": len(group) - 1,
                               **({"comparison":variants} if row is group[0] else {"comparison_id":group[0]["id"]}),
                               "related_ids": [item["id"] for item in group[:9] if item is not row][:8]})
        elif values and any(row["payload_key"] is None for row in group):
            for row in group:
                issue(row, "same_observation_incomplete", "D03",
                      "At least one extraction for this source cell is incomplete. Confirm the original before filling any gap.",
                      details={"related_count": len(group) - 1,
                               "related_ids": [item["id"] for item in group[:9] if item is not row][:8]}, block=False)

    # An explicit direct link is independently checked. Chains and cycles remain reviewable.
    explicit = defaultdict(list)
    for row in rows:
        hint = text_id(row["mapped"].get("duplicate_of"))
        if hint is None:
            continue
        options = id_index[hint]
        target = options[0] if len(options) == 1 else None
        if (target is not None and target is not row and not target["mapped"].get("duplicate_of")
                and scope(row) and scope(row)==scope(target) and comparable(row) and comparable(target)
                and anchors_compatible(row,target) and context_key(row)==context_key(target)
                and row["payload_key"]!=target["payload_key"]):
            for here,other in ((row,target),(target,row)):
                issue(here,"source_value_conflict","D03","重复指向与换算后结果矛盾，双方暂停统计。",
                      details={"related_ids":[other["id"]],"exact":here["exact"],"other":other["exact"]})
            continue
        if (target is None or target is row or target["mapped"].get("duplicate_of") or not scope(row) or
            scope(row) != scope(target) or not comparable(row) or not comparable(target) or
            context_key(row) != context_key(target) or row["payload_key"] != target["payload_key"] or
            not anchors_compatible(row, target)):
            issue(row, "unconfirmed_duplicate_link", "D02",
                  "Duplicate link lacks a unique compatible source, context, value or terminal kept row.",
                  details={"duplicate_of": hint})
            continue
        explicit[target["id"]].append((target, row, hint))

    for edges in explicit.values():
        target = edges[0][0]
        candidates = [row for _, row, _ in edges]
        coordinate_sets = [
            {identity_key(item["source"][k]) for item in candidates if present(item["source"].get(k))}
            for k in COORDINATES
        ]
        if not comparable(target) or any(len(values) > 1 for values in coordinate_sets):
            for row in (target, *candidates):
                issue(row, "duplicate_link_conflict", "D03",
                      "The linked extractions disagree on source coordinates. Keep them for source review.")
            continue
        pinned.add(target["id"])
        for _, row, hint in edges:
            merge(target, row, "D01", {"paper": scope(row), "duplicate_of": hint,
                                        "context": row["context"], "value": row["exact"]}, groups)

    for signature, group in exact.items():
        available = [row for row in group if row["disposition"] == "retained" and comparable(row)]
        if len(available) < 2:
            continue
        kept = next((row for row in available if row["id"] in pinned), available[0])
        for row in available:
            if row is not kept and row["id"] not in pinned:
                merge(kept, row, "D01", {"paper": signature[0], "anchor": signature[1],
                                         "context": row["context"], "value": row["exact"]}, groups)

    for row in rows:
        if row["disposition"] == "retained" and comparable(row) and scope(row):
            weak[(scope(row), context_key(row), row["payload_key"])].append(row)
    for group in weak.values():
        if len(group) < 2 or all(anchor(row) is not None for row in group):
            continue
        for row in group:
            issue(row, "possible_duplicate", "D02",
                  "Same paper, context and normalized measurement with an incomplete observation locator. Review before pooling.",
                  details={"candidate_count": len(group) - 1,
                           "candidate_ids": [item["id"] for item in group[:9] if item is not row][:8]},
                  block=True)
    return groups


MACHINE_FIELDS = ("id", "input_id", "input_ref", "entity", "metric", "value_kind", "qualifier",
                  "value", "lower", "upper", "uncertainty", "uncertainty_type", "unit", "source_unit",
                  "raw_value", "raw_unit", "original_decimal", "decimal", "exact", "source", "context")


def summarize(case_id, tables, rows, physical, groups, profile_hash, catalog, profile_version, unmatched=()):
    records, audit, issues, changes, provenance = [], [], list(unmatched), [], []
    for row in rows:
        if row["disposition"]=="retained" and row["payload_key"] and (
                row["value_kind"] in ("limit","range") or row["qualifier"]):
            issue(row,"non_point_value","B02","限值、区间和近似报告单独保留，不直接作为实测点求均值。",field="value")
        blocks = any(item["blocks_statistics"] for item in row["issues"])
        analysis_ready = row["payload_key"] is not None and not blocks and row["disposition"] == "retained"
        codes = list(dict.fromkeys(item["code"] for item in row["issues"]))
        rules = list(dict.fromkeys(item["rule_id"] for item in (*row["changes"], *row["issues"])))
        links={k:row[k] for k in ("parent_input_id","identity_ref","uncertainty_column") if row.get(k)}
        provenance.append({"id": row["id"], "input_id": row["input_id"], "input_ref": row["input_ref"],"canonical_id":row["canonical_id"],
                           **links,**row["source"], "field_origins": row["source_layers"]})
        if row["disposition"] == "retained":
            conv=next((item for item in row["changes"] if item["field"]=="measurement"),{})
            records.append({**{name: row[name] for name in MACHINE_FIELDS},**links,
                            **{k:row[k] for k in ("raw_uncertainty","raw_uncertainty_unit") if present(row[k])},
                            "formula":conv.get("formula"),"uncertainty_formula":conv.get("uncertainty_formula"),
                            "analysis_ready": analysis_ready, "issues": codes, "rule_ids": rules,
                            "input_members": [row["id"], *row["members"]]})
        audit.append({"id": row["id"], "input_id": row["input_id"], "parent_input_id": row["parent_input_id"],**links,
                      "input_ref": row["input_ref"], "physical_ref": row["physical_ref"], "source": row["source"],
                      "source_field_origins": row["source_layers"],
                      "raw": row["raw"], "raw_decimal_literals": decimal_literals(row["raw"]),
                      "disposition": row["disposition"], "canonical_id": row["canonical_id"],
                      "mapped_headers": row["mapped_headers"], "unmapped_fields": row["extra"],
                      "rule_ids": rules, "issue_codes": codes})
        issues.extend(row["issues"])
        changes.extend(row["changes"])
    ready = [row for row in records if row["analysis_ready"]]
    counts = {
        "physical_input_rows": physical, "input_rows": len(rows), "retained_rows": len(records),
        "merged_rows": len(groups), "analysis_ready_rows": len(ready),
        "review_retained_rows": len(records) - len(ready),
        "point_counts_by_metric": dict(sorted(Counter(r["metric"] for r in ready).items())),
        "bounds_and_qualified": sum("non_point_value" in r["issues"] for r in records),
        "linked_physical_rows":len({r["physical_ref"] for r in rows if r["identity_ref"]}),
        "expanded_columns":list(dict.fromkeys(r["column"] for r in rows if r["column"])),
        "issue_counts": dict(sorted(Counter(item["code"] for item in issues).items())),
        "rows_with_paper_id": sum(bool(scope(row)) for row in rows),
        "rows_with_source_locator": sum(enough_locator(row["source"]) for row in rows),
        "unmapped_fields": sorted({k for row in rows for k in row["extra"] if k not in SOURCE_CONTAINERS})
    }
    if not rows:
        issues.append({"id": None, "input_id": None, "input_ref": None, "source": {}, "code": "empty_table",
                       "rule_id": "I01", "severity": "review", "blocks_statistics": True,
                       "message": "The observed table contains no usable row identities."})
        counts["issue_counts"]["empty_table"] = 1
    status = "partial" if issues else "success"
    if not rows:
        status = "unable"
    result = {
        "case_id": case_id, "status": status,
        "status_reason": "Empty input table." if not rows else "See review items for unresolved rows or evidence." if issues else "All observed rows processed.",
        "records": records, "statistical_records": ready, "review": issues,
        "changes": changes, "sources": provenance, "duplicates": groups, "row_audit": audit,
        "summary": counts, "unmapped_fields": counts["unmapped_fields"],
        "reproducibility": {"profile_sha256": profile_hash, "profile_version": profile_version,
                            "unit_catalog_version": catalog.version,
                            "inputs": [{"name": table.name, "sha256": table.digest} for table in tables]}
    }
    check_capture(result)
    return result


def check_capture(result):
    records, audit = result["records"], result["row_audit"]
    retained_ids = {row["id"] for row in records}
    original_ids = {row["id"] for row in audit}
    if len(audit) != len(original_ids) or len(records) != len(retained_ids):
        raise RuleError("audit_invariant", "Each logical row must have a distinct identity.")
    member_ids = [i for row in records for i in row["input_members"]]
    if len(member_ids) != len(audit) or set(member_ids) != original_ids:
        raise RuleError("audit_invariant", "Each input row must belong to exactly one retained row.")
    if any(item["canonical_id"] not in retained_ids for item in audit):
        raise RuleError("audit_invariant", "Every canonical row must be retained.")
    if result["summary"]["merged_rows"] + len(records) != len(audit):
        raise RuleError("audit_invariant", "Rows were lost or added during consolidation.")
    for row in records:
        for name in ("value", "lower", "upper", "uncertainty"):
            number = row[name]
            if number is not None and type(number) not in (int, float):
                raise RuleError("audit_invariant", f"Output {name} must be numeric or null.")
            if isinstance(number, float) and not isfinite(number):
                raise RuleError("audit_invariant", f"Output {name} must be finite.")
        if row["value_kind"] in ("missing", "censored") and any(row[k] is not None for k in ("value", "lower", "upper")):
            raise RuleError("audit_invariant", "Missing or unquantified results must have null numeric values.")
