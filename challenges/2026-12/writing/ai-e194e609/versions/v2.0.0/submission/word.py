"""Read a Word main story in order, including tables, ranged comments and run highlights."""
from zipfile import ZipFile
from xml.etree import ElementTree as ET
from collections import defaultdict
import re

def local(q):
    return q.rsplit("}",1)[-1]

def attr(el,k,default=""):
    return next((v for a,v in el.attrib.items() if local(a)==k),default) if el is not None else default

def child(el,name):
    if el is not None:
        return next((c for c in el if local(c.tag)==name),None)

def xml(z,f):
    if z.getinfo(f).file_size>24_000_000:
        raise ValueError("Word XML too large for this reader")
    data=z.read(f)
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ValueError("DTD in Word")
    return ET.fromstring(data)

def read_doc(path):
    comments={}
    notes={}
    warnings=[]
    styles={}
    with ZipFile(path) as z:
        doc=xml(z,"word/document.xml")
        for part in ("comments","footnotes","endnotes"):
            f="word/"+part+".xml"
            if f not in z.namelist():
                continue
            for node in xml(z,f):
                key=attr(node,"id")
                val="\n".join("".join(q.text or "" for q in p.iter() if local(q.tag)=="t")
                              for p in node.iter() if local(p.tag)=="p")
                if part=="comments":comments[key]=val
                elif val:notes[part[:-1]+":"+key]=val
        if "word/styles.xml" in z.namelist():
            for s in xml(z,"word/styles.xml"):
                h=child(child(s,"rPr"),"highlight")
                if h is not None:styles[attr(s,"styleId")]=attr(h,"val")
    paras=[]
    active=set()
    tab_count=0

    def paragraph(p,cell):
        num="P%04d"%(len(paras)+1)
        prop=child(p,"pPr")
        style=attr(child(prop,"pStyle"),"val")
        text=""
        yellow=[]
        formatting=[]
        ranges={i:[0,None] for i in active}
        complex_parts=[]
        def walk(node,hi=False):
            nonlocal text
            t=local(node.tag)
            if t in ("del","moveFrom","pPr","rPr","instrText","delText"):return
            if t=="p" and node is not p:
                complex_parts.append("nested paragraph/text box")
                return
            if t in ("ins","moveTo","oMath","sym","fldChar","fldSimple","drawing","txbxContent","vanish","object"):
                complex_parts.append(t)
            if t in ("commentRangeStart","commentRangeEnd","commentReference"):
                i=attr(node,"id")
                if t=="commentRangeStart":
                    ranges[i]=[len(text),None]
                    active.add(i)
                elif t=="commentRangeEnd":
                    ranges.setdefault(i,[0,None])[1]=len(text)
                    active.discard(i)
                else:ranges.setdefault(i,[len(text),len(text)])
                return
            run_start=len(text)
            fmt=[]
            if t=="r":
                pr=child(node,"rPr")
                color=attr(child(pr,"highlight"),"val",styles.get(attr(child(pr,"rStyle"),"val"),styles.get(style,"")))
                hi=color.lower()=="yellow" or (not color and attr(child(pr,"shd"),"fill").lower()=="ffff00")
                if child(pr,"vanish") is not None:complex_parts.append("hidden")
                for tag in ("b","i","u","vertAlign","smallCaps","strike","rStyle"):
                    prop=child(pr,tag)
                    if prop is not None and attr(prop,"val") not in ("0","false","none","off"):
                        fmt.append(tag+"="+attr(prop,"val","on"))
            if t in ("footnoteReference","endnoteReference"):
                complex_parts.append(t.replace("Reference","")+":"+attr(node,"id"))
            piece=(node.text or "") if t=="t" else {"tab":"\t","br":"\n","cr":"\n","noBreakHyphen":"‑"}.get(t,"")
            if piece:
                start=len(text)
                text+=piece
                if hi:
                    if yellow and yellow[-1][1]==start:yellow[-1][1]=len(text)
                    else:yellow.append([start,len(text)])
            for x in node:walk(x,hi)
            if fmt and text[run_start:].strip():
                formatting.append(dict(range=[run_start,len(text)],quote=text[run_start:],properties=fmt))
        walk(p)
        marks=[]
        for i,(a,b) in sorted(ranges.items()):
            if b is None:b=len(text)
            if i not in comments:warnings.append(f"{num} missing comment {i}")
            marks.append(dict(id=i,range=[a,b],quote=text[a:b],note=comments.get(i,"")))
        paras.append(dict(loc=num,cell=cell,style=style,text=text,comments=marks,formatting=formatting,
                          highlights=[dict(range=[a,b],quote=text[a:b]) for a,b in yellow],
                          special=sorted(set(complex_parts))))
    def visit(node,cell=""):
        nonlocal tab_count
        kind=local(node.tag)
        if kind=="p":paragraph(node,cell)
        elif kind=="tbl":
            tab_count+=1
            prefix=(cell+"/" if cell else "")+"T"+str(tab_count)
            for i,row in enumerate((c for c in node if local(c.tag)=="tr"),1):
                for j,col in enumerate((c for c in row if local(c.tag)=="tc"),1):
                    visit(col,f"{prefix}R{i}C{j}")
        elif kind not in ("del","moveFrom"):
            for n in node:visit(n,cell)
    visit(child(doc,"body"))
    if active:warnings.append("open comment range "+",".join(sorted(active)))
    anchored={c["id"] for p in paras for c in p["comments"]}
    if set(comments)-anchored:warnings.append("unanchored comments "+",".join(sorted(set(comments)-anchored)))
    return dict(paras=paras,comments=comments,notes=notes,warnings=warnings)

ID=r"(?<![A-Za-z0-9])E[0-9]{2}(?![0-9A-Za-z])"
LEAD=re.compile(r"^\s*(?:[【\[（(〔［〈《#]\s*)?(E\d\d)(?![0-9A-Za-z])\s*(?:[】\]）)〕］〉》]\s*)?(?:[:：、.．|—]\s*)?")
TAG=re.compile(r"^\s*[【\[（(〔［〈《]\s*(E\d\d)\s*[｜|·:：\-—][^】\]）)〕］〉》\n]{1,48}[】\]）)〕］〉》]\s*")
TAIL=re.compile(r"\s*[【\[（(〔［](E\d\d)[】\]）)〕］]\s*$")
def strip_id(text,i):
    for rg in (TAG,LEAD,TAIL):
        m=rg.search(text)
        if m and m[1]==i:
            return (text[:m.start()]+text[m.end():]).strip()
    return text.strip()

def row_refs(txt):
    """Resolve a commissioning table's explicit ranges without expanding general prose."""
    ids=set(re.findall(ID,txt))
    for a,b in re.findall(r"\bE(\d\d)\s*(?:至|到|to|[-—–~～])\s*E(\d\d)",txt):
        ids.update("E%02d"%n for n in range(int(a),int(b)+1))
    return ids

def marker_info(p,i):
    text=p["text"]
    for pattern in (TAG,LEAD,TAIL):
        m=pattern.search(text)
        if m and m[1]==i:
            return dict(source="printed",printed=m[0].strip(),offset=list(m.span()))
    matched=[c["id"] for c in p["comments"] if i in re.findall(ID,c["note"])]
    if matched:return dict(source="comment",printed=None,comment_ids=matched)
    return dict(source="external",printed=None)

def from_comment_locks(p):
    locks=[]
    for mark in p["comments"]:
        note=mark["note"]
        if not re.search(r"逐字|原样保留|不得改动|保留原文|原句不动|verbatim|exact wording|unchanged",note,re.I):continue
        scope=mark["quote"] or p["text"]
        quoted=r"“[^”\n]+”|「[^」\n]+」|\"[^\"\n]+\""
        selected=[]
        for term in re.findall(quoted,note):
            if term in scope:selected.append(term)
            elif term[1:-1] in scope:selected.append(term[1:-1])
        for sentence in re.findall(r"[^。！？\n]+[。！？]",scope):
            clean=re.sub(r"^\s*[【\[(（]?[Ee]\d\d[】\])）]?\s*","",sentence.strip())
            if len(clean)>2 and re.search(re.escape(clean[:-1])+r"(?:[。！？])?(?:这|该)?(?:一)?句",note):
                selected.append(clean)
        if not selected and re.search(r"批注选区|被选文字|selected text|annotated span",note,re.I):
            selected.append(scope)
        if not selected:selected=re.findall(quoted,scope)
        for term in selected:
            if term and term not in locks:locks.append(term)
    return locks

def suggest(doc,ids):
    """Collect possible assignments; mapping must be confirmed by the editor."""
    rows=defaultdict(list)
    for p in doc["paras"]:
        if p["cell"]:rows[p["cell"].rsplit("C",1)[0]].append(p)
    found={i:[] for i in ids}
    prev=None
    for p in doc["paras"]:
        text=p["text"]
        if not text.strip():continue
        in_comment=" ".join(c["note"] for c in p["comments"])
        row=rows.get(p["cell"].rsplit("C",1)[0],[])
        row_ids=set(re.findall(ID," ".join(x["text"] for x in row)))
        prev_id=LEAD.match(prev["text"]) if prev and prev["cell"]==p["cell"] else None
        for i in ids:
            body=strip_id(text,i)
            if not body:continue
            labels=[]
            if body!=text.strip() and not (p["cell"] and not p["highlights"] and len(row_refs(text))>1):
                labels.append("inline")
            if i in re.findall(ID,in_comment):labels.append("comment")
            if prev_id and prev_id[1]==i and not strip_id(prev["text"],i):labels.append("preceding label")
            if p["highlights"] and row_ids=={i}:labels.append("table row")
            if labels:
                found[i].append(dict(loc=p["loc"],cell=p["cell"],basis=labels,highlight=bool(p["highlights"])))
        prev=p
    choices={}
    for i,candidates in found.items():
        main=[x for x in candidates if not x["cell"]]
        preferred=main or candidates
        yellow=[x for x in preferred if x["highlight"]]
        group=yellow or preferred
        choices[i]=group[0]["loc"] if len(group)==1 else ""
    return choices,found
