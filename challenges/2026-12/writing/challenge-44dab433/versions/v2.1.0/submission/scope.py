"""Checks shared by native DW02 and exact-span editing."""
import re


def need(test, message):
    if not test:
        raise ValueError(message)


# Strip explicitly cancelled suffixes only. Preserve physical line numbers.
RETIRED = re.compile(
    r"^(?:[-*>#\s]*|【)(?:作废|已作废|已撤销|撤回|已撤回|废弃|已废弃|失效批注|"
    r"过时批注|无效批注|旧批注\s*[（(]已撤销|撤销草案|"
    r"RETRACTED\b|WITHDRAWN\b|SUPERSEDED\b)",re.I)
PROMPT = re.compile(r"^(?:界面(?:文案|提示)|命令示例|操作口令|屏幕提示|导出指令|格式指令|编辑指令)(?:\s*[（(:：]|$)")


def active_lines(record):
    rows=[]
    for line in record.splitlines():
        cells=re.split(r"([|｜]\s*|[；;]\s*)",line)
        out=[]
        skip=False
        for j in range(0,len(cells),2):
            if j and cells[j-1].strip() in ("|","｜"):
                skip=False
            if RETIRED.match(cells[j].strip()):
                skip=True
            if not skip:
                out.extend(([cells[j-1]] if j and out else [])+[cells[j]])
        rows.append("".join(out).rstrip())
    return rows


def study_record(record):
    return "\n".join("" if PROMPT.match(line.strip()) else line for line in active_lines(record))


TOKEN=r"(?:[0-9]+|[一二三四五六七八九十两]+)"
SCOPE=re.compile(r"(?:只|仅)(?:可|能|允许|准|限)?(?:对)?(?:改动|改写|调整|修改|润色|编辑|改|修订)"
                 r"(?:正文)?(?:的)?(?:第)?("+TOKEN+r"(?:段?(?:、|和|及|与|至|到|~|～|–|-)(?:第)?"+TOKEN+r")*)段")
QUOTED=re.compile(r'“[^”\n]*”|「[^」\n]*」|"[^"\n]*"|‘[^’\n]*’|\x60[^\x60\n]+\x60')
CITED=re.compile(r"\[\s*\d+(?:\s*[,，、\-–—]\s*\d+)*\s*\]|【\d+】|\\(?:cite\w*|ref)\{[^}]+\}")


def number(word):
    if word.isdecimal():
        return int(word)
    digits={"一":1,"二":2,"两":2,"三":3,"四":4,"五":5,"六":6,"七":7,"八":8,"九":9}
    if word in digits:
        return digits[word]
    if word.count("十")==1:
        left,right=word.split("十")
        return digits.get(left,1)*10+digits.get(right,0)
    raise ValueError("请核对段号 "+word)


def editable(task,count):
    text=re.sub(r"\s+","",task)
    m=SCOPE.search(text)
    if not m:
        return None
    if not re.search(r"标题(?:不计|不算|除外|不纳入)|不(?:含|计|包括)标题",text):
        return None
    chunks=re.split(r"段?[、和及与]第?",m[1])
    out=set()
    for c in chunks:
        bounds=[number(s) for s in re.split(r"段?[至到~～–-]第?",c)]
        need(len(bounds)<=2 and 1<=bounds[0]<=bounds[-1]<count,"请核对原稿分段与授权段号")
        out.update(range(bounds[0],bounds[-1]+1))
    return out


def blocks(text):
    return re.split(r"\r?\n(?:[ \t]*\r?\n)+",text.rstrip("\r\n"))


def compare_text(task,original,record,body):
    """Check only explicit constraints. The caller must still judge semantics."""
    old=blocks(original)
    new=blocks(body)
    enabled=editable(task,len(old))
    if enabled:
        need(len(old)==len(new),"指定了段级授权，请保留原段落边界")
        for j,(x,y) in enumerate(zip(old,new)):
            if j not in enabled:
                need(x==y,("标题" if j==0 else f"正文第 {j} 段")+"超出授权，须原样保留")
    for pattern,label,names in [(QUOTED,"引语",r"引语|引号|原话|引文原文|界面原文|直接引用"),
                                (CITED,"引文标号",r"引文|引用|标号|引注")]:
        if re.search(names,task) and re.search(r"原样|锁定|保留|不动|不变|逐字",task):
            groups=zip(old,new) if len(old)==len(new) else [(original,body)]
            for earlier,later in groups:
                need(pattern.findall(earlier)==pattern.findall(later),label+"内容或归属段落变动，核对原稿")
    facts=study_record(record)
    unmeasured=r"未(?:作|做|曾|能|曾经)?(?:测|记|采集|收集|调查|评估)|没(?:有)?(?:测|记|采集|收集|调查|评估)"
    null=r"未(?:见|达|达到|观察到|发现)(?:统计学)?显著|无(?:统计学)?显著|不显著|无统计学意义"
    positive=r"差异(?:已|有)?(?:为|达|达到|具有)?(?:统计学)?显著|差异(?:有|具有)统计学意义"
    if re.search(null,original) and re.search(null,facts) and not re.search(null,body):
        need(not re.search(positive,body) or re.search(positive,facts),"阴性结果与记录相反")
    if all(re.search(unmeasured,t) for t in [original,facts]) and not re.search(unmeasured,body):
        for verb in re.finditer(unmeasured,original):
            subject=re.split(r"[，。？：、；\n]",original[verb.end():])[0].lstrip("录量了")
            if len(subject)>=3 and subject in facts:
                need(not re.search(r"(?<![没未无不])(?:记录|测量|调查|评估)了"+re.escape(subject),body),
                     "原稿及记录均未测量或记录该项")
    return enabled


def exact_support(entry,files,ids,source):
    """Resolve a DW02 material ID and optional L3-4 shorthand to the actual text."""
    key=entry["material_id"]
    reverse={value:name for name,value in ids.items()}
    need(key in reverse, "未列明的材料编号 "+str(key))
    name=reverse[key]
    claim=entry['supports']
    need(isinstance(claim,str) and claim.strip(),"依据不能为空")
    code=re.fullmatch(r"L?(\d+)(?:-L?(\d+))?",claim.strip())
    if code:
        rows=active_lines(files[name]) if name==source else files[name].splitlines()
        first=int(code[1])
        last=int(code[2] or code[1])
        need(1<=first<=last<=len(rows),"引用行越界")
        selected="\n".join(rows[first-1:last]).strip()
        need(bool(selected),"指定行没有可用内容，请重新核对")
        # Retain labelled UI quotations verbatim. study_record() separately excludes
        # them when checking whether new measurements are justified.
        claim="L"+str(first)+(f"-{last}" if first!=last else "")+" "+selected
    else:
        need(not any(RETIRED.match(s.strip()) for s in re.split(r"[|｜；;\n]",claim)),
             "引证包含明确撤销的条目")
        if name==source:
            check_numbers("",study_record(files[source]),re.sub(r"^L\d+(?:-\d+)?\s+","",claim))
    return {"material_id":key,"supports":claim}


def check_numbers(original,facts,body):
    rx=re.compile(r"\d+(?:\.\d+)?")
    # A bracketed reference number is not a measured quantity.
    def measured(t):
        return set(rx.findall(CITED.sub("",t)))
    extras=measured(body)-measured(original)-measured(facts)
    need(not extras,"新增数字没有有效记录依据 "+", ".join(sorted(extras)))
    for pat,label in [(r"(?<![\d.])([+−-])\s*(\d+\.\d+)","差值符号"),
                      (r"\b[pP]\s*([=<>≤≥])\s*(\d+(?:\.\d+)?)","P 比较符号")]:
        before,ref,now=[set(re.findall(pat,t.replace("−","-"))) for t in [original,facts,body]]
        for sign,value in (before&ref)-now:
            need(not any(number==value for _,number in (now-before-ref)),label+"与原始材料冲突")
