"""Expand verified citations in a native result draft. Never infer a scientific verdict."""
import argparse
import csv
import operator
from decimal import Decimal
from fractions import Fraction
import json
import os
import re
import tempfile
from pathlib import Path
from readpaper import load,write,fingerprint
from statscheck import ratio,cell,paired,NUM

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

def summarize(rows,mode,request):
    """Turn an explicitly selected exact table into a source-bound sentence."""
    args=request.split("|")
    ncol=4 if mode=="pairs" else 3
    require(len(args) in (ncol,ncol+1),"use file|id|value or file|id|left|right and optional cutoff")
    file,key,*fields=args[:ncol]
    source=[r for r in rows if r["file"]==file]
    require(file.lower().endswith((".csv",".tsv")) and len(source)>1,"need a nonempty CSV or TSV")
    def split(s):
        return [a.strip() for a in next(csv.reader([s],delimiter="," if file.lower().endswith(".csv") else "\t",strict=True))]
    head=split(source[0]["text"])
    # A literal column name always wins. A composite key is an explicit instruction
    # to estimate a mean for each independent unit before comparing units.
    group=mode=="pairs" and key not in head and key.count("/")==1
    keys=key.split("/") if group else [key]
    columns=keys+fields
    require(all(columns) and len(set(head))==len(head) and set(columns).issubset(head) and
            len(set(columns))==len(columns),"column names must be distinct and exact")
    values={}
    def num(s):
        require(re.fullmatch(NUM,s),"missing or non-numeric observation; do not silently exclude")
        d=Decimal(s.replace("−","-"))
        require(abs(d.adjusted())<100 and len(d.as_tuple().digits)<=24,"precision requires manual review")
        return d
    for r in source[1:]:
        cells=split(r["text"])
        require(len(cells)==len(head),"column count mismatch")
        row=dict(zip(head,cells))
        labels=tuple(row[c] for c in keys)
        k=labels if group else labels[0]
        require(k not in values and all(s and s.lower() not in ("na","nan","null","n/a","none","-") for s in labels),
                f"missing or repeated key at {file} L{r['line']}; confirm independent units")
        x=num(row[fields[0]])
        values[k]=x-num(row[fields[1]]) if mode=="pairs" else x
    comparison=[]
    row_values=None
    if group:
        units={}
        for (unit,run),delta in values.items():
            units.setdefault(unit,[]).append(Fraction(delta))
        count=len(values)
        row_mean=sum(map(Fraction,values.values()))/count
        key=keys[0]
        comparison.append(f"{count} 次配对观测，逐行均差 {float(row_mean):.6g}（按重复数加权）")
        if count>len(units) and len(set(values.values()))>1:
            row_values=list(values.values())
            nominal=paired(*row_values)
            comparison.append(f"若将各行视为独立，名义 t({count-1})={nominal['t']:.6g}，p={nominal['p_two']:.6g}（仅核对逐行算法）")
        detail="、".join(f"{u}={float(sum(ds)/len(ds)):.6g}（{len(ds)}次）" for u,ds in list(units.items())[:8])
        comparison.append(f"先在每个 {key} 内按 {keys[1]} 取配对差均值，{detail}"+(" 等" if len(units)>8 else ""))
        values={u:sum(ds)/len(ds) for u,ds in units.items()}
        require(len(values)>=2 and len(set(values.values()))>1,"unit t undefined; report descriptive results and inspect the unit means")
    def members(pred):
        ids=[k for k,v in values.items() if pred(v)]
        return str(len(ids))+("（"+"、".join(ids[:8])+("等" if len(ids)>8 else "")+"）" if ids else "")
    n=len(values)
    ret=[file+f" L{source[0]['line']}–{source[-1]['line']}，按 {key} 等权，n={n}"]
    ret.extend(comparison)
    if mode=="pairs":
        res=paired(*(float(x) for x in values.values()))
        lo,hi=res["ci95"]
        ret.extend([f"{fields[0]} − {fields[1]}，均差 {res['difference']:.6g}，SD {res['sd']:.5g}，SE {res['se']:.5g}",
             f"配对 t({n-1})={res['t']:.6g}，双侧 p={res['p_two']:.6g}，95% CI [{lo:.6g}, {hi:.6g}]",
             f"正差 {members(lambda x:x>0)}、零差 {members(lambda x:x==0)}、负差 {members(lambda x:x<0)}"])
    else:
        total=sum(values.values())
        ret.append(f"{fields[0]} 合计 {total}，均值 {float(total/n):.8g}")
    if len(args)>ncol:
        hit=re.fullmatch(r"(>=|>|<=|<|=)("+NUM+r")",args[-1])
        require(hit,"invalid threshold")
        op,v=hit.groups()
        cmp={">=":operator.ge,"<=":operator.le,">":operator.gt,"<":operator.lt,"=":operator.eq}[op]
        valid=lambda x:cmp(x,num(v))
        text=f"按 {op}{v} 有 {sum(valid(x) for x in values.values())}/{n}，符合 {members(valid)}，恰在界值 {members(lambda x:x==num(v))}"
        if row_values:
            text+=f"。若按记录计为 {sum(valid(x) for x in row_values)}/{len(row_values)}"
        ret.append(text)
    return "。".join(ret)

MACRO=re.compile(r"\{\{(\d+)(?:\.(file|line|quote|loc|page|pointer|sheet|paragraph))?(?:\|([^{}\n]+))?\}\}")
class Citations:
    def __init__(self,index):
        self.rows={r["id"]:r for r in index["rows"]}
        self.seen=set()

    def cite(self,i,quote=None):
        require(isinstance(i,int) and i in self.rows,f"no such evidence row {i}")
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
        obj=re.sub(r"\{\{(pairs|mean)\|([^{}\n]+)\}\}",lambda m:summarize(self.rows.values(),m[1],m[2]),obj)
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
        require(isinstance(line,int) and line>0 and isinstance(quote,str) and quote.strip(),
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

HEADINGS={
    "summary":"判断摘要","sources":"复核材料","checks":"核查范围","findings":"给作者的逐条意见",
    "uncertainty":"待核与边界","change_log":"复核记录","review":"审查结果","issues":"问题与修订",
    "supported":"原稿中可以保留的结论","supported_claims":"证据支持的主张","scope":"材料和适用范围",
    "recalculation":"独立复算","calculations":"独立复算","open_questions":"需补充的材料","evidence":"原文",
    "basis":"判断依据","impact":"结论影响","revision":"建议修改","issue":"问题","status":"状态",
    "confidence":"证据强度","reason":"理由","location":"原稿位置","recommendation":"修改建议",
    "replacement":"可替换为","claim":"原主张","comparison":"对应比较","limitations":"边界",
    "review_findings":"逐项意见","unchecked":"未检查","results":"结果","report":"审查说明",
    "action":"修订","revisions":"修改意见","evidence_map":"证据对应","conclusion":"审查结论"}
def report(result):
    """One author-facing view from native fields. Keep any extra task-specific outcomes."""
    out=["# 研究方法与统计审查",show(result["case_id"])+"　"+show(result.get("status",""))]
    head=("id","finding_id","severity","facet","type","title")
    def section(key,value,level):
        if key=="report" and isinstance(value,str) and value.endswith(".md"):
            return
        out.append("#"*min(level,5)+" "+HEADINGS.get(key,key.replace("_"," ")))
        if isinstance(value,dict) and value and all(isinstance(x,str) for x in value) and any(
                isinstance(x,(list,dict)) for x in value.values()) and not any(k in value for k in head):
            for child,sub in value.items():
                section(child,sub,level+1)
            return
        seq=value if isinstance(value,list) else [value]
        if not seq:
            out.append("没有列出需修改项。" if key in ("findings","issues") else "无记录。")
        for item in seq:
            if isinstance(item,dict) and key not in ("checks","sources") and any(
                    name in item for name in ("revision","recommendation","evidence","impact","finding_id")):
                header="　".join(show(item[k]) for k in head if k in item)
                if header:
                    out.append("#"*min(level+1,6)+" "+header)
                for k,v in item.items():
                    if k not in head:
                        out.append("**"+HEADINGS.get(k,k.replace("_"," "))+"**　"+show(v))
            elif key=="checks" and isinstance(item,dict):
                out.append("- "+"　".join(show(i) for i in item.values()))
            else:
                out.append(("- " if isinstance(value,list) else "")+show(item))
    for k,v in result.items():
        if k not in ("case_id","status"):
            section(k,v,2)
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
    saved=out/"result.json"
    result=load(saved) if check_only else citations.expand(load(work/"draft.json"))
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
    text=json.dumps(result,ensure_ascii=False,separators=(',',':'),allow_nan=False)+"\n"
    if md:
        path=(out/md).resolve()
        require(path.is_relative_to(out) and path.suffix.lower()==".md","use a relative .md report path")
        if check_only:
            require(path.is_file() and path.stat().st_size>0,"report missing")
        else:
            manual=work/"report.md"
            if manual.exists():
                body=citations.expand(manual.read_text(encoding="utf-8-sig"))
            else:
                body=report(result)
            require(body.strip(),"empty report")
            atomic(path,body)
    if not check_only:
        atomic(out/"result.json",text)
        require(load(out/"result.json")==result,"result roundtrip changed")
    summary={"case_id":result["case_id"],"bytes":len(text.encode("utf-8")),
             "possible_missing_keys":missing,"expanded_rows":sorted(citations.seen),
             "file_line_quotes_checked":len(verified),
             "recheck_claims":review_wording(result),
             "source_warnings":index["warnings"],
             "manual":"Check actual schema/types, other evidence forms, semantic support, severity and report."}
    write(work/("recheck.json" if check_only else "build.json"),summary)
    print(json.dumps(summary,ensure_ascii=False)[:2500])
    if summary["recheck_claims"]:
        print("逐句确认：有原文证明没有实施吗？已由汇总值重算的步骤不能写为无法复算。缺失的是哪一步的哪些材料？")
    return summary

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("work",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--md",help="relative Markdown path; uses optional work/report.md or renders all native fields")
    parser.add_argument("--check",action="store_true",help="check existing result.json, do not rewrite")
    args=parser.parse_args()
    try:
        build(args.work,args.output,args.md,args.check)
    except (ValueError,TypeError,OSError,ImportError,ArithmeticError,csv.Error) as e:
        parser.error(str(e))
