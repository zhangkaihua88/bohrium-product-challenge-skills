"""Selector resolution, exact alias mapping and bounded revision evidence."""
import difflib
import re
from collections import defaultdict

CURRENT={"current","active","latest","当前","现行","有效"}
OLD={"obsolete","superseded","archived","retired","historical","旧版","历史","过期"}
COPY={"alias","duplicate","copy","副本","别名"}

def many(x):
    return x if isinstance(x,list) else [] if x is None else [x]

def identity(value):
    if isinstance(value,dict):return str(value.get("id") or value.get("source") or "")
    return str(value or "")

def target_selectors(row):
    targets=many(row.get("target"))
    if len(targets)>1:raise ValueError("multiple targets need separate confirmation")
    target=targets[0] if targets else {}
    source=identity(target.get("source") or target.get("id")) if isinstance(target,dict) else identity(target)
    positions=[];quotes=[]
    for sel in many(target.get("selector")) if isinstance(target,dict) else []:
        if not isinstance(sel,dict):continue
        if sel.get("type")=="TextPositionSelector":positions.append(sel)
        if sel.get("type")=="TextQuoteSelector":quotes.append(sel)
    if "start" in row or "end" in row:positions.append(row)
    if len({str(q.get('exact')) for q in quotes})>1:raise ValueError("different quotes")
    chosen=None
    for s in positions:
        values=[s.get(k) for k in ("start","end")]
        if not all(re.fullmatch(r"[0-9]+",str(v)) for v in values):raise ValueError("invalid offset")
        pos=tuple(int(v) for v in values)
        if pos[0]>=pos[1] or (chosen and chosen!=pos):raise ValueError("offset conflict")
        chosen=pos
    return source,chosen

def annotation_fields(row,author,tags,comment):
    if isinstance(author,dict):author=author.get("name") or author.get("id") or ""
    bodies=[x for x in many(row.get("body")) if isinstance(x,dict)]
    if bodies:
        statements=[]
        for body in bodies:
            val=body.get("value")
            if not isinstance(val,str):continue
            if body.get("purpose")=="tagging":
                if val not in tags:tags.append(val)
            else:statements.append(val)
        comment=row.get("comment") or "\n".join(statements) or None
    return author,tags,comment

def registered_names(docs):
    index=defaultdict(set)
    for path,d in docs.items():
        for key in [path,d.get("source"),*d.get("aliases",[])]:
            if isinstance(key,str) and key:index[key].add(path)
        if d.get("doi") and not d["identity_conflict"] and not d.get("current_uncertain"):
            # Only a proved same-version byte copy may defer to a canonical name.
            index["doi:"+d["doi"]].add(d.get("current_copy") or path)
    return index

def resolve(row,direct,declared,docs,names,base,ident):
    """Never open a target URI. Aliases must be listed and unambiguous."""
    try:target,_=target_selectors(row)
    except ValueError: return direct,"selector_conflict",{}
    primary=identity(declared)
    sources=[x for x in (primary,target) if x]
    origins=[]
    for ref in dict.fromkeys(sources):
        relative=ref.replace("\\","/").removeprefix("./")
        if base and ":" not in relative:relative=base.rstrip("/")+"/"+relative
        candidates=names.get(relative,set()) | names.get(ref,set())
        match=re.fullmatch(r"(?i)(?:(?:https?://(?:dx\.)?doi\.org/)|doi:\s*)?(10\.\d{4,9}/\S+)",ref.strip())
        if match:
            candidates|=names.get("doi:"+match[1].lower(),set())
            if direct in docs and docs[direct].get("current_copy") in candidates and len(candidates)==1:
                candidates={direct}
        if primary==ref and direct in docs:candidates=candidates|{direct}
        if len(candidates)>1:return direct,"ambiguous_alias",{"reference":ref,"candidates":sorted(candidates)}
        if not candidates:return direct,"target_unresolved",{"reference":ref}
        origins.append(next(iter(candidates)))
    if len(set(origins))>1:return direct,"source_conflict",{"references":sources}
    if origins:
        path=origins[0]
        return path,None,{"references":sources,"resolved":path} if any(x!=path for x in sources) else {}
    if ident["doc_id"]:
        choices=[path for path,d in docs.items() if d["doc_id"]==ident["doc_id"] and (not ident["version"] or d["version"]==ident["version"])]
        if len(choices)==1:return choices[0],None,{"doc_id":ident["doc_id"],"version":ident["version"]}
    return direct,None,{}

def differences(before,after):
    """Line-level examples. An alignment is not a scientific correction."""
    def lines(pages):
        for page,s in enumerate(pages,1):
            for line,item in enumerate(s.split("\n"),1):
                if item.strip():yield page,line,item
    old,new=list(lines(before)),list(lines(after))
    if len(old)+len(new)>12000:return [],True
    def ref(items,i):
        page,line,text=items[i]
        return dict(segment=page,line=line,excerpt=text[:120],clipped=len(text)>120)
    matcher=difflib.SequenceMatcher(None,[x[2] for x in old],[x[2] for x in new])
    examples=[]
    for op,i,j,k,z in matcher.get_opcodes():
        if op=="equal":continue
        for delta in range(max(j-i,z-k)):
            if len(examples)>=4:return examples,True
            row=dict(operation=op)
            if i+delta<j:row["before"]=ref(old,i+delta)
            if k+delta<z:row["after"]=ref(new,k+delta)
            examples.append(row)
    return examples,False

def reconcile(families,docs,pages,edges,event):
    for family,paths in families.items():
        usable=[p for p in paths if p in pages and not docs[p]["identity_conflict"] and
            not docs[p].get("current_uncertain") and not docs[p]["parser"].get("ocr")]
        active=[p for p in usable if str(docs[p]["status"]).casefold() in CURRENT]
        if len(active)!=1:continue
        cur=active[0]
        current=docs[cur]
        seen=set()
        for p in usable:
            d=docs[p]
            role=str(d["status"]).casefold()
            if role in COPY and d["version"] and d["version"]==current["version"]:
                if d["sha256"]==current["sha256"]:
                    d["current_copy"]=cur
                else:
                    event(p,"alias bytes disagree with declared current version","查登记与两份原文；该副本不能代表当前版本")
                    d["identity_conflict"].append("alias_digest")
            if role not in OLD or not d["version"] or not current["version"] or d["version"]==current["version"]:continue
            key=(d["version"],d["sha256"])
            if key in seen:continue
            seen.add(key)
            changes,limited=differences(pages[p],pages[cur])
            edges.append(dict(type="version_change",doc_id=family,left=p,right=cur,
                versions=[d["version"],current["version"]],basis="登记旧版→现行；行差异仅作复核，未断定修订原因",
                same_bytes=d["sha256"]==current["sha256"],changes=changes,limited=limited))

