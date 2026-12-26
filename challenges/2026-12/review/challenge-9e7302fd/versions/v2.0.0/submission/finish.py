"""Expand verified citations in a native result draft. Never infer a scientific verdict."""
import argparse
import json
import os
import re
import tempfile
from pathlib import Path
from readpaper import load,write,fingerprint
from statscheck import ratio,cell
from bindings import compute,find_issues,inspect_contract

def require(ok,msg):
    if not ok:
        raise ValueError(msg)

def loc(row):
    place=["p."+str(row["page"])] if "page" in row else []
    for name in ("pointer","sheet"):
        if name in row:
            place.append(row[name])
    if "paragraph" in row:
        place.append("¶"+str(row["paragraph"]))
    else:
        place.append("L"+str(row["line"]))
    return row["file"]+" "+"/".join(place)

def quote_text(row):
    return loc(row)+"「"+row["quote"]+"」"

MACRO=re.compile(r"\{\{(\d+)(?:\.(file|line|quote|loc|page|pointer|sheet|paragraph))?(?:\|([^{}\n]+))?\}\}")
class Citations:
    def __init__(self,index):
        self.rows={r["id"]:r for r in index["rows"]}
        self.seen=set()
        self.series=index.get("bindings",{}).get("series",{})

    def cite(self,i,quote=None):
        require(type(i) is int and i in self.rows,f"no such evidence row {i}")
        obj=dict(self.rows[i])
        text=obj.pop("text")
        obj.pop("id")
        q=text.strip() if quote is None else quote
        require(isinstance(q,str) and q.strip() and q in text,f"row {i}: quote not verbatim")
        obj["quote"]=q
        self.seen.add(i)
        return obj

    def expand(self,obj):
        if isinstance(obj,dict):
            if "$cite" in obj:
                require(set(obj).issubset({"$cite","quote"}),"unexpected $cite fields")
                return self.cite(obj["$cite"],obj.get("quote"))
            return {k:self.expand(v) for k,v in obj.items()}
        if isinstance(obj,list):
            return [self.expand(v) for v in obj]
        if not isinstance(obj,str):
            return obj
        def fill(m):
            i,key,q=m.groups()
            source=self.cite(int(i),q)
            if not key:
                return quote_text(source)
            if key=="loc":
                return loc(source)
            require(key in source,f"row {i}: no {key}")
            return source[key]
        obj=compute(obj,self.series)
        match=MACRO.fullmatch(obj)
        if match:
            return fill(match)
        return MACRO.sub(lambda m:str(fill(m)),obj)

def fields(contract):
    if isinstance(contract,list):
        return [x if isinstance(x,str) else x.get("name",x.get("field","")) if isinstance(x,dict) else "" for x in contract]
    if isinstance(contract,dict):
        for name in ("required","required_fields","fields"):
            if isinstance(contract.get(name),list):
                return fields(contract[name])
        if "properties" in contract and isinstance(contract["properties"],dict):
            return list(contract["properties"])
        return list(contract)
    return []

def crossref(node,rows,verified,location="result"):
    if isinstance(node,list):
        for i,v in enumerate(node):
            crossref(v,rows,verified,f"{location}[{i}]")
    if not isinstance(node,dict):
        return
    if all(k in node for k in ["file","line","quote"]):
        quote=node["quote"]
        line=node["line"]
        require(type(line) is int and line>0 and isinstance(quote,str) and quote.strip(),
                f"{location}: invalid evidence")
        candidates=[r for r in rows.get((node["file"],line),[]) if quote in r["text"] and
                    all(k not in node or r.get(k)==node[k] for k in ("page","sheet","pointer","paragraph"))]
        require(len(candidates)==1,f"{location}: absent/ambiguous quote or locator. Check file, line, page.")
        verified.append(candidates[0]["id"])
    for k,v in node.items():
        crossref(v,rows,verified,f"{location}.{k}")

def show(x):
    if x is None:
        return ""
    if isinstance(x,list):
        return " · ".join(show(i) for i in x)
    if not isinstance(x,dict):
        return str(x)
    if {"file","line","quote"}<=x.keys():
        return quote_text(x)
    return "　".join(str(k)+" "+show(v) for k,v in x.items())

def report(result):
    """Optional compact human view from ordinary checks and findings fields."""
    out=["# 研究方法与统计审查",show(result["case_id"])+"　"+show(result.get("status",""))]
    for key in ("summary","sources","checks","findings","uncertainty","change_log"):
        if key not in result:
            continue
        title={"summary":"判断摘要","sources":"复核材料","checks":"已查范围","findings":"逐条回复",
               "uncertainty":"待核与边界","change_log":"复核记录"}[key]
        out.append("## "+title)
        values=result[key] if isinstance(result[key],list) else [result[key]]
        if not values:
            out.append("无记录。")
        for v in values:
            if key=="findings" and isinstance(v,dict):
                head=["id","severity","facet","type","title"]
                out.append("### "+"　".join(show(v[k]) for k in head if k in v))
                labels={"evidence":"原文","basis":"依据","impact":"影响","revision":"建议修改",
                        "status":"状态","issue":"问题","location":"位置","confidence":"把握"}
                for k,field in v.items():
                    if k not in head:
                        out.append("**"+labels.get(k,k)+"**　"+show(field))
            elif key=="checks" and isinstance(v,dict):
                out.append("- "+"　".join(show(i) for i in v.values()))
            else:
                out.append("- "+show(v))
    return "\n\n".join(out)+"\n"

def atomic(path,text):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,mode="w",encoding="utf-8",delete=False) as f:
        f.write(text)
    os.replace(f.name,path)

def review_wording(result):
    """Surface strong claims for human review. Never silently change a verdict."""
    cues=re.compile(r"未(?:做|实施|预设|进行|执行|开展|采用|校正)|没有(?:做|进行|预设)|"
                    r"(?:无法|不能|不可)[^。，；\n]{0,12}(?:复算|重算|复现|复跑|重复)|"
                    r"(?:did not|never) (?:perform|conduct|specify)|cannot (?:verify|recompute|reproduce)",re.I)
    notes=[]
    product=re.compile(r"(?<![\w.*/+−-])([0-9]*\.[0-9]+)\s*[×*]\s*(\d+)\s*=\s*([0-9]*\.[0-9]+)")
    fraction=re.compile(r"(?<![\d./])(\d+)\s*/\s*(\d+)\s*[(（=]\s*(\d+(?:\.\d+)?)\s*[%％]")
    def visit(v,route):
        if isinstance(v,dict):
            for key,item in v.items():
                if key not in ("quote","file","sources"):
                    visit(item,route+"."+str(key))
        elif isinstance(v,list):
            for i,item in enumerate(v):
                visit(item,f"{route}[{i}]")
        elif isinstance(v,str):
            for pat in (product,fraction):
                for hit in pat.finditer(v):
                    left,right,out=hit.groups()
                    try:
                        if pat is product:
                            low,high=cell(out)
                            valid=low<=float(left)*int(right)<=high
                        else:
                            valid=ratio(left,right,out)["compatible"]
                    except (ValueError,ArithmeticError):
                        valid=False
                    if not valid:
                        notes.append(route+" 核验算式/分母 "+hit.group())
            for m in cues.finditer(v):
                notes.append(route+" …"+v[max(0,m.start()-10):m.end()+15]+"…")
    visit(result,"result")
    return notes[:8]

def build(work,out,md=None,check_only=False):
    work,out=work.resolve(),out.resolve()
    index=load(work/"index.json")
    source=Path(index["root"])
    require(source!=out and source not in out.parents,"keep input read-only")
    for name,meta in index["files"].items():
        if "sha256" in meta:
            path=(source/name).resolve()
            require(path.is_relative_to(source) and path.is_file() and
                    fingerprint(path)==meta["sha256"],f"source changed: {name}, rebuild index")
    citations=Citations(index)
    result=load(out/"result.json") if check_only else citations.expand(load(work/"draft.json"))
    require(isinstance(result,dict) and "case_id" in result,"expected result object with case_id")
    if index["case_id"] is not None:
        require(result["case_id"]==index["case_id"],"case_id mismatch")
    expected=fields(index["contract"])
    missing=[k for k in expected if k and k not in result]
    grouped={}
    for row in index["rows"]:
        grouped.setdefault((row["file"],row["line"]),[]).append(row)
    verified=[]
    crossref(result,grouped,verified)
    flags=find_issues(result,index)
    invalid=inspect_contract(result,index["contract"])
    text=json.dumps(result,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n"
    if md:
        path=(out/md).resolve()
        require(path.is_relative_to(out) and path.suffix.lower()==".md","use a relative .md report path")
        manual=work/"report.md"
        if manual.exists():
            body=citations.expand(manual.read_text(encoding="utf-8-sig"))
        elif isinstance(result.get("findings"),list):
            body=report(result)
        else:
            require(check_only,"custom schema needs work/report.md")
            body=None
        if check_only:
            require(path.is_file() and path.stat().st_size>0,"report missing")
            if body is not None and path.read_text(encoding="utf-8-sig").strip()!=body.strip():
                invalid.append("report differs from current result or template: "+str(md))
        else:
            require(body.strip(),"empty report")
            atomic(path,body)
        if isinstance(result.get("report"),str) and result["report"].endswith(".md") and result["report"]!=str(md):
            invalid.append("report path disagrees with --md")
    if not check_only:
        atomic(out/"result.json",text)
        require(load(out/"result.json")==result,"result roundtrip changed")
    # Avoid a second blanket alarm for source-checked findings. Keep arithmetic checks.
    advice=[]
    for note in review_wording(result):
        anchor=re.match(r"result\.findings\[(\d+)\]\.(basis|impact|issue|description|claim|reason|revision|judgment|recommendation|rationale) ", note)
        if anchor and "核验算式" not in note:
            evidence=result["findings"][int(anchor[1])].get("evidence",[])
            if isinstance(evidence,list) and any(isinstance(z,dict) and {"file","line","quote"}<=z.keys() for z in evidence):
                continue
        advice.append(note)
    summary={"case_id":result["case_id"],"contract_warnings":invalid,
             "evidence_review":flags,"review_count":len(flags),"bytes":len(text.encode("utf-8")),
             "possible_missing_keys":missing,"expanded_rows":sorted(citations.seen),
             "file_line_quotes_checked":len(verified),
             "recheck_claims":advice,
             "source_warnings":index["warnings"],
             "manual":"Check actual schema/types, other evidence forms, semantic support, severity and report."}
    write(work/("recheck.json" if check_only else "build.json"),summary)
    print(json.dumps({k:v for k,v in summary.items() if k!="evidence_review"},ensure_ascii=False)[:1350])
    for flag in flags[:8]:
        print(flag['finding'],flag['path'],flag['code'],flag['why'],flag['source_rows'][:6])
    if summary["recheck_claims"]:
        print("逐句确认：有原文证明没有实施吗？已由汇总值重算的步骤不能写为无法复算。缺失的是哪一步的哪些材料？")
    return summary

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("work",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--md",help="relative Markdown path; uses work/report.md or canonical fields")
    parser.add_argument("--check",action="store_true",help="check existing result.json, do not rewrite")
    parser.add_argument("--strict",action="store_true",help="return nonzero on structural warnings after preserving the files")
    args=parser.parse_args()
    try:
        checks=build(args.work,args.output,args.md,args.check)
        if args.strict and (checks["contract_warnings"] or checks["possible_missing_keys"]):
            parser.error("review structural warnings in work; evidence prompts need human assessment")
    except (ValueError,TypeError,OSError,ArithmeticError,ImportError) as e:
        parser.error(str(e))
