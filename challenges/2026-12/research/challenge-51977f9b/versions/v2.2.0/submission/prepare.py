"""Create an editable native review with grounded citations. No model calls or network."""
import argparse
import re
import subprocess
import sys
from pathlib import Path
from collections import defaultdict, Counter
from material import (read, write, locate, leaves, document, compact, first, child, inventory,
                      ensure, sha, matrix, summary, normalize)
from review import contract_errors, now

RECORDS=("records","screening_records","citations","candidates","search_results","entries","references")
SOURCES=("sources","reports","papers","articles","documents","studies")
BIB=("title","abstract","year","doi","pmid","reference","keywords","journal","author","authors","language",
     "version","lang","type","source_id","record_id","id","study_id","trial_id","dataset_id","database","index")
BODY=("full","text","body","fulltext","full_text","excerpt","excerpts","passages","evidence","extract","methods",
      "results","findings","content","sections","snippets","paragraphs","正文","原文","结果")
EXPOSURE=("question","research_question","research_questions","objective","research_problem")
PLANS=("protocol","search_protocol","screening_protocol","eligibility","constraints","scope","filters","review_protocol")

def find(root,names):
    found={}
    def check(obj,p,depth):
        if not isinstance(obj,dict) or depth>4:return
        for k,v in obj.items():
            if k in ("output_contract","example","schema","expected"):continue
            if k in RECORDS+SOURCES and isinstance(v,(list,dict)):
                sample=next(iter(v.values()),None) if isinstance(v,dict) else next(iter(v),None)
                if not v or isinstance(sample,dict):found.setdefault(k,child(p,k))
            elif isinstance(v,dict):check(v,child(p,k),depth+1)
    for name in sorted(names,key=lambda x:x!="case.json"):
        if Path(name).suffix.lower() not in (".json",".jsonl",".csv",".tsv"):continue
        try:obj=document(root,name)
        except (OSError,ValueError):continue
        if isinstance(obj,list) and Path(name).stem in RECORDS+SOURCES:
            found.setdefault(Path(name).stem,name+"#")
        else:check(obj,name+"#",0)
    return next((found[k] for k in RECORDS if k in found),None),next((found[k] for k in SOURCES if k in found),None)

def controls(case):
    def prune(x):
        if isinstance(x,dict):return {k:prune(v) for k,v in x.items() if k not in RECORDS+SOURCES+("materials","full_text","full")}
        if isinstance(x,list):return [prune(v) for v in x]
        return x
    return {k:prune(case[k]) for k in PLANS if k in case}

def fragment(loc,raw,start=0,end=None):
    end=len(raw) if end is None else min(len(raw),end)
    return dict(at=loc,chars=[start,end],quote=raw[start:end])

def snippets(root,m):
    meta={};refs=[];errors=[]
    for route in [m["row"]]+([m["source"]] if "source" in m else []):
        p,x=locate(root,route)
        for key in BIB:
            v=x.get(key)
            if isinstance(v,(str,int,float)) and str(v).strip():
                meta.setdefault(key,(child(p,key),str(v)))
        for key in BODY:
            if key not in x:continue
            for where,text in leaves(x[key],child(p,key)):
                if text.strip().lower() in ("", "false","none","missing","unavailable","na","n/a","不可得"):continue
                if any(t[1]==text for t in refs):continue
                refs.append((where,text))
        for key in ("path","pdf_path","fulltext_path","file_path","document_path","file"):
            rel=x.get(key)
            if not isinstance(rel,str) or Path(rel).suffix.lower() not in (".pdf",".txt",".md"):continue
            try:
                for where,text in leaves(document(root,rel),rel+"#"):
                    refs.append((where,text))
            except (ValueError,OSError,subprocess.TimeoutExpired) as exc:errors.append(str(exc)[:130])
    return meta,refs,errors

def window(p,s,limit=210):
    if len(s)<=limit:return fragment(p,s)
    hit=re.search(r"95\s*%|[0-9]\s*(?:±|mg|kg|ms|dB|℃)|显著|reduc|increas",s,re.I)
    a=min(max(0,(hit.start()-90) if hit else 0),len(s)-limit)
    return fragment(p,s,a,a+limit)

def shortlist(parts):
    if len(parts)<=2:return [window(p,s) for p,s in parts]
    def score(t):
        loc,text=t
        return (bool(re.search(r"result|finding|table|结果",loc,re.I)),bool(re.search(r"95%|±|\d",text)),min(len(text),180))
    high=max(parts,key=score)
    low=next((v for v in parts if v!=high and re.search(r"method|design|样本|方法",v[0],re.I)),None)
    return [window(*v) for v in (low,high) if v]

def describe(root,entry,requires,yrs):
    m=entry["meta"]
    meta,parts,errors=snippets(root,m)
    item={k:v for k,v in m.items() if k not in ("join_missing",)}
    item.update(hit=entry["matched"],title_screen="advance",full_screen="pending",reason="核对原研究与结果")
    if meta.get("abstract"):
        item["title_basis"]=meta["abstract"][0]
    elif meta.get("title"):
        item["title_basis"]=meta["title"][0]
    for key in ("study_id","trial_id","version"):
        if key in meta:item[key]=meta[key][1]
    if errors:item["read_errors"]=errors
    criterion=None
    title=meta.get("title",("", ""))[1]
    if yrs and re.fullmatch(r"\d{4}",meta.get("year",("",""))[1]) and not yrs[0]<=int(meta["year"][1])<=yrs[1]:
        criterion=("year","超出登记年份 "+str(yrs[0])+"–"+str(yrs[1]))
    elif requires and re.search(r"综述|\breview\b",title,re.I):criterion=("title","题名为综述，须核对是否含独立原始研究")
    if criterion:
        key,reason=criterion
        item.update(title_screen="exclude",full_screen="not_reached",reason=reason,evidence=[window(*meta[key],95)])
    elif not parts:
        item.update(full_screen="unavailable",reason="未取得可读正文，请核附件及可接受的证据层级")
        if meta.get("abstract"):item["evidence"]=[window(*meta["abstract"],105)]
    else:
        item["evidence"]=shortlist(parts)
        if len(parts)>len(item["evidence"]) or any(len(v)>210 for p,v in parts):
            item["excerpt_only"]=True
    return item

def code(x):
    return str(x.get("key",x["record_id"]))

def groups(rows):
    trial=defaultdict(list);keep={}
    for x in rows:
        key=(x["source_id"],normalize(x.get("title","")),str(x.get("doi","")).casefold())
        if key in keep and x.get("source") and x["source"]==keep[key].get("source"):
            report=keep[key]
            x.update(title_screen="duplicate",full_screen="not_reached",
                     duplicate_of=code(report),reason="同一来源、题名和关联报告，保留 "+code(report))
            x.pop("evidence",None)
            continue
        keep[key]=x
        t=x.get("trial_id",x.get("study_id"))
        if t and t.lower() not in ("nr","unknown","na","n/a","-","未报"):trial[t].append(code(x))
    return {k:v for k,v in trial.items() if len(v)>1}

def identify(spec):
    fields=spec.get("properties",spec.get("fields",spec)) if isinstance(spec,dict) else {}
    names=spec.get("required",spec.get("required_fields",fields)) if isinstance(spec,dict) else spec
    if not isinstance(names,(list,dict)):names=[]
    keys=[n if isinstance(n,str) else n.get("name",n.get("field")) for n in names if isinstance(n,(str,dict))]
    keys=[k for k in keys if k]
    if not keys:keys=["case_id","status","protocol","flow","review","evidence_matrix","uncertainty","changes"]
    def kind(k):
        x=fields.get(k) if isinstance(fields,dict) else None
        return x.get("type") if isinstance(x,dict) else x
    return keys,kind

def count(rows):
    c=Counter()
    for r in rows:
        decision=r.get("title_screen")
        state=r.get("full_screen")
        if decision=="duplicate":c["duplicates"]+=1
        elif decision=="exclude":c["title_excluded"]+=1
        elif state=="exclude":c["full_excluded"]+=1
        elif state in ("unavailable","companion","include"):c[state]+=1
        else:c["pending"]+=1
    return dict(records=len(rows),sources=len(set(x["source_id"] for x in rows)),duplicates=c["duplicates"],
                title_excluded=c["title_excluded"],sought=len(rows)-c["duplicates"]-c["title_excluded"],
                unavailable=c["unavailable"],full_excluded=c["full_excluded"],companions=c["companion"],
                pending=c["pending"],included=c["include"],
                included_ids=[code(x) for x in rows if x["full_screen"]=="include" and x["title_screen"]=="advance"])

def make_contract(case,protocol,rows):
    keys,kind=identify(case.get("output_contract"))
    default_for={"array":[],"list":[],"object":{},"dict":{},"string":"","str":""}
    keyset=set(keys)
    result={"case_id":case["case_id"]}
    table=next((k for k in ("evidence_matrix","screening","screening_records","evidence","sources") if k in keys),"evidence_matrix")
    for k in keys:
        if k=="case_id":continue
        if k==table:v=rows
        elif k in ("status","run_status"):v="partial"
        elif k in ("flow","counts"):v=count(rows)
        elif k in ("protocol","search_protocol","methods"):v=protocol
        elif k in ("search","search_strategy"):v=protocol["search"]
        elif k in ("uncertainty","uncertainties","limitations"):v=["尚未完成原件判断和综合"]
        elif k in ("changes","change_records","change_log"):v=[]
        elif k=="sources":v=[{f:r[f] for f in ("record_id","source_id","row","source") if f in r} for r in rows]
        else:v=default_for.get(kind(k),"")
        result[k]=v
    if table not in result:result[table]=rows
    return result,table

def prepare(root,work,out,case,layout):
    stamp=now()
    info=inventory(root)
    plan=controls(case)
    raw=dict(case_id=case["case_id"],question=first(case,EXPOSURE,"见任务说明"),preset=plan,files=info,layout=layout.copy())
    ref=sha(compact(raw).encode())
    if (work/"input.json").is_file():
        prev=read(work/"input.json")
        ensure(prev["sha256"]==ref and prev["data"]==raw,"输入或范围已变，请保留旧结果并使用新的工作目录")
        stamp=prev["utc"]
    else:write(work/"input.json",dict(sha256=ref,utc=stamp,data=raw))
    rr,ss=find(root,info)
    records=layout.get("records") or rr or ss
    sources=layout.get("sources") or ss
    ensure(records,"未找到题录或来源表。请用 --records '文件#/指针' 或直接按原契约完成综述")
    layout["records"]=records
    if sources and sources!=records:layout["sources"]=sources
    for p in [layout,*plan.values(),case]:
        if isinstance(p,dict):
            s=p.get("search",p)
            if isinstance(s,dict) and isinstance(s.get("terms"),dict) and s["terms"]:
                layout.update(terms=s["terms"],fields=s.get("fields",["title","abstract"]))
                break
    terms=layout.setdefault("terms",{})
    fields=layout.setdefault("fields",["title","abstract"])
    ensure(isinstance(fields,list) and all(isinstance(g,list) and g and all(isinstance(w,str) and w.strip() for w in g)
             for g in terms.values()),"检索词使用概念组到同义词数组的映射")
    rows,missing=matrix(root,layout)
    bydb,_=summary(rows)
    expr=" AND ".join("("+" OR ".join(compact(w) for w in values)+")" for values in terms.values()) or "*"
    scope=compact(plan)
    yr=re.search(r"(?<!\d)((?:19|20)\d\d)\s*(?:[-–—~至])\s*((?:19|20)\d\d)(?!\d)",scope)
    yrs=tuple(map(int,yr.groups())) if yr else None
    requires=re.search("原始试验|综述不纳|排除综述|原始研究|exclude reviews",scope,re.I)
    candidates=[describe(root,m,requires,yrs) for m in rows.values()]
    related=groups(candidates)
    protocol=dict(question=raw["question"],preset=plan,snapshot_sha256=ref,reviewer="Agent（单人）",
       search=dict(date_utc=stamp,expression=expr,fields=fields,databases=bydb,unlinked=missing,
                   method="仅列举快照，待补充分组检索" if not terms else "本地字段同组 OR、跨组 AND，年限和语言在筛选核对"))
    if related:protocol["related_reports"]=related
    draft,table=make_contract(case,protocol,candidates)
    dest=out/"result.json"
    if dest.exists():dest=work/"new_draft.json"
    write(dest,draft)
    write(work/"search.json",protocol)
    write(work/"source-map.json",{code(r):{k:r[k] for k in ("row","source","record_id","source_id","study_id","trial_id") if k in r} for r in candidates})
    print("已生成可直接编辑的草稿",dest.name,"矩阵",table)
    if (root/"task.md").exists():print((root/"task.md").read_text("utf-8-sig")[:1400])
    print("原契约",compact(case.get("output_contract",{}))[:2500])
    print(compact(protocol)[:3800])
    print("初始判断都需复核。全文排除、研究主报告、同研究附属报告用 exclude/include/companion，缺全文 unavailable。")
    for x in candidates[:60]:
        q=" ".join(a["quote"] for a in x.get("evidence",[]))
        print(code(x), x.get("year",""), x.get("title",""), x["title_screen"],x["full_screen"],x.get("study_id",""),
              "" if x["hit"] else "未命中仍筛",q[:435], "需查全段" if x.get("excerpt_only") else "")
    print("在 result.json 内逐行更新 reason、full_screen、quality 和以研究为单位的综合结论，核 flow 与 status。companion 用 primary 指向主报告。无需另建筛选表。")
    print("保留原有 evidence（逐字短引和位置），--recount 可从矩阵自动复算 flow。重要门槛列出纳入全部和移除严重偏倚后的研究编号与结果。")

def recount(root,out,case,work):
    dest=out/"result.json"
    doc=read(dest)
    rows=next((doc[k] for k in ("evidence_matrix","screening","screening_records","evidence") if k in doc),None)
    ensure(isinstance(rows,list),"自定义矩阵请按实际结构直接复算")
    ledger=count(rows)
    stamp=read(work/"input.json")
    ensure(stamp["data"]["files"]==inventory(root),"输入已变，勿混用旧稿")
    source_map=read(work/"source-map.json")
    ensure({code(r) for r in rows}==source_map.keys(),"题录集合发生变化，检查漏行与重号")
    included=set(ledger["included_ids"])
    issues=contract_errors(doc,case)
    units={}
    seen=set()
    for r in rows:
        rid=code(r)
        ensure(rid not in seen,"重复记录键 "+rid)
        ensure(all(r.get(k)==v for k,v in source_map[rid].items()),rid+" 来源标识与原件不一致")
        seen.add(rid)
        for anchor in r.get("evidence",[]):
            if not isinstance(anchor,dict) or "chars" not in anchor:continue
            at,value=locate(root,anchor["at"])
            raw=value if isinstance(value,str) else compact(value)
            ensure(raw[slice(*anchor["chars"])]==anchor["quote"],rid+" 引文不符")
            ensure(any(at.startswith(r.get(k,"#missing")+"/") for k in ("row","source")) or at.split("#")[0].endswith((".txt",".pdf",".md")),rid+" 引文跨行")
        if rid in included:
            for field in ("study_id","trial_id","source_id"):
                val=r.get(field)
                if val and str(val).lower() not in ("-","nr","unknown","na","n/a","未报"):
                    item=(field,val)
                    if item in units:issues.append(f"{rid} 与 {units[item]} 共用 {field}，请核实独立性")
                    units[item]=rid
        elif r.get("full_screen")=="companion":
            target=r.get("primary")
            if target not in included:issues.append(rid+" 请在 primary 指向所用主报告")
            else:
                for field in ("study_id","trial_id"):
                    if r.get(field) and source_map[target].get(field) not in (None,r[field]):
                        issues.append(rid+" 报告研究号有冲突，需核原件")
        elif r.get("title_screen")=="duplicate":
            target=r.get("duplicate_of")
            if target not in source_map or target==rid:issues.append(rid+" 缺少正确的重复保留行")
    pending=[code(r) for r in rows if r.get("full_screen")=="pending"]
    if pending and doc.get("status") in ("ok","complete","completed"):
        issues.append("仍有 pending 行，需明确去向或说明待定原因")
    for k in ("flow","counts"):
        if isinstance(doc.get(k),dict):doc[k].update(ledger)
    print("可复算去向",compact(ledger))
    if issues:
        raise ValueError("请复核 "+compact(issues[:12]))
    write(dest,doc)
    ensure(read(dest)==doc,"回读失败")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name,path in (("input","/input"),("work","/app/work"),("output","/app/output")):
        p.add_argument(name,type=Path,nargs="?",default=Path(path))
    p.add_argument("--records")
    p.add_argument("--sources")
    p.add_argument("--recount",action="store_true")
    a=p.parse_args()
    root,w,out=(x.resolve() for x in (a.input,a.work,a.output))
    ensure(len({root,w,out})==3 and root not in w.parents and root not in out.parents,"输入、工作和输出应分开")
    case=document(root,"case.json")
    if a.recount:
        recount(root,out,case,w)
        return
    plan=read(w/"layout.json") if (w/"layout.json").is_file() else {}
    if a.records:plan["records"]=a.records
    if a.sources:plan["sources"]=a.sources
    prepare(root,w,out,case,plan)

if __name__=="__main__":
    try:main()
    except (ValueError,KeyError,IndexError,OSError,TypeError,AttributeError) as e:
        raise SystemExit(f"请按原件继续交付。{e}")
