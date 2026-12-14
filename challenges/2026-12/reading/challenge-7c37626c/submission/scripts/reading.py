"""Compact case-specific material view and lossless reference expansion. No question-specific answers."""
from pathlib import Path
from collections import defaultdict
import re, json
from evidence import build_index, evidence_by_id, read_json, write_json, sha
from mathml import render,apply_inherited_variants,ConversionError,compact
from numbers_check import rhs_tree

def glyph_label(s):
    return re.sub(r"[\s{}_]", "", re.sub(r"\\(?:mathrm|text|mathit)\b","",s))

def fragments(tree):
    """Keep operator roles and flag ambiguous letter runs. Never edit the transcription."""
    restrictions=[]
    runs=[]
    def visit(n):
        tag,kids=n["tag"],n.get("children",[])
        if tag=="mfrac" and len(kids)==2:
            if re.fullmatch(r"0+(?:\.0+)?(?:[a-z%]+)?",n.get("attrs",{}).get("linethickness","1")):
                restrictions.append("barless fraction: check meaning")
            else:
                restrictions.append("if quotient: "+render(kids[1]).strip()+" != 0")
        if tag=="msqrt" and kids:
            restrictions.append("real root: "+"".join(render(c) for c in kids)+" >= 0")
        if tag in {"munderover","msubsup"} and len(kids)==3 and kids[0].get("text") in {"∑","∏"}:
            restrictions.append("bounds: "+render(kids[1])+" .. "+render(kids[2])+"; check completeness")
        if tag in {"math","mrow","mtd","mstyle"}:
            letters=""
            for c in [*kids,{}]:
                if c.get("tag")=="mi" and re.fullmatch("[A-Za-z]",c.get("text","")):
                    letters+=c["text"]
                else:
                    if len(letters)>1:
                        runs.append(letters)
                    letters=""
        for c in kids:
            visit(c)
    visit(tree)
    return list(dict.fromkeys(restrictions)),list(dict.fromkeys(runs))

def equation_view(f):
    src=f["source"]
    entry={"formula_id":src["node_id"] or src.get("math_id"),"label":src["label"],"source":src["file"],
           "locator":src["xpath"],"key":f["key"],"latex":f["latex"]}
    if src.get("math_id") and src["math_id"]!=src["node_id"]:
        entry["math_id"]=src["math_id"]
    if f.get("issue"):
        entry["review"]=f["issue"]
    if f.get("transcription_notes"):
        entry["notes"]=f["transcription_notes"]
    refs=list(dict.fromkeys(s["symbol"] for s in f.get("symbols",[])))
    entry["tokens"]=refs
    if f.get("tree") and f.get("latex"):
        tree=apply_inherited_variants(f["tree"])
        rules,words=fragments(tree)
        entry["domain_checks"]=rules
        if words:
            entry["letter_runs"]=words
            entry["tokens"]=[s for s in refs if not (re.fullmatch(r"\\mathrm\{[A-Za-z]\}",s)
                              and any(glyph_label(s) in w for w in words))]
            entry["tokens_note"]="Confirm adjacent letters as abbreviations or products in source prose. Tokens are candidate symbols only."
        indexed={glyph_label(s) for s in refs if "_" in s}
        possible=[x for x in words if x in indexed]
        if possible:
            entry["check_flat_vs_subscript"]=possible
        try:
            rhs,_=rhs_tree(tree)
            lhs=f["latex"].split("=",1)[0].strip()
            if lhs:
                entry["lhs"]=lhs
            entry["rhs"]=render(rhs).strip()
        except (ValueError,KeyError,RecursionError):
            pass
    return entry

def candidates(entry, f, records, all_forms):
    """Return prioritized rows from the same file, including definitions across sections."""
    src=f["source"]
    neighborhood=f["candidate_evidence_ids"]
    names=[glyph_label(x) for x in [*entry.get("letter_runs",[]),*entry["tokens"]]]
    names=[x for x in dict.fromkeys(names) if 0<len(x)<36 and not x.startswith("\\")]
    shape=re.compile(r"(?<!\w)(?:"+"|".join(map(re.escape,names[:50]))+r")(?!\w)") if names else None
    nearby=set(neighborhood)
    ranked=[]
    for row in records:
        order=row.get("document_order",0)
        loc=row.get("xpath","")
        text=row["text"]
        has_ref=bool(set(row.get("xrefs",[])).intersection([src["node_id"],src.get("math_id"),*src.get("nested_ids",[])]))
        embedded=[all_forms[k]["latex"] for k in row.get("formula_keys",[]) if k!=f["key"] and all_forms[k]["placement"]=="inline"]
        inline=any(v and glyph_label(v) in names for v in embedded)
        body=re.sub(r"⟦formula:.*?⟧"," ",text)
        seen=len(set(shape.findall(body))) if shape else 0
        definition=bool(re.search(r"\b(?:where|are|is|refers?|denotes?|represents?|means?|defined|respectively|assum\w*)\b|其中|表示|定义|假定|指的是",body,re.I))
        readout=bool(re.search(r"[=:]\s*[-+−]?\d|(?:report\w*|measur\w*)\s+\d|实测|取值",body,re.I))
        same=row.get("section")==src["section"]
        contains=bool(loc and src["xpath"].startswith(loc+"/"))
        assumption=bool(re.search(r"\b(?:assum\w*|steady|boundary|provided that|subject to|well-mixed)\b|假设|前提|仅当",body,re.I))
        if not (has_ref or inline or row["id"] in nearby or (seen and (definition or readout)) or assumption):
            continue
        score=has_ref*22+inline*14+min(4,seen)*4+contains*9+same*3+definition*6+readout*5
        if order>src["document_order"] and row["id"] in nearby:score+=4
        if row["id"] in nearby:score+=5
        ranked.append((-(score+assumption*7),abs(order-src["document_order"]),row["id"]))
    return [k for _,_,k in sorted(ranked) if k]

def read_case(case_path,work,selectors):
    selectors=[s for s in selectors if s!="."]
    summary=build_index(case_path,work)
    idx=read_json(work/"index.json")
    records=evidence_by_id(work)
    forms=idx["formulas"]
    by_key={f["key"]:f for f in forms}
    origins={k for link in idx["crosswalk"] for k in link["candidate_keys"]}
    derived={link["derived_key"] for link in idx["crosswalk"]}
    rows=defaultdict(list)
    for row in records.values():
        if row["file"] not in {"case.json","task.md"}:
            rows[row["file"]].append(row)
    def ids(f):
        s=f["source"]
        names={f["key"],s["node_id"],s["label"],s.get("math_id")}
        if s["node_id"] and "." in s["node_id"]:
            names.add(s["node_id"].rsplit(".",1)[-1])
        if s["label"]:
            names.add(s["label"].strip("() "))
        return names
    requested={f["key"] for f in forms if ids(f).intersection(selectors)}
    if selectors:
        keys=requested.copy()
        for link in idx["crosswalk"]:
            if link["derived_key"] in requested and link["candidate_keys"]:
                keys.update(link["candidate_keys"])
                keys.discard(link["derived_key"])
    else:
        keys=origins or {f["key"] for f in forms if f["placement"]=="display" and f["key"] not in derived}
        if not keys: keys={f["key"] for f in forms}
    chosen=[f for f in forms if f["key"] in keys]
    chosen.sort(key=lambda f:(f["source"]["file"],f["source"]["document_order"]))
    chosen=chosen[:12]
    aliases={f["key"]:"F"+str(i+1) for i,f in enumerate(chosen)}
    evidence_refs={}
    sheet={"case_id":idx.get("case_id"),"representation":summary["representation"],
           "files":[{k:v for k,v in row.items() if k in {"file","status","formulas","reason","pages_without_text","normalization"}}
                    for row in summary["files"] if row["file"] not in {"case.json","task.md"}],
           "formula_count":len(forms),"selection_count":len(keys),"more_than_twelve":len(keys)>12,
           "unmatched":[s for s in selectors if not any(s in ids(f) for f in forms)],
           "formulas":{},"catalog_links":[],"evidence":{}}
    def add_row(key):
        if key not in evidence_refs:
            r=records[key]
            token="E"+str(len(evidence_refs)+1)
            evidence_refs[key]=token
            row={"source":r["file"],"locator":r["locator"],"id":key,"text":r["text"]}
            for k in ("node_id","line","page"):
                if r.get(k) is not None: row[k]=r[k]
            if r.get("formula_keys"):
                row["embedded"]=[{"id":by_key[k]["source"]["node_id"] or by_key[k]["source"].get("math_id") or k,
                                  "latex":by_key[k]["latex"]} for k in r["formula_keys"]
                                 if by_key[k]["placement"]=="inline"]
            sheet["evidence"][token]=row
        return evidence_refs[key]
    for f in chosen:
        src=f["source"]
        entry=equation_view(f)
        sheet["formulas"][aliases[f["key"]]]=entry
        picks=candidates(entry,f,rows[src["file"]],by_key)
        entry["context"]=[add_row(eid) for eid in picks[:6]]
        others=[]
        for k in f.get("same_label_and_structure_other_files",[]):
            peer=by_key[k]
            others.append([peer["source"]["node_id"],peer["key"],[add_row(e) for e in peer["candidate_evidence_ids"][:1]]])
        if others:entry["other_papers"]=others
    for dest,b in sheet["formulas"].items():
        for origin,a in sheet["formulas"].items():
            if origin==dest or not a.get("lhs") or "rhs" not in b or a["source"]!=b["source"]: continue
            left=glyph_label(a["lhs"])
            if left and any(glyph_label(s)==left for s in b["tokens"]) and (
                       re.search(r"(?<![A-Za-z])"+re.escape(a["lhs"])+r"(?![A-Za-z])",b["rhs"])):
                b.setdefault("possible_inputs_from",[]).append({"formula":origin,"quantity":a["lhs"]})
    for link in idx["crosswalk"]:
        key=link["derived_key"]
        peers=[aliases[k] for k in link["candidate_keys"] if k in aliases]
        if not peers and link["candidate_keys"] and selectors and key not in requested: continue
        item=by_key[key]
        short={"derived_id":item["source"]["node_id"] or item["source"].get("math_id") or key,
               "publisher_candidates":peers,"status":link["status"]}
        if link["status"]!="same_structure":
            short.update(origin_ids=item["declared_origin_ids"],derived_latex=item["latex"])
            if "first_difference" in link:short["first_difference"]=link["first_difference"]
        sheet["catalog_links"].append(short)
    if not chosen:
        for group in rows.values():
            for r in group[:40]:
                add_row(r["id"])
    if not chosen or sheet["more_than_twelve"] or sheet["unmatched"]:
        sheet["catalog"]=[[a["source"]["node_id"],a["source"]["label"],a["placement"]] for a in forms[:80]]
    write_json(work/"sheet.json",sheet)
    return sheet

def display(sheet):
    lines=[json.dumps({k:v for k,v in sheet.items() if k not in ("formulas","evidence","catalog_links")},ensure_ascii=False)]
    for key,f in sheet["formulas"].items():
        lines.append(key+" "+json.dumps({k:v for k,v in f.items() if k not in ("key","lhs","rhs")},ensure_ascii=False))
    for link in sheet["catalog_links"][:30]:
        lines.append("link "+json.dumps(link,ensure_ascii=False))
    for key,r in sheet["evidence"].items():
        body=r["text"]
        if len(body)>530:body=body[:215]+" … [see sheet.json] … "+body[-275:]
        line=key+" "+r["id"]+" "+str(r.get("node_id",""))+" "+body
        if r.get("embedded"):line+="  inline="+json.dumps(r["embedded"],ensure_ascii=False)
        lines.append(line)
    body="\n".join(lines)
    return body[:15000]+("\n[cut: see sheet.json, catalog.json]" if len(body)>15000 else "")

def expand(obj,sheet):
    """Only entire field values are substituted, preserving native types and structure."""
    if isinstance(obj,list):return [expand(x,sheet) for x in obj]
    if isinstance(obj,dict):return {k:expand(v,sheet) for k,v in obj.items()}
    if not isinstance(obj,str):return obj
    token=re.fullmatch(r"@([EF]\d+)\.(\w+)",obj)
    if not token:return obj
    table=sheet["formulas"] if token[1].startswith("F") else sheet["evidence"]
    field=token[2]
    if field not in {"formula_id","source","key","locator","label","latex","math_id","id","text","node_id","line","page"} or table.get(token[1],{}).get(field) is None:
        raise ValueError("Unavailable exact reference "+obj)
    return table[token[1]][field]


def formula_evidence(draft,idx):
    """Resolve a free-form equation cited as evidence only when a unique original is known.
    Prose quotations and the actual equation answers are never changed here.
    """
    from verify_reading import walk,row_locator
    changes=draft.get("changes") if isinstance(draft,dict) else None
    notes=[]
    if not isinstance(changes,list) or not all(isinstance(x,str) for x in changes):
        return notes
    for path,obj in list(walk(draft)):
        if not re.search(r"\.evidence(?:\[\d+\])?$",path) or not isinstance(obj.get("quote"),str):
            continue
        if "latex" in obj or "transcription" in obj or "=" not in obj["quote"]:
            continue
        source,loc=row_locator(obj)
        known=[f for f in idx["formulas"] if f["source"]["file"]==source and
               loc in (f["source"]["xpath"],f["source"].get("math_xpath")) and loc and
               Path(source).name!="source-formulas.xml" and f.get("transcription")=="structured" and f["latex"]]
        if len(known)!=1:
            continue
        f=known[0]
        lhs=f["latex"].split("=",1)[0]
        if compact(obj["quote"].split("=",1)[0])!=compact(lhs) or not lhs.strip():
            continue
        label=f["source"].get("node_id") or f["source"].get("math_id") or loc
        if obj.get("formula_id",label)!=label:
            continue
        del obj["quote"]
        obj.update(latex=f["latex"],formula_id=label)
        notes.append(f"{path}: replaced a nonliteral equation quotation with source MathML transcription ({label}).")
    changes.extend(notes)
    return notes

def current_index(work,case_path):
    idx=read_json(work/"index.json")
    if idx.get("case_digest")!=sha(case_path.read_bytes()):
        raise ValueError("Input case changed; refresh the work index")
    for row in idx["files"]:
        if row.get("sha256"):
            p=case_path.resolve().parent/row["file"]
            if not p.is_file() or sha(p.read_bytes())!=row["sha256"]:
                raise ValueError("Source changed: "+row["file"])
    return idx


def verify_workspace(work,index):
    """Reject stale provisional data after an interrupted scan or manual index edit."""
    source=read_json(work/"sheet.json")
    if source["case_id"]!=index["case_id"]:
        raise ValueError("Case and sheet differ. Run scan again.")
    by_key={f["key"]:f for f in index["formulas"]}
    for f in source["formulas"].values():
        expected=equation_view(by_key[f["key"]])
        if any(f.get(k)!=expected.get(k) for k in ("latex","formula_id","label","source","locator","math_id")):
            raise ValueError("Transcription changed after scan. Refresh the sheet.")
    rows=evidence_by_id(work)
    for e in source["evidence"].values():
        original=rows.get(e["id"])
        if not original or e["source"]!=original["file"] or any(e.get(k)!=original.get(k) for k in ("locator","text","line","page","node_id")):
            raise ValueError("Evidence changed after scan. Refresh the sheet.")
    return source


def checkpoint(sheet,case,path):
    """Write real, located transcriptions first, only where the contract has matching fields."""
    from audit import contract_schema,schema_issues
    schema=contract_schema(case.get("output_contract")) or {}
    props=schema.get("properties",{})
    if not isinstance(props,dict) or "status" not in props or not isinstance(case.get("case_id"),(str,int)):
        return "skip: unknown result shape"
    name=next((k for k in ("formulas","equations","formulae","formula_list") if k in props),None)
    if not name or not isinstance(props[name],dict) or props[name].get("type") not in (None,"array","list"):
        return "skip: no recognized formula array"
    if schema_issues("partial",props["status"]):
        return "skip: status does not allow partial"
    items=props[name].get("items",{})
    if not isinstance(items,dict):return "skip: incompatible row contract"
    rows=[]
    for code,entry in sheet["formulas"].items():
        if not entry["latex"] or not entry["formula_id"] or Path(entry["source"]).name=="source-formulas.xml":
            continue
        obj={k:entry[k] for k in ("formula_id","label","latex","source","locator") if entry.get(k) is not None}
        align=[x for x in sheet["catalog_links"] if code in x["publisher_candidates"]]
        if align:obj["alignment"]=json.dumps(align,ensure_ascii=False)
        if items.get("additionalProperties") is False:
            obj={k:v for k,v in obj.items() if k in items.get("properties",{})}
        if "latex" in obj and "locator" in obj and not schema_issues(obj,items):
            rows.append(obj)
    if not rows:return "skip: no sufficiently located transcriptions"
    reason="Only source transcription and location are available. Definitions, interpretation, derivation and numeric checks are pending."
    obj={"case_id":case["case_id"],"status":"partial",name:rows}
    for field,spec in props.items():
        if field in obj or not isinstance(spec,dict):continue
        if field in {"uncertainty","limitations","reason","notes","missing_inputs"}:
            candidate=[reason] if spec.get("type") in {"list","array"} else reason
        elif spec.get("type") in {"array","list"}:candidate=[]
        else:continue
        if not schema_issues(candidate,spec):obj[field]=candidate
    if not any(key in obj and obj[key] for key in ("uncertainty","limitations","reason","notes")) or schema_issues(obj,schema):
        return "skip: unsupported required fields"
    if path.exists():
        return "kept existing result"
    path.parent.mkdir(parents=True,exist_ok=True)
    try:
        with path.open("x",encoding="utf8",newline="\n") as f:
            f.write(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
    except FileExistsError:
        return "kept existing result"
    return f"partial result saved ({len(rows)} expressions); complete the remaining fields"
