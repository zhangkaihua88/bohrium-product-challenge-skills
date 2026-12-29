"""Locate short verbatim comparisons, never infer scientific equivalence."""
from collections import Counter
from difflib import SequenceMatcher
import re
from audit import CIT, NUM, aligned

def clauses(text):
    """Preserve citations, decimals, quotes, nested lists and author punctuation."""
    blocked={j for m in CIT.finditer(text) for j in range(m.start(),m.end())}
    pieces=[]
    at=0
    close=[]
    pairs={"(":")","（":"）","[":"]","“":"”","「":"」","《":"》"}
    for j,c in enumerate(text):
        if j in blocked:continue
        if c in pairs:close.append(pairs[c])
        elif close and c==close[-1]:close.pop()
        elif c=='"':
            if close and close[-1]==c:close.pop()
            else:close.append(c)
        if close:continue
        cut=c in "。！？；;!?\n"
        if c=="." and (j+1==len(text) or text[j+1].isspace()):
            cut=not re.search(r"\b(?:al|Mr|Dr|Fig|vs|Prof|[A-Z]|e\.g|i\.e)\.$",text[max(0,j-12):j+1])
        if cut:
            part=text[at:j+1].strip()
            if part:pieces.append(part)
            at=j+1
    rest=text[at:].strip()
    if rest:pieces.append(rest)
    # When a joined comparison repeats digits, retain both subjects and
    # point to the relevant clause. Do not cut through grouped numbers,
    # parenthetical citations, or a number's decimal separator.
    refined=[]
    for piece in pieces:
        if len(NUM.findall(piece))<2 or CIT.search(piece) or re.search(r"[（(“「]",piece):
            refined.append(piece);continue
        start=0
        for m in re.finditer(r"，[ \t]*|,\s+|\s+(?:but|whereas|while)\s+",piece):
            if NUM.search(piece[start:m.start()]) and NUM.search(piece[m.end():]):
                refined.append(piece[start:m.start()].strip());start=m.end()
        if piece[start:].strip():refined.append(piece[start:].strip())
    return refined

def measure(a,b):
    if a==b:return 8.0
    left,right=CIT.findall(a),CIT.findall(b)
    if left or right:
        shared=set(left)&set(right)
        if not shared:return -1.
        if any(not aligned(a,b,c) for c in shared):return -1.
    x,y=Counter(NUM.findall(a)),Counter(NUM.findall(b))
    if x and y and not x&y:return -1.
    # Use concrete phrase matches rather than token frequency or sentence length.
    aa,bb=(re.sub(r"[^\w]","",s.casefold()) for s in (a,b))
    if not aa or not bb:return -1.
    match=SequenceMatcher(None,aa,bb,autojunk=False)
    overlap=sum(n for _,_,n in match.get_matching_blocks() if n>=2)
    return (3. if left and right else 0.)+(.8 if x&y else 0.)+overlap/min(len(aa),len(bb))*.55+match.ratio()*.45

def locate(src,dst,regions=(),offset=0):
    """Link both ways to handle splits, moves and mergers. Leave absences explicit."""
    if regions:
        # A neighboring note can repeat the same interface message. Never
        # allow a removed selection to borrow that note as its replacement.
        pairs=[];removed=[];added=[]
        left=right=0
        for r in regions:
            a,b=(k-offset for k in r["range"])
            c,d=r["target"]
            unchanged=src[left:a]
            if unchanged!=dst[right:c]:raise ValueError("protected context mismatch")
            for s in clauses(unchanged):pairs.append([s,s,"选区外"])
            q,x,y=locate(src[a:b],dst[c:d])
            pairs.extend(q);removed.extend(x);added.extend(y)
            left=b;right=d
        if src[left:]!=dst[right:]:raise ValueError("protected suffix mismatch")
        for s in clauses(src[left:]):pairs.append([s,s,"选区外"])
        return pairs,removed,added
    a,b=clauses(src),clauses(dst)
    links=set()
    scores=[[measure(x,y) for y in b] for x in a]
    for i,row in enumerate(scores):
        if not row:continue
        j=max(range(len(row)),key=lambda j:(row[j],-abs(j-i)))
        if row[j]>=.2:links.add((i,j))
    for j in range(len(b)):
        if not scores:continue
        i=max(range(len(a)),key=lambda i:(scores[i][j],-abs(i-j)))
        if scores[i][j]>=.2:links.add((i,j))
    if not links and len(a)==len(b)==1:
        links.add((0,0))
    left=[q for i,q in enumerate(a) if not any(x==i for x,_ in links)]
    right=[q for j,q in enumerate(b) if not any(y==j for _,y in links)]
    pairs=[[a[i],b[j],"原文和改稿片段"] for i,j in sorted(links)]
    return pairs,left,right

def infer_method(src,paragraph):
    focus=" ".join(h["quote"] for h in paragraph["highlights"])
    if re.search(r"开展|进行|实施|加以|予以|\b(?:carry out|conduct|perform)\b",focus,re.I):return "verb"
    if re.search(r"先|随后|再|只有|拟|尚未|\b(?:then|first|before|after|plan)\b",focus,re.I):return "order"
    if re.search(r"相比|高于|低于|少出|多出|升高|降低|下降|\b(?:compared|higher|lower|than)\b",src,re.I):return "compare"
    if CIT.search(src):return "source"
    if re.search(r"换句话|也就是|重复|\bin other words\b",focus,re.I):return "merge"
    return "trim"
