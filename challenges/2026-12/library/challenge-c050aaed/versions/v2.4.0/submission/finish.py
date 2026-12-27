"""Assemble a compact result from a verified reading ledger and human-reviewed answers."""
import argparse
import copy
import json
from pathlib import Path
from contextlib import closing

from ledger import load,sha,verify,brief,keys_for,contract_check
from lookup import connect,whole_number_boundaries,overlaps

def evidence(db,request):
    """Return original line, never a target guessed from a question or a supplied answer."""
    if isinstance(request,str):
        # Paths may contain '#', so split at the last separator.
        raw,where=request.rsplit("#",1)
        loc=where.split("/")
        request=dict(path=raw,line=int(loc[-1]),page=int(loc[0]) if len(loc)==2 else None)
    target=request["path"]
    rows=[]
    for raw, in db.execute("select payload from records where kind='passage' and review=0"):
        row=json.loads(raw)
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
    out={k:r[k] for k in ("path","doc_id","version","status","current_uncertain","current_copy","page","line") if r.get(k)}
    requested=request.get("quote")
    quote=requested or r["text"][:126]
    if not requested and len(r["text"])>len(quote):
        while quote and not whole_number_boundaries(r["text"],0,len(quote)):quote=quote[:-1]
        if not quote:raise ValueError("请给出带完整数值的明确短引")
    start=r["start"]+r["text"].index(quote)
    out.update(quote=quote,start=start,end=start+len(quote))
    if not requested and len(r["text"])>len(quote):out["clipped"]=True
    return out

def finish(work,root,output,extra,library=None):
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
        operations.append(dict(action="verify_handover",verified_files=len(assets),method="SHA-256 readback"))
    if (work/"hits.json").exists():
        hits=load(work/"hits.json")
        runs=[]
        for h in hits:
            runs.append({"id":h.get("id"),"terms":h.get("filters"),"total":h["total"],
                        "sample":[[row["path"],row.get("mark_id",row.get("line"))] for row in h["hits"][:2]]})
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
        questions=case.get("questions") or []
        prompts={q["id"]:q.get("question") or q.get("text") or q.get("query") for q in questions if isinstance(q,dict) and "id" in q}
        with closing(connect(export/"index.sqlite")) as c:
            for item in answers:
                if isinstance(item,dict) and "_refs" in item:
                    prompt=prompts.get(item.get("id"))
                    if isinstance(prompt,str) and prompt:item["question"]=prompt
                    item["evidence"]=[evidence(c,r) for r in item.pop("_refs")]
                    for mark in report["cards"]:
                        if "id" in item and any(overlaps(mark,e) for e in item["evidence"]):
                            mark["note"].setdefault("answer_ids",[]).append(item["id"])
        if answers and library and "/" not in folder and output.name=="result.json" and all(
                isinstance(a,dict) and "answer" in a and "evidence" in a for a in answers):
            handover["recall"]=f'python -B -X utf8 "{folder}/lookup.py" "原问题或编号" --kind answer --short'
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
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("book",type=Path)
    p.add_argument("root",type=Path)
    p.add_argument("reply",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--handover",type=Path)
    args=p.parse_args()
    finish(args.book,args.root,args.output,load(args.reply),args.handover)

