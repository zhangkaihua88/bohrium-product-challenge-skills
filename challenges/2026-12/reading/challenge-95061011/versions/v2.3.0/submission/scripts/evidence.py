"""Exact source spans and conservative, pairwise numerical comparisons."""
from decimal import Decimal as D
from itertools import combinations
import re

CORE = ["task", "metric", "raw_value", "raw_unit", "material", "pollutant"]
CONTEXT = ["object", "data", "method", "conditions", "conclusion", "limitations"]
EXTRA = ["dataset", "split", "version", "population", "denominator", "baseline", "endpoint",
         "timepoint", "statistic", "dispersion", "protocol", "temperature", "pH", "analyte", "light",
         "dataset_id", "dataset_version", "test_set", "data_split", "test_split", "evaluation_protocol",
         "metric_definition", "averaging", "dose", "dye", "catalyst", "sample_type", "exposure_time",
         "CPU","GPU","hardware","device","precision","thread_count","resolution","input_size",
         "cohort","model_version","test_set_version","protocol_version","operating_point","aggregation","control_name",
         "mode","scenario","workload","regime","matrix","substrate","exposure","subgroup","stratum"]
NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?"
# factor = numerator / denominator relative to the canonical unit
UNITS = {
    "%": ("%", 1, 1), "％": ("%", 1, 1), "fraction": ("%", 100, 1),
    "min": ("min", 1, 1), "s": ("min", 1, 60), "h": ("min", 60, 1),
    "min^-1": ("min^-1", 1, 1), "h^-1": ("min^-1", 1, 60), "s^-1": ("min^-1", 60, 1),
    "mg/L": ("mg/L", 1, 1), "g/L": ("mg/L", 1000, 1), "μg/L": ("mg/L", 1, 1000),
    "mg/g": ("mg/g", 1, 1), "g/g": ("mg/g", 1000, 1), "g/kg": ("mg/g", 1, 1),
    "mg": ("mg", 1, 1), "g": ("mg", 1000, 1), "mL": ("mL", 1, 1), "L": ("mL", 1000, 1),
    "mM": ("mM", 1, 1), "μM": ("mM", 1, 1000), "M": ("mM", 1000, 1),
    "W": ("W", 1, 1), "mW": ("W", 1, 1000), "μg/mL":("mg/L",1,1),
    "mg/mL":("mg/L",1000,1), "ng/mL":("mg/L",1,1000), "min⁻¹":("min^-1",1,1)
}


def decimal(x):
    return format(x.normalize(), "f")


def amount(raw, unit):
    u = unit.strip().replace("µ", "μ").replace("−", "-").replace("⁻¹", "^-1")
    u = re.sub(r"^(ng|μg|mg|g)\s*[·⋅ ]\s*(mL|L|g|kg)(?:\^?-1)$",r"\1/\2",u)
    u = re.sub(r"\s*/\s*","/",u)
    if u in ("h-1", "min-1", "s-1"):
        u = u[:-2] + "^-1"
    if u in ("1/h", "1/min", "1/s"):
        u = u[2:] + "^-1"
    target, a, b = UNITS.get(u, (u, 1, 1))
    if not re.fullmatch(NUMBER, raw.strip()) or len(raw) > 64:
        return None
    value = D(raw)
    if abs(value.adjusted()) > 100:
        return None
    if u == "fraction" and not 0 <= value <= 1:
        return None
    return dict(value=decimal(value*a/b), unit=target, formula=f"({raw}) × {a}/{b}",
                original_value=raw, original_unit=unit)

def outcome(raw,unit,metric):
    """Only convert duration endpoints to ms. Budgets remain on their original time base."""
    result=amount(raw,unit)
    scale={"ns":D("0.000001"),"us":D(".001"),"µs":D(".001"),"μs":D(".001"),
           "ms":D(1),"s":D(1000),"sec":D(1000),"min":D(60000)}
    if (result and unit in scale and re.search(
        r"latency|elapsed|runtime|duration|time|延迟|时延|耗时",metric or "",re.I)):
        result.update(value=decimal(D(raw)*scale[unit]),unit="ms",formula=f"({raw}) × {decimal(scale[unit])}")
    return result


def anchor(r):
    return {k:r[k] for k in ("source_document_id", "paragraph_id", "path", "locator", "page", "id_origin") if k in r}


def locate(r, text):
    """Return half-open Python Unicode character offsets, excluding numeric substrings."""
    if r.get("reference_section"):
        raise ValueError(f"#{r['n']} is bibliographic material")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Expected a nonempty literal quote")
    pattern = re.escape(text)
    if re.fullmatch(NUMBER, text):
        pattern = r"(?<![\d.])" + pattern + r"(?!\d|\.\d|[eE][+-]?\d)"
    match = re.search(pattern, r["text"])
    if not match:
        raise ValueError(f"{text!r} absent in #{r['n']}")
    return dict(**anchor(r), quote=text, start=match.start(), end=match.end())


def check_literal(k, raw, quote):
    # Short labels may otherwise match inside a different dye or unit.
    if k in ("metric","material","pollutant","dye","dataset","raw_unit") and raw.isascii():
        left = r"(?<![a-zA-Z])" if raw[0].isalpha() else ""
        right = r"(?![a-zA-Z0-9])" if raw[-1].isalnum() else ""
        if k=="raw_unit" and raw[-1].isalnum():
            right=r"(?![a-zA-Z0-9/⁻^]|[-−]1)"
        if not re.search(left+re.escape(raw)+right,quote):
            raise ValueError(f"{k}: incomplete label or unit {raw!r}")


def qualify(r,span,q,val,unit,metric,binding):
    """Block stripping signs, bounds, interval endpoints, and partial units."""
    if val is None or not re.fullmatch(NUMBER,val):
        return
    if (metric or "").strip().casefold() in {"accuracy","precision","recall","sensitivity","specificity",
                                             "probability","准确率","召回率","灵敏度","特异度","概率"}:
        if unit in ("%","％","fraction") and not 0 <= D(val) <= (1 if unit=="fraction" else 100):
            raise ValueError("outside the absolute metric domain: check signs, changes and measurement type")
    pos=locate(dict(r,text=q),val)["start"]
    start=span["start"]+pos
    end=start+len(val)
    before=r["text"][max(0,start-48):start]
    after=r["text"][end:end+35]
    if re.search(r"(?:[<≤>≥≲≳≈~±−+\-–—]|[<>]=|at (?:most|least)|less than|more than|"
                 r"up to|below|above|under|approximately|约|不超过|大于|小于|不足|至少|超过)\s*$",before,re.I):
        raise ValueError("retain sign, bound or uncertainty marker in raw_value; never use it as an exact point")
    if re.search(r"(?:\d[eE][+-]?|\d[.,])$",before) or re.match(r"(?:[eE][+-]?\d|[.,]\d)",after):
        raise ValueError("partial decimal or scientific notation")
    tail=after.lstrip()
    if unit and tail.startswith(unit):
        tail=tail[len(unit):].lstrip()
    if re.match(r"(?:[-–—~至]|to\b)\s*\d",tail):
        raise ValueError("report the entire range in raw_value")
    if unit and unit in q and not binding:
        if not re.match(r"\s*"+re.escape(unit)+r"(?![A-Za-z0-9/⁻^]|[-−]1)",q[pos+len(val):]):
            raise ValueError("unit detached from measurement; cite header or document binding")


def resolve(index, n):
    if not isinstance(n, int) or n < 1 or n > len(index):
        raise ValueError(f"invalid record number {n!r}")
    return index[n-1]


def missing(doc, state, reason):
    return dict(status=state, reason=reason, value=None, source_document_id=doc,
                paragraph_id=None, quote=None)


def build_rows(cat, plan):
    index = cat["index"]
    forms, fields, errors = [], list(dict.fromkeys(CORE+cat["fields"]+CONTEXT)), []
    budget = list(dict.fromkeys(cat["budgets"] + plan.get("budget_fields", [])))
    if not budget:
        budget = ["budget"]
    for i, arm in enumerate(plan.get("arms", []), 1):
        n = arm.get("n")
        aid = str(arm.get("id", f"R{i}"))
        vals = dict(plan.get("shared", {}).get(str(n), {}), **arm.get("v", {}))
        fields.extend(v for v in vals if v not in fields)
        forms.append((aid, n, vals, arm))
    mandatory=[k for k in cat.get("dimensions",[]) if k not in
               ("task","metric","unit","units","material","pollutant","budget","raw_unit","raw_value")]
    fields = list(dict.fromkeys(fields + budget + plan.get("align", []) + mandatory))
    aligned = list(dict.fromkeys(plan.get("align", []) + mandatory + [k for k in EXTRA if k in fields]))
    rows, ids, seen = [], set(), set()
    for aid, n, vals, arm in forms:
        try:
            if aid in ids:
                raise ValueError("duplicate arm id")
            ids.add(aid)
            r = resolve(index, n)
            doc = r["source_document_id"]
            if arm.get("doc", doc) != doc:
                raise ValueError(f"wrong source document at #{n}")
            q = arm.get("q", "")
            result = locate(r, q)
            cells, gaps, todo = {}, [], []
            for k in fields:
                v = vals.get(k)
                state = arm.get("missing", {}).get(k)
                if v is None:
                    exemption = plan.get("na", {}).get(k)
                    if exemption:
                        cell = missing(doc, "not_applicable", exemption)
                    elif state:
                        cell = missing(doc, "unreported", state)
                    elif plan.get("reviewed") and arm.get("reviewed", True):
                        cell = missing(doc, "unreported", "Not reported for this arm in supplied material")
                    else:
                        cell = missing(doc, "unreviewed", "Check supplied material")
                        todo.append(k)
                    if cell["status"] == "unreported":
                        gaps.append(k)
                    cells[k] = cell
                    continue
                if isinstance(v, list):
                    m, raw = v[:2]
                    src = resolve(index, m)
                    quote = v[2] if len(v) > 2 else raw
                else:
                    src, raw, quote = r, v, v
                if src["source_document_id"] != doc:
                    raise ValueError(f"{k}: cross-document citation #{src['n']}")
                if not isinstance(raw, str):
                    raise ValueError(f"{k}: use an exact source string, including significant zeros")
                if k in ("metric", "raw_value", "raw_unit") and src == r and not isinstance(v, list):
                    quote = q
                span = locate(src, quote)
                locate(dict(src, text=quote), raw)
                check_literal(k,raw,quote)
                if k in ("pollutant","material","dataset","dye","metric") and quote==raw:
                    window=src["text"][max(0,span["start"]-1):span["end"]+1]
                    check_literal(k,raw,window)
                cells[k] = dict(status="reported", value=raw, **span)
            raw = {k:c["value"] for k,c in cells.items()}
            val, unit, metric = [raw[k] for k in ("raw_value", "raw_unit", "metric")]
            if val is not None:
                locate(dict(r, text=q), val)
                try:
                    qualify(r,result,q,val,unit,metric,arm.get("binding"))
                except ValueError as ex:
                    errors.append(f"{aid}: {ex}")
                    cells["raw_value"].update(status="uncertain",value=None,reason=str(ex))
                    raw["raw_value"]=None
            if raw["raw_value"] is not None:
                if cells["raw_value"]["paragraph_id"] != r["paragraph_id"]:
                    raise ValueError("raw_value must be in the primary result paragraph")
                if metric and metric in q:
                    # A value belonging to a different endpoint in a neighbouring clause is not evidence.
                    chunks = re.split(r"[;；。|\n]|,(?!\d)|，", q)
                    if not any(metric in s and re.search(r"(?<![\d.])"+re.escape(val)+r"(?!\d|\.\d)",s)
                               for s in chunks) and not arm.get("binding"):
                        raise ValueError("separate clauses: shorten q or document the table/header binding")
                    if re.fullmatch(NUMBER,val) and not arm.get("binding"):
                        found = re.findall(r"(?<![\w.])"+NUMBER+r"(?![\w])",q.replace(metric," ").replace(unit or "\x00"," "))
                        if len(found)>1:
                            raise ValueError("multiple figures in q; shorten q or give binding for components")
                elif metric and not arm.get("binding"):
                    raise ValueError("metric outside result quote requires binding rationale")
            identity = (doc, metric, val, unit, tuple(raw[k] for k in ["task","material","pollutant"]+budget+aligned))
            if identity in seen and not arm.get("replicate"):
                raise ValueError("duplicate observation; check repeated abstract, table or appendix")
            seen.add(identity)
            norm = outcome(val, unit,metric) if raw["raw_value"] and unit and arm.get("estimate","point")=="point" else None
            family = cat["families"].get(doc, str(doc))
            row = dict(**raw)
            row.update(**anchor(r), arm_id=aid, study_id=plan.get("studies", {}).get(str(doc), family),
                       evidence_anchor=result, evidence_quote=q, cells=cells,
                       unreported_fields=gaps, unreviewed_fields=todo, normalized=norm,
                       budget={k:raw[k] for k in budget}, note=arm.get("binding", ""),
                       interpretation=arm.get("interpretation", ""))
            if arm.get("estimate"):
                row["estimate"]=arm["estimate"]
            metadata=cat.get("metadata",{}).get(str(doc),{})
            for name in ("report_type","revision"):
                if name in metadata and name not in row:
                    row[name]=metadata[name]
            if str(doc) in cat.get("superseded",{}):
                row["superseded"]=cat["superseded"][str(doc)]
            if str(doc) in cat.get("ambiguous",[]):
                row["ambiguous_version"]=True
            if raw.get("control") and norm:
                m=re.fullmatch(fr"\s*({NUMBER})\s*([^\d\s].*)",raw["control"])
                if m:
                    ref=outcome(m[1],m[2],metric)
                    if ref and ref["unit"]==norm["unit"]:
                        shift=D(norm["value"])-D(ref["value"])
                        row["within_study"]=dict(operation="outcome minus control",difference=decimal(shift),
                            unit="percentage points" if norm["unit"]=="%" else norm["unit"],
                            direction="higher" if shift>0 else "lower" if shift<0 else "equal")
            if raw.get("paired_interval"):
                from effects import interval
                interval(row)
            rows.append(row)
        except (ValueError, TypeError, KeyError, IndexError) as e:
            errors.append(f"{aid} {e}")
    # A correction may address one measurement, without withdrawing the rest of the paper.
    for effect in cat.get("local_updates",[]):
        prior=[r for r in rows if str(r["source_document_id"])==effect["old"] and
               all(r.get(k)==v for k,v in effect["select"].items())]
        for r in prior:
            newer=[q for q in rows if str(q["source_document_id"])==effect["by"] and
                   q.get("metric")==r.get("metric")]
            if len(newer)>1:
                newer=[q for q in newer if all(q.get(k)==r.get(k) for k in aligned+budget)]
            if len(newer)==1 and not r.get("superseded") and newer[0]["arm_id"]!=r["arm_id"]:
                r["superseded"]={**effect,"replacement_arm":newer[0]["arm_id"],
                                  "replacement_paragraph":newer[0]["paragraph_id"]}
            else:
                errors.append(f"Unresolved scoped correction for {r['arm_id']}: {effect}")
                for q in [r]+newer:
                    q["ambiguous_version"]=True
        if not prior:
            errors.append(f"Correction target not found: {effect}")
            for r in rows:
                if str(r["source_document_id"]) in (effect["old"],effect["by"]):
                    r["ambiguous_version"]=True
    # Identical observations in separate reports of a study can otherwise each
    # enter an external comparison. Never choose a conflicting revision by date.
    groups={}
    for row in rows:
        if row.get("superseded"):
            continue
        key=(row["study_id"],row["metric"],tuple(row.get(k) for k in
            ["task","method","material","pollutant"]+budget+aligned))
        groups.setdefault(key,[]).append(row)
    for group in groups.values():
        if len({r["source_document_id"] for r in group})<2:
            continue
        target=plan.get("primary",{}).get(str(group[0]["study_id"]))
        chosen=next((r for r in group if r["source_document_id"]==target),None)
        reported={(r.get("raw_value"),r.get("raw_unit"),r.get("control")) for r in group}
        if not chosen and len(reported)>1:
            for r in group:
                r["ambiguous_version"]=True
            continue
        chosen=chosen or group[0]
        for r in group:
            if r["source_document_id"]!=chosen["source_document_id"]:
                r["secondary_report_of"]=chosen["arm_id"]
    return rows, budget, aligned, fields, errors


def budget_test(vals,rule):
    """Relative protocol tolerance only when workorder explicitly supplies the denominator."""
    if not isinstance(rule,dict) or "relative" not in rule:
        return None
    match=[re.fullmatch(fr"({NUMBER})\s*(.*)",v) for v in vals]
    if not all(match) or match[0][2]!=match[1][2]:
        return None
    a,b=map(lambda m:D(m[1]),match)
    name=str(rule.get("denominator","")).lower()
    base={"max":max(abs(a),abs(b)),"min":min(abs(a),abs(b)),
          "mean":(abs(a)+abs(b))/2}.get(name)
    if not base or not re.fullmatch(NUMBER,str(rule["relative"])):
        return None
    tol=D(str(rule["relative"]))
    if tol<0 or tol>1:
        return None
    delta=abs(a-b)/base
    return (delta<=tol,f"|{a}−{b}|/{name}={decimal(delta)} vs limit {decimal(tol)}")


def compare(rows, plan, budget, aligned, errors=None,tolerance=None):
    """Require all necessary dimensions and explicit semantic review, never transitive closure."""
    rules = plan.get("aliases", {})
    pairs, allowed = [], {}
    for pair in plan.get("confirm", []):
        if not isinstance(pair,list) or len(pair)!=3:
            if errors is not None:
                errors.append("Use [left_arm,right_arm,reason] for each confirmed pair")
            continue
        a, b, why = pair
        if isinstance(why,str) and why.strip():
            allowed[frozenset((str(a), str(b)))] = why
    ids = {r["arm_id"] for r in rows}
    unknown = [sorted(key) for key in allowed if not key <= ids or len(key) < 2]
    if unknown:
        if errors is None:
            raise ValueError(f"unknown confirm pair {unknown}")
        errors.append(f"Unresolved confirmation, no comparison issued: {unknown}")
    for a,b in combinations(rows, 2):
        keys = [a["arm_id"], b["arm_id"]]
        if a["source_document_id"] == b["source_document_id"]:
            continue
        details = {}
        for k in list(dict.fromkeys(["task", "metric", "raw_unit", "material", "pollutant"] + budget + aligned)):
            ca, cb = a["cells"][k], b["cells"][k]
            vals = [ca["value"], cb["value"]]
            dim = "units" if k == "raw_unit" else k
            reason = None
            if ca["status"] == cb["status"] == "not_applicable" and k not in ("task","metric","raw_unit"):
                status, reason = "not_applicable", ca["reason"]
            elif None in vals:
                status = "unknown"
            else:
                canonical = []
                for value,row in zip(vals,(a,b)):
                    key = value
                    if dim == "units":
                        key = row["normalized"]["unit"] if row["normalized"] else value
                    elif k in budget or k in ("timepoint","temperature","pH"):
                        match = re.fullmatch(fr"({NUMBER})\s*([^\d\s].*)?", value.strip())
                        if match and match[2]:
                            n = amount(match[1], match[2])
                            if n:
                                key = n["value"] + " " + n["unit"]
                    elif value in rules.get(k, {}):
                        key, why = rules[k][value]
                        if not why:
                            raise ValueError(f"alias for {k} needs justification")
                        reason = (reason or "") + f" {value} → {key}: {why}"
                    canonical.append(key)
                status = "match" if canonical[0] == canonical[1] else "different"
                if status=="different" and k in budget and tolerance:
                    rule=tolerance.get(k,tolerance) if isinstance(tolerance,dict) else None
                    result=budget_test(canonical,rule)
                    if result:
                        accepted,reason=result
                        if accepted:
                            status="within_tolerance"
                if canonical != vals:
                    reason = (reason or "") + f" canonical={canonical}"
            details[dim] = dict(state=status, values=vals)
            if reason:
                details[dim]["reason"] = reason
        dims = {k:v["state"] for k,v in details.items()}
        dims["budget"] = next((s for s in ["different","unknown"] if any(dims[k] == s for k in budget)),
                              "not_applicable" if all(dims[k] == "not_applicable" for k in budget)
                              else ("within_tolerance" if any(dims[k]=="within_tolerance" for k in budget) else "match"))
        blockers = [k for k,s in dims.items() if s in ("different", "unknown")]
        if (not plan.get("reviewed") or a["unreviewed_fields"] or b["unreviewed_fields"]
                or any(x.get("reviewed") is False and str(x.get("id")) in keys for x in plan.get("arms",[]))):
            blockers.append("unreviewed")
        if a["study_id"] == b["study_id"]:
            blockers.append("same_study")
        if a.get("superseded") or b.get("superseded"):
            blockers.append("superseded")
        if a.get("ambiguous_version") or b.get("ambiguous_version"):
            blockers.append("ambiguous_version")
        if a.get("secondary_report_of") or b.get("secondary_report_of"):
            blockers.append("duplicate_report")
        if not (a["normalized"] and b["normalized"]):
            blockers.append("no_normalized_point_estimates")
        reason = allowed.get(frozenset(keys))
        if not reason and not blockers:
            blockers.append("needs_semantic_review")
        record = dict(arms=keys, source_document_ids=[a["source_document_id"], b["source_document_id"]],
                      dimensions=dims, checks=details, blockers=blockers,
                      decision="qualitative_only" if blockers else "comparable",
                      review=reason, evidence=[anchor(a),anchor(b)])
        if not blockers:
            na,nb = a["normalized"], b["normalized"]
            record["contrast"] = dict(left=na["value"], right=nb["value"], operation="left minus right",
                                      difference=decimal(D(na["value"])-D(nb["value"])),
                                      unit="percentage points" if na["unit"] == "%" else na["unit"],
                                      value_unit=na["unit"], scope="descriptive only")
            tolerance_notes={k:d["reason"] for k,d in details.items() if d["state"]=="within_tolerance"}
            if tolerance_notes:
                record["contrast"]["budget_check"]=tolerance_notes
        pairs.append(record)
    return pairs
