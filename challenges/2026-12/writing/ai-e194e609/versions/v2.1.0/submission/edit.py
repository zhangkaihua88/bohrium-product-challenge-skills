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

from audit import audit, witness_merges, CIT
from align import locate,infer_method
from word import (read_doc, suggest, strip_id, marker_info, row_refs, from_comment_locks,
                  editable_ranges,scope_edits,commission,table_locks,ID)

ROOT=Path(__file__).resolve().parent
VERSION="2.1.0"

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

def render(ctx):
    lines=[json.dumps(ctx["meta"],ensure_ascii=False,indent=2)]
    for name,body in ctx["instructions"].items():lines.extend(["\n-- "+name+" --",body])
    doc=ctx["doc"]
    lines.append("\n-- Word (read only); offsets [start,end) --")
    for p in doc["paras"]:
        info=" ".join(x for x in (p["loc"],p["cell"],p["style"],",".join(p["special"])) if x)
        lines.append(info+" | "+p["text"])
        for h in p["highlights"]:
            lines.append("  yellow "+str(h["range"])+" "+h["quote"])
        for c in p["comments"]:
            lines.append("  comment "+c["id"]+" "+str(c["range"])+" «"+c["quote"]+"» "+c["note"])
        if p["formatting"] and p["special"]:
            lines.append("  run styles "+json.dumps(p["formatting"],ensure_ascii=False))
        for term in from_comment_locks(p):lines.append("  verbatim "+term)
    for k,v in doc["notes"].items():lines.append(k+" "+v)
    for i,note in doc["comments"].items():
        if not any(c["id"]==i for p in doc["paras"] for c in p["comments"]):
            lines.append("unanchored comment "+i+" "+note)
    lines.append("\n-- Check target candidates against the brief --")
    grouped={}
    for p in doc["paras"]:
        if p["cell"]:grouped.setdefault(p["cell"].rsplit("C",1)[0],[]).append(p)
    for i,c in ctx["candidates"].items():
        lines.append(i+" "+json.dumps(c,ensure_ascii=False))
        for row,ps in grouped.items():
            joined=" / ".join(p["loc"]+" "+p["text"] for p in ps)
            if i in row_refs(joined):lines.append("  cross-check "+row+" "+joined)
        for entry in commission(doc).get(i,[]):
            for lock in entry["locks"]:lines.append("  table verbatim "+lock["source"]+" "+lock["text"])
        for x in c:
            p=next(p for p in doc["paras"] if p["loc"]==x["loc"])
            try:
                for portion in editable_ranges(p,i):
                    a,b=portion["range"]
                    lines.append("  parts ONLY "+p["loc"]+" comment "+portion["comment"]+" "+repr(p["text"][a:b]))
            except ValueError as e:lines.append("  review "+str(e))
    return "\n".join(lines)+"\n"

def editor_view(ctx,choices,w):
    """A single reading copy and a ready-to-fill paragraph template."""
    meta=ctx["meta"]
    targets={loc:i for i,loc in choices.items() if loc}
    out=[f"{meta['case_id']} / {meta['material']} / {len(choices)} 项"]
    for k in ("common_task","common_output"):
        if k in ctx["instructions"]:out.append(ctx["instructions"][k].strip())
    task=json.loads(ctx["instructions"].get("input.json","{}"))
    for k in ("instruction","case_specific_instruction"):
        if task.get(k):out.append(task[k])
    if meta["config"]["author"]:out.append(meta["config"]["author"])
    out.extend(meta["warnings"]+meta["gaps"])
    if meta["gaps"]:return "\n".join(out+["无有效原件，请直接完成缺件记录，不写替换稿。"])
    out.append("原稿和委托按原顺序排列，→ 是要交的段落。")
    instructions=commission(ctx["doc"])
    for p in ctx["doc"]["paras"]:
        loc=p["loc"]
        i=targets.get(loc)
        label=("→ "+i+" " if i else "")+loc+(" "+p["cell"] if p["cell"] else "")
        out.append(label+"  "+p["text"])
        for c in p["comments"]:out.append("  批注 "+c["id"]+" «"+c["quote"]+"» "+c["note"])
        if i:
            if p["highlights"]:out.append("  黄色 "+repr([q["quote"] for q in p["highlights"]]))
            if p["special"]:out.append("  需复查 "+str(p["special"]))
            locks=meta["config"]["locks"].get(i,[])+from_comment_locks(p)+table_locks(instructions.get(i,[]),p["text"])
            if locks:out.append("  原样保留 "+repr(locks))
            try:
                for piece in editable_ranges(p,i):
                    l,r=piece["range"]
                    out.append("  只改 «"+p["text"][l:r]+"»，仍交完整段")
            except ValueError as e:out.append(str(e))
    if ctx["doc"]["notes"]:out.append(str(ctx["doc"]["notes"]))
    if meta["config"]["allow_keep"]:out.append("允许原样保留并说明理由 "+str(meta["config"]["allow_keep"]))
    if any(not loc for loc in choices.values()):
        for i,loc in choices.items():
            if not loc:out.append(i+" 请核对候选 "+str(ctx["candidates"][i])+"，有歧义再用 loc 和 basis")
    out.append("读稿结束，以上就是 editor.txt 全文。下一步请直接写入新文件 "+str(w/"text.json")+"，把下面的空串全部换成无编号正文。context.json 只有脚本校验信息，无需另读。")
    out.append(json.dumps(dict.fromkeys(choices,""),ensure_ascii=False))
    key=next(iter(choices))
    out.append('另文的填法为 '+json.dumps({key:"我们只量了外径。内径还没量。"},ensure_ascii=False))
    out.append("脚本从原件和成稿自动配对短引。再运行 python -B -X utf8 "+Path(sys.argv[0]).as_posix()+" finish "+w.as_posix()+" <指定的结果路径>")
    return "\n".join(out)+"\n"

def scan(args):
    w=args.work
    need(not w.exists() or not any(w.iterdir()),"scan requires a fresh work directory")
    inp=args.input.resolve()
    quick=getattr(args,"verb","")=="open"
    if quick and inp.is_dir():
        root=inp
        files=[x for x in inp.rglob("input.json") if x.is_file() and not x.is_symlink()]
        if args.case:files=[f for f in files if read(f).get("case_id")==args.case]
        need(len(files)==1,"select the assigned input.json (or --case) from "+str([str(f.relative_to(root)) for f in files]))
        inp=files[0]
        args.find.append(root)
    if quick and not args.config and (inp.parent/"settings.json").is_file():
        args.config=inp.parent/"settings.json"
    config=read(args.config) if args.config else {}
    task=read(inp) if inp.suffix.lower()==".json" else {}
    case=task.get("case_id") or args.case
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
    ctx=dict(meta=meta,path=str(raw) if raw else "",instructions=instructions,doc=doc,candidates=candidates)
    draft=dict(model="未提供",randomness="未提供",author_requirements=cfg["author"],source_review="",
               edits={i:dict(loc=choices[i],basis="",locks=cfg["locks"].get(i,[]),diagnosis="",change="",rewrite="",
                             checks=[],boundary="",review=[],explanation="",extra={},skip="") for i in ids})
    w.mkdir(parents=True,exist_ok=True)
    if quick:
        # A short form has no second draft, no duplicate source and no manual worksheet.
        if gaps:
            dump(w/"context.json",ctx)
            dump(w/"edits.json",draft)
        else:
            dump(w/"context.json",dict(meta=meta,path=ctx["path"]))
        view=editor_view(ctx,choices,w)
        (w/"editor.txt").write_text(view,"utf8")
        print(view)
        return
    dump(w/"context.json",ctx)
    dump(w/"edits.json",draft)
    (w/"source.txt").write_text(render(ctx),"utf-8")
    print(json.dumps(dict(case=case,paragraphs=len(doc["paras"]),comments=len(doc["comments"]),
                          targets=choices,warnings=warnings,gaps=gaps),ensure_ascii=False))
    if getattr(args,"show",False):print(render(ctx))

def valid_list(x):
    return isinstance(x,list) and all(isinstance(item,str) and item.strip() for item in x)

def assignment(i,d,p,ctx):
    choices=ctx["candidates"][i]
    loc=p["loc"]
    matches=[x for x in choices if x["loc"]==loc]
    if not matches:
        if any(a["highlight"] and not a["cell"] for a in choices):
            raise ValueError(i+" has an explicit highlighted target elsewhere; verify assignments")
        conflicting=[j for j,group in ctx["candidates"].items() if j!=i and any(x["loc"]==loc for x in group)]
        need(not conflicting,i+" conflicting target "+str(conflicting))
        need(p["highlights"] and d["basis"].strip(),
             i+" unlinked target; require highlight + documented Word anchor")
        refs=re.findall(r"P\d{4,}",d["basis"])
        need(any(x["loc"] in refs and i in re.findall(ID,x["text"]+" "+" ".join(c["note"] for c in x["comments"]))
                 for x in ctx["doc"]["paras"]),i+" cite an explicit numbered instruction paragraph in basis")
    if p["cell"] or len(choices)>1 or not p["highlights"] or p["special"]:
        need(d["basis"].strip(),i+" explain assignment, formatting or ambiguous markers in basis")
    return strip_id(p["text"],i)

def apply_draft(w,compact):
    """Expand the short authoring form using the read-only Word map. No prose is generated here."""
    ctx=read(w/"context.json")
    m=ctx["meta"]
    ids=m["ids"]
    need(isinstance(compact,dict),"draft must be a JSON object")
    items=compact.get("edits",{n:compact[n] for n in ids if n in compact})
    need(set(items)==set(ids),"draft IDs must match "+", ".join(ids))
    need(not any(re.fullmatch(ID,k) and k not in ids for k in compact),"unexpected draft ID")
    choices,found=suggest(ctx["doc"],ids)
    pp={p["loc"]:p for p in ctx["doc"]["paras"]}
    draft=dict(model=compact.get("model","未提供"),randomness=compact.get("randomness","未提供"),
               author_requirements=compact.get("author_requirements") or m["config"]["author"],
               source_review=compact.get("source_review",""),edits={})
    for i in ids:
        row=items[i]
        if isinstance(row,str):row={"rewrite":row}
        need(isinstance(row,dict),i+" must be a JSON object")
        loc=row.get("loc",choices[i])
        p=pp.get(loc)
        basis=row.get("basis","")
        matches=[x for x in found[i] if x["loc"]==loc]
        if p and matches and loc==choices[i] and not p["special"] and (len(found[i])==1 or (not p["cell"] and p["highlights"])):
            if not basis:basis=loc+" / "+", ".join(matches[0]["basis"])
        fixed=list(m["config"]["locks"].get(i,[]))
        if p:fixed.extend(from_comment_locks(p))
        need(valid_list(row.get("locks",[])),i+" expected verbatim locks as a list")
        locks=list(dict.fromkeys(fixed+row.get("locks",[])))
        obj=dict(loc=loc,basis=basis,locks=locks,diagnosis="",change="",rewrite="",checks=[],boundary="",
                 review=[],explanation="",extra={},skip="")
        unknown=set(row)-set(obj)-{"parts","method"}
        need(not unknown,i+" unexpected field "+str(sorted(unknown)))
        obj.update(row)
        obj["locks"]=locks
        obj["basis"]=basis
        draft["edits"][i]=obj
    dump(w/"edits.json",draft)

def span_index(s,quote):
    """All matching positions, since a phrase can occur more than once."""
    pairs=[]
    start=s.find(quote)
    while start!=-1:
        pairs.append([start,start+len(quote)])
        start=s.find(quote,start+1)
    return pairs

def evidence_for(p,i,src,dst,d,merges,regions,brief):
    # Original offsets always refer to the unmodified paragraph, including its marker.
    pairs=[[span_index(p["text"],a),span_index(dst,b)] for a,b,_ in d["checks"]]
    result=dict(id=i,location=p["loc"],source_sha256=sha256(p["text"].encode()).hexdigest(),
                anchors=pairs,yellow=[h["range"] for h in p["highlights"]])
    if p["cell"]:result["cell"]=p["cell"]
    if p["comments"]:
        result["comments"]=[dict(id=c["id"],range=c["range"],note=c["note"],
                               **({"quote":c["quote"]} if len(c["quote"])<100 else {})) for c in p["comments"]]
    if brief:result["commission"]=brief
    if regions:result["edited_ranges"]=regions
    if d["locks"]:
        result["verbatim_positions"]=[dict(text=k,original=span_index(p["text"],k),revised=span_index(dst,k)) for k in d["locks"]]
    if p["special"]:result["special"]=p["special"]
    fmt=[x for x in p["formatting"] if x["quote"].strip() in src]
    if fmt:result["source_formatting"]=fmt
    if d["basis"] and not d["basis"].startswith(p["loc"]+" / "):result["basis"]=d["basis"]
    if merges:
        offset=p["text"].index(src)
        result["merged"]=[dict(**{k:v for k,v in e.items() if k!="source"},
                               source=[[a+offset,b+offset] for a,b in e["source"]]) for e in merges]
    return result

def reading_copy(ctx,out):
    """Insert accepted passages into read-only context for an editorial read."""
    revised={row["id"]:row["text"] for row in out["result"]["replacements"]}
    slots={row["location"]:row["id"] for row in out["result"]["fidelity_checklist"] if row["id"] in revised}
    lines=[]
    links=commission(ctx["doc"])
    instructions={x["row"].rsplit("R",1)[0] for entries in links.values() for x in entries}
    for p in ctx["doc"]["paras"]:
        i=slots.get(p["loc"])
        if p["cell"] and not i and p["cell"].rsplit("R",1)[0] in instructions:continue
        lines.append(revised[i] if i else p["text"])
    return "\n".join(lines)+"\n"

# Editing intentions never restate the manuscript's claims. In particular,
# attribution remains attached to the verb actually used in the quotation.
REASONS={
    "verb":"用具体动作代替抽象名词串，让读者看清谁做了什么。",
    "trim":"去掉不承载独立信息的铺垫，让句子直接进入主题。",
    "merge":"合并同一范围内的复述，避免重复交代同一件事。",
    "compare":"集中交代比较基准，让各对象的方向和例外容易区分。",
    "order":"分清前提和执行次序，避免多个限定词挤在一起。",
    "source":"分开叙述各项证据，让读者看清引文或话语指向哪一句。",
    "scope":"收紧句式，让条件、否定和适用范围紧跟所限的陈述。",
    "voice":"去掉套式引导，接续上下文的人称和语气。"
}

def direct_checks(d,p,src,dst,selection):
    """Quote both sides from validated text; captions describe edits only.

    An arbitrary gloss from an earlier draft is neither a source quotation
    nor a fact. It stays in the working file and is never silently promoted.
    """
    checks=[]
    for a,b,_ in d["checks"]:
        ia,ib=src.index(a),dst.index(b)
        old,new=src[ia:ia+len(a)],dst[ib:ib+len(b)]
        if old==new:kind="短引逐字相同"
        elif old.endswith(new):kind="删去前置文字"
        elif old.startswith(new):kind="删去后置文字"
        elif old.casefold()==new.casefold():kind="调整大小写"
        elif new in old:kind="截取原句中的连续文字"
        elif old in new:kind="保留原短引并调整衔接"
        else:kind="句内改写，见两侧短引"
        if any(c in new for c in CIT.findall(old)):kind+="，引文及其所在分句见原新短引"
        checks.append([old,new,kind])
    # A retained passage needs its own editorial justification.
    if src==dst:return d["change"],checks
    method=d.get("method","")
    if method in REASONS:return REASONS[method],checks
    if selection:return "只调整批注圈选的表述，避免牵动选区外的原话与上下文。",checks
    for old,new,_ in checks:
        if old!=new and old.endswith(new) and old[:-len(new)].strip():
            return "删去开头的“"+old[:-len(new)].strip()+"”，让后面的陈述直接起句。",checks
    # Older records may describe a method in prose. Use it only to identify
    # the type of edit; its paraphrased explanation is not evidence.
    for cue,key in [(r"比较|基准|compare","compare"),(r"先后|步骤|前提|次序|sequence","order"),
                    (r"复述|重复|重复表述|redundan","merge"),(r"动作|动词|verb","verb"),
                    (r"引文|文献|自述|来源|归属|cite|attribution","source"),
                    (r"条件|否定|限定|scope","scope")]:
        if re.search(cue,d["change"],re.I):return REASONS[key],checks
    return REASONS["trim"],checks

def collect(w):
    ctx=read(w/"context.json")
    draft=read(w/"edits.json")
    m=ctx["meta"]
    ids=m["ids"]
    cfg=m["config"]
    need(set(draft["edits"])==set(ids),"unexpected or missing ID")
    if ctx["path"]:
        path=Path(ctx["path"])
        need(hash_file(path)==m["actual_sha256"],"source changed, rescan")
        if not m["gaps"]:
            fresh=read_doc(path)
            need(fresh==ctx["doc"] and suggest(fresh,ids)[1]==ctx["candidates"],"source map changed, rescan")
    pp={p["loc"]:p for p in ctx["doc"]["paras"]}
    used=Counter(d["loc"] for d in draft["edits"].values() if d.get("loc"))
    forms=commission(ctx["doc"])
    rows=[]
    replacements=[]
    checklist=[]
    risks=list(m["gaps"])
    notes=[]
    if not m["gaps"]:
        if m["warnings"] and not draft["source_review"].strip():risks.extend(m["warnings"])
    for i in ids:
        d=draft["edits"][i]
        loc=d["loc"]
        issue=""
        alerts=[]
        src=""
        p=pp.get(loc)
        try:
            if m["gaps"]:issue=m["gaps"][0]
            elif d["skip"].strip():issue=d["skip"]
            else:
                need(p and used[loc]==1,"loc missing or repeated")
                src=assignment(i,d,p,ctx)
                need(src.strip(),"no text in paragraph")
                need(valid_list(d["locks"]) and set(cfg["locks"].get(i,[]))<=set(d["locks"]),"locks missing")
                brief=forms.get(i,[])
                d["locks"]=list(dict.fromkeys(d["locks"]+from_comment_locks(p)+table_locks(brief,src)))
                need(valid_list(d["review"]) and isinstance(d["extra"],dict),"review/extra type")
                need(isinstance(d["checks"],list) and isinstance(d["rewrite"],str),"checks must be a list; rewrite must be text")
                # Accept the two-column format as well as legacy triples.
                d["checks"]=[row+["原新短引"] if isinstance(row,list) and len(row)==2 else row for row in d["checks"]]
                if d.get("method") in REASONS and not d.get("change"):
                    d["change"]=REASONS[d["method"]]
                regions=scope_edits(p,i,d)
                auto=not d["checks"]
                unmatched=None
                if auto:
                    d["checks"],removed,added=locate(src,d["rewrite"],regions,p["text"].index(src))
                    unmatched={"source":removed,"revision":added}
                    if not d["change"]:
                        if d["rewrite"]==src and i in cfg["allow_keep"]:
                            raise ValueError("give a specific change reason when retaining the passage")
                        d["method"]=infer_method(src,p)
                        d["change"]=REASONS[d["method"]]
                mandate=" ".join(c["note"] for c in p["comments"])
                merges=witness_merges(src,d["rewrite"],d["checks"],mandate)
                err,alerts=audit(src,d,i in cfg["allow_keep"],cfg["language"],merges)
                if auto:
                    if not d["checks"]:err.append("no matching quotation; provide checks as [[original,revision]]")
                    if removed:alerts.append("unmatched original: "+repr(removed))
                    if added:alerts.append("unmatched revised: "+repr(added))
                if any(e.startswith("numbers lost") for e in err):
                    err.append("If the author asks to collapse a repeated quantity, link each distinct original clause to the same retained clause in checks.")
                issue=" / ".join(err)
        except (ValueError,TypeError,KeyError,AttributeError) as ex:
            issue=str(ex)
        rows.append(dict(id=i,loc=loc,problem=issue,alerts=alerts))
        if issue:
            if not m["gaps"]:risks.append(i+" "+issue)
            checklist.append(dict(id=i,status="无法判断",review=[issue]))
            continue
        dst=d["rewrite"]
        risks.extend(i+" "+q for q in d["review"])
        replacements.append(dict(id=i,text=dst))
        reason,quotes=direct_checks(d,p,src,dst,regions)
        auditrow=dict(id=i,location=loc,marker=marker_info(p,i),action="保留" if src==dst else "改写",
                      status="待复核" if d["review"] else "已核对",
                      change=reason,checks=quotes,review=d["review"])
        auditrow.update({k:d[k] for k in ("locks","extra") if d.get(k)})
        if auto:
            auditrow["alignment"]="自动定位，供核对"
            if any(unmatched.values()):auditrow["unmatched"]=unmatched
        checklist.append(auditrow)
        notes.append(evidence_for(p,i,src,dst,d,merges,regions,brief))
    untouched=[p["text"] for p in pp.values() if p["loc"] not in {n["location"] for n in notes}]
    evidence=dict(**m,model=draft["model"],randomness=draft["randomness"],
                  author_requirements=draft["author_requirements"],source_review=draft["source_review"],
                  read_only_paragraphs=len(untouched),read_only_sha256=sha256(json.dumps(untouched,ensure_ascii=False).encode()).hexdigest(),
                  anchors_key="checks 顺序，左为含编号的 Word 段，右为改稿，各列出全部命中位置。字符从 0 起计，左闭右开。",
                  passages=notes,completed=len(replacements),finished_utc=datetime.now(timezone.utc).isoformat())
    status="无法判断" if not replacements else ("部分完成" if risks else "成功")
    out=dict(case_id=m["case_id"],result=dict(replacements=replacements,fidelity_checklist=checklist),
             evidence=evidence,status=status,uncertainties=risks)
    return rows,out

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    commands=cli.add_subparsers(dest="verb",required=True)
    a=commands.add_parser("scan",aliases=["open"])
    a.add_argument("input",type=Path)
    a.add_argument("work",type=Path)
    a.add_argument("--find",type=Path,action="append",default=[])
    a.add_argument("--case")
    a.add_argument("--config",type=Path)
    a.add_argument("--show",action="store_true",help="print the extracted text in the scan call")
    for name in ("check","finish"):
        a=commands.add_parser(name)
        a.add_argument("work",type=Path)
        a.add_argument("--draft",type=Path,help="import a concise draft before checking")
        if name=="finish":
            a.add_argument("output",type=Path)
            a.add_argument("--partial",action="store_true")
            a.add_argument("--replace",action="store_true")
    args=cli.parse_args()
    if args.verb in ("open","scan"):return scan(args)
    if (args.work/"editor.txt").is_file():
        # Re-open the exact original at export. No copy of the editable text is authoritative.
        ctx=read(args.work/"context.json")
        if "doc" not in ctx:
            source=Path(ctx["path"])
            need(hash_file(source)==ctx["meta"]["actual_sha256"],"source changed, rescan")
            ctx["doc"]=read_doc(source)
            ctx["candidates"]=suggest(ctx["doc"],ctx["meta"]["ids"])[1]
            dump(args.work/"context.json",ctx)
    if not args.draft and (args.work/"editor.txt").is_file():
        args.draft=args.work/"text.json"
        if not args.draft.is_file() and read(args.work/"context.json")["meta"]["gaps"]:args.draft=None
    if args.draft:
        need(args.draft.resolve() not in [(args.work/name).resolve() for name in ("edits.json","context.json","diagnostics.json")],
             "use a separate draft filename")
        apply_draft(args.work,read(args.draft))
    rows,out=collect(args.work)
    dump(args.work/"diagnostics.json",rows)
    proof=reading_copy(read(args.work/"context.json"),out)
    (args.work/"reading.txt").write_text(proof,"utf8")
    print(json.dumps([r for r in rows if r["problem"]],ensure_ascii=False))
    attention={r["id"]:sorted({a.split(":")[0][:44] for a in r["alerts"]}) for r in rows if r["alerts"]}
    if attention:print("朗读时核对以下段落的范围和语气，不需要补写说明。",", ".join(attention))
    for entry in out["result"]["fidelity_checklist"]:
        if "unmatched" in entry:print(entry["id"],"未自动配对，请核查",json.dumps(entry["unmatched"],ensure_ascii=False))
    print(out["case_id"],out["status"],str(out["evidence"]["completed"])+"/"+str(len(rows)))
    bad=any(r["problem"] for r in rows)
    if args.verb=="check":return 2 if bad else 0
    need(not bad or args.partial or out["evidence"]["gaps"],"resolve errors; use --partial only for unresolved items")
    target=args.output
    need(target.suffix.lower()==".json" and target.resolve() not in [(args.work/n).resolve() for n in ("context.json","edits.json","diagnostics.json")],"invalid output")
    need(not target.exists() or (args.replace and out["status"]=="成功" and read(target).get("case_id")==out["case_id"]),
         "output exists; use a fresh path or --replace for successful same case")
    dump(target,out)
    need(read(target)==out,"failed final readback")
    print(json.dumps({"file":target.name,"status":out["status"],
                      "checklist":[[x["id"],x["status"],len(x.get("checks",[]))] for x in out["result"]["fidelity_checklist"]],
                      "uncertainties":out["uncertainties"]},ensure_ascii=False))
    print(proof if len(proof)<9000 else "Read "+str(args.work/"reading.txt"))

if __name__=="__main__":
    try:sys.exit(main())
    except (ValueError,OSError,TypeError,AttributeError,KeyError) as exc:
        print("Input or draft error:",exc,file=sys.stderr)
        sys.exit(2)
