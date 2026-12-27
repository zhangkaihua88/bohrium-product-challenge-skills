"""Assemble a compact result from a verified reading ledger and human-reviewed answers."""
import argparse
import copy
import json
import sqlite3
import sys
from pathlib import Path
from contextlib import closing

from ledger import load,sha,verify,brief,keys_for,contract_check,build,handover,dump,js
from lookup import connect,norm,lookup
from lookup import whole_number_boundaries

def evidence(db,request,lines=None):
    """Return original line, never a target guessed from a question or a supplied answer."""
    if isinstance(request,str):
        # Paths may contain '#', so split at the last separator.
        raw,where=request.rsplit("#",1)
        loc=where.split("/")
        request=dict(path=raw,line=int(loc[-1]),page=int(loc[0]) if len(loc)==2 else None)
    target=request["path"]
    rows=[]
    if lines is None:
        lines={}
        for raw, in db.execute("select payload from records where kind='passage' and review=0"):
            row=json.loads(raw)
            lines.setdefault((row["path"],row["line"]),[]).append(row)
    for row in lines.get((target,request["line"]),[]):
        if row["path"]!=target or row["line"]!=request["line"]:continue
        if request.get("page") is not None and request["page"]!=row["page"]:continue
        if request.get("version") is not None and str(request["version"])!=row["version"]:continue
        if request.get("quote"):
            q=request["quote"]
            i=row["text"].find(q)
            if i<0 or not whole_number_boundaries(row["text"],i,i+len(q)):continue
        rows.append(row)
    if len(rows)!=1:raise ValueError("ambiguous, inaccessible or missing line, give page or precise quote: "+str(request))
    r=rows[0]
    out={k:r[k] for k in ("path","doc_id","version","status","page","line") if r.get(k) not in ("",None)}
    requested=request.get("quote")
    quote=requested or r["text"][:126]
    start=r["start"]+r["text"].index(quote)
    out.update(quote=quote,start=start,end=start+len(quote))
    if not requested and len(r["text"])>len(quote):out["clipped"]=True
    if requested and r["text"].count(quote)>1:raise ValueError("repeated fragment; give enough context or cite the whole line")
    return out

def bind(db,refs,lines=None):
    """Retain the user's role for each line. Don't infer contradiction from different numbers."""
    groups=refs if isinstance(refs,dict) else {"":refs}
    result=[]
    for use,items in groups.items():
        for ref in items if isinstance(items,list) else [items]:
            item=evidence(db,ref,lines)
            if use:item["use"]=use
            result.append(item)
    return result

def readers(book,refs):
    """Join a note only to reader marks that overlap the actual cited characters."""
    documents={d["path"]:d for d in book["inventory"]}
    found=[]
    for card in book["cards"]:
        if card["state"]!="anchored" or card["type"]=="agent_excerpt":continue
        for ref in refs:
            d=documents[ref["path"]]
            if not (d["path"]==card["path"] or (d["doc_id"] and d["version"] and
                    (d["doc_id"],d["version"],d["sha256"])==(card["doc_id"],card["version"],card["sha256"]))):continue
            if any(a.get("page")==ref.get("page") and a["start"]<ref["end"] and a["end"]>ref["start"] for a in card["anchors"]):
                found.append({k:card[k] for k in ("id","mark_id","path","author","comment","tags")})
                break
    return found

def notebook(rows,unresolved):
    md=["# 阅读交接",""]
    safe=lambda t:str(t).replace("\n"," ").replace("<","&lt;").replace(">","&gt;").replace("[",r"\[").replace("]",r"\]")
    for row in rows:
        md+=["## "+safe(row["question"]),"",safe(row["text"]),""]
        if row["review"]:md+=["缺少已核对的来源，暂不用于论证。",""]
        for e in row["evidence"]:
            loc=(str(e["page"])+" 页 " if "page" in e else "")+str(e["line"])+" 行"
            labels={"current":"现行","alias":"副本","obsolete":"历史","superseded":"已替换"}
            state=e.get("status")
            label=("现行同版副本 → "+e["current_copy"]) if e.get("current_copy") else labels.get(state,state)
            status=" · ".join(str(k) for k in (e.get("use"),("版次 "+e["version"]) if e.get("version") else None,label) if k)
            md.append("- "+safe(e["path"])+" "+loc+"  "+safe(status)+"  「"+safe(e["quote"])+"」")
        for c in row["reader_comments"]:
            if c.get("comment"):md.append("\n> 读者 "+safe(c.get("author") or "未署名")+"（"+safe(c["mark_id"])+"）  "+safe(c["comment"]))
        md.append("")
    if unresolved:
        md.extend(["## 暂缓引用",""])
        for c in unresolved:
            md.append(f'- {safe(c["mark_id"])} · {safe(c["path"])} · {safe(c["state"])}')
    return "\n".join(md)

def index_answers(work,book,case,answers):
    """Extend the private staging db before handing a copy to the recipient."""
    questions={q["id"]:q.get("question") or q.get("text") for q in case.get("questions",[]) if isinstance(q,dict) and "id" in q}
    db=work/"index.sqlite"
    rows=[]
    inventory={d["path"]:d for d in book["inventory"]}
    with closing(sqlite3.connect(db)) as c:
        grams=c.execute("SELECT 1 FROM sqlite_master WHERE name='grams'").fetchone()
        lines={}
        for raw, in c.execute("select payload from records where kind='passage' and review=0"):
            r=json.loads(raw)
            lines.setdefault((r["path"],r["line"]),[]).append(r)
        for a in answers:
            if not isinstance(a,dict) or "id" not in a or "_refs" not in a:continue
            refs=a["evidence"]=bind(c,a.pop("_refs"),lines)
            for ref in refs:
                d=inventory[ref["path"]]
                for key in ("current_copy","current_uncertain"):
                    if d.get(key):ref[key]=d[key]
            q=a["id"]
            if not a.get("answer"):raise ValueError("missing answer for "+str(q))
            comments=readers(book,refs)
            row=dict(kind="note",id="note:"+str(q),answer_id=q,question=questions.get(q) or a.get("question") or str(q),
                     text=a["answer"],evidence=refs,reader_comments=comments,review=not bool(refs),
                     author=[m["author"] for m in comments if m.get("author")],
                     tags=a.get("tags",[])+[t for m in comments for t in m.get("tags",[])])
            rows.append(row)
            if not refs:
                book["status"]="partial"
                book["issues"].append(dict(path=str(q),issue="no supporting references",recovery="补充授权原件或保留未确定说明"))
            search=norm(" ".join(str(item) for item in (q,row["question"],row["text"],row["author"],row["tags"],
                        *[e["quote"] for e in refs],*[m.get("comment") or "" for m in comments])))
            cur=c.execute("INSERT INTO records(kind,doc,version,review,search,payload) VALUES('note','','',?,?,?)",
                          (int(row["review"]),search,js(row)))
            if grams:c.execute("INSERT INTO grams(rowid,search) VALUES(?,?)",(cur.lastrowid,search))
        c.commit()
    if rows:
        book["index"]["sha256"]=sha(db.read_bytes())
        book["index"]["rows"]["note"]=len(rows)
        book["operations"]=[dict(action="build_index",**book["index"]) if o["action"]=="build_index" else o for o in book["operations"]]
        dump(work/"ledger.json",book)
    return rows

def quick(root,reply,output,restore=False,notes=False,plan=None):
    work=reply.parent/"book"
    library=output/"book"
    root=root.resolve()
    if output.resolve().is_relative_to(root) or work.resolve().is_relative_to(root):raise ValueError("keep input read-only")
    if (output/"result.json").exists() or library.exists():raise ValueError("choose a fresh output directory")
    extra=load(reply)
    rules=load(plan) if plan else {}
    book=build(root,work,rules,restore=restore)
    case=load(root/"case.json")
    rows=index_answers(work,book,case,extra.pop("_notes",None) or extra.get("answers",[]))
    dump(work/"brief.json",brief(book))
    handover(work,library,book)
    if rows:
        for row in rows:
            matches=lookup(library/"index.sqlite",row["question"],kind="note",include_review=True,limit=len(rows))
            if not any(h["answer_id"]==row["answer_id"] and h["evidence"]==row["evidence"] for h in matches["hits"]):
                raise ValueError("note failed handover lookup: "+str(row["answer_id"]))
        if notes:(library/"notes.md").write_text(notebook(rows,[c for c in book["cards"] if c["state"]!="anchored"]),"utf8")
    searches=rules.get("queries",[]) or case.get("searches",[])
    results=[]
    for number,item in enumerate(searches if isinstance(searches,list) else []):
        if isinstance(item,str):item={"query":item}
        if not isinstance(item,dict) or not item.get("query"):continue
        opts={k:v for k,v in item.items() if k in ("query","tag","doc","version","source","author","since","until","kind","current","include_review","any_term","limit")}
        opts["id"]=item.get("id",number+1)
        result=lookup(library/"index.sqlite",**{k:v for k,v in opts.items() if k!="id"})
        results.append(dict(id=opts["id"],filters=opts,**result))
    if results:dump(work/"hits.json",results)
    finish(work,root,output/"result.json",extra,library,rows)
    result=load(output/"result.json")
    print(js(dict(case_id=result["case_id"],status=result.get("status"),written="result.json",
        recovered=[d["output"] for d in book["inventory"] if d.get("recovered_from") and d.get("output")],
        readback=[dict(id=n["answer_id"],quotes=len(n["evidence"]),readers=[m["mark_id"] for m in n["reader_comments"]],
                       review=n["review"]) for n in rows],
        handover=["book/"+p.relative_to(library).as_posix() for p in library.rglob("*") if p.is_file()])))

def finish(work,root,output,extra,library=None,rows=None):
    if output.exists():raise ValueError("choose a new result path to preserve the previous version")
    if output.resolve().is_relative_to(root.resolve()):raise ValueError("output cannot be in input")
    if library and not library.resolve().is_relative_to(output.parent.resolve()):
        raise ValueError("handover folder must belong to the output tree")
    if not verify(work,root,handover_dir=library):raise ValueError("source or handover validation failed")
    case=load(root/"case.json")
    book=load(work/"ledger.json")
    report=brief(book)
    if report["case_id"]!=case.get("case_id"):raise ValueError("case changed")
    if not isinstance(extra,dict):raise ValueError("reply must be a JSON object")
    export=library or work
    operations=report["operations"]
    handover={"limitations":"持疑卡片只作复核。查询结果须回原处，别名和恢复件不算独立证据。"}
    if library:
        folder=library.resolve().relative_to(output.parent.resolve()).as_posix()
        assets=[{"path":folder+"/"+name,"sha256":sha((library/name).read_bytes())} for name in ("lookup.py","index.sqlite")]
        for row in report["inventory"]:
            if row.get("output"):
                row["output"]=folder+"/"+row["output"]
                assets.append({"path":row["output"],"sha256":row["sha256"]})
        for op in operations:
            if op.get("target"):op["target"]=folder+"/"+op["target"]
            if op.get("file"):op["file"]=folder+"/"+op["file"]
        handover.update(files=assets,query=f'python -B -X utf8 "{folder}/lookup.py" "词" --short',
                        filters="--current 查登记现行，移除后 --version 指定历史版本，--include-review 含待核")
        if rows:
            if (library/"notes.md").is_file():assets.append(dict(path=folder+"/notes.md",sha256=sha((library/"notes.md").read_bytes())))
            handover["notes"]="--kind note 按问题或关键词查结论、证据及原读者意见。版本筛选保留对照上下文。"
            operations.append(dict(action="note_readback",question_ids=[n["answer_id"] for n in rows]))
            for row in rows:
                report["cards"].append(dict(id=row["id"],type="question_note",answer_id=row["answer_id"],
                    question=row["question"],note=row["text"],state="review" if row["review"] else "linked",
                    evidence_count=len(row["evidence"]),reader_mark_ids=[m["mark_id"] for m in row["reader_comments"]]))
                for m in row["reader_comments"]:
                    report["edges"].append(dict(type="overlap",left=row["id"],right=m["id"],basis="同一版引文与标记区间重合，评论仅代表读者。"))
        operations.append(dict(action="verify_handover",verified_files=len(assets),method="SHA-256 readback"))
    if (work/"hits.json").exists():
        hits=load(work/"hits.json")
        runs=[]
        for h in hits:
            runs.append({"id":h.get("id"),"terms":h.get("filters"),"total":h["total"],
                        "sample":[[row.get("path",row.get("answer_id")),row.get("mark_id",row.get("line"))] for row in h["hits"][:2]]})
        operations.append(dict(action="queries",runs=runs))
        handover["replay_queries"]="保存 queries 操作各 terms 为 JSON 数组，用 lookup.py --batch 该文件 --short"
    operations.append(dict(action="extraction",version=book["version"],implementation=book["implementation"],
                           flags=book["options"],plan_sha256=book["plan_sha256"],inputs=[
                               {k:x[k] for k in ("path","role","sha256","imported","state") if k in x} for x in book["inputs"] if x.get("role")]))
    for issue in book["issues"]:operations.append(dict(action="review",**issue))
    supplied=copy.deepcopy(extra)
    names=supplied.pop("_map",{})
    answers=supplied.get("answers",[])
    if isinstance(answers,list):
        with closing(connect(export/"index.sqlite")) as c:
            for item in answers:
                if isinstance(item,dict) and "_refs" in item:
                    item["evidence"]=bind(c,item.pop("_refs"))
        questions=case.get("questions",[])
        if questions and all(isinstance(q,dict) and "id" in q for q in questions) and (
                "answers" in keys_for(case) or "answers" in supplied):
            ids=[q["id"] for q in questions]
            given=[a["id"] for a in answers if isinstance(a,dict) and "id" in a]
            if len(given)!=len(ids) or set(given)!=set(ids):raise ValueError("answer IDs differ from question IDs")
    report.update(handover=handover,directories=book["directories"])
    if isinstance(supplied.get("handover"),dict):supplied["handover"]={**handover,**supplied["handover"]}
    result={"case_id":case["case_id"]}
    for name in keys_for(case):
        key=names.get(name,name)
        if key in report:result[name]=report[key]
    if not keys_for(case):
        result.update({k:report[k] for k in ("inventory","cards","edges","operations","handover","status")})
    result.update(supplied)
    errors=contract_check(case,result)
    if errors:raise ValueError(errors)
    text=json.dumps(result,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open("x",encoding="utf8") as f:f.write(text+"\n")
    if load(output)!=result:raise ValueError("write verification failed")
    print(json.dumps(dict(written=output.name,bytes=output.stat().st_size,keys=list(result),
        markers=len(report["cards"]),review_count=len(book["issues"])),ensure_ascii=False))

if __name__=="__main__":
    if len(sys.argv)>1 and sys.argv[1]=="read":
        p=argparse.ArgumentParser(description="Make a searchable question notebook and source ledger.")
        p.add_argument("root",type=Path);p.add_argument("reply",type=Path);p.add_argument("output",type=Path)
        p.add_argument("--restore",action="store_true");p.add_argument("--notes",action="store_true");p.add_argument("--plan",type=Path)
        quick(**vars(p.parse_args(sys.argv[2:])))
        raise SystemExit(0)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("book",type=Path)
    p.add_argument("root",type=Path)
    p.add_argument("reply",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--handover",type=Path)
    args=p.parse_args()
    finish(args.book,args.root,args.output,load(args.reply),args.handover)

