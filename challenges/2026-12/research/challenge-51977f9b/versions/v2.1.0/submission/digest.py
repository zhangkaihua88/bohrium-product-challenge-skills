"""Two invocations, one reading pass. No network or third-party imports."""
import argparse
import collections
import datetime
import json
import re
import sys
from pathlib import Path
import subprocess
from material import (read, write, compact, document, first, inventory, sha,
                      child, at, leaves, matrix, summary, ensure, locate, matches, normalize)
from review import contract_errors

NOW=lambda: datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
R=("records","candidate_records","search_records","citations","entries","candidates","search_results","references","catalog","文献记录","题录")
S=("sources","reports","source_documents","documents","papers","articles","文献","来源")
HEAD=("title","abstract","keywords","authors","author","language","lang","year","database",
      "version","index","source_id","record_id","publication_date","doi","id","pmid",
      "study_id","trial_id","cohort_id","registration","journal","type","标题","摘要","年份")
PROTOCOL=("protocol","search_protocol","screening_protocol","eligibility","eligibility_criteria",
          "constraints","criteria","scope","inclusion_criteria","exclusion_criteria")
HOW='''Write work/notes.json once. Keep the exact input keys. One array per record:
I = ["I","实测比较、样本和时点",1,"+条件名","LUU 设计、测量、精度依据"]
F = ["F","全文不符的具体依据",1]    V = ["V","同试验早版依据",1,"主行ID"]
D = ["D","重复导出理由","保留行ID"]    T/U/P = ["T","题录排除理由"] / ["U","材料缺失"] / ["P","待定"]
1 is a LOCAL excerpt number; use [1,2] for two. Direction starts with + - 0 or ? then the comparable stratum.
Use the SAME label across comparable studies, e.g. "+dry" and "-dry". Keep values and commentary OUT of the label.
三项质量为设计、测量、精度，L 有支撑 U 未明 H 严重偏倚。请给出实际引用行号、跨研究冲突、分层判断及去掉 H 后是否改变。
{"rows":{"<id>":["I","...",1,"+group","LUU ..."]},"take":"综合答案 [行键]","limits":["偏倚、空白及补证条件"]}
Repeat the same Python command with --notes work/notes.json appended.'''
def clean_controls(x,level=0):
    if level>=5:return "…"
    if isinstance(x,dict):
        return {k:clean_controls(v,level+1) for k,v in x.items() if k not in R+S+("materials","full_text","full","text","results")}
    if isinstance(x,list):return [clean_controls(v,level+1) for v in x[:40]]
    return x

def find_tables(root,files):
    options={key:[] for key in R+S}
    def visit(value,path,depth):
        if not isinstance(value,dict) or depth>4:return
        for key,obj in value.items():
            if key in ("output_contract","examples","schema"):continue
            label=child(path,key)
            if key in options and isinstance(obj,(dict,list)):
                sample=next(iter(obj.values()),None) if isinstance(obj,dict) else next(iter(obj),None)
                if not obj or isinstance(sample,dict):options[key].append(label)
            elif isinstance(obj,dict):visit(obj,label,depth+1)
    for name in sorted(files,key=lambda n:n!="case.json"):
        f=Path(name)
        if f.suffix.lower() not in (".json",".csv",".tsv",".jsonl"):continue
        try:
            x=document(root,name)
        except (ValueError,OSError):continue
        if f.stem in options and isinstance(x,list):options[f.stem].append(name+"#")
        else:visit(x,name+"#",0)
    def best(keys):
        return next((v for k in keys for v in options[k]),None)
    return best(R),best(S)

def clauses(case):
    return {k:clean_controls(case[k]) for k in PROTOCOL if k in case}

def make_rows(root,case,layout):
    fields=layout.get("fields",["title","abstract","keywords"])
    groups=layout.get("terms",{})
    ensure(isinstance(groups,dict) and all(isinstance(t,list) and t and all(isinstance(w,str) and w.strip() for w in t) for t in groups.values()),"terms 为概念到非空同义词数组")
    ensure(isinstance(fields,list) and fields,"检索字段须为数组")
    rows,orphan=matrix(root,{**layout,"terms":groups,"fields":fields})
    return rows,orphan

def extract(record,root,files):
    """Store exact spans, never normalized quote text. Show each matched source once."""
    origins=[record[k] for k in ("row","source") if k in record]
    metadata={}
    texts=[]
    errors=[]
    for origin in list(origins):
        _,obj=locate(root,origin)
        for key in ("full_text_path","document_path","pdf_path","file_path","path","file"):
            path=obj.get(key)
            if isinstance(path,str) and path in files and Path(path).suffix.lower() in (".txt",".pdf",".md"):
                origins.append(path+"#")
    dedup=set()
    for origin in dict.fromkeys(origins):
        try:
            ptr,item=locate(root,origin)
        except (ValueError,OSError,subprocess.TimeoutExpired) as exc:
            errors.append(f"{origin} {str(exc)[:90]}")
            continue
        for path,line in leaves(item,ptr):
            field=path[len(ptr):].strip("/").split("/")[0]
            if field in HEAD:
                metadata.setdefault(field,(path,line))
                continue
            if field.endswith("_path") or field in ("file","path","url","link","license","hash","source","uid","sourceId","paper_id","availability","fulltext_available","full_text_available"):continue
            if not line.strip() or line.strip().lower() in ("none","n/a","unavailable","false","not available","缺失"):continue
            start=0
            while start<len(line):
                end=min(len(line),start+270)
                if end<len(line):
                    split=max(line.rfind(c,start+90,end) for c in ("。",". ","\n","；"))
                    if split>=0:end=split+1
                raw=line[start:end]
                if raw.strip() and (path,raw) not in dedup:
                    texts.append({"at":path,"chars":[start,end],"quote":raw})
                    dedup.add((path,raw))
                start=end
    order=("title","标题","abstract","摘要","year","年份")
    info={k:v[1] for k,v in metadata.items() if k in HEAD}
    return dict(bib=info,bib_paths={k:metadata[k][0] for k in order if k in metadata},text=texts,errors=errors)

def search_plan(case,layout):
    for source in (layout,case.get("search_protocol"),case.get("protocol"),case):
        if not isinstance(source,dict):continue
        item=source.get("search",source)
        if isinstance(item,dict) and item.get("terms") and isinstance(item["terms"],dict):
            return item["terms"],item.get("fields",["title","abstract"])
    return {},layout.get("fields",["title","abstract"])

def receive(root,w,out,case,options):
    files=inventory(root)
    question=first(case,["question","research_question","objective","task","research_questions"],"见任务说明")
    contract=case.get("output_contract",{})
    controls=clauses(case)
    layout=read(w/"layout.json") if (w/"layout.json").is_file() else {}
    if options.records:layout["records"]=options.records
    if options.sources:layout["sources"]=options.sources
    registered={"case_id":case["case_id"],"question":question,"protocol":controls,"files":files,"layout":layout.copy()}
    fingerprint=sha(compact(registered).encode())
    stampfile=w/"intake.json"
    if stampfile.exists():
        stamp=read(stampfile)
        ensure(stamp["sha256"]==fingerprint and stamp["inputs"]==registered,"原料或范围已变。请更换 work 目录重读并记录差异")
    else:
        stamp={"sha256":fingerprint,"utc":NOW(),"inputs":registered}
        write(stampfile,stamp)
    rowroute,srcroute=find_tables(root,files)
    records=options.records or layout.get("records") or rowroute or srcroute
    sources=options.sources or layout.get("sources") or srcroute
    ensure(records,"缺可辨题录表，用 --records '文件#/指针' 指定。原任务仍可直接按契约完成")
    layout["records"]=records
    if sources and sources!=records:layout["sources"]=sources
    terms,fields=search_plan(case,layout)
    layout.update(terms=terms,fields=fields)
    rows,orphan=make_rows(root,case,layout)
    bydb,hints=summary(rows)
    store={}
    lines=[f"问题 {compact(question)}",f"原契约 {compact(contract)}",f"给定规则 {compact(controls)}",
           f"题录 {records} 来源 {layout.get('sources','随题录')}，{len(rows)} 行。漏项照筛。"]
    if (root/"task.md").is_file():
        lines.insert(0,(root/"task.md").read_text("utf-8-sig")[:1600])
    if not terms:lines.append("未见结构化词组，先枚举快照；请在 notes 的 terms 写可复跑分组检索式。")
    if orphan:lines.append("未关联来源 "+compact(orphan))
    if hints:lines.append("查重线索，不能凭同名合并 "+compact(hints)[:900])
    shown={}
    for key,entry in rows.items():
        meta=entry["meta"]
        data=extract(meta,root,files)
        store[key]=dict(meta=meta,matched=entry["matched"],**data)
        bib=data["bib"]
        fields=[str(bib.get(x,"")) for x in ("year","title","abstract","doi","trial_id","study_id","version","标题","摘要")]
        previously=shown.get(meta["source_id"])
        lines.append(f"\n{key} | {meta['source_id']} | {meta['database']} | {'命中' if terms and entry['matched'] else '漏项' if terms else '枚举'} | "+" / ".join(x for x in fields if x))
        if data["errors"]:lines.append(compact(data["errors"]))
        if data["text"] and previously and data["text"]==store[previously]["text"]:
            lines.append(f"同 {previously} 的原文")
        elif data["text"]:
            for i,span in enumerate(data["text"],1):
                lines.append(f" {i} {span['at'].split('/')[-1]} {span['quote']}")
            shown[meta["source_id"]]=key
        else:lines.append(" 无正文片段。请核附件和可得性。")
    mem=dict(stamp=fingerprint,utc=stamp["utc"],layout=layout,search=bydb,orphan=orphan,rows=store)
    write(w/"spans.json",mem)
    write(w/"index.sha256",sha(compact(mem).encode()),True)
    rendered="\n".join(lines)
    write(w/"read.txt",rendered,True)
    if not (out/"result.json").exists():
        write(out/"result.json",dict(case_id=case["case_id"],status="partial",protocol={"question":question,"registered":stamp["utc"]},
            flow={"records":len(rows)},screening=[],evidence=[],quality=[],synthesis={},uncertainty=["已登记材料，待逐篇筛选与综合。"],changes=[]))
    print(rendered[:21000])
    if len(rendered)>21000:print("内容过长。务必续读 work/read.txt。")
    print(HOW)

def cited(row,sel):
    if isinstance(sel,(int,str)):sel=[sel]
    ensure(isinstance(sel,list) and sel,"需提供当前主报告的片段号")
    spans=[]
    for v in sel:
        if isinstance(v,int) or str(v).isdigit():
            n=int(v)
            ensure(0<n<=len(row["text"]),f"没有片段 {v}")
            span=row["text"][n-1]
        else:
            ensure(isinstance(v,str) and v.strip(),"需提供片段号或原句")
            candidates=[x for x in row["text"] if v in x["quote"]]
            ensure(len(candidates)==1,"短引在本条原文未唯一命中，请改用序号")
            base=candidates[0]
            start=base["chars"][0]+base["quote"].index(v)
            span=dict(at=base["at"],chars=[start,start+len(v)],quote=v)
        if span not in spans:spans.append(span)
    return spans

def grade(reason):
    marks=reason[:3].upper()
    ensure(len(marks)==3 and set(marks)<=set("LUH") and reason[3:].strip(),"质量须依次给三字符和依据")
    return {"domains":marks,"basis":reason[3:].strip(),"use":"sensitivity" if "H" in marks else "caution" if "U" in marks else "primary"}

def unpack_notes(raw,book):
    """Accept an unambiguous ID inside prose. Keep unstructured decisions usable as partial."""
    issues=[]
    entries=raw.get("rows",{})
    if not isinstance(entries,dict):return raw
    rows=book["rows"]
    for k,v in entries.items():
        if k not in rows or not isinstance(v,list) or len(v)<2 or not isinstance(v[0],str):continue
        code=v[0].partition(":")[0]
        if code in ("D","V") and isinstance(v[-1],str) and v[-1] not in entries:
            targets=[s for s in entries if s!=k and re.search(r"(?<![A-Za-z0-9_])"+re.escape(s)+r"(?![A-Za-z0-9_])",v[-1])]
            if len(targets)==1:v[-1]=targets[0]
        # Only when there is exactly one source span and no explicit numeric selector.
        one=len(rows[k]["text"])==1
        if code=="V" and one and len(v)>=3 and isinstance(v[2],str) and v[2] in entries and v[-1]==v[2]:
            entries[k]=[v[0],v[1],1,v[2]]
            issues.append(k+" 已按唯一原文关联主报告，须复核版本依据。")
        if code=="I" and len(v) in (2,3,4) and one:
            if len(v)>2 and (isinstance(v[2],(int,list)) or str(v[2]).isdigit()) and v[2] not in (1,[1],"1"):
                continue
            details=" ".join(str(x) for x in v[1:])
            entries[k]=[v[0],details,1,"?待核/"+k,"UUU 原笔记未分维，须复核。"]
            issues.append(k+" 仅能定位唯一正文段。请按 I 五项格式补可比层、方向和分维依据。")
        elif code=="F" and one and (len(v)==2 or (len(v)>3 and not str(v[2]).isdigit() and isinstance(v[2],str))):
            entries[k]=[v[0],v[1],1]
            issues.append(k+" 复筛依据仅能定位唯一正文段，需确认片段号。")
    if issues:
        raw["status"]="partial"
        raw["limits"]=(raw.get("limits",[]) if isinstance(raw.get("limits"),list) else [str(raw.get("limits"))])+issues
        print("已保留主判断但格式需修订。",*issues,HOW,sep="\n")
    return raw

def group_rows(items):
    bucket=collections.defaultdict(list)
    for r in items:bucket[r["group"]].append(r)
    def compare(group):
        by={d:[r["record_id"] for r in group if r["direction"]==d] for d in "+-0?"}
        return {k:v for k,v in by.items() if v},bool(by["+"] and by["-"])
    groups=[]
    for key,g in bucket.items():
        signs,mixed=compare(g)
        remaining=[v for v in g if v["quality"]["use"]!="sensitivity"]
        after,mixed_after=compare(remaining)
        summary="方向相反" if mixed else "单项，不能判断一致性" if len(g)==1 else "存在未定或零差" if "?" in signs or "0" in signs else "观测同向"
        if not remaining: impact="无剩余证据"
        elif mixed and not mixed_after:impact="方向冲突消失，不能由此确认效应"
        elif mixed_after:impact="方向冲突仍在"
        elif len(remaining)==1:impact="只剩一项"
        else:impact="未见方向反转"
        groups.append(dict(group=key,by_direction=signs,pattern=summary,without_H=after,impact=impact))
    return groups

def stratum(label):
    """Discard only an explicitly labelled numerical result after the group delimiter."""
    parts=re.split(r"[:：]",label.strip(),maxsplit=1)
    if len(parts)==2 and parts[0].strip() and re.match(
        r"(?i)^\s*(?:改善(?:量)?|效应(?:量)?|差值|净变化|变化量|增量|.{1,14}减.{1,14}为|difference|effect|change|delta)\s*[=为]?\s*[+−-]?\d",
        parts[1]):
        return parts[0].strip()
    return label.strip()

def link_text(row,reason):
    paths=row["bib_paths"]
    if row["bib"].get("year") and row["bib"]["year"] in reason and "year" in paths:return paths["year"]
    return first(paths,["abstract","摘要","title","标题","year"],row["meta"]["row"])

def build(root,w,out,case,notes):
    stamp=read(w/"intake.json")
    book=read(w/"spans.json")
    ensure(inventory(root)==stamp["inputs"]["files"] and stamp["sha256"]==book["stamp"]==sha(compact(stamp["inputs"]).encode()),"材料有变化，原结果保留，另建工作目录重新读取")
    ensure((w/"index.sha256").read_text("utf8").strip()==sha(compact(book).encode()),"索引被修改，须从原输入重新生成")
    notes=unpack_notes(notes,book)
    entries=notes["rows"]
    rows=book["rows"]
    ensure(entries.keys()==rows.keys(),f"行键差异 {sorted(entries.keys()^rows.keys())[:18]}")
    layout=book["layout"].copy()
    origin="登记时快照检索"
    if notes.get("terms"):
        layout["terms"]=notes["terms"]
        layout["fields"]=notes.get("fields",layout["fields"])
        origin="阅读后补检，未据此改纳排"
    if not layout["terms"]:origin="枚举给定快照，未提供词组"
    candidates,missing=make_rows(root,case,layout)
    bydb,_=summary(candidates)
    expr=" AND ".join("("+" OR ".join(compact(w) for w in words)+")" for words in layout["terms"].values()) or "*"
    protocol=dict(question=stamp["inputs"]["question"],preset=stamp["inputs"]["protocol"],registered_utc=stamp["utc"],
        input_sha256=stamp["sha256"],reviewer=notes.get("reviewer","Agent 单人复核"),version=notes.get("version","1"),
        search=dict(query=expr,fields=layout["fields"],scope=origin,databases=bydb,unlinked=missing,
                    executed_utc=stamp["utc"] if origin.startswith("登记") else NOW()),
        scale="依次为设计可比性、测量与缺失、精度报告。L有依据，U不明，H有重大局限仅敏感性。",
        scope_note=notes.get("scope","限给定材料；未查外库"))
    prespecified={k:layout[k] for k in ("scope","rules","synthesis","version","priority") if k in layout}
    if prespecified:protocol["prespecified"]=prespecified
    if notes.get("rules"):protocol["supplement"]=notes["rules"]
    if notes.get("search"):protocol["other_search"]=notes["search"]
    counts=collections.Counter()
    results=[]
    used={}
    include=[]
    identity={}
    for key,r in rows.items():
        try:
            v=entries[key]
            ensure(isinstance(v,list) and len(v)>=2 and v[1], "缺判定与理由")
            action,_,rule=v[0].partition(":")
            ensure(action in ("I","F","T","U","P","D","V"),"未知判定")
            m=r["meta"]
            source=m["source_id"]
            trial=first(r["bib"],["trial_id","study_id"],"")
            outrow=dict(record_id=key,source_id=source,database=m["database"],title=m.get("title"),
                        row=m["row"],title_basis=link_text(r,v[1]),
                        title_screen="duplicate" if action=="D" else "exclude" if action=="T" else "advance",
                        full_screen=dict(I="include",V="companion",T="not_reached",D="not_reached",P="unclear",F="exclude",U="unavailable")[action],
                        rule=rule or action,why=v[1])
            if key!=m["record_id"]:outrow["original_record_id"]=m["record_id"]
            for field in ("year","doi","pmid","version","source"):
                if m.get(field):outrow[field]=m[field]
            if trial:outrow["study"]=trial
            if action in ("D","V"):
                target=v[-1]
                ensure(target in entries and target!=key,"找不到保留行")
                dest=entries[target][0].split(":")[0]
                ensure(dest!="D" and (action!="V" or dest=="I"),"指向无效行")
                other=rows[target]
                for k in ("trial_id","study_id"):
                    a,b=r["bib"].get(k),other["bib"].get(k)
                    ensure(not a or not b or a==b,"不同试验号不能合并")
                if action=="D":
                    ensure(source==other["meta"]["source_id"] or
                           any(m.get(x) and m[x]==other["meta"].get(x) for x in ["doi","pmid"]) or
                           notes.get("duplicate_basis",{}).get(key),"同名不足以去重，请核对或提供 duplicate_basis")
                    outrow["duplicate_of"]=target
                else:outrow["primary"]=target
            if action in ("I","F","V"):
                outrow["quotes"]=cited(r,v[2])
                for span in outrow["quotes"]:
                    _,raw=locate(root,span["at"])
                    text=raw if isinstance(raw,str) else compact(raw)
                    ensure(text[slice(*span["chars"])]==span["quote"],"原件与短引不符")
            if action=="I":
                ensure(len(v)==5,"I 需理由、证据序号、方向及条件、质量")
                signed=v[3].strip().replace("−","-")
                ensure(signed[:1] in ("+","-","0","?") and signed[1:].strip(),"请用方向符号开头，后接条件层")
                for k,code in [("source",source),("study",trial),("doi",m.get("doi")),("pmid",m.get("pmid"))]:
                    if not code or str(code).lower() in ("unknown","na","n/a","未报告","-"):continue
                    val=(k,normalize(str(code)))
                    ensure(val not in identity, f"与 {identity.get(val)} 共用 {k}，请查重或按同研究多报告处理")
                    identity[val]=key
                outrow.update(group=stratum(signed[1:]),direction=signed[0],quality=grade(v[4]))
                include.append(outrow)
                used[key]=outrow
            counts[action]+=1
            results.append(outrow)
        except (ValueError,IndexError,TypeError,AttributeError) as e:
            raise ValueError(f"{key} {e}") from e
    flow=dict(records=len(rows),sources=len({r["source_id"] for r in results}),duplicates=counts["D"],
        title_excluded=counts["T"],sought=len(rows)-counts["T"]-counts["D"],unavailable=counts["U"],
        full_excluded=counts["F"],pending=counts["P"],companions=counts["V"],included=len(used),
        included_keys=list(used),recovered=[k for k in used if not candidates[k]["matched"]])
    ensure(notes.get("take") and notes.get("limits"),"需写成可用结论及不确定性")
    for key in notes.get("evidence_keys",[]):
        ensure(key in used,f"{key} 未纳入，不能作为效应证据")
    synthesis=dict(answer=notes["take"],strata=group_rows(include))
    result=dict(case_id=case["case_id"],status=notes.get("status","complete"),protocol=protocol,flow=flow,
                synthesis=synthesis,evidence_matrix=results,uncertainty=notes["limits"],changes=notes.get("changes",[]))
    write(w/"review.json",result)
    final=project(result,notes,case)
    defects=contract_errors(final,case)
    if defects:
        path=out/"result.json"
        if not path.exists() or read(path).get("status")=="partial":
            write(path,dict(result,status="partial",unresolved_mapping=defects[:15]))
        raise ValueError("已保留综述底稿 work/review.json，请映射缺项："+compact(defects[:15]))
    if notes.get("status")=="partial" and (out/"result.json").exists() and read(out/"result.json").get("status") in ("complete","completed","ok","done"):
        print("修订稿未完成，保留已交付版本；新增判断见 work/review.json")
        return
    write(out/"result.json",final)
    confirm=read(out/"result.json")
    ensure(confirm==final,"回读不一致")
    print(compact({"case_id":case["case_id"],"flow":flow,"strata":synthesis["strata"],"keys":list(final)})[:3100])

def project(result,notes,case):
    spec=case.get("output_contract",{})
    props=spec.get("properties",spec.get("fields",spec)) if isinstance(spec,dict) else {}
    names=spec.get("required",spec.get("required_fields",props)) if isinstance(spec,dict) else spec
    if not isinstance(names,(dict,list)):names=[]
    keys={v if isinstance(v,str) else v.get("name",v.get("field")) for v in names if isinstance(v,(str,dict))}
    def kind(k):
        x=props.get(k) if isinstance(props,dict) else None
        return x.get("type") if isinstance(x,dict) else x
    core=result.copy()
    aliases={"synthesis":["research_product","research_output","main_result","review","conclusion"],
             "changes":["change_records","change_log"],"uncertainty":["uncertainties","limitations"],
             "protocol":["search_protocol"],"status":["run_status"]}
    for key,options in aliases.items():
        alias=next((n for n in options if n in keys),None)
        if not alias:continue
        if key not in keys:core.pop(key,None)
        core[alias]=result[key]
        if key=="synthesis":
            if kind(alias) in ("string","str"):core[alias]=result[key]["answer"]
            else:
                core[alias]=result[key].copy()
                for add in ("flow","protocol"):
                    if add not in keys and add not in notes.get("extra",{}):
                        core[alias][add]=core.pop(add,result[add])
    rows=result["evidence_matrix"]
    if "sources" in keys:core["sources"]=[{f:r[f] for f in ("record_id","source_id","row","source") if f in r} for r in rows]
    if keys.intersection({"screening","evidence","quality"}) and "evidence_matrix" not in keys:
        core.pop("evidence_matrix")
        core["screening"]=[]
        core["quality"]=[]
        core["evidence"]=[]
        for row in rows:
            r=row.copy()
            if r["full_screen"]=="include":
                core["quality"].append({"record_id":r["record_id"],**r.pop("quality")})
                core["evidence"].append({"record_id":r["record_id"],"source_id":r["source_id"],"study":r.get("study",r["source_id"]),
                   **{f:r.pop(f) for f in ("quotes","group","direction","why")}})
                r["why"]="见 evidence 同键研究的事实与纳入依据"
            core["screening"].append(r)
    if "map" in notes:
        core={"case_id":case["case_id"],**{k:at(result,p) for k,p in notes["map"].items()}}
    if isinstance(spec,dict) and spec.get("additionalProperties") is False and isinstance(props,dict):
        core={k:v for k,v in core.items() if k in props or k=="case_id"}
    ensure(not core.keys()&notes.get("extra",{}).keys(),"extra 不能覆盖已生成字段，请显式 map")
    core.update(notes.get("extra",{}))
    return core

def main():
    arg=argparse.ArgumentParser(description=__doc__)
    arg.add_argument("input",nargs="?",type=Path,default=Path("/input"))
    arg.add_argument("work",nargs="?",type=Path,default=Path("/app/work"))
    arg.add_argument("output",nargs="?",type=Path,default=Path("/app/output"))
    arg.add_argument("--records")
    arg.add_argument("--sources")
    arg.add_argument("--notes",type=Path)
    args=arg.parse_args()
    root,w,out=(p.resolve() for p in (args.input,args.work,args.output))
    ensure(len({root,w,out})==3 and root not in w.parents and root not in out.parents,"请隔离输入与工作、输出目录")
    case=document(root,"case.json")
    if args.notes:build(root,w,out,case,read(args.notes))
    else:receive(root,w,out,case,args)

if __name__=="__main__":
    try:main()
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,OSError) as exc:
        print(f"{type(exc).__name__}: {exc}",HOW,sep="\n",file=sys.stderr)
        raise SystemExit(2)
