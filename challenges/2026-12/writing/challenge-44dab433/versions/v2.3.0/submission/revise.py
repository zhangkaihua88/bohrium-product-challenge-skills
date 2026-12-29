"""Discussion proofreader 2.3. Offline, Python 3.9+, no third party modules."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys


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


def edit_span(text, row, locked=(), allowed=()):
    a,b=(0,len(text)) if "line" not in row else line_span(text,row["line"])
    piece=row["before"]
    if piece and isinstance(piece,str) and row.get("occurrence") is None and (locked or allowed):
        # A quotation may repeat a phrase in prose. Match only if just one
        # candidate is editable. Never reinterpret an explicit occurrence.
        candidates=[]
        for match in re.finditer("(?="+re.escape(piece)+")",text[a:b]):
            start=a+match.start()
            end=start+len(piece)
            if allowed and not any(i<=start<end<=j for i,j in allowed):
                continue
            if not any(i<end and start<j for i,j in locked):
                candidates.append((start,end))
        if len(candidates)==1:
            return candidates[0]
    i,j=locate(text[a:b],row["before"],row.get("occurrence"))
    return a+i,a+j


def source_claim(row, files, ids, default):
    name = row.get("file", default)
    require(name in files, "evidence file must be listed")
    lines = files[name].splitlines()
    m = re.fullmatch(r"(\d+)(?:-(\d+))?", str(row["lines"]))
    require(m, "lines 应为行号或 2-4 格式")
    a, b = int(m[1]), int(m[2] or m[1])
    require(1 <= a <= b <= len(lines) and "".join(lines[a-1:b]).strip(), "证据行为空或越界")
    excerpt = "\n".join(lines[a-1:b]).strip()
    claim = row.get("supports", excerpt)
    if isinstance(claim,list):
        # Validate each selected piece, but expose complete source lines so that
        # omitted clauses or negators cannot change the meaning of the quotes.
        require(claim and all(isinstance(x,str) and x.strip() and x in excerpt for x in claim),
                "摘引数组中有文字不在指定记录行内；只写 lines 即可取原行")
        claim=excerpt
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


COUNTER=r"[只件组个处页次台种站对条套枚段行项份张批道轮人名]"
DIGITS="零一二三四五六七八九"


def numeral(n):
    if n<10:
        return DIGITS[n]
    return ("" if n<20 else DIGITS[n//10])+"十"+(DIGITS[n%10] if n%10 else "")


def written_counts(text):
    """Keep whole Chinese numerals; never read the final digit of a larger number."""
    names={numeral(n):str(n) for n in range(1,100)}
    names["两"]="2"
    words=r"[零〇一二两三四五六七八九十百千万]+"
    for m in re.finditer(r"(?<![第点.\d零〇一二两三四五六七八九十百千万])("+words+r"|\d+)\s*("+COUNTER+r")",text):
        token=m[1]
        yield (names.get(token,token),m[2],not token.isdecimal())


def count_guard(original,record,text):
    known={(n,c) for n,c,_ in written_counts(original+"\n"+record)}
    old_counts=Counter((n,c) for n,c,_ in written_counts(original))
    original_units={c for _,c in old_counts}
    missing=old_counts-Counter((n,c) for n,c,_ in written_counts(text))
    for number,unit,is_word in written_counts(text):
        if is_word and unit in original_units:
            if number in ("1","2") and not any(unit==c for _,c in missing):
                continue  # Generic quantifiers may occur without replacing a count.
            require((number,unit) in known,"中文计数与材料不符，请核对 "+number+unit)


def stated_count(source, target, value):
    """A stated small count can be restyled only with its own classifier."""
    if not re.fullmatch(r"[1-9]\d?",value):
        return False
    n=int(value)
    word=numeral(n) if n!=2 else "[二两]"
    classifiers=COUNTER
    matcher=r"(?<![零〇一二两三四五六七八九十百千万第点负\d])"+word+r"\s*("+classifiers+r")"
    seen=set(re.findall(matcher,source))
    targets=list(re.finditer(r"(?<![\d.])"+value+r"(?![\d.])",target))
    for m in targets:
        tail=re.match(r"\s*("+classifiers+r")",target[m.end():])
        if not tail or tail[1] not in seen or re.search(r"[+−-]\s*$",target[:m.start()]):
            return False
    return bool(targets)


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
    unsupported=set(new_num) - set(NUM.findall(backing))
    require(all(stated_count(local,after,num) for num in unsupported),f"改动 {index} 新数字未见于所引证据")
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


def paired_checks(old, source, new):
    """Keep value + unit + reference attached to the measured comparison.

    Restrict hard stops to explicit agreements between record and draft.
    More complex changes still need an editor.
    """
    if old==new:
        return
    normalized=[re.sub(r"\s+", "",s.replace("−","-")) for s in (old,source,new)]
    old,source,new=normalized
    # Test an explicit change of estimand. Parentheses often name the contrast.
    compact=lambda s:re.sub(r"[（(][^（）()]{1,60}[）)]", "",s)
    for statistic in ("中位数","平均值","均值"):
        paired=r"差(?:值)?的?"+statistic
        opposite=statistic+r"(?:之|的)差"
        if all(re.search(paired,compact(s)) and not re.search(opposite,compact(s)) for s in [old,source]):
            for sentence in re.split(r"[。；\n]",compact(new)):
                hit=re.search(opposite,sentence)
                if hit:
                    require(re.search(r"不(?:等于|是|指)|不能|并非|有别于|区别于",sentence[:hit.start()]),
                            "核对计算次序，差值的"+statistic+"和"+statistic+"之差含义不同")
    # Detect reusing the magnitude of an existing value with a different sign/unit.
    spec=r"(?<![\d.])([+\-]?)(\d+(?:\.\d+)?)(ms|s|秒|毫秒|μs|ns|mV|V|kW|W|km|mm|cm|m|GB|MB|%|％)(?![a-zA-Z])"
    def values(s):
        out={}
        for sign,num,unit in re.findall(spec,s):
            unit={"秒":"s","毫秒":"ms","％":"%"}.get(unit,unit)
            out.setdefault(num,set()).add((sign=="-",unit))
        return out
    a,b,c=map(values,normalized)
    for number in a.keys()&b.keys()&c.keys():
        if len(a[number])==1 and a[number]==b[number]:
            require(not (a[number].isdisjoint(c[number])), "核对 "+number+" 的符号与单位")
    value=r"[+\-]?\d+(?:\.\d+)?"
    span=r"(?:CI|置信区间)[：:=(（]*("+value+r")(?:至|到|～|~|,|，|–)("+value+r")"
    intervals=lambda s:set(re.findall(span,s,re.I))
    for lo,hi in intervals(old)&intervals(source):
        require((hi,lo) not in intervals(new) or (hi,lo) in intervals(old),"区间端点次序反转")
    # If measurements have stayed in order, reference renumbering is not a prose edit.
    ref=r"\[\d+(?:[,，–-]\d+)*\]"
    refs=lambda s:re.findall(ref,s)
    if refs(old) and refs(old)==refs(source):
        numeric=lambda s:re.findall(value,re.sub(ref,"",s))
        if numeric(old)==numeric(new):
            require(refs(old)==refs(new),"数字顺序未变，原始引文标号或先后发生变化")
    for prior,changed,label in [
        (r"未(?:达到?|见|发现)?(?:统计学)?显著|不显著|无显著",r"差异(?:达到?|为)?(?:统计学)?显著","阴性结果"),
        (r"(?:未|没有|没)(?:做|进行)?(?:检验|分析)(?:组间)?交互",r"(?:已经|已)(?:检验|分析)(?:组间)?交互","未检验交互"),
        (r"(?:未|没有|没)(?:测量|记录)",r"(?:已测量|已记录|测量了|记录了)","未测项目")]:
        if all(re.search(prior,s) and not re.search(changed,s) for s in (old,source)):
            require(not (re.search(changed,new) and not re.search(prior,new)),label+"的证据状态发生反转")


QUOTED=re.compile(r'“[^”\n]+”|「[^」\n]+」|"[^"\n]+"|‘[^’\n]+’')


def count_contexts(text):
    """Find clause-local labels attached to unique counts, independently for each text."""
    # Use the adjacent Han character as a local context marker instead of a
    # fixed list of counters. Only reciprocal label exchanges can trigger a stop.
    found={}
    for match in re.finditer(r"([\u4e00-\u9fffA-Za-z]{2,20})\s*(\d+(?:\.\d+)?)\s*([\u4e00-\u9fff]|[A-Za-z]+)",text):
        label,value,unit=match.groups()
        parts=set(label[i:i+2] for i in range(len(label)-1))
        found.setdefault((value,unit),[]).append(parts)
    return {k:v[0] for k,v in found.items() if len(v)==1}


def reader_check(meta,old,record,new):
    """Look for changes that would alter the reader's action, not stylistic preferences."""
    task=meta.get("task","")
    protect=r"原样|照录|保留|锁定|逐字|(?:不允许|不准|不可|不许|不得|不能|不要|严禁|请勿|勿|不)(?:再)?(?:动|变|改|删|调|替换)"
    if re.search(r"引语|原话|引号|逐字",task) and re.search(protect,task):
        lost=Counter(QUOTED.findall(old))-Counter(QUOTED.findall(new))
        require(not lost,"受保护的原话发生变化，请按原文逐字恢复")
    a,b,c=[count_contexts(s) for s in (old,record,new)]
    # Only a reciprocal swap of two distinctive labels is actionable.
    common={k:a[k]&b[k] for k in a.keys()&b.keys()&c.keys() if a[k]&b[k]}
    moved=[k for k in common if common[k]-c[k]]
    for j,x in enumerate(moved):
        for y in moved[j+1:]:
            if x[1]!=y[1]:
                continue
            left=(common[x]-common[y]-c[x])&c[y]
            right=(common[y]-common[x]-c[y])&c[x]
            require(not (left and right),f"数字还在但比较对象互换，请复核 {x[0]}、{y[0]} {x[1]} 的归属")
    # Speech in a protected quotation is not a report of the method.
    source="\n".join(QUOTED.sub("",row) for row in record.splitlines())
    body=QUOTED.sub("",new)
    notes=[]
    for lineno,line in enumerate(source.splitlines(),1):
        where=f"研究记录 L{lineno} "
        if "并集" in line and "交集" not in line:
            inverse=r"(?:仅|只)(?:对|复核|核对|检查|统计|纳入|处理|保留){1,3}(?:了)?[^，。；\n]{0,12}(?:交集|共同标记|同时标记|都标记|都出现|都有的|重合部分)"
            require(old==new or not re.search(inverse,body) or "并集" in body,where+"给出并集，改稿却限定为重合部分")
            if not re.search(r"并集|至少(?:一个|一方|一版)|任一|任意一|合并去重",body):
                notes.append([where,"请核实纳入的范围能否从正文读出。",line[:120]])
        if old!=new and "交集" in line and "并集" not in line and "交集" not in body:
            require(not re.search(r"(?:对|复核|核对|统计|纳入|处理|保留)[^，。；\n]{0,12}并集",body),
                    where+"给出交集，改稿却扩为并集")
        if re.search(r"(?:建议|拟|计划|下一|下轮|下批)",line):
            if re.search(r"随机(?:抽|选|分配|安排)",line) and "随机" not in body:
                require(old==new or not re.search(r"(?:按方便程度|方便抽样|便利抽样|就近抽取|选取最方便)",body),
                        where+"的随机方案不能换成便利取样")
                notes.append([where,"核对后续动作的对象和方法，记录明确写有随机步骤。",line[:120]])
            if re.search(r"建议|拟",line) and not re.search(r"承诺|保证",line):
                require(old==new or not re.search(r"(?:下一|下轮|下批|后续)[^。！？\n]{0,12}我们(?:保证|承诺)",body),
                        where+"是建议，不能改为承诺")
        for m in re.finditer(r"(?:未曾|未|没有)(记录|测量|检验|核对|评估)([\u4e00-\u9fff]{2,12})(?=[，。；\n]|$)",line):
            verb,what=m.groups()
            for claim in re.finditer(r"(?:我们|已经|本研究|本次|试验中|实验中|已)"+verb+r"了([^，。；！？\n]{2,12})(?=[，。；！？\n]|$)",body):
                obj=claim[1]
                if obj==what or (len(obj)>=4 and what.endswith(obj) and len(what)-len(obj)<=2):
                    require(old==new or claim[0] in source,where+"未"+verb+what+"，请核对原始状态与时态")
    return notes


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
        a, b = edit_span(old,edit,locks,allowed)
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
    require(all(stated_count(old,text,num) for num in extras-set(NUM.findall(supporting))),
            "合并后的新数字未见于研究依据")
    paired_checks(old,files[source],text)
    count_guard(old,files[source],text)
    for item in reader_check(meta,old,files[source],text):
        reviewed.append({"reader_note":item})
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
    p.add_argument("command",choices=["read","check","finish","missing"])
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
    else:
        require(all(t.strip() for t in files.values()),"缺件，请核对实际目录和文件路径")
        plan=json.loads(read_text(a.plan or a.work/"plan.json"))
        obj,reviewed=revise(plan,data)
        signature=sha(json_text([meta,files,plan,obj]))[:16]
        old,new=files[draft],obj["result"]["text"]
        if a.command=="check":
            report={"input_sha256":{n:sha(t) for n,t in files.items()},
                    "review":audit(old,new)+[r["reader_note"] for r in reviewed if "reader_note" in r],
                    "verified_edits":[r for r in reviewed if "reader_note" not in r],
                    "candidate":obj,"confirm":signature}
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
    print(json_text({"file":str(a.out),"sha256":sha(read_text(a.out)),
                     "case_id":delivered["case_id"],"status":delivered["status"],
                     "changes":len(delivered["changes"]),"evidence":len(delivered["evidence"]),
                     "read_back_equal":True,"text":delivered["result"]["text"]}))


if __name__=="__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as e:
        sys.exit("需复核 " + str(e))
