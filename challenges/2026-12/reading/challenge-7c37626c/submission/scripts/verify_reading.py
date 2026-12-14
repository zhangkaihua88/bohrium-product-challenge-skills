"""Source readback for native result objects. Detection is scoped to explicit, recognizable claims."""
from collections import defaultdict
from decimal import Decimal,InvalidOperation
from fractions import Fraction
import re
from pathlib import PurePosixPath
from audit import LATEX_FIELDS,identity_matches,latex_matches
from evidence import quote_matches
from numbers_check import parse_unit


def scalar(obj,*fields):
    for field in fields:
        if type(obj.get(field)) in (str,int,float):
            return obj[field]
    return None


def walk(obj,path="$"):
    if isinstance(obj,dict):
        yield path,obj
        for k,v in obj.items():
            yield from walk(v,f"{path}.{k}")
    elif isinstance(obj,list):
        for i,v in enumerate(obj):
            yield from walk(v,f"{path}[{i}]")


def row_locator(obj):
    loc=scalar(obj,"locator","evidence_id","source_id","node_id","xpath","line")
    source=obj.get("source") or obj.get("file")
    if isinstance(source,dict):
        loc=loc or scalar(source,"locator","xpath","node_id","line")
        source=source.get("file")
    if not loc and isinstance(obj.get("id"),str) and "#" in obj["id"]:
        loc=obj["id"]
    if isinstance(source,str) and "#" in source and not loc:
        loc=source
    if isinstance(loc,int) or (isinstance(loc,str) and loc.isdigit()):
        loc="line="+str(loc)
    if isinstance(loc,str):
        if "#" in loc:
            source,loc=loc.split("#",1)
        found=re.search(r"""@(?:xml:)?id=['"]([^'"]+)['"]""",loc)
        loc=found[1] if found else re.split(r"[ |；]",loc.strip())[0]
    return source,loc


def literal_number(v,text):
    try:
        x=Decimal(str(v).replace("−","-"))
    except InvalidOperation:
        return None
    if not x.is_finite():
        return False
    tokens=re.findall(r"(?<![A-Za-z0-9_.+\-])[+\-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?(?!\d|\.\d)",text.replace("−","-"))
    return any(Decimal(t)==x for t in tokens)


def adjacent_reading(metric,lines):
    """Exact printed metric followed by a numeric literal. No guessing across table columns."""
    words=re.split(r"[\s_\-]+",str(metric).strip())
    if not words or not words[0] or len(str(metric))>100:
        return []
    name=r"[\s_\-]+".join(re.escape(t) for t in words)
    pattern=r"(?<![A-Za-z0-9])"+name+r"\s*(?:(?:was|is|of|为|[:=：])\s*)?([+\-−]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?)"
    return [hit for line in lines for hit in re.findall(pattern,line,flags=re.I)]


def inconsistent_si(row):
    if not {"value","unit"} <= row.keys() or not ({"exact_si","value_si_exact"} & row.keys()):
        return False
    try:
        x=str(row["value"])
        si=str(row.get("value_si_exact",row.get("exact_si")))
        if max(len(x),len(si))>80 or re.search(r"[eE][+-]?\d{4}",x+" "+si):
            return True
        return Fraction(x)*parse_unit(row["unit"]).value!=Fraction(si)
    except (ArithmeticError,TypeError,ValueError):
        return True


def missing_source(result,errors,warnings):
    """Use only when the reader has confirmed a formula-free, non-recomputable input."""
    if str(result.get("status","")).casefold() in {"success","ok","complete","completed","verified"}:
        errors.append("$.status: cannot mark full success for a missing-source derivation task")
    for path,obj in walk(result):
        if any(obj.get(k) for k in LATEX_FIELDS):
            errors.append(path+": unexpected mathematical transcription in evidence-only mode")
        if path=="$" and any(k in obj and not obj[k] for k in ("missing_inputs","missing_materials")):
            errors.append(path+": explain the missing inputs")
        if path=="$":
            continue
        if re.search(r"deriv|recomput|recalcul|reproduc|推导|复算",path,re.I):
            if str(obj.get("status","")).casefold() in {"success","computed","verified","complete","ok","matched"}:
                errors.append(path+": no independent verification is possible")
            if any(obj.get(k) is not None for k in ("computed_value","recomputed_value","formula","equation")):
                errors.append(path+": unsupported formula or computed output")
            if re.search(r"recomput|recalcul|复算",path,re.I) and (isinstance(obj.get("value"),(float,int))
                    or re.fullmatch(r"[+\-−]?\d+(?:\.\d+)?",str(obj.get("value","")))):
                errors.append(path+": preserve absence; do not fill a missing computation with a number")


def review(result,index,records,errors,warnings,checks):
    by_loc=defaultdict(list)
    for r in records.values():
        for key in {r.get("node_id"),r.get("locator")} - {None,""}:
            by_loc[key].append(r)
    formulas=index.get("formulas",[])
    ambiguous={ln["derived_key"] for ln in index.get("crosswalk",[]) if ln["status"]!="same_structure"}
    aids=defaultdict(list)
    for f in formulas:
        for key in {f["key"],f["source"]["node_id"],f["source"].get("math_id")} - {None,""}:
            aids[key].append(f)

    def resolve(item):
        source,loc=row_locator(item)
        rows=by_loc.get(loc,[])
        if isinstance(source,str) and re.search(r"\.[a-zA-Z0-9]+$",source):
            source=source.replace("\\","/")
            rows=[r for r in rows if source in {r["file"],PurePosixPath(r["file"]).name,
                                                "input/"+r["file"],"/input/"+r["file"]}]
        return rows,loc

    quotes=matches=reads=0
    reported_groups={}
    for path,item in walk(result):
        eqid=scalar(item,"formula_id","node_id","id","key")
        if eqid is not None and any(isinstance(item.get(k),str) for k in LATEX_FIELDS):
            candidates=aids.get(eqid,[])
            aligned=[f for f in candidates if identity_matches(item,f)]
            if not candidates:
                warnings.append(path+": ID not uniquely linked to an indexed formula; inspect source")
            elif not aligned:
                errors.append(path+": formula identity conflicts with supplied file, ID or fingerprint")
            elif len(aligned)>1:
                warnings.append(path+": same ID appears in multiple formulas; supply original file and key")
            else:
                f=aligned[0]
                if f["key"] in ambiguous:
                    warnings.append(path+": unresolved derivative; use publisher or describe both readings")
                if f.get("latex") and latex_matches(item,f["latex"]):
                    matches+=1
                elif f.get("latex"):
                    bad={ln["derived_key"] for ln in index["crosswalk"] if f["key"] in ln["candidate_keys"]
                         and ln["status"]=="different_structure"}
                    if any(row["key"] in bad and row.get("latex") and latex_matches(item,row["latex"]) for row in formulas):
                        errors.append(path+": transcribed a conflicting derivative as the publisher original")
                    else:
                        warnings.append(path+": verify changes to the indexed typesetting or sign: "+f["latex"][:230])
        if inconsistent_si(item):
            errors.append(path+": SI value does not equal displayed value times its unit scale")
        if item.get("quote") and isinstance(item["quote"],str):
            rows,loc=resolve(item)
            if len(rows)==1:
                row=rows[0]
                if "⟦formula:" in item["quote"] or not quote_matches({"id":row["id"],"quote":item["quote"]},records):
                    errors.append(f"{path}.quote: not a continuous source excerpt at {row['id']}")
                elif item.get("basis")=="reported" and row["file"] in {"task.md","case.json"}:
                    errors.append(path+": reported statement cites task instructions")
                else:
                    quotes+=1
            elif loc and not rows and (str(loc).startswith(("line=","/article["))):
                errors.append(f"{path}: unresolved source {loc}")
            elif loc:
                warnings.append(path+": quote requires source verification")
        metric=scalar(item,"metric","metric_name")
        if metric is None and re.search("metric|reading",path,re.I):
            metric=scalar(item,"name","indicator")
        value=scalar(item,"reported_value","value")
        if metric is not None and value is not None and not item.get("basis") in ("derived","computed","inferred"):
            if isinstance(value,str) and re.fullmatch(r"[+\-−]?\d+(?:\.\d+)?",value):
                warnings.append(path+": value is text; use a JSON number if the task requests a numeric field")
            fragments=[]
            for _,ref in walk(item):
                rows,_=resolve(ref)
                if len(rows)==1 and rows[0]["file"] not in ("case.json","task.md"):
                    fragments.append(rows[0]["text"])
            if not fragments:
                warnings.append(path+": reported measurement has no resolved material line")
            else:
                joined=" ".join(fragments)
                adjacent=adjacent_reading(metric,fragments)
                if adjacent and literal_number(value," ".join(adjacent)) is False:
                    errors.append(path+": value not attached to this metric on the original line")
                elif literal_number(value,joined) is False:
                    errors.append(path+": reported value missing from the cited lines")
                else:
                    reads+=1
                split=scalar(item,"split","subset","segment")
                if split is not None:
                    label=re.search(r"\b(?:split|subset|group)\s+([A-Z])\b",joined)
                    if label and re.fullmatch(r"[A-Z]",str(split)) and str(split)!=label[1]:
                        errors.append(path+": claimed split differs from source")
                    code=str(split).lower()
                    if "validation" in code and re.search(r"\btest\b",joined,re.I) and "validation" not in joined.lower():
                        errors.append(path+": validation measurement cites test data")
                    if "test" in code and re.search(r"\bvalidation\b",joined,re.I) and "test" not in joined.lower():
                        errors.append(path+": test measurement cites validation data")
                threshold=scalar(item,"threshold")
                if threshold is not None:
                    values=re.findall(r"(?:threshold|阈值)\s*(?:of|was|为|=|:)?\s*(\d+(?:\.\d+)?)",joined,re.I)
                    if values and literal_number(threshold," ".join(values)) is False:
                        errors.append(path+": threshold disagrees with cited condition")
                group=(str(metric).casefold(),str(split),str(threshold))
                reported_groups.setdefault(group,set()).add(str(value))
        if item.get("status") in ("insufficient_evidence","undefined","not_computable","not_recomputable"):
            if any(type(item.get(k)) in (int,float) for k in ("computed_value","recomputed_value")) or (
                    re.search(r"recomput|recalcul|derivation",path,re.I) and item.get("value") is not None):
                errors.append(path+": unsupported computation carries a value")
    if any(len(values)>1 for values in reported_groups.values()) and not any(result.get(k) for k in
            ("conflicts","uncertainty","discrepancies","limitations")):
        warnings.append("Multiple readings for one metric/split/threshold. Verify provenance and explain conflicts.")
    if not formulas and not any(f["status"] in {"read_error","visual_review"} or f["kind"]=="pdf" for f in index.get("files",[])):
        for k,v in result.items():
            if isinstance(v,dict) and re.search(r"derivation|recomput|recalcul",k,re.I):
                if v.get("status") in ("success","complete","computed","verified"):
                    warnings.append(f"$.{k}: no indexed formula; verify actual expression and raw data in materials")
    if not (matches or reads or quotes):
        warnings.append("No automatic evidence match. Inspect actual source fields, claims and locators manually.")
    checks.extend([f"exact_equations={matches}",f"located_quotes={quotes}",f"reported_readings_with_source={reads}"])
