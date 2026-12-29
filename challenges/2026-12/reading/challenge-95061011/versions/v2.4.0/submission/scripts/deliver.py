"""Self-contained matrix with positional evidence, shared pair decisions and schema opt-outs."""
from collections import OrderedDict
import json
from corpus import first


def encoded(x):
    return json.dumps(x, ensure_ascii=False, separators=(",",":"), allow_nan=False)


def size(x):
    return len(encoded(x).encode("utf-8"))


def schema_of(contract):
    if not isinstance(contract, dict):
        return {}
    value=first(contract, ("result_schema","json_schema","result.json","schema"),contract)
    if value is contract and isinstance(contract.get("result_json"),dict):
        value=contract["result_json"]
    return value if isinstance(value,dict) else contract


def direct_schema(node, schema):
    if not isinstance(node,dict):
        return {}
    ref=node.get("$ref","")
    if isinstance(ref,str) and ref.startswith("#/"):
        target=schema
        for k in ref[2:].split("/"):
            key=k.replace("~1","/").replace("~0","~")
            target=target.get(key,{}) if isinstance(target,dict) else {}
        if isinstance(target,dict):
            return {**target,**node}
    return node


def shaped(schema):
    return isinstance(schema,dict) and any(k in schema for k in
        ("required","properties","additionalProperties","prefixItems","patternProperties",
         "items","oneOf","anyOf","allOf","enum","const","$ref"))


def compact_cell(c,row):
    """Cell locator inherits document and paragraph unless explicitly overridden."""
    if c["status"]=="uncertain":
        return {k:c[k] for k in ("status","value","reason","start","end","quote","paragraph_id")}
    if c["status"]!="reported":
        node={"status":c["status"],"value":None}
        if c["reason"] not in ("Check supplied material","Not reported for this arm in supplied material"):
            node["reason"]=c["reason"]
        elif c["status"]=="unreported":
            node.pop("status")  # listed by field name under unreported_fields
        return node
    cell={"value":c["value"],"start":c["start"],"end":c["end"]}
    if c["paragraph_id"]!=row["paragraph_id"] or c["path"]!=row["path"]:
        cell.update(paragraph_id=c["paragraph_id"],path=c["path"],locator=c["locator"])
        if c.get("page"):
            cell["page"]=c["page"]
    if c["quote"]!=c["value"]:
        cell["quote"]=c["quote"]
    return cell


def compact_row(row, spec, schema):
    info={k:v for k,v in row.items() if k not in
          ("normalized","path","locator","page","id_origin","unreviewed_fields","interpretation","note")}
    for k in ("note","interpretation","unreviewed_fields"):
        if row[k]:
            info[k]=row[k]
    props=spec.get("properties",{})
    needed=set(spec.get("required",[]))|set(props)
    def inner(k):
        return direct_schema(props.get(k,{}),schema)
    if not shaped(inner("cells")):
        info["cells"]={k:compact_cell(c,row) for k,c in row["cells"].items()}
        if "unreported_fields" not in props and spec.get("additionalProperties") is False:
            for k in row["unreported_fields"]:
                info["cells"][k]["status"]="unreported"
    if not shaped(inner("evidence_anchor")):
        info["evidence_anchor"]={k:v for k,v in row["evidence_anchor"].items()
                                 if k not in ("source_document_id","paragraph_id","quote")}
    for k in needed-set(info):
        if k in row:
            info[k]=row[k]
    return info


def grouped(pairs):
    """Only collapse identical dimension states and exact blocking reasons, never infer links."""
    groups=OrderedDict()
    for p in pairs:
        key=(tuple(p["dimensions"].items()),tuple(p["blockers"]),p["decision"])
        if key not in groups:
            groups[key]=dict(group_id=f"G{len(groups)+1}",pairs=[],dimensions=p["dimensions"],
                             blockers=p["blockers"],decision=p["decision"])
        groups[key]["pairs"].append(p["arms"])
    return list(groups.values())


def deliver(full, plan, contract):
    """Preserve hard schema conditions. Exact quotations remain attached to original arms."""
    doc=dict(full)
    if plan.get("expanded") is True:
        return doc
    schema=schema_of(contract)
    props=schema.get("properties",{})
    mappings=plan.get("map",{})
    def spec(k):
        name=next((x for x,y in mappings.items() if y==k and x in props),k)
        return direct_schema(props.get(name,{}),schema)
    def item(k):
        return direct_schema(spec(k).get("items",{}),schema)
    keep=plan.get("expanded_fields",[])
    def free(k):
        return k not in keep and not shaped(item(k)) and not any(
            flag in spec(k) for flag in ("oneOf","anyOf","allOf","prefixItems","contains","const"))
    if "common_field_matrix" not in keep:
        row_spec=item("common_field_matrix")
        doc["common_field_matrix"]=[compact_row(r,row_spec,schema) for r in full["common_field_matrix"]]
    pairs=full["comparability_matrix"]
    if free("comparability_matrix"):
        direct=[{k:p[k] for k in ("arms","dimensions","decision","blockers")} for p in pairs]
        groups=grouped(pairs)
        minimum=spec("comparability_matrix").get("minItems") or 0
        aggregate=(len(direct)>8 and len(groups)>=minimum and size(groups)<size(direct)*0.88)
        doc["comparability_matrix"]=groups if aggregate else direct
        if aggregate and free("noncomparable_conditions"):
            rejected=[dict(group_id=g["group_id"],reasons=g["blockers"]) for g in groups if g["blockers"]]
            if len(rejected)>=(spec("noncomparable_conditions").get("minItems") or 0):
                doc["noncomparable_conditions"]=rejected
        reasons=[]
        for p in pairs:
            if p["review"] and p["blockers"]:
                reasons.append(dict(arms=p["arms"],requested_basis=p["review"],blocked=p["blockers"]))
        if reasons:
            doc["uncertainty"]=doc["uncertainty"]+["Blocked despite proposed match: "+encoded(reasons)]
    for key in ("claims","conflict_attributions"):
        if free(key):
            doc[key]=[{k:v for k,v in claim.items() if k!="evidence"} for claim in full[key]]
    if free("normalized_values"):
        doc["normalized_values"]=[{k:v for k,v in item.items() if k not in ("original_value","original_unit")}
                                   for item in full["normalized_values"]]
    if free("unreported_conditions") and len(full["unreported_conditions"])>8:
        buckets={}
        for gap in full["unreported_conditions"]:
            buckets.setdefault(tuple(gap["fields"]),[]).append(gap["arm_id"])
        shared=[dict(arms=refs,fields=list(keys)) for keys,refs in buckets.items()]
        if len(shared)>=(spec("unreported_conditions").get("minItems") or 0) and size(shared)<size(doc["unreported_conditions"]):
            doc["unreported_conditions"]=shared
    if not shaped(spec("conservation_summary")) and "conservation_summary" not in keep:
        doc["conservation_summary"]=dict(full["conservation_summary"],
            evidence_rule="Each cell inherits the row source_document_id and paragraph_id unless stated. "
                          "Offsets [start,end) select quote or literal value. Claims and pairs cite arm_id. "
                          "Null cells named under unreported_fields are unreported.")
        if plan.get("aliases"):
            doc["conservation_summary"]["reviewed_aliases"]=plan["aliases"]
        if plan.get("na"):
            doc["conservation_summary"]["not_applicable"]=plan["na"]
    return doc


def evidence_rows(full):
    """Optional standalone audit when requested, without a second pair matrix."""
    return [dict(arm_id=r["arm_id"],source_document_id=r["source_document_id"],
                 paragraph_id=r["paragraph_id"],path=r["path"],locator=r["locator"],
                 cells={k:compact_cell(c,r) for k,c in r["cells"].items()})
            for r in full["common_field_matrix"]]
