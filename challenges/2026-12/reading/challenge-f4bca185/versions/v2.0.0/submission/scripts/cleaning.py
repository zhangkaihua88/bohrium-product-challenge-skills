from collections import Counter, defaultdict
from fractions import Fraction
from math import isfinite

from inputs import FORMAT_FIELDS, SOURCE_CONTAINERS, SOURCE_FIELDS, decimal_literals, first, identity_key, label, paper_key, present, text_id
from quantities import RuleError, convert_amount, format_measurement, json_number, locale_parameters, parse_amount, scales, unit_text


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


def row_source(fields, raw, inherited, profile, identity_raw=None, identity_fields=()):
    source, disagreements = profile.source_fields(profile.data["default_source"])
    base, inherited_conflicts = profile.source_fields(inherited)
    prior = paper_key(first(source.get("paper_id"), source.get("url")))
    current = paper_key(first(base.get("paper_id"), base.get("url")))
    if prior and current and prior != current:
        source.clear()
    source.update(base)
    layers_used = {field: "table" if field in base else "profile" for field in source}
    disagreements.update(inherited_conflicts)
    layers = defaultdict(list)
    scoped = [(name, value) for name, value in raw.items() if label(name) in SOURCE_CONTAINERS]
    scoped += [("identity." + name, value) for name, value in (identity_raw or {}).items() if label(name) in SOURCE_CONTAINERS]
    nested_context = {}
    for name, nested in scoped:
        if not present(nested):
            continue
        if isinstance(nested, dict):
            normalized, conflicts = profile.source_fields(nested)
            if not normalized.get("paper_id") and text_id(nested.get("id")):
                normalized["paper_id"] = nested["id"]
            layers[name].extend(normalized.items())
            disagreements.update(conflicts)
            # The origin object can contain method, cohort, sample or run identifiers.
            # Unclassified nested metadata is never silently discarded for equality.
            details = {k: v for k, v in nested.items() if present(v) and k != "id"
                       and k not in profile.data["ignore_for_identity"]
                       and profile.fields.get(label(k)) not in SOURCE_FIELDS}
            if details:
                nested_context[name] = details
            if isinstance(nested.get("locator"), dict):
                pointer, detail_conflicts = profile.source_fields(nested["locator"])
                layers[name].extend(pointer.items())
                disagreements.update(detail_conflicts)
        elif label(name.split(".")[-1]) == "source" and text_id(nested):
            layers[name].append(("paper_id", nested))
        else:
            nested_context[name] = nested
    direct, direct_conflicts = profile.source_fields(fields)
    if isinstance(direct.get("locator"), dict):
        pointer, detail_conflicts = profile.source_fields(direct["locator"])
        layers["locator"].extend(pointer.items())
        disagreements.update(detail_conflicts)
    for field, value in direct.items():
        layers["identity" if field in identity_fields else "row"].append((field, value))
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
    return source, disagreements, layers_used, overrides, nested_context


def expand_rows(tables, profile):
    seen_refs = set()
    rows = []
    wide = profile.data["wide"]
    wide_columns = {*wide, *(layout.get("uncertainty_column") for layout in wide.values())}
    for table in tables:
        for ref, raw in zip(table.locators, table.records):
            if ref in seen_refs:
                raise RuleError("duplicate_input_ref", f"Repeated input locator: {ref}")
            seen_refs.add(ref)
            data = raw if isinstance(raw, dict) else {}
            fields, headers, collisions, extra = profile.read_field(data)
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
                    if text_id(current.get("duplicate_of")):
                        current["duplicate_of"] = text_id(current["duplicate_of"]) + ":" + column
                    if spec.get("uncertainty_column") in data:
                        error_column = spec["uncertainty_column"]
                        current["uncertainty"] = data[error_column]
                        unused.pop(error_column, None)
                    if "uncertainty_type" in spec:
                        current["uncertainty_type"] = spec["uncertainty_type"]
                    if spec.get("locale") is not None:
                        current["locale"] = spec["locale"]
                rows.append({
                    "raw": raw, "input_id": identified, "parent_input_id": text_id(fields.get("row_id")), "input_ref": input_ref,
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
    return rows, len(seen_refs)


def exact_affine(profile, model, metric, source, target):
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
    if metric == "temperature" and any(
        model.aliases.get(unit_text(symbol), unit_text(symbol)).startswith("delta_") for symbol in (source, target)
    ):
        raise RuleError("temperature_basis_conflict", "A temperature difference has no absolute temperature origin.")
    factor, offset = model.conversion(source, target, difference=metric == "temperature_difference")
    return ("U01" if factor != 1 or offset else "U00"), factor, offset


def fraction_bound(raw, metric, name):
    try:
        return Fraction(str(raw))
    except (ValueError, ZeroDivisionError) as exc:
        raise RuleError("invalid_metric_bound", f"Invalid {name} in {metric} rules.") from exc


def row_locale(row, profile):
    fields = row["mapped"]
    inherited = row["inherited_source"]
    if any(k == "paper_scope" for k in row.get("source_overrides", [])):
        inherited = {}
    layer, kind = (fields, "row") if any(present(fields.get(k)) for k in FORMAT_FIELDS) else (
        (inherited, "table") if any(present(inherited.get(k)) for k in FORMAT_FIELDS) else (profile.data, "profile"))
    if layer is fields and set(FORMAT_FIELDS).intersection(row.get("identity_fields", ())):
        kind = "identity"
    name = layer.get("locale")
    locale = profile.data["locale_rules"].get(name, name) if isinstance(name, str) else name
    dec, group = layer.get("decimal_separator"), layer.get("group_separator")
    if present(dec) or group not in ("", None):
        if not present(dec) and not present(locale):
            raise RuleError("invalid_locale", "A grouping mark alone does not determine the decimal mark.")
        prior = locale_parameters(locale, "") if locale and locale != "auto" else None
        explicit = {"decimal": first(dec, prior[0] if prior else None), "group": group if group is not None else prior[1] if prior else []}
        choice = locale_parameters(explicit, "")
        if prior and (prior[0] != choice[0] or set(choice[1]) - set(prior[1])):
            raise RuleError("conflicting_locale", "Named locale conflicts with explicit decimal or grouping marks.")
        locale = explicit
    return locale, kind


def clean_measurement(row, profile, model):
    fields = row["mapped"]
    raw_value = fields.get("value")
    raw_unit = fields.get("unit")
    row.update(raw_value=raw_value, raw_unit=raw_unit, value=None, lower=None, upper=None,
               uncertainty=None, value_kind=None, qualifier=None, source_unit=raw_unit,
               unit=None, decimal={}, original_decimal={}, exact={}, payload_key=None,
               uncertainty_type=fields.get("uncertainty_type"))
    if isinstance(row["raw"], dict) and "__malformed_cells__" in row["raw"]:
        issue(row, "ragged_row", "I01", "Column count differs from the header; raw cells were retained.")
        return
    if not isinstance(row["raw"], dict):
        issue(row, "unsupported_row", "I01", "The input row is not a field-to-value object.")
        return
    if set(row["field_conflicts"]).intersection({"metric", "value", "unit", "lower", "upper", "qualifier",
                                                *FORMAT_FIELDS, "uncertainty", "uncertainty_type"}):
        return
    metric = row["metric"]
    policy = profile.metrics.get(metric, {})
    target = policy.get("unit")
    row["unit"] = target
    absent = not present(raw_value) or isinstance(raw_value, str) and label(raw_value) in profile.missing
    if present(fields.get("lower")) or present(fields.get("upper")):
        if not absent:
            issue(row, "ambiguous_range", "N01", "Point value and separate bounds coexist. Confirm interval meaning.", field="value")
            return
        raw_value = {"lower": first(fields.get("lower")), "upper": first(fields.get("upper"))}
        row["raw_value"] = raw_value
        change(row, "F04", "value", fields.get("value"), raw_value, origin="separate bounds")
    elif absent:
        row["value_kind"] = "missing"
        change(row, "N02", "value", raw_value, None)
        issue(row, "missing_value", "N02", "Value is unreported or missing. Confirm against the source before filling.", field="value")
        return
    if isinstance(raw_value, str) and label(raw_value) in profile.censored:
        row["value_kind"] = "censored"
        change(row, "N03", "value", raw_value, None)
        issue(row, "unquantified_censoring", "N03", "Reported as censored without a numeric threshold. Preserve the marker.", field="value")
        return
    try:
        locale, locale_origin = row_locale(row, profile)
        amount = parse_amount(raw_value, locale, fields.get("uncertainty"), first(fields.get("qualifier")))
    except RuleError as exc:
        issue(row, exc.code, "N01", str(exc), field="value")
        return
    row["original_decimal"] = scales(amount)
    row.update(value_kind=amount.kind, qualifier=amount.qualifier)
    change(row, "N01", "value", raw_value, row["original_decimal"], locale=locale, locale_origin=locale_origin,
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
        formatted = {k: format_measurement(converted[k], policy) for k in ("value", "lower", "upper", "uncertainty")}
    except RuleError as exc:
        issue(row, exc.code, "U01", str(exc), field="unit")
        return
    row["decimal"] = {k: v for k, v in formatted.items() if v is not None}
    row["exact"] = {k: str(converted[k]) for k in row["decimal"]}
    row.update({k: json_number(v) for k, v in formatted.items()})
    change(row, rule, "measurement", {"value": row["original_decimal"], "unit": unit},
           {"value": row["decimal"], "unit": target}, factor=str(factor), offset=str(offset),
           formula=f"y = ({factor}) * x + ({offset})", uncertainty_formula=f"u_y = ({factor}) * u_x",
           precision={k: policy[k] for k in ("decimal_places", "significant_figures", "rounding") if k in policy},
           exact=row["exact"], rule_evidence=next((r.get("evidence") for r in profile.data["unit_rules"] if r["id"] == rule), None))
    normalized = [converted[k] for k in ("value", "lower", "upper") if converted[k] is not None]
    if normalized and (("min" in policy and min(normalized) < fraction_bound(policy["min"], metric, "min"))
                       or ("max" in policy and max(normalized) > fraction_bound(policy["max"], metric, "max"))):
        # Thresholds on censored values are not themselves observations.
        issue(row, "bound_outside_domain" if amount.kind == "limit" else "outside_domain", "B01",
              "Converted value or bound lies outside the configured range; confirm condition and units.", field="value",
              details={k: policy[k] for k in ("min", "max") if k in policy})
    row["payload_key"] = (converted["kind"], converted["qualifier"], target,
                          *(converted[k] for k in ("value", "lower", "upper", "uncertainty")),
                          identity_key(row["uncertainty_type"]))


def enough_locator(source):
    return any(present(source.get(k)) for k in ("locator", "page", "table", "figure", "section",
                                                 "source_row", "cell", "observation_id"))


def prepare_row(row, profile, model):
    raw = row["raw"] if isinstance(row["raw"], dict) else {}
    fields = row["mapped"]
    source, source_conflicts, source_layers, overrides, nested = row_source(
        fields, raw, row["inherited_source"], profile, row.get("identity_raw"), row.get("identity_fields", ()))
    row.update(source=source, changes=[], issues=[], disposition="retained", canonical_id=row["id"], members=[],
               source_conflicted=bool(source_conflicts), source_layers=source_layers,
               source_overrides=[k for k, *_ in overrides])
    if row.get("identity_ref"):
        change(row, "I02", "identity", row["parent_input_id"], row["identity_ref"],
               supplemented=row["identity_fields"])
    if row.get("identity_issue"):
        issue(row, row["identity_issue"], "I02", "Identity join requires one extraction and one matching identity.",
              details={"candidate_refs": row["identity_refs"]}, field="row_id")
    if row["mapped_headers"] or row["column"]:
        change(row, "F01", "columns", row["mapped_headers"], sorted(fields), extracted_column=row["column"])
    for field, variants in {**row["field_conflicts"], **source_conflicts}.items():
        issue(row, "conflicting_fields", "F03", f"Aliases supplied conflicting values for {field}.", field=field, details=variants)
    for field, before, after, layer in overrides:
        change(row, "S02", field, before, after, source_layer=layer)
        if field == "paper_scope" and not enough_locator(source):
            issue(row, "unverified_source_override", "S02", "The row supplied an independent source but lacks its own locator.",
                  field=field, details={"previous_source": before, "reported_paper": after})
    if row["repeated_input_id"]:
        issue(row, "repeated_input_id", "I01", "Input ID occurs multiple times. Each occurrence has its own location.",
              field="row_id", block=False)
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
    inherited = row["inherited_source"] if "paper_scope" not in row["source_overrides"] else {}
    row["context"] = {"condition": first(fields.get("condition"), inherited.get("condition")),
                      "extra": {k: v for k, v in row["extra"].items() if k not in ignored and present(v)}}
    if nested:
        row["context"]["nested_source"] = nested
    for k in ("source_context", "replicate_id"):
        if present(source.get(k)):
            row["context"][k] = source[k]
    if row["column"]:
        row["context"]["measurement_column"] = row["column"]
    if not present(fields.get("condition")) and present(inherited.get("condition")):
        change(row, "S02", "condition", None, inherited["condition"], source_layer="table")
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


COORDINATES = ("page", "table", "figure", "section", "source_row", "source_column", "cell",
               "observation_id", "locator", "url", "source_context", "replicate_id")


def anchors_compatible(left, right):
    a, b = left["source"], right["source"]
    # Page labels and table/figure coordinates can disambiguate even a shared observation ID.
    return all(not present(a.get(k)) or not present(b.get(k)) or identity_key(a[k]) == identity_key(b[k])
               for k in COORDINATES)


def merge(kept, dropped, rule, key_details, groups):
    dropped["disposition"], dropped["canonical_id"] = "merged", kept["id"]
    kept["members"].append(dropped["id"])
    change(dropped, rule, "duplicate", dropped["id"], kept["id"], basis=key_details,
           source_precision_preserved=True, same_reported_precision=same_precision(kept, dropped))
    groups.append({"kept_id": kept["id"], "merged_id": dropped["id"], "rule_id": rule, "basis": key_details})


def check_paper_cells(rows, cells):
    """Compare an independent transcription. Never supply or repair a missing extraction."""
    lookup = defaultdict(list)
    for cell in cells:
        if scope(cell) and anchor(cell) and cell["metric"]:
            lookup[(scope(cell), anchor(cell), cell["metric"])].append(cell)
    for row in rows:
        matches = lookup.get((scope(row), anchor(row), row["metric"]), [])
        refs = [cell["input_ref"] for cell in matches]
        if len(matches) != 1:
            row["paper_check"] = {"status": "ambiguous" if matches else "unmatched", "candidate_refs": refs[:8]}
            issue(row, "paper_cell_unresolved", "S03", "No unique paper cell for this paper, anchor and metric.",
                  details=row["paper_check"], block=False)
            continue
        cell = matches[0]
        detail = {"input_ref": cell["input_ref"], "source": cell["source"], "raw_value": cell["raw_value"],
                  "raw_unit": cell["raw_unit"], "exact": cell["exact"], "unit": cell["unit"],
                  "kind": cell["value_kind"], "qualifier": cell["qualifier"], "uncertainty_type": cell["uncertainty_type"],
                  "entity": cell["entity"], "context": cell["context"]}
        if not comparable(cell):
            status = "unusable"
        elif not anchors_compatible(row, cell) or context_key(row) != context_key(cell):
            status = "context_conflict"
        elif row["payload_key"] is None:
            status = "not_quantified"
        elif row["payload_key"] != cell["payload_key"]:
            status = "value_conflict"
        else:
            status = "matched"
        row["paper_check"] = {"status": status, **detail}
        change(row, "S03", "paper_check", row["input_ref"], status, paper_ref=cell["input_ref"])
        if status != "matched":
            issue(row, "paper_cell_" + status, "S03",
                  "Check the transcription and extraction side by side. The extracted value has not been replaced.",
                  details=row["paper_check"], block=status != "unusable")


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
            differing = [k for k, variants in locators.items() if len(variants) > 1]
            for field in ("entity", "context", "value_kind", "qualifier", "exact", "uncertainty_type"):
                if len({identity_key(item[field]) for item in group}) > 1:
                    differing.append(field)
            for row in group:
                issue(row, code, "D03", "Same reported identity carries differing contexts, source coordinates or measurements.",
                      details={"compare_fields": differing, "related_count": len(group) - 1,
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
        if any(len(values) > 1 for values in coordinate_sets):
            for row in (target, *candidates):
                issue(row, "duplicate_link_conflict", "D03",
                      "The linked extractions disagree on source coordinates. Keep them for source review.")
            continue
        pinned.add(target["id"])
        for _, row, hint in edges:
            merge(target, row, "D01", {"paper": scope(row), "duplicate_of": hint, "metric": row["metric"],
                                        "entity": row["entity"], "context": row["context"], "value": row["exact"],
                                        "unit": row["unit"], "qualifier": row["qualifier"]}, groups)

    for signature, group in exact.items():
        available = [row for row in group if row["disposition"] == "retained" and comparable(row)]
        if len(available) < 2:
            continue
        kept = next((row for row in available if row["id"] in pinned), available[0])
        # A target with partial coordinates must not bridge two incompatible members.
        linked = [c for _, c, _ in explicit.get(kept["id"], ()) if c["disposition"] == "merged"]
        for row in available:
            if row is not kept and row["id"] not in pinned:
                if not all(anchors_compatible(row, other) for other in linked):
                    for affected in (kept, row):
                        issue(affected, "duplicate_link_conflict", "D03",
                              "Direct and coordinate-linked members disagree. Verify their source positions.")
                    continue
                merge(kept, row, "D01", {"paper": signature[0], "anchor": signature[1], "metric": row["metric"],
                                         "entity": row["entity"], "context": row["context"], "value": row["exact"],
                                         "unit": row["unit"], "qualifier": row["qualifier"]}, groups)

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


def summarize(case_id, tables, rows, physical, groups, profile_hash, catalog, profile_version, extra_issues=()):
    records, audit, issues, changes, provenance = [], [], list(extra_issues), [], []
    for row in rows:
        blocks = any(item["blocks_statistics"] for item in row["issues"])
        analysis_ready = row["payload_key"] is not None and not blocks and row["disposition"] == "retained"
        codes = list(dict.fromkeys(item["code"] for item in row["issues"]))
        rules = list(dict.fromkeys(item["rule_id"] for item in (*row["changes"], *row["issues"])))
        conversion = next((item for item in row["changes"] if item["field"] == "measurement"), {})
        numeric = next((item for item in row["changes"] if item["rule_id"] == "N01"), {})
        state = ("merged" if row["disposition"] == "merged" else
                 "conflict" if any("conflict" in code for code in codes) else
                 row["value_kind"] if row["value_kind"] in ("missing", "censored") else
                 "unknown_unit" if "unknown_unit" in codes else
                 "review" if blocks else "retained")
        trace = {"decision": state, "formula": conversion.get("formula"), "conversion_rule": conversion.get("rule_id"),
                 "locale": numeric.get("locale"), "identity_ref": row.get("identity_ref")}
        if "paper_check" in row:
            trace["paper_check"] = row["paper_check"]
        provenance.append({"id": row["id"], "input_id": row["input_id"], "input_ref": row["input_ref"],
                           **row["source"], "field_origins": row["source_layers"], "canonical_id": row["canonical_id"],
                           "identity_ref": row.get("identity_ref")})
        if row["disposition"] == "retained":
            records.append({**{name: row[name] for name in MACHINE_FIELDS}, **trace,
                            "analysis_ready": analysis_ready, "issues": codes, "rule_ids": rules,
                            "input_members": [row["id"], *row["members"]]})
        audit.append({**{name: row[name] for name in MACHINE_FIELDS}, **trace,
                      "parent_input_id": row["parent_input_id"], "physical_ref": row["physical_ref"],
                      "analysis_ready": analysis_ready, "identity_raw": row.get("identity_raw"),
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
        "issue_counts": dict(sorted(Counter(item["code"] for item in issues).items())),
        "rows_with_paper_id": sum(bool(scope(row)) for row in rows),
        "rows_with_source_locator": sum(enough_locator(row["source"]) for row in rows),
        "rows_with_paper_and_location": sum(bool(scope(row)) and enough_locator(row["source"]) for row in rows),
        "identity_matches": sum(bool(row.get("identity_ref")) for row in rows),
        "paper_checks": dict(sorted(Counter(row["paper_check"]["status"] for row in rows if "paper_check" in row).items())),
        "decisions": dict(sorted(Counter(item["decision"] for item in audit).items())),
        "rule_row_counts": dict(sorted(Counter(rule for item in audit for rule in item["rule_ids"]).items())),
        "ready_by_metric": dict(sorted(Counter(row["metric"] for row in ready).items())),
        "value_kinds": dict(sorted(Counter(row["value_kind"] or "unparsed" for row in records).items())),
        "unmapped_fields": sorted({k for row in rows for k in row["extra"] if label(k) not in SOURCE_CONTAINERS})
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
    owner = {member: row["id"] for row in records for member in row["input_members"]}
    if any(owner[item["id"]] != item["canonical_id"] for item in audit):
        raise RuleError("audit_invariant", "Member and canonical ID links disagree.")
    for item in audit:
        if item["analysis_ready"] and not item["conversion_rule"]:
            raise RuleError("audit_invariant", "Ready value has no auditable unit conversion.")
        if item["analysis_ready"] and not (scope(item) and enough_locator(item["source"])):
            raise RuleError("audit_invariant", "Ready value has incomplete source attribution.")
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
