"""Deterministic text checks. A match says nothing about semantic equivalence."""
from collections import Counter
import re

YEAR = r"(?:1[89]|20)\d\d[a-z]?"
AUTHOR = r"(?:[A-ZÀ-Þ][\w’'–-]+(?:,?\s+(?:de|van|von|da|del|al\.?|et|and|&|[A-ZÀ-Þ][\w’'–-]+)){0,8})"
LOCATOR = r"(?:[,，;；]\s*(?:pp?\.|页)\s*\d+(?:[-–]\d+)?)?"
CHINESE = re.compile(r"([\u3400-\u9fff]{2,9})(?=\s*[（(](?:1[89]|20)\d{2}[a-z]?[）)])")
CIT = re.compile(r"\[(?:\s*\d+[a-z]?\s*[,，;；–−\-\s]*)+\]|【\d+(?:[-，,、–]\d+)*】|"
                 + AUTHOR + r"\s*[(（]" + YEAR + r"(?:[,，;； ]+\s*" + YEAR + r")*"+LOCATOR+r"[）)]|"
                 + r"[(（](?:[A-ZÀ-Þ\u3400-\u9fff][^()（）\n]{0,180}[,， ]\s*)?" + YEAR + r"[^()（）\n]{0,110}[）)]")
NUM = re.compile(r"(?:[<>≤≥±≈=+−-]\s*)?\d+(?:,\d{3})*(?:[.．]\d+)?(?:[eE][+−-]?\d+)?(?:\s*(?:%|％|‰|°[CF]?|℃|μm|µm|mm|cm|km|mg|kg|ms|kHz|Hz|MPa|m/s|m²|nm|mL|min|s|h|秒|分钟|毫秒|小时|毫米|厘米|个百分点)(?![a-zA-Z]))?|[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+")
FLAGS = {
    "prospective": r"拟|计划|有待|待定|尚未|将(?:在|对|于|由|检|采|通)|\b(?:plan\w*|would|will|propos\w*|intend\w*|pending|protocol)\b",
    "negation": r"无(?!论)|未(?!来)|不(?!同|仅|但)|并非|没有|排除|\b(?:not|never|no|without|neither|nor|cannot|lack\w*)\b",
    "qualification": r"可能|或许|尚难|提示|推测|推断|倾向|\b(?:may|can|might|could|suggest\w*|potential\w*|consistent with|possibly|likely|appear\w*)\b",
    "example": r"构造|虚构|假设|示例|示意|\b(?:illustrat\w*|construct\w*|hypothetical|example\w*|invented|simulat\w*)\b",
    "attribution": r"自述|自报|访谈|报告称|\b(?:report\w*|account\w*|interview\w*|said|describ\w*)\b",
    "condition": r"若|仅|限于|除外|只有|除非|条件|前提|\b(?:if|when|only|except|unless|under|provided|limited to|subject to)\b",
    "increase": r"多出|多(?=[\u4e00-\u9fa5]{0,3}\s*\d)|升高|上升|增加|增大|增高|高于|升至|更高|正相关|\b(?:higher|larger|greater|rose|increas\w*|positiv\w*)\b",
    "decrease": r"少出|少(?=[\u4e00-\u9fa5]{0,3}\s*\d)|降低|下降|减少|减小|低于|降至|更低|负相关|\b(?:lower|smaller|less|fell|declin\w*|decreas\w*|reduc\w*|negativ\w*)\b",
    "quantifier": r"[一二三四五六七八九十百千万两]+(?=[次项人类名个所组种班段条倍])|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|both|each)\b",
    "strength": r"证实|证明|必然|导致|造成|显著|普遍|所有|全部|驱动|促进|抑制|\b(?:prove\w*|demonstrat\w*|cause\w*|drives?|drove|resulted in|ensure\w*|universal\w*|all|always|significant\w*)\b"
}

def tokens(s):
    return dict(numbers=[re.sub(r"\s+","",n) for n in NUM.findall(s)], citations=CIT.findall(s))

def compare(a,b,merged=()):
    before,after=tokens(a),tokens(b)
    errors,warnings=[],[]
    for k in before:
        if k=="numbers" and merged:
            before[k]=list(before[k])
            for value in merged:
                if value in before[k]:before[k].remove(value)
        if Counter(before[k]) != Counter(after[k]):
            errors.append(f"{k} lost {list((Counter(before[k])-Counter(after[k])).elements())}, added {list((Counter(after[k])-Counter(before[k])).elements())}")
        elif before[k]!=after[k]:
            warnings.append(f"{k} order changed; verify referents")
    # Ask about a possible change in meaning. A removed occurrence of a
    # repeated cue is not a request to put the boilerplate back.
    checks=[
        (r"拟|打算|计划|准备在|要等|将要|预定|\b(?:plan\w*|intend\w*|would|will|propos\w*)\b","未来步骤是否被误写成实绩"),
        (FLAGS["negation"],"否定是否仍管住原先的动作"),
        (FLAGS["qualification"]+r"|也许|说不准|看来","推测是否被写成了定论"),
        (FLAGS["attribution"],"说话者与记录是否分清"),
        (r"构造|虚构|编写|自拟|\b(?:invent\w*|construct\w*|made up|fict\w*)\b","示例的来源和构造状态是否说清"),
        (r"示意|举例|说明用|\b(?:illustrat\w*|example\w*|exemplif\w*)\b","举例的用途是否仍明确"),
        (r"只有|仅当|除非|才可|\bonly (?:if|when|after)\b|\bunless\b","必要条件是否只剩下时间顺序"),
    ]
    for pattern,question in checks:
        if re.search(pattern,a,re.I) and not re.search(pattern,b,re.I):
            warnings.append(question)
    if re.search(FLAGS["strength"],b,re.I) and not re.search(FLAGS["strength"],a,re.I):
        warnings.append("有没有把观察扩大成因果或普遍结论")
    if CHINESE.findall(a)!=CHINESE.findall(b):
        warnings.append(f"check narrative authors: {CHINESE.findall(a)} → {CHINESE.findall(b)}")
    for c in dict.fromkeys(before["citations"]):
        claims=lambda s:[claim_side(q,c) for _,_,q in sentences(s) if c in q]
        if c in b and claims(a)!=claims(b):warnings.append("核实 "+c+" 所支持的分句")
    return errors,warnings

def claim_side(span,c):
    """Require a local single-sentence citation witness, excluding the citation itself."""
    if c not in span:return ""
    left,_,right=span.partition(c)
    text=CIT.sub("",left+" "+right).strip()
    text=re.sub(r"\b(?:e\.g|i\.e|Dr|Prof|Fig|al|vs)\.","",text)
    if re.search(r"[。！？!?]\s*\S|(?<!\b[A-Z])\.\s+\S",text):return ""
    # Narrative authors generally take a predicate on the right. For a
    # trailing reference the nearest clause to its left carries the claim.
    lhs=re.split(r"[。；;！？]",left)[-1].strip(" ,，:：")
    rhs=re.split(r"[。；;！？]",right)[0].strip(" ,，:：.")
    if AUTHOR_RE.match(c) and rhs:
        return re.split(r",\s+(?!(?:and|or)\b)",rhs)[0]
    return lhs or rhs

AUTHOR_RE=re.compile(AUTHOR)

def aligned(a,b,c):
    old,new=claim_side(a,c),claim_side(b,c)
    if not old or not new:return False
    # A narrative subject cannot turn into a detached sentence-final name.
    # A short witness must show the proposition governed by this author.
    if AUTHOR_RE.match(c):
        tail=lambda s:s.partition(c)[2].strip(" .,;:!?")
        if re.search(r"\b(?:proposed?|introduced?|described?|argued?|reported?|observed?|found|suggested?|identified|developed?)\b",tail(a),re.I):
            if not re.search(r"\w",tail(b)):return False
    if old==new:return True
    def anchors(s):
        terms=set(re.findall(r"[a-zà-öø-ÿ0-9]{3,}",s.lower()))
        terms-=set("the and with that this has was are have were had been for from not but can may would which who they its also".split())
        for block in re.findall(r"[\u3400-\u9fff]+",s):
            terms.update(block[j:j+2] for j in range(len(block)-1))
        return terms
    x,y=anchors(old),anchors(new)
    return bool(x & y) and (len(x)<3 or len(x & y)>=2)



def sentences(s):
    # Never split a decimal or an abbreviated narrative author.
    a=0
    for m in re.finditer(r"[。！？；;!?](?=[^”])|(?<!\bet al)\.(?=\s+[A-Z])",s):
        if not re.search(r"\b(?:Mr|Dr|Ms|Prof|Fig|vs|[A-Z])\.$",s[a:m.end()]):
            yield (a,m.end(),s[a:m.end()].strip())
            a=m.end()
    if s[a:].strip():yield (a,len(s),s[a:].strip())

def merges(src,dst,brief):
    """One reported quantity, one retained occurrence, all original passages on file."""
    if not re.search(r"(?:合并|精简|删|压缩).{0,12}(?:同一|重报|重复|复述)|(?:同一|重报|重复|复述).{0,12}(?:合并|精简|删|压缩)|仅报一次|只(?:写|报|留|保留)一次|redundan|merge .*same|report .*once",brief,re.I):
        return []
    if re.search(r"不得合并|不能合并|不要合并|分别保留|do not (?:merge|combine)",brief,re.I):return []
    def groups(s):
        rows={}
        for a,b,q in sentences(s):
            for k in tokens(q)["numbers"]:
                rows.setdefault(k,[]).append((a,b,q))
        return rows
    def topics(s):
        s=NUM.sub("",s)
        words=set(re.findall(r"[a-z]{3,}",s.lower()))-set("the and for was this were its from with that".split())
        for w in re.findall(r"[\u3400-\u9fff]+",s):
            words.update(w[i:i+2] for i in range(len(w)-1))
        return words
    out=[]
    after=groups(dst)
    for key,rows in groups(src).items():
        if len(rows)<2 or len(after.get(key,[]))!=1:continue
        allrows=rows+after[key]
        if any(CIT.search(q) or tokens(q)["numbers"]!=[key] for _,_,q in allrows):continue
        if not set.intersection(*(topics(q) for _,_,q in allrows)):continue
        # Equivalent repetitions need an explicit restatement cue or reused subject.
        keyterms=set.intersection(*(topics(q) for _,_,q in allrows))
        restated=all(re.search(r"换言之|换句话说|即|也就是|亦即|也就是说|in other words|that is|i\.e\.",q,re.I) for _,_,q in rows[1:])
        if not restated and (len(keyterms)<2 or len(set(re.findall(r"\b[A-Z]\b|[甲乙丙丁]", " ".join(q for _,_,q in rows))))>1):continue
        directions={name for _,_,q in allrows for name in ["increase","decrease"] if re.search(FLAGS[name],q,re.I)}
        if len(directions)>1:continue
        out.append(dict(value=key,original=[[a,b] for a,b,_ in rows],revised=list(after[key][0][:2])))
    return out

def evaluate(src,dst,brief,locks,keep):
    folded=merges(src,dst,brief)
    removed=[r["value"] for r in folded for _ in r["original"][1:]]
    problems,alerts=compare(src,dst,removed)
    if not dst or dst!=dst.strip() or re.match(r"^[【\[(（#\s]*E\d\d",dst) or "\n\n" in dst:
        problems.append("交单段完整正文，不带编号")
    if src==dst and not keep:problems.append("原稿未改，核对允许保留的范围")
    for k in locks:
        if not k or k not in src or src.count(k)!=dst.count(k):problems.append("请按原句保留 "+k)
    for c in set(CIT.findall(src)):
        originals=[q for _,_,q in sentences(src) if c in q]
        revisions=[q for _,_,q in sentences(dst) if c in q]
        for x in originals:
            if not any(aligned(x,y,c) for y in revisions):
                problems.append("引文所在命题需复核 "+c)
            if AUTHOR_RE.match(c) and re.match(r"\s*(?:used|adopted|applied|employed)\b",x.partition(c)[2],re.I):
                if any(re.match(r"\s*(?:coined|invented|first proposed|originated)\b",y.partition(c)[2],re.I) for y in revisions):
                    problems.append("使用某术语不能改成首创 "+c)
    for who in (r"我们",r"(?<![你他她])我(?!们)",r"\bI\b",r"\bwe\b"):
        if re.search(who,src,re.I) and not re.search(who,dst,re.I):alerts.append("复核是否改变了作者人称")
    if not folded:
        # A simple one-sided reversal in a quantity-bearing paragraph requires correction.
        for up,down in (("increase","decrease"),("decrease","increase")):
            if (NUM.search(src) and re.search(FLAGS[up],src,re.I) and not re.search(FLAGS[up],dst,re.I)
              and len(re.findall(FLAGS[down],dst,re.I))>len(re.findall(FLAGS[down],src,re.I))):
                alerts.append("核对每个对象的比较基准与方向")
    return problems,alerts,folded
