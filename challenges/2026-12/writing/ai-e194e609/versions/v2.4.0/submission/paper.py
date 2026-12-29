"""Read one authorized manuscript. Bind the editor's own copy and checks to their Word paragraphs."""
import argparse,json,sys,re,os,tempfile,shlex
from pathlib import Path
from collections import Counter
from hashlib import sha256
from datetime import datetime,timezone
from word import read_doc,suggest,strip_id,marker_info,commission,table_locks,from_comment_locks,editable_ranges

YEAR = r"(?:1[89]|20)\d\d[a-z]?"
AUTHOR = r"(?:[A-ZÀ-Þ][\w’'–-]+(?:,?\s+(?:de|van|von|da|del|al\.?|et|and|&|[A-ZÀ-Þ][\w’'–-]+)){0,8})"
LOCATOR = r"(?:[,，;；]\s*(?:pp?\.|页)\s*\d+(?:[-–]\d+)?)?"
CIT = re.compile(r"\[(?:\s*\d+[a-z]?\s*[,，;；–−\-\s]*)+\]|【\d+(?:[-，,、–]\d+)*】|"
                 + AUTHOR + r"\s*[(（]" + YEAR + r"(?:[,，;； ]+\s*" + YEAR + r")*"+LOCATOR+r"[）)]|"
                 + r"[(（](?:[A-ZÀ-Þ\u3400-\u9fff][^()（）\n]{0,180}[,， ]\s*)?" + YEAR + r"[^()（）\n]{0,110}[）)]")
NUM = re.compile(r"(?:[<>≤≥±≈=+−-]\s*)?\d+(?:,\d{3})*(?:[.．]\d+)?(?:[eE][+−-]?\d+)?(?:\s*(?:%|％|‰|°[CF]?|℃|μm|µm|mm|cm|km|mg|kg|ms|kHz|Hz|MPa|m/s|m²|nm|mL|min|s|h|秒|分钟|毫秒|小时|毫米|厘米|个百分点)(?![a-zA-Z]))?|[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+")


def need(ok,message):
    if not ok:raise ValueError(message)

def load(p):return json.loads(p.read_text("utf-8-sig"))
def digest(p):return sha256(p.read_bytes()).hexdigest()
def splitrows(data):
    rows={}
    for line in data.strip("\ufeff \r\n").splitlines():
        if not line.strip():continue
        fields=[q.strip() for q in re.split(r"\|\||｜｜|\t",line,maxsplit=3)]
        if len(fields)>1:need(fields[0] not in rows,"重复编号 "+fields[0]);rows[fields[0]]=fields[1:]
        else:raise ValueError("每段用一行，正文和核对之间用 || 分开")
    return rows

def input_case(a):
    src=a.input
    roots=list(a.find)
    if src.is_dir():
        roots.append(src)
        fs=[p for p in src.rglob("input.json") if p.is_file() and not p.is_symlink()]
        if a.case:fs=[p for p in fs if load(p).get("case_id")==a.case]
        if not fs and a.case:
            fs=[p for p in src.rglob("*.docx") if p.name.startswith(a.case) and not p.name.startswith("~$")]
        need(len(fs)==1,"请指定本案 input.json 或 --case，找到 "+str(len(fs))+" 份")
        src=fs[0]
    task=load(src) if src.suffix.lower()==".json" else {}
    cid=task.get("case_id") or a.case
    need(cid and (not a.case or a.case==cid),"Word 单件需 --case 案名，案名须与实际一致")
    fixed=load(Path(__file__).with_name("profiles.json")).get(cid,{})
    cfg=dict(count=8,language="auto",genre="",author="",locks={},allow_keep=[])
    cfg.update(fixed)
    if a.config:cfg.update(load(a.config))
    need(0<cfg["count"]<100,"请核实目标数")
    if fixed:need(cfg["count"]==fixed.get("count",8) and cfg["allow_keep"]==fixed.get("allow_keep",[]),"勿改变原案范围")
    mat=task.get("material",{})
    expected=mat.get("sha256") or fixed.get("sha256")
    need(not fixed or expected==fixed["sha256"],"原件版本与登记不符")
    book=src.parent/(mat.get("path") or mat["filename"]) if task else src
    hashes={"input.json":digest(src)} if task else {}
    brief=[];gaps=[]
    for k in ("common_task","common_output"):
        if not task.get(k):continue
        p=src.parent/task[k]
        if not p.is_file():p=next((r/"common"/p.name for r in roots if (r/"common"/p.name).is_file()),p)
        if p.is_file():brief.append(p.read_text("utf-8-sig").strip());hashes[k]=digest(p)
        else:gaps.append("未提供 "+p.name+"，无法核对该文件中的要求")
    brief.extend(x for x in [task.get("instruction"),task.get("case_specific_instruction"),cfg["author"]] if x)
    def match(p):
        return p.is_file() and not p.is_symlink() and (not expected or digest(p)==expected)
    if not match(book) and expected:
        book=next((p for r in roots for p in r.rglob("*.docx") if match(p)),book)
    data=dict(paras=[],notes={},comments={},warnings=[])
    if match(book):
        hashes["word"]=digest(book)
        try:data=read_doc(book)
        except Exception as ex:gaps.append("原件不可读 "+type(ex).__name__)
    else:gaps.append("找不到对应版本的 "+book.name+"，无法核实原段、委托和引文，须提供相符原件")
    ids=["E%02d"%n for n in range(1,cfg["count"]+1)]
    choices,options=suggest(data,ids)
    return dict(cid=cid,cfg=cfg,doc=data,ids=ids,brief=brief,book=book,hashes=hashes,expected=expected,
                gaps=gaps+data["warnings"],positions=choices,options=options,commissions=commission(data))


def editorial_focus(p,rules):
    """A local, optional cue based on the real editorial target. Never creates a claim."""
    text=p["text"]
    clips=" ".join(h["quote"] for h in p["highlights"])
    ask=" ".join(c["note"] for c in p["comments"])+" "+" ".join(r["request"] for r in rules)
    if re.search(r"(?:只|仅)(?:记|写|报|留|出现|保留)(?:一处|一次|一遍)|report .*once\b",ask,re.I):
        return "同一件事只说一遍。保留度量对象、起止和限定，不把一次记录当典型值。"
    if re.search(r"各自|两者|相比|比较|对照",ask) or (len(p["highlights"])>1 and len(NUM.findall(text))>=2):
        return "先想清两项分别与谁比。能共用的基准提到句首，尽量让对象紧接各自的方向和量，例外另说。"
    if re.search(r"只有|除非|方可|才能|only if|only after",text,re.I):
        return "进度可以先交代。门槛直接领起计划，核对分句后面的每一步仍受它限制。"
    if CIT.search(text):
        return "保留文献所支持的主谓关系。轮到自己的判断或例子时，换回自己的口吻，明确依据或用途。"
    if re.search(r"开展|实施|进行|予以",clips):
        return "从邻句接住施事，把动作和对象直接放在一起。别把试做写成做成。"
    if len(p["highlights"])>1:
        return "去掉成对的开场，让两条陈述各有清楚的主语。能承接上文的转折留着。"
    return ""

def paired_observations(text):
    """Only pair literal, uniquely identified subjects with explicit signed comparisons."""
    # Keep the topical phrase when the author says e.g. '就底座而言，...'.
    text=re.sub(r"(?:就|从)([^，。；、]{1,24}?)(?:而言|来说|来看)，",r"\1",text)
    signals={"快":1,"慢":-1,"高":1,"低":-1,"多":1,"少":-1,"早":1,"晚":-1,"长":1,"短":-1,"升高":1,"下降":-1,"增加":1,"减少":-1}
    lex=r"(升高|下降|增加|减少|快|慢|高|低|多|少|早|晚|长|短)(?:了|出|约)?\s*("+NUM.pattern+r")"
    for chunk in re.split(r"[，。；：！？\n]",text):
        pairs=list(re.finditer(lex,chunk))
        if len(pairs)!=1:continue
        m=pairs[0]
        intro=chunk[:m.start()]
        if re.search(r"不|没|未|不是|并非|尚难|至少|至多",intro):continue
        who=re.split(r"(?:反倒|反而|却|仍然|倒|比|较|相比|相对|分别)",intro,1)[0]
        who=re.sub(r"^(?:【E[0-9]{2}】\s*|但|而|则|至于|至於|其中)","",who).strip()
        if len(who)>=2:yield who,signals[m[1]],re.sub(r"\s+","",m[2])

def protect_contrast(old,new):
    a,b=list(paired_observations(old)),list(paired_observations(new))
    for item,polarity,key in a:
        other=[x for x,s,k in a if k==key and s!=polarity]
        if not other:continue
        # A writer can retain a short name and elide a common suffix.
        subject=item.split("的",1)[0]
        if len(subject)<2 or any(subject in q for q in other):continue
        matches=[s for name,s,n in b if n==key and (name==item or name==subject)]
        if matches and len(matches)==1:
            need(polarity==matches[0],"请按原对象核对方向 "+subject+" "+key)

def read_once(a,m):
    cfg=m["cfg"]
    print(m["cid"],cfg["genre"],cfg["language"],"原件",m["book"].name)
    print(*m["brief"],*m["gaps"],sep="\n")
    if cfg["allow_keep"]:print("允许原样保留并解释原因",cfg["allow_keep"])
    marks={v:k for k,v in m["positions"].items() if v}
    for p in m["doc"]["paras"]:
        i=marks.get(p["loc"])
        print(("→ "+i+"  " if i else "")+p["loc"],p["cell"],p["text"])
        if p["highlights"]:print("  黄标",*[q["quote"] for q in p["highlights"]],sep=" / ")
        for c in p["comments"]:print("  批注 «"+c["quote"]+"»",c["note"])
        if i:
            cue=editorial_focus(p,m["commissions"].get(i,[]))
            if cue:print("  编辑提示（不写入正文）",cue)
        if i in cfg["locks"]:print("  须保留",cfg["locks"][i])
        if p["special"]:print("  需人工查看",p["special"])
    for k,v in m["doc"]["notes"].items():print(k,v)
    for i,p in m["positions"].items():
        if not p:print(i,"请核对候选",m["options"][i],"同号时写 编号@P段号")
    print("读稿完毕。下一次 shell 把下列每行的两格都写好，整条命令一起运行，程序已含回读。")
    ps=os.name=="nt"
    quote=(lambda s:"'"+s.replace("'","''")+"'") if ps else shlex.quote
    args=" ".join(quote(z) for z in sys.argv)
    cmd=("python" if ps else "python3")+" -B -X utf8 "+args+" --write"
    print("$OutputEncoding=[System.Text.UTF8Encoding]::new($false)\n@'" if ps else cmd+" <<'END_COPY'")
    for i in m["ids"]:print(i+" || 整段正文 || 具体改法和保护点")
    print("'@ | "+cmd if ps else "END_COPY")

def units(s):
    return Counter(re.sub(r"\s+","",x) for x in NUM.findall(s))

def check_quantities(old,new,mandate):
    before,after=units(old),units(new)
    if before==after:
        protect_contrast(old,new)
        # Equal magnitudes can hide a reversed contrast. Protect a pair of
        # explicit opposing measurements if a rewrite makes both agree.
        def signs(text):
            found={}
            for m in re.finditer(r"(高|低|多|少|升高|下降|降低|增加|减少)(?:了|出|约)?\s*("+NUM.pattern+r")",text):
                key=re.sub(r"\s+","",m[2])
                found.setdefault(key,[]).append(m[1] in ["高","多","升高","增加"])
            return found
        left,right=signs(old),signs(new)
        for key,dirs in left.items():
            if len(set(dirs))==2 and len(right.get(key,[]))==len(dirs):
                need(len(set(right[key]))==2,"复核同值对照各自的方向 "+key)
        return []
    need(not after-before,"出现原文没有的量值或单位")
    allow=re.search(r"重报|(?:只|仅)(?:记|写|列|报|留|出现|保留)(?:一次|一处|一遍)|(?:同一|重复).{0,14}(?:只|一次|合并|精简|压缩)|(?:合并|精简|压缩|去除).{0,14}(?:同一|重报|重复)|(?:only )?once\b|redundan",mandate,re.I)
    need(allow and not re.search(r"分别保留|不可合并|不得合并|不要合并|不得只|不能只|不可只|do not merge|keep separate",mandate,re.I),"核实漏掉的数值或单位")
    folded=[]
    for n in before-after:
        need(before[n]>1 and after[n]==1,"量值丢失")
        pieces=lambda t:[p.strip() for p in re.split(r"(?<=[。！？])|(?<=\.)\s+",t) if n in units(p)]
        a,b=pieces(old),pieces(new)
        need(len(a)==before[n] and len(b)==1 and all(units(q)==Counter({n:1}) and not CIT.search(q) for q in a+b),"不能确定是同一项读数")
        topics=lambda q:set(re.findall(r"[a-z]{3,}",q.lower()))|set(re.findall(r"(?=([\u3400-\u9fff]{2}))",q))
        common=set.intersection(*(topics(q) for q in a+b))-{"the","and","was","for","with","this"}
        cue=all(re.search(r"换言之|换句话说|也就是说|亦即|in other words|that is",q,re.I) for q in a[1:])
        need(common and (cue or len(common)>=2),"需核实同值读数的对象")
        need(not (re.search(r"高于|上升|多出|higher",old,re.I) and re.search(r"低于|下降|少出|lower",old,re.I)),"方向不同，不可只保留一个量值")
        folded.append(dict(value=n,source=a,retained=b[0]))
    return folded

def guard(p,i,old,new,rules,cfg):
    locks=cfg["locks"].get(i,[])+from_comment_locks(p)+table_locks(rules,old)
    for s in locks:need(s in old and old.count(s)==new.count(s),"逐字要求不符 "+s)
    spans=editable_ranges(p,i)
    if spans:
        off=p["text"].index(old)
        bounds=[off]+[a for r in spans for a in r["range"]]+[off+len(old)]
        fixed=[p["text"][a:b] for a,b in zip(bounds[::2],bounds[1::2])]
        need(re.fullmatch(r".*?".join(re.escape(s) for s in fixed),new,re.S),"超出批注允许的范围")
    need(Counter(CIT.findall(old))==Counter(CIT.findall(new)),"引文或年份改变")
    for c in set(CIT.findall(old)):
        def around(s):
            left,_,right=s.partition(c)
            part=right if re.match(AUTHOR,c) else left
            v=re.split(r"[。！？；;]|\.\s",part)
            return (v[0] if part==right else v[-1]).strip()
        a,b=around(old),around(new)
        if a and b:
            if re.match(r"(?:used|adopted|applied)\b",a,re.I):
                need(not re.match(r"(?:invented|coined|originated|first proposed)\b",b,re.I),"使用不能改成首创")
            terms=lambda q:set(re.findall(r"[a-z]{3,}",q.lower()))|set(re.findall(r"(?=([\u3400-\u9fff]{2}))",q))
            if terms(a) and terms(b):need(terms(a)&terms(b),"核实引文仍支持同一分句 "+c)
    authority=" ".join([c["note"] for c in p["comments"]]+[q["request"] for q in rules])
    return check_quantities(old,new,authority),locks,spans


def compose(m,rows):
    cfg=m["cfg"];results={};anchors={};risks=m["gaps"][:];used=set()
    pp={p["loc"]:p for p in m["doc"]["paras"]}
    for i in m["ids"]:
        try:
            if not pp:raise ValueError("原件缺失，不能核实原文和修改边界")
            keys=[k for k in rows if k.partition("@")[0]==i]
            need(len(keys)==1,"未找到唯一的成稿和核对")
            k=keys[0];cells=rows[k]
            loc=k.partition("@")[2] or m["positions"][i]
            need(loc in pp and loc not in used and any(q["loc"]==loc for q in m["options"][i]),"核实编号原段")
            need(not m["positions"][i] or m["positions"][i]==loc,"所指位置与原件明确编号不同")
            p=pp[loc]
            old=strip_id(p["text"],i)
            need(2<=len(cells)<=3 and cells[0] and cells[1],"正文、逐段核对缺项")
            text,note=cells[:2];review=cells[2:] if len(cells)>2 and cells[2] else []
            need(text not in ["整段正文","正文"] and not re.match(r"^[【\[(（ ]*E\d\d",text),"应填写去掉编辑编号的正文")
            need(text!=old or i in cfg["allow_keep"],"未改原文，请核实保留许可")
            need(cfg["language"]!="en" or re.search(r"[A-Za-z]",text),"请按要求保留英文")
            rules=m["commissions"].get(i,[])
            merged,locks,ranges=guard(p,i,old,text,rules,cfg)
            check=dict(original=old,change_and_evidence=note,action="保留" if text==old else "改写",
                       review=review,status="待复核" if review else "已核对")
            results[i]=dict(replacement=text,fidelity_check=check)
            ref=dict(paragraph=loc,marker=marker_info(p,i))
            for key,data in [("cell",p["cell"]),("yellow",[q["range"] for q in p["highlights"]]),
                             ("comments",p["comments"]),("commission",[q["row"] for q in rules]),("verbatim",locks),
                             ("edited_ranges",ranges),("merged",merged),("special",p["special"])]:
                if data:ref[key]=data
            anchors[i]=ref
            risks.extend(i+" "+r for r in review);used.add(loc)
        except (KeyError,TypeError,ValueError) as err:
            results[i]=dict(replacement="",fidelity_check=dict(status="无法判断",review=[str(err)]))
            if pp:risks.append(i+" "+str(err))
    if pp:need(digest(m["book"])==m["hashes"]["word"],"原件已变化")
    state="无法判断" if not used else "部分完成" if risks else "成功"
    evidence=dict(source=m["book"].name,input_sha256=m["hashes"],expected_word_sha256=m["expected"],
       targets=anchors,skill_version="2.4.0",language=cfg["language"],genre=cfg["genre"],
       model=cfg.get("model","宿主未提供"),randomness=cfg.get("randomness","宿主未提供"),
       finished_at=datetime.now(timezone.utc).isoformat())
    return dict(case_id=m["cid"],result=results,evidence=evidence,status=state,uncertainties=risks)

def save(m,rows,target):
    out=compose(m,rows)
    need(target.suffix==".json" and target.name not in ("input.json","profiles.json"),"需要独立的结果文件")
    if target.exists():
        prev=load(target)
        need(prev.get("case_id")==m["cid"] and "result" in prev and not (prev.get("status")=="成功" and out["status"]!="成功"),"不覆盖其他案例、原件或已有成功结果")
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile("w",encoding="utf8",dir=target.parent,delete=False) as f:
        json.dump(out,f,ensure_ascii=False,indent=2);f.write("\n")
    tmp=Path(f.name)
    try:
        need(load(tmp)==out,"文件复核失败")
        os.replace(tmp,target)
    finally:tmp.unlink(missing_ok=True)
    x=load(target)
    need(x==out and list(x["result"])==m["ids"],"回读失败")
    print(target,m["cid"],x["status"],"已回读五字段及逐项核对表",len(x["evidence"]["targets"]),"/",len(m["ids"]))
    for note in x["uncertainties"]:print(note)
    slots={r["paragraph"]:i for i,r in x["evidence"]["targets"].items()}
    # Read the revised paragraphs next to their real transitions and examples.
    lines=[]
    for p in m["doc"]["paras"]:
        i=slots.get(p["loc"])
        if i:lines.append(i+"  "+x["result"][i]["replacement"])
        elif not p["cell"]:lines.append(p["text"])
    print("回填通读，编号只作位置标记")
    if sum(map(len,lines))<=6500:print("\n".join(lines))
    else:
        for i,d in x["result"].items():print(i,d["replacement"])
    return x

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input",type=Path)
    cli.add_argument("--write",action="store_true",help="read all rows from stdin, save and read back the result")
    cli.add_argument("--out",type=Path,default=Path("output/result.json"))
    cli.add_argument("--case")
    cli.add_argument("--config",type=Path)
    cli.add_argument("--find",type=Path,action="append",default=[])
    a=cli.parse_args()
    m=input_case(a)
    if not m["doc"]["paras"]:save(m,{},a.out)
    elif a.write:save(m,splitrows(sys.stdin.read()),a.out)
    else:read_once(a,m)
if __name__=="__main__":
    try:main()
    except (OSError,ValueError,KeyError,TypeError) as error:sys.exit(str(error))
