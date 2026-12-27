"""Discussion proofreader 2.1. Offline, Python 3.9+, no third party modules."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
from scope import active_lines, study_record, editable, blocks, compare_text, exact_support, check_numbers


def require(test, message):
    if not test:
        raise ValueError(message)


def json_text(x):
    return json.dumps(x, ensure_ascii=False, indent=2, allow_nan=False)


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_text(path):
    return path.read_bytes().decode("utf-8-sig")


def save(path, obj):
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(".part")
    tmp.write_bytes((json_text(obj) + "\n").encode("utf-8"))
    require(json.loads(read_text(tmp)) == obj, "serialisation error")
    tmp.replace(path)
    require(json.loads(read_text(path)) == obj, "read-back differs")


def check_output(path, root):
    require(root.resolve() not in path.resolve().parents, "输出目录不得位于输入区")
    require(not path.is_symlink() and not path.with_suffix(".part").is_symlink(), "拒绝链接输出")


def load(root, draft, source):
    require(root.resolve() in (root/"case.json").resolve().parents, "unsafe case file")
    meta = json.loads(read_text(root / "case.json"))
    cid = meta.get("case_id")
    require(isinstance(cid, str) and cid.strip(), "missing case_id")
    items = meta.get("materials", [])
    require(isinstance(items, list), "need list of material paths")
    files, ids = {}, {}
    for item in items:
        if isinstance(item, str):
            name, key = item, item
        else:
            name = item.get("path") or item.get("file")
            key = item.get("material_id") or item.get("id") or name
        require(name and key and name not in files and key not in ids.values(), "bad or duplicate material entry")
        path = (root / name).resolve()
        require(root.resolve() in path.parents, "unsafe material path")
        ids[name] = key
        files[name] = read_text(path) if path.is_file() else ""
    def choose(custom, stem):
        if custom:
            require(custom in files, "not a listed file: " + custom)
            return custom
        matches = [n for n in files if Path(n).stem.lower() == stem]
        require(len(matches) == 1, "identify draft and source with --draft/--source")
        return matches[0]
    draft, source = choose(draft, "original"), choose(source, "evidence")
    require(draft != source, "draft and research record must be distinct")
    return meta, files, ids, draft, source


def locate(text, piece, occurrence=None):
    require(isinstance(piece, str) and piece, "empty locator")
    at = [m.start() for m in re.finditer("(?="+re.escape(piece)+")", text)]
    require(at, "原稿中找不到 " + repr(piece[:65]))
    if occurrence is None and len(at)!=1:
        places=[1+text.count("\n",0,i) for i in at[:8]]
        raise ValueError(f"重复片段 {piece[:40]!r} 共 {len(at)} 处，行号 {places}。"
                         "改动可指定 occurrence 或 line，保护区改用 keep_lines / only_lines")
    k = 1 if occurrence is None else occurrence
    require(type(k) is int and 1 <= k <= len(at), "occurrence 从 1 起")
    return at[k - 1], at[k - 1] + len(piece)


def line_span(text, selector, locked=False):
    """For locks preserve even an empty line, including its line ending."""
    m=re.fullmatch(r"(\d+)(?:-(\d+))?", str(selector))
    require(m,"行号请写 3 或 3-5 格式")
    first,last=int(m[1]),int(m[2] or m[1])
    lines=text.splitlines(keepends=True)
    require(1<=first<=last<=len(lines),f"范围 {selector} 超出原稿的 {len(lines)} 行")
    begin=sum(map(len,lines[:first-1]))
    block="".join(lines[first-1:last])
    if locked:
        return begin,begin+len(block)
    block=block.rstrip("\r\n")
    require(block.strip(),f"原稿范围 {selector} 为空")
    return begin,begin+len(block)


def edit_span(text, row):
    a,b=(0,len(text)) if "line" not in row else line_span(text,row["line"])
    i,j=locate(text[a:b],row["before"],row.get("occurrence"))
    return a+i,a+j


def source_claim(row, files, ids, default):
    name = row.get("file", default)
    require(name in files, "evidence file must be listed")
    # A labelled UI string may be evidence for the quotation, never for a measurement.
    lines = active_lines(files[name]) if name==default else files[name].splitlines()
    m = re.fullmatch(r"(\d+)(?:-(\d+))?", str(row["lines"]))
    require(m, "lines 应为行号或 2-4 格式")
    a, b = int(m[1]), int(m[2] or m[1])
    require(1 <= a <= b <= len(lines) and "".join(lines[a-1:b]).strip(), "证据行为空或越界")
    excerpt = "\n".join(lines[a-1:b]).strip()
    claim = row.get("supports", excerpt)
    require(isinstance(claim, str) and claim.strip() and claim in excerpt,
            "supports 需逐字摘自所引行。省略此字段可自动取原行")
    # A fragment such as "significant" may have a negator on its left.
    # Return the source sentence, with its modifiers, even for a short selection.
    if claim != excerpt:
        start,end = locate(excerpt,claim)
        bounds = [0]+[m.end() for m in STOP.finditer(excerpt)]+[len(excerpt)]
        claim=excerpt[max(i for i in bounds if i<=start):min(i for i in bounds if i>=end)].strip()
    return {"material_id": ids[name], "supports": "L" + str(row["lines"]) + " " + claim}


NUM = re.compile(r"\d+(?:[.,]\d+)*(?:[eE][-+]?\d+)?(?:[%％])?")
TERMS = re.compile(
    r"未随机|非随机|随机分|观察性|回顾性|因果|导致|造成|证实|显著|等效|"
    r"未达|未发现|未见|无差异|阳性|阴性|低于|高于|上升|下降|减少|增加|"
    r"相关|差异|分别|建议|计划|下一步|局限|缺失|失访|"
    r"non[- ]?random\w*|observational|caus\w*|significant\w*|higher|lower|recommend\w*|"
    r"\bOR\b|\bHR\b|\bCI\b|\bP\s*[=<>≤≥]|\[[\d,– -]+\]", re.I)
MODAL = re.compile(r"并非|没有|不能|不|未|无|仅|只|至多|可能|必然|否认|从未|\bnot\b|\bnever\b|\bonly\b",re.I)
STOP = re.compile(r"[。！？；;\n]|(?<!\d)\.(?=\s|$)")


def check_boundary(old, new, a, b, c, d):
    # A protected phrase can be negated from just outside its span.
    edges=[(STOP.split(old[:a])[-1],STOP.split(new[:c])[-1])]
    if STOP.split(old[a:b])[-1].strip():
        edges.append((STOP.split(old[b:])[0],STOP.split(new[d:])[0]))
    for before,after in edges:
        require(MODAL.findall(before) == MODAL.findall(after),
                "锁定片段同句的否定或范围发生变化，检查整句及边界")


def inspect_edit(old, a, b, replacement, evidence, refs, note, index):
    before = old[a:b]
    left, right = STOP.split(old[:a])[-1], STOP.split(old[b:])[0]
    # The next sentence may report a different endpoint. Do not attribute that
    # endpoint's numbers to an edit ending at the preceding sentence boundary.
    if not STOP.split(before)[-1].strip() and (not replacement or not STOP.split(replacement)[-1].strip()):
        right=""
    local = left + before + right
    after = left + replacement + right
    new_num = Counter(NUM.findall(after)) - Counter(NUM.findall(local))
    backing = " ".join(evidence[i-1]["supports"].split(" ",1)[1] for i in refs)
    require(not (set(new_num) - set(NUM.findall(backing))),f"改动 {index} 新数字未见于所引证据")
    high = []
    if NUM.findall(local)!=NUM.findall(after):
        high.append("数字、单位或顺序")
    if TERMS.findall(local)!=TERMS.findall(after):
        high.append("关键信息或方向")
    if re.search(r"[<>±≈≤≥=+\-−%％]",before+replacement) and NUM.search(local):
        high.append("符号或比较关系")
    if NUM.search(local) or TERMS.search(local):
        if (Counter(before)==Counter(replacement) and before!=replacement) or (
                re.search(r"[a-zA-Z\u4e00-\u9fff]",before) and replacement.strip(" ，。；,.;") and
                (NUM.search(local) or MODAL.findall(local)!=MODAL.findall(after))):
            high.append("组别、终点或限定")
    if MODAL.findall(local)!=MODAL.findall(after) and (
            re.search(r"建议|显著|随机|因果|低于|高于|升高|降低|等效|suggest|significant|random", local, re.I)
            and len(before.strip())<=4):
        high.append("局部否定或限定变化")
    if high:
        require(isinstance(note,str) and note.strip(),
                f"改动 {index} 涉及{'、'.join(high)}。核对前后组别、数值、方向和所引原句，无误后在此改动加 verify 具体说明，否则回改")
    return high


def revise(plan, data):
    meta, files, ids, draft, source = data
    old = files[draft]
    evidence = [source_claim(r, files, ids, source) for r in plan["evidence"]]
    require(evidence and any(r["material_id"]==ids[source] for r in evidence), "须引用研究记录，不能只用原稿")
    require(all(isinstance(plan.get(k,[]),list) for k in ("keep","only","keep_lines","only_lines","changes","evidence")), "计划字段需为数组")
    unknown = set(plan)-{"keep","only","keep_lines","only_lines","changes","evidence","uncertainties"}
    require(not unknown, "存在未识别字段，检查保护范围及计划格式 " + str(sorted(unknown)))
    locks = [locate(old, s) for s in plan.get("keep", [])]
    locks.extend(line_span(old,s,locked=True) for s in plan.get("keep_lines",[]))
    allowed = [locate(old, s) for s in plan.get("only", [])]
    require(not ("only" in plan and "only_lines" in plan), "only 和 only_lines 只能选用一种")
    allowed.extend(line_span(old,s) for s in plan.get("only_lines",[]))
    require(("only" not in plan and "only_lines" not in plan) or allowed, "授权区不能为空")
    edits = []
    reviewed = []
    needs_review=[]
    for index,edit in enumerate(plan["changes"],1):
        a, b = edit_span(old,edit)
        replacement = edit["after"]
        require(isinstance(replacement, str) and replacement != old[a:b], "无效改动")
        require(not any(a < y and x < b for x, y in locks), "触及 keep")
        require(not allowed or any(x <= a and b <= y for x, y in allowed), "超出 only")
        refs = edit["refs"]
        require(isinstance(refs, list) and refs and all(type(i) is int and 1 <= i <= len(evidence) for i in refs), "refs 应为证据序号列表，从 1 起")
        require(isinstance(edit["why"], str) and edit["why"].strip(), "缺 why")
        note=edit.get("verify")
        try:
            risks=inspect_edit(old,a,b,replacement,evidence,refs,note,index)
        except ValueError as e:
            needs_review.append(str(e))
            continue
        if risks:
            reviewed.append({"edit":index, "checked":risks, "basis":note})
        edits.append((a, b, replacement, edit["why"], refs))
    require(not needs_review,"\n".join(needs_review))
    changes, parts, start = [], [], 0
    for a,b,replacement,why,refs in sorted(edits, key=lambda t:t[0]):
        require(a >= start, "改动相互重叠")
        parts.extend([old[start:a],replacement])
        start = b
        pos = old[:a].count("\n")+1
        changes.append({"location": f"{ids[draft]} L{pos}", "before": old[a:b], "after": replacement, "reason": why, "evidence": refs})
    text = "".join(parts) + old[start:]
    require(text.strip(), "正文为空")
    for a,b in locks:
        shift = sum(len(t) - (j-i) for i,j,t,_,_ in edits if j<=a)
        if old[a:b].strip():
            check_boundary(old,text,a,b,a+shift,b+shift)
    # Recombine neighboring edits as well, e.g. splitting a scalar over two spans.
    extras=set(NUM.findall(text))-set(NUM.findall(old))
    supporting=" ".join(e["supports"].split(" ",1)[1] for e in evidence if e["material_id"]!=ids[draft])
    require(extras <= set(NUM.findall(supporting)), "合并后的新数字未见于研究依据")
    compare_text(meta.get("task",""),old,files[source],text)
    check_numbers(old,study_record(files[source]),text)
    gaps = plan.get("uncertainties", [])
    require(isinstance(gaps,list) and all(isinstance(g,str) and g.strip() for g in gaps), "uncertainties 应为实际问题字符串列表")
    status = {"code": "partial" if gaps else "success", "reason": "；".join(gaps)}
    return {"case_id": meta["case_id"], "result": {"text": text}, "evidence": evidence, "changes": changes, "status": status, "uncertainties": gaps}, reviewed


def missing(data):
    meta, files, ids, draft, source = data
    gaps = ["文件缺失或为空 " + n for n,v in files.items() if not v.strip()]
    require(gaps, "材料均存在，请按修订流程处理")
    old = files[draft]
    if old.strip():
        code, reason = "partial", "材料不全，原稿照录，未进行证据校订。"
    else:
        code, reason = "unable_to_determine", "缺完整原稿，无法修订。"
    return {"case_id":meta["case_id"],"result":{"text":old if old.strip() else ""},"evidence":[],"changes":[],"status":{"code":code,"reason":reason+" ".join(gaps)},"uncertainties":gaps}


def deliver(doc,data):
    """Take native DW02. A body is the only required content in result."""
    meta,files,ids,draft,source=data
    require(doc['case_id']==meta['case_id'],"case_id 与当前输入不同")
    status=doc["status"]
    require(status["code"] in ("success","partial","unable_to_determine","refused","failed"),
            "核对 status.code")
    require(isinstance(status['reason'],str) and (status['code']=='success' or status['reason'].strip()),
            "非成功请写明具体原因")
    require(all(isinstance(doc[k],list) for k in ("changes","evidence","uncertainties")),"核对三个数组")
    original=files[draft]
    text=doc["result"]["text"]
    require(isinstance(text,str),"正文须为字符串")
    good=status['code']=="success"
    if good:
        require(original.strip() and files[source].strip() and text.strip(),"缺原稿、研究记录或正文")
        require(not doc['uncertainties'],"涉及交付的缺口请用 partial，正常研究局限留在正文")
        require(doc['evidence'] and any(e['material_id']==ids[source] for e in doc['evidence']),"请提供研究记录依据")
    doc['evidence']=[exact_support(row,files,ids,source) for row in doc["evidence"]]
    enabled=None
    if original.strip() and text.strip():
        enabled=compare_text(meta.get('task',''),original,files[source],text)
        facts=study_record(files[source])
        check_numbers(original,facts,text)
        if good and original.strip()!=text.strip():
            require(any(row for row in doc['changes']),"修订稿要说明主要修改")
    original_blocks,final_blocks=blocks(original),blocks(text)
    affected=[i for i,(a,b) in enumerate(zip(original_blocks,final_blocks)) if a!=b]
    return {"authorized":sorted(enabled) if enabled else None,
            "modified":affected if enabled else None,
            "before_blocks":len(original_blocks),"after_blocks":len(final_blocks)}


CUES = {
    "设计与证据力度":r"非随机|未随机|观察性|回顾性|因果|关联|相关|observational|causal",
    "阴性及范围": r"未见|无显著|不显著|未达|未能|未发现|尚未|仅限|未检验|not significant",
    "限制与建议":r"建议|计划|下一步|局限|受限|随访|缺失|recommend|future",
    "可能需精简":r"不能排除|无法排除|不能说明|并不意味|任何|所有|谨慎|仅供参考|也许|或许|necessarily|cannot exclude"
}


def audit(old, new):
    notes=[]
    for label,pat in CUES.items():
        x,y = [re.findall(pat,t,re.I) for t in (old,new)]
        if x!=y or (label=="可能需精简" and y):
            notes.append([label,x,y])
    pat = r"(?:[<>=≤≥±+\-−]\s*)?\d+(?:\.\d+)?(?:[%％]|[ \t]*[A-Za-zμ°/]+)?"
    x,y=[re.findall(pat,t) for t in (old,new)]
    if x!=y:
        notes.append(["数字、单位或顺序变动", x,y])
    return notes


def main():
    p=argparse.ArgumentParser()
    p.add_argument("command",choices=["read","deliver","check","finish","missing"])
    p.add_argument("--root",type=Path,default=Path("/input"))
    p.add_argument("--work",type=Path,default=Path("/app/work"))
    p.add_argument("--out",type=Path,default=Path("/app/output/result.json"))
    p.add_argument("--plan",type=Path)
    p.add_argument("--draft")
    p.add_argument("--source")
    p.add_argument("--confirm")
    p.add_argument("--summary",action="store_true",help="check 时仅打印回读摘要")
    p.add_argument("--lines",nargs=2,type=int,help="read 时各文件的起止行")
    a=p.parse_args()
    data=load(a.root,a.draft,a.source)
    meta, files, ids, draft, source=data
    if a.command=="read":
        print(json_text(meta))
        doc_blocks=blocks(files[draft])
        permitted=editable(meta.get('task',''),len(doc_blocks)) if files[draft].strip() else None
        if permitted:
            print("按委托识别的正文可改段",sorted(permitted),"，标题单列。请对照原文核实。")
            for k,section in enumerate(doc_blocks):
                print("题名" if k==0 else f"第{k}段", "可改" if k in permitted else "保留",section[:22])
        contract=a.root/"output-contract.md"
        if contract.is_file() and a.root.resolve() in contract.resolve().parents and not a.lines:
            print("output-contract.md\n"+read_text(contract))
        for n,t in files.items():
            print(n,ids[n],sha(t),"" if t.strip() else "MISSING/EMPTY")
            for j,line in enumerate(t.splitlines(),1):
                if not a.lines or a.lines[0] <= j <= a.lines[1]:
                    print("L%d"%j,line)
        return
    require(meta.get("question_id","DW02")=="DW02", "本工具只组装 DW02 修订结果")
    if a.command=="missing":
        obj=missing(data)
    elif a.command=="deliver":
        obj=json.loads(read_text(a.work/"result.json"))
        report=deliver(obj,data)
        report["input_sha256"]={k:sha(t) for k,t in files.items()}
        report["review"]=audit(files[draft],obj["result"]["text"])
        report["output_sha256"]=sha(json_text(obj)+"\n")
        check_output(a.work/'review.json',a.root)
        save(a.work/'review.json',report)
        print(json_text(report))
    else:
        require(all(t.strip() for t in files.values()),"缺件，请核对实际目录和文件路径")
        plan=json.loads(read_text(a.plan or a.work/"plan.json"))
        obj,reviewed=revise(plan,data)
        signature=sha(json_text([meta,files,plan,obj]))[:16]
        old,new=files[draft],obj["result"]["text"]
        if a.command=="check":
            report={"input_sha256":{n:sha(t) for n,t in files.items()}, "review":audit(old,new),"verified_edits":reviewed,"candidate":obj,"confirm":signature}
            check_output(a.work/"review.json",a.root)
            save(a.work/"review.json",report)
            if a.summary:
                report["candidate"]={"characters":len(new),"edits":len(obj["changes"])}
            print(json_text(report))
            return
        require(a.confirm==signature, "核对当前 check 回读后使用 --confirm 及对应摘要")
        report = json.loads(read_text(a.work/"review.json"))
        require(report.get("candidate")==obj and report.get("confirm")==signature, "复核记录不符，请重做 check")
    check_output(a.out,a.root)
    save(a.out,obj)
    delivered=json.loads(read_text(a.out))
    require(delivered==obj,"最终输出与核准结果不同")
    if a.command=="deliver":
        print(json_text(delivered))
        print("read_back_equal",True, str(a.out),sha(read_text(a.out)))
        return
    print(json_text({"file":str(a.out),"sha256":sha(read_text(a.out)),
                     "case_id":delivered["case_id"],"status":delivered["status"],
                     "changes":len(delivered["changes"]),"evidence":len(delivered["evidence"]),
                     "read_back_equal":True,"text":delivered["result"]["text"]}))


if __name__=="__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as e:
        sys.exit("需复核 " + str(e))
