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
    "increase": r"多出|升高|上升|增加|增大|增高|高于|升至|更高|正相关|\b(?:higher|larger|greater|rose|increas\w*|positiv\w*)\b",
    "decrease": r"少出|降低|下降|减少|减小|低于|降至|更低|负相关|\b(?:lower|smaller|less|fell|declin\w*|decreas\w*|reduc\w*|negativ\w*)\b",
    "quantifier": r"[一二三四五六七八九十百千万两]+(?=[次项人类名个所组种班段条倍])|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|both|each)\b",
    "strength": r"证实|证明|必然|导致|造成|显著|普遍|所有|全部|驱动|促进|抑制|\b(?:prove\w*|demonstrat\w*|cause\w*|drives?|drove|resulted in|ensure\w*|universal\w*|all|always|significant\w*)\b"
}

def tokens(s):
    return dict(numbers=[re.sub(r"\s+","",n) for n in NUM.findall(s)], citations=CIT.findall(s))

def vicinity(s,c):
    out=[]
    for match in re.finditer(re.escape(c),s):
        left=re.split(r"[。！？\n；;]|(?<!\bet al)\.\s",s[:match.start()])[-1]
        right=re.split(r"[。！？\n；;]|\.\s",s[match.end():])[0]
        out.append(left[-60:]+c+right[:60])
    return out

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
    for category,pattern in FLAGS.items():
        x,y=[re.findall(pattern,s,re.I) for s in (a,b)]
        if len(x)!=len(y) or (category in {"quantifier","strength"} and Counter(map(str.casefold,x))!=Counter(map(str.casefold,y))):
            warnings.append(f"{category}: {x} → {y}")
    if CHINESE.findall(a)!=CHINESE.findall(b):
        warnings.append(f"check narrative authors: {CHINESE.findall(a)} → {CHINESE.findall(b)}")
    for c in dict.fromkeys(before["citations"]):
        if c in b and vicinity(a,c)!=vicinity(b,c):
            warnings.append(f"check claim attached to {c}: {vicinity(a,c)} → {vicinity(b,c)}")
    return errors,warnings

def witness_merges(src,dst,checks,mandate):
    """Certify many-to-one literal alignment, never a change of value.

    Only an explicit compression request can enable this exception. Different
    numeric roles and citations still need separate witnesses.
    """
    if not re.search(r"只留一次|只写一次|保留一次|不重复|重复.*合并|合并.*重复|避免重复|只报一次|once\b|redundant|repeated mention",mandate,re.I):return []
    def groups(s):
        result={}
        for m in NUM.finditer(s):
            result.setdefault(re.sub(r"\s+","",m.group()),[]).append(list(m.span()))
        return result
    old,new=groups(src),groups(dst)
    saved=[]
    for key,occ in old.items():
        if len(occ)<2 or len(new.get(key,[]))!=1:continue
        if any(key in tokens(c)["numbers"] for c in CIT.findall(src)):continue
        witnesses=[]
        for start,end in occ:
            choices=[]
            for j,row in enumerate(checks):
                if not isinstance(row,list) or len(row)!=3 or not all(isinstance(x,str) and x.strip() for x in row):continue
                a,b,_=row
                if src.count(a)!=1 or dst.count(b)!=1:continue
                if tokens(a)["numbers"]!=[key] or tokens(b)["numbers"]!=[key]:continue
                if a.strip()==src[start:end].strip() or b.strip()==dst[slice(*new[key][0])].strip():continue
                if src.index(a)<=start and end<=src.index(a)+len(a):choices.append(j)
            if not choices:break
            witnesses.append(choices[0])
        if len(set(witnesses))!=len(occ):continue
        # An unchanged number can denote different groups. Never infer identity from the value.
        polarity=set()
        for j in witnesses:
            for flag in ("increase","decrease"):
                if re.search(FLAGS[flag],checks[j][0],re.I):polarity.add(flag)
        if len(polarity)>1:continue
        saved.append(dict(literal=key,source=occ,target=new[key][0],check_rows=[j+1 for j in witnesses]))
    return saved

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


# Two high-precision contradictions. Only block when the complete local
# subject, comparator and measured amount (or author and object) agree.
_OPPOSITES=[("多出","少出"),("增加","减少"),("升高","降低"),("上升","下降"),("延长","缩短"),("多","少"),("高","低")]
_REVERSE={x:y for a,b in _OPPOSITES for x,y in ((a,b),(b,a))}
_DIFFERENCE=re.compile(r"([^\s，。；：！？,;]{1,26}?比[^\s，。；：！？,;]{1,26}?)("+"|".join(_REVERSE)+r")\s*(\d+(?:\.\d+)?\s*[\w%％°℃]*)$")
def direct_conflicts(a,b):
    def observations(text):
        # Resolve an explicit fronted topic before matching the same comparison.
        text=re.sub(r"(^|[。；\n])从([^，。；！？]{1,16}?)(?:来看|看)，",r"\1\2",text)
        for clause in re.split(r"[，。；：！？,;\n]",text):
            m=_DIFFERENCE.fullmatch(clause.strip())
            if m and not re.search(r"不|未|否|没有|并非",m[1]):
                yield ((m[1],re.sub(r"\s+","",m[3])),m[2])
    old,new=set(observations(a)),set(observations(b))
    for item,d in sorted(old-new):
        if (item,_REVERSE[d]) in new-old:
            yield "比较方向改变，请核对 "+item[0]+d+item[1]
    def reported(text):
        for c in CIT.finditer(text):
            if not AUTHOR_RE.match(c[0]):continue
            predicate=re.match(r"\s+(used|adopted|cited|mentioned|applied|employed|coined|invented|devised|first proposed|originated)\s+([^.\n;!?。！？；]+)",text[c.end():],re.I)
            if predicate:
                role="origin" if re.match(r"coined|invented|devised|first|originated",predicate[1],re.I) else "use"
                yield ((c[0],predicate[2].strip().casefold()),role)
    old,new=set(reported(a)),set(reported(b))
    for item,role in sorted(old-new):
        if role=="use" and (item,"origin") in new-old:
            yield "作者使用或提及不等于首创，请核对 "+item[0]+" "+item[1]

def audit(src,d,allow_keep=False,language="auto",merges=()):
    dst=d.get("rewrite","")
    removed=[m["literal"] for m in merges for _ in range(len(m["source"])-1)]
    errors,warnings=compare(src,dst,removed)
    errors.extend(direct_conflicts(src,dst))
    if not dst.strip() or dst.strip()!=dst or re.match(r"^[【\[(（#\s]*E\d\d",dst) or re.search(r"\n\s*\n",dst):
        errors.append("empty, label, whitespace or multiple paragraphs")
    if dst==src and not allow_keep:
        errors.append("unchanged without explicit permission")
    if language=="en" and len(re.findall("[a-zA-Z]",dst))<min(8,len(src)//2):
        errors.append("expected English")
    if not isinstance(d.get("change"),str) or not d.get("change","").strip():
        errors.append("missing change")
    for lock in d["locks"]:
        if not lock or lock not in src or src.count(lock)!=dst.count(lock):
            errors.append("verbatim lock changed or anchor absent: "+repr(lock))
    checks=d["checks"]
    if not checks:errors.append("missing paired evidence")
    good=[]
    for i,row in enumerate(checks,1):
        if not isinstance(row,list) or len(row)!=3 or not all(isinstance(s,str) and s.strip() for s in row):
            errors.append(f"check {i}: need [source span, rewrite span, relation]")
        elif row[0] not in src or row[1] not in dst:
            errors.append(f"check {i}: substring mismatch")
        else:
            good.append(row)
            if Counter(tokens(row[0])["numbers"])!=Counter(tokens(row[1])["numbers"]):
                warnings.append(f"check {i}: numbers differ in paired quotes")
            for name in ("increase","decrease","qualification","negation","prospective","strength","example"):
                if bool(re.search(FLAGS[name],row[0],re.I))!=bool(re.search(FLAGS[name],row[1],re.I)):
                    warnings.append(f"check {i}: compare {name} locally")
    for col,side in enumerate((src,dst)):
        for clause in re.split(r"[。！？\n；;]|(?<!\bet al)\.\s",side):
            if not (NUM.search(clause) or any(re.search(p,clause,re.I) for p in FLAGS.values())):continue
            if not any(row[col].strip("。，,.!?;； ") in clause or clause in row[col] for row in good):
                warnings.append(("source" if col==0 else "rewrite")+" clause missing a direct check: "+clause[:85])
    for c in dict.fromkeys(tokens(src)["citations"]):
        if not any(aligned(a,b,c) for a,b,_ in good):
            errors.append("give single-sentence quotes preserving the citation and its own claim terms: "+c)
    return errors,warnings
