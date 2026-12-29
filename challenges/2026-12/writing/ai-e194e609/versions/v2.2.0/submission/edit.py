"""Read, draft, verify, then emit a single case without changing the source."""
from pathlib import Path
from datetime import datetime, timezone
from hashlib import sha256
from collections import Counter
from zipfile import BadZipFile
from xml.etree.ElementTree import ParseError
import argparse
import json
import os
import re
import sys
import tempfile
import platform

from audit import evaluate
from word import commission, table_locks, scope_edits, read_doc, suggest, strip_id, marker_info, row_refs, from_comment_locks, ID

ROOT=Path(__file__).resolve().parent
VERSION="2.2.0"

def need(ok,msg):
    if not ok:raise ValueError(msg)

def unique(pairs):
    d={}
    for k,v in pairs:
        need(k not in d,"duplicate JSON key "+k)
        d[k]=v
    return d

def read(p):
    return json.loads(Path(p).read_text("utf-8-sig"),object_pairs_hook=unique)

def dump(p,data):
    s=json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n"
    p.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.NamedTemporaryFile("w",dir=p.parent,encoding="utf-8",delete=False) as f:
        f.write(s)
    tmp=Path(f.name)
    try:
        need(read(tmp)==data,"output roundtrip failed")
        os.replace(tmp,p)
    finally:tmp.unlink(missing_ok=True)

def hash_file(p):
    h=sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(65536),b""):h.update(b)
    return h.hexdigest()

def source_file(path,expected,roots):
    checked=[]
    seen=set()
    def paths():
        yield path
        for root in roots:
            if root.is_file():yield root
            else:
                for p in sorted(root.rglob("*")):
                    if p.suffix.lower()==".docx" and not p.name.startswith("~$"):
                        if expected or p.name==path.name:yield p
    for f in paths():
        if not f.is_file() or f.is_symlink() or f.resolve() in seen:continue
        seen.add(f.resolve())
        sha=hash_file(f)
        if not expected or sha==expected:return f.resolve(),sha,checked
        if f.name==path.name or f==path:checked.append(dict(name=f.name,actual_sha256=sha))
    return None,None,checked

def load(args):
    inp=args.input.resolve()
    if inp.is_dir():
        args.find.append(inp)
        files=[p for p in inp.rglob("input.json") if p.is_file() and not p.is_symlink()]
        if args.case:files=[p for p in files if read(p).get("case_id")==args.case]
        need(len(files)==1,"给出本案 input.json 或 --case，候选为 "+str([str(f.relative_to(inp)) for f in files]))
        inp=files[0]
    config=read(args.config) if args.config else {}
    task=read(inp) if inp.suffix.lower()==".json" else {}
    case=task.get("case_id") or args.case
    need(not args.case or args.case==case,"case does not match input")
    need(case and isinstance(case,str),"provide input.json or --case ID with DOCX")
    fixed=read(ROOT/"profiles.json").get(case,{})
    material=task.get("material",{})
    expected=material.get("sha256") or fixed.get("sha256")
    if fixed:need(expected==fixed["sha256"],"input hash disagrees with published version")
    path=inp if not task else inp.parent/(material.get("path") or material["filename"])
    cfg=dict(language="auto",genre="",count=8,locks={},allow_keep=[],author="")
    cfg.update({k:v for k,v in fixed.items() if k!="sha256"})
    cfg.update(config)
    if fixed:
        need(cfg["count"]==fixed.get("count",8) and cfg["allow_keep"]==fixed.get("allow_keep",[]),"fixed case scope changed")
    need(0<cfg["count"]<100,"invalid count")
    ids=["E%02d"%n for n in range(1,cfg["count"]+1)]
    need(set(cfg["locks"])<=set(ids) and set(cfg["allow_keep"])<=set(ids),"lock/keep ID outside scope")
    instructions={}
    sources={}
    gaps=[]
    warnings=[]
    if task:
        instructions["input.json"]=json.dumps(task,ensure_ascii=False,indent=2)
        sources["input.json"]=hash_file(inp)
        for name in ("common_task","common_output"):
            if not task.get(name):continue
            p=inp.parent/task[name]
            if not p.is_file():
                p=next((r/"common"/p.name for r in args.find if (r/"common"/p.name).is_file()),p)
            if p.is_file():
                instructions[name]=p.read_text("utf-8-sig")
                sources[name]=hash_file(p)
            else:warnings.append("unavailable "+name+" "+task[name])
    raw,sha,checked=source_file(path,expected,args.find)
    doc=dict(paras=[],comments={},notes={},warnings=[])
    if raw:
        try:
            doc=read_doc(raw)
            if not doc["paras"]:gaps.append("Word 正文为空。")
        except (OSError,KeyError,ParseError,BadZipFile,ValueError,AttributeError,RuntimeError) as e:
            gaps.append("无法读取 Word / "+type(e).__name__)
    else:
        reason="Word 与冻结哈希不符" if checked else "未找到指定 Word"
        gaps.append(reason+"（"+path.name+"），无法核验委托、编号段原文、引文落点或锁定要求。需提供匹配原件后重跑。")
    warnings.extend(doc["warnings"])
    choices,candidates=suggest(doc,ids)
    meta=dict(case_id=case,input_files=sources,material=path.name,expected_sha256=expected,
              actual_name=raw.name if raw else None,actual_sha256=sha,mismatches=checked,
              config=cfg,ids=ids,gaps=gaps,warnings=warnings,skill_version=VERSION,
              python=platform.python_version(),started_utc=datetime.now(timezone.utc).isoformat())
    return dict(meta=meta,path=str(raw) if raw else "",instructions=instructions,doc=doc,candidates=candidates,
                targets=choices,brief=commission(doc))


def show(ctx):
    meta=ctx["meta"]
    doc=ctx["doc"]
    task=json.loads(ctx["instructions"].get("input.json","{}"))
    cfg=meta["config"]
    print(meta["case_id"],meta["actual_name"] or meta["material"],len(meta["ids"]),"处",cfg["genre"],cfg["language"])
    for k in ("common_task","common_output"):
        if ctx["instructions"].get(k):print(ctx["instructions"][k].strip())
    for k in ("instruction","case_specific_instruction"):
        if task.get(k):print(task[k])
    if cfg["author"]:print(cfg["author"])
    if cfg["allow_keep"]:print("可照录但要说明原因",cfg["allow_keep"])
    for x in meta["warnings"]+meta["gaps"]:print(x)
    if meta["gaps"]:return
    target={loc:i for i,loc in ctx["targets"].items() if loc}
    print("── 委托及原文，按原件顺序。箭头标出对应正文。")
    for p in doc["paras"]:
        i=target.get(p["loc"],"")
        print(("→"+i+" " if i else "")+p["loc"]+" "+p["cell"],p["text"])
        if p["highlights"]:print("   黄标",*[a["quote"] for a in p["highlights"]],sep=" / ")
        if p["special"]:print("   格式需复核",p["special"])
        for c in p["comments"]:print("   批注",c["id"],"「"+c["quote"]+"」",c["note"])
        if i and cfg["locks"].get(i):print("   逐字保留",cfg["locks"][i])
    for k,v in doc["notes"].items():print(k,v)
    seen={c["id"] for p in doc["paras"] for c in p["comments"]}
    for k,v in doc["comments"].items():
        if k not in seen:print("未定位批注",k,v)
    for i,loc in ctx["targets"].items():
        if not loc:print("核对",i,"候选",ctx["candidates"][i],"有明确证据可指定 loc 与 basis")
    print("── 读稿结束。直接写一份 JSON，每个编号只交 [整段正文, 本段实际改动与保真依据]。")
    print("本次编号"," ".join(meta["ids"]))
    print('另文填法 {"E01":["我只核过箱号。封条没拆。","写明核的是箱号，保留封条未拆，未推断箱内情况。"]}')

def one(ctx,i,row,used):
    if isinstance(row,list) and 2<=len(row)<=3:
        row=dict(text=row[0],check=row[1],review=row[2] if len(row)>2 else [])
    need(isinstance(row,dict),"缺定稿或本段核对")
    if row.get("skip"):raise ValueError(str(row["skip"]))
    loc=row.get("loc",ctx["targets"][i])
    need(loc and loc not in used,"请核实同号或重复段落")
    p=next((p for p in ctx["doc"]["paras"] if p["loc"]==loc),None)
    need(p,"请核实原段位置")
    choices=ctx["candidates"][i]
    source=next((x for x in choices if x["loc"]==loc),None)
    why=row.get("basis","")
    need(not ctx["targets"][i] or loc==ctx["targets"][i],"不能把已有定位换成相邻段")
    if not source:
        refs=re.findall(r"P[0-9]{4,}",why)
        need(not choices and p["highlights"] and
             any(q["loc"] in refs and i in re.findall(ID,q["text"]) for q in ctx["doc"]["paras"]),
             "需要明确指向该黄标的带编号委托段号")
    if not ctx["targets"][i]:need(why.strip(),"同号歧义需说明判读依据")
    original=strip_id(p["text"],i)
    need(original.strip(),"原段为空")
    text=row.get("text",row.get("rewrite",""))
    check=row.get("check",row.get("change",""))
    review=row.get("review",[])
    if isinstance(review,str):review=[review] if review.strip() else []
    need(isinstance(review,list) and all(isinstance(q,str) and q.strip() for q in review),"未决项请用文字")
    need(isinstance(text,str) and isinstance(check,str) and check.strip(),"填写完整成稿和具体核对说明")
    cfg=ctx["meta"]["config"]
    rules=ctx["brief"].get(i,[])
    evidence=[c["note"] for c in p["comments"]]+[r["request"] for r in rules]
    locks=list(dict.fromkeys(cfg["locks"].get(i,[])+from_comment_locks(p)+table_locks(rules,original)+row.get("locks",[])))
    scope={"rewrite":text}
    if "parts" in row:scope["parts"]=row["parts"]
    ranges=scope_edits(p,i,scope)
    text=scope["rewrite"]
    errors,alerts,merged=evaluate(original,text," ".join(evidence),locks,i in cfg["allow_keep"])
    if cfg["language"]=="en" and re.search("[a-z]",original,re.I) and not re.search("[a-z]",text,re.I):errors.append("请按原语种交英文稿")
    need(not errors," / ".join(errors))
    used.add(loc)
    proof=dict(id=i,location=loc,original=original,check=check,review=review,
               action="保留" if text==original else "改写",status="待复核" if review else "已核对")
    if row.get("extra"):proof["extra"]=row["extra"]
    src=dict(id=i,location=loc,marker=marker_info(p,i),basis=why or source["basis"],
             offset=p["text"].index(original),yellow=[q["range"] for q in p["highlights"]])
    for k,v in [("cell",p["cell"]),("verbatim",locks),("table",[r["row"] for r in rules]),
                ("instructions",evidence),("selected",ranges),("merged",merged),("format",p["special"])]:
        if v:src[k]=v
    return dict(id=i,text=text),proof,src,alerts

def compose(ctx,rows):
    meta=ctx["meta"]
    guards=list(meta["gaps"])+list(meta["warnings"])
    need(isinstance(rows,dict),"草稿应为以编号为键的对象")
    rows=rows.get("edits",rows)
    need(all(i in meta["ids"] for i in rows if re.fullmatch(ID,i)),"出现委托外编号")
    fixes=[];checks=[];records=[];used=set();warnings={}
    for i in meta["ids"]:
        try:
            if meta["gaps"]:raise ValueError(meta["gaps"][0])
            item,c,src,alerts=one(ctx,i,rows.get(i),used)
            fixes.append(item);checks.append(c);records.append(src)
            if alerts:warnings[i]=alerts
            guards+= [i+" "+q for q in c["review"]]
        except (ValueError,TypeError,AttributeError,KeyError) as ex:
            if not meta["gaps"]:guards.append(i+" "+str(ex))
            checks.append(dict(id=i,status="无法判断",review=[str(ex)]))
    status="无法判断" if not fixes else "部分完成" if guards else "成功"
    if ctx["path"]:need(hash_file(Path(ctx["path"]))==meta["actual_sha256"],"Word 原件已变更")
    proof={k:v for k,v in meta.items() if k not in ("case_id","ids","gaps","warnings") and v}
    proof.update(model=rows.get("model","运行环境未说明"),randomness=rows.get("randomness","运行环境未说明"),
                 passages=records,finished_utc=datetime.now(timezone.utc).isoformat())
    result=dict(case_id=meta["case_id"],result=dict(replacements=fixes,fidelity_checklist=checks),
                evidence=proof,status=status,uncertainties=guards)
    return result,warnings

def emit(ctx,rows,target,replace=False):
    result,warnings=compose(ctx,rows)
    if target.exists():
        prev=read(target)
        need(replace and prev.get("case_id")==result["case_id"] and
             not (prev.get("status")=="成功" and result["status"]!="成功"),
             "保留已有文件，请核对同案输出或使用新路径")
    need(target.suffix.lower()==".json" and target.name not in ("input.json","settings.json"),"需要单独的结果 JSON 路径")
    dump(target,result)
    need(read(target)==result,"结果文件回读失败")
    changes=result["result"]["replacements"]
    locs={s["location"]:r["text"] for s,r in zip(result["evidence"]["passages"],changes)}
    print("成品已回读核实五字段及内容",target,result["case_id"],result["status"],len(changes),"/",len(ctx["meta"]["ids"]))
    print("逐段成稿和原件核对表",[(x["id"],x["status"]) for x in result["result"]["fidelity_checklist"]])
    for e in result["evidence"]["passages"]:
        if e.get("merged"):print(e["id"],"已按原件的合并委托核过重报量值",e["merged"])
    for msg in result["uncertainties"]:print(msg)
    for i,alerts in warnings.items():
        print(i,"通读时留意",*[a[:84] for a in alerts[-2:]])
    print("── 回填通读")
    lines=[locs.get(p["loc"],p["text"]) for p in ctx["doc"]["paras"] if not p["cell"] or p["loc"] in locs]
    print("\n".join(lines) if sum(map(len,lines))<8000 else "\n".join(locs.values()))

def main():
    cli=argparse.ArgumentParser(description="Read one manuscript, then bind each edited paragraph to its original.")
    cli.add_argument("input",type=Path)
    cli.add_argument("draft",nargs="?",help="JSON or - for standard input")
    cli.add_argument("output",nargs="?",type=Path,default=Path("output/result.json"))
    cli.add_argument("--find",type=Path,action="append",default=[])
    cli.add_argument("--config",type=Path)
    cli.add_argument("--case")
    cli.add_argument("--replace",action="store_true")
    a=cli.parse_args()
    ctx=load(a)
    if not a.draft:
        show(ctx)
        if not ctx["meta"]["gaps"]:return
    if ctx["meta"]["gaps"]:rows={}
    elif a.draft=="-":rows=json.load(sys.stdin,object_pairs_hook=unique)
    else:
        need(Path(a.draft).resolve()!=a.output.resolve(),"草稿和结果要分开")
        rows=read(a.draft)
    emit(ctx,rows,a.output,a.replace)

if __name__=="__main__":
    try:main()
    except (OSError,ValueError,TypeError,KeyError) as error:
        sys.exit("请核查输入或草稿 "+str(error))
