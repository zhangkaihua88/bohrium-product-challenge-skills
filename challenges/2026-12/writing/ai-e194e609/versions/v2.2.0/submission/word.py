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

def selects_only(note):
    """Bind an exclusive instruction to its own live comment range, never to every highlight."""
    return bool(re.search(
        r"(?<!不)(?:只|仅)(?:可|能|允许|需)?(?:改写|改动|改|修订|修改|润色|编辑|调整|处理)(?:本|此|该)?(?:批注)?(?:所圈|框选|选中|划选|选区|选定|标黄|高亮)"
        r"|(?:选区|选中部分|批注范围)(?:外|以外)(?:的?文字)?(?:一律|均|保持|须)?(?:不[动改变]|锁定|原样|逐字)"
        r"|\b(?:only\s+(?:edit|change|revise|rewrite)|(?:edit|change|revise|rewrite)\s+only)\s+(?:the\s+|this\s+)?(?:selected|annotated|marked|selection|span\b)"
        r"|\b(?:keep|leave|preserve)\s+(?:everything|all text)\s+outside\s+(?:this|the)\s+(?:selection|range|span)",
        note,re.I))

def editable_ranges(p,i):
    """Return explicit permissions in raw paragraph coordinates. The printed tag is metadata."""
    src=strip_id(p["text"],i)
    if not src:return []
    begin=p["text"].index(src)
    end=begin+len(src)
    regions=[]
    for c in p["comments"]:
        if not selects_only(c["note"]):continue
        if re.search("标黄|高亮",c["note"]) and not any(h["range"]==c["range"] for h in p["highlights"]):
            raise ValueError("check the exact highlighted range against comment "+c["id"])
        a,b=c["range"]
        if b<=a or b<=begin or a>=end:
            raise ValueError("selected range is empty or outside the passage: comment "+c["id"])
        regions.append(dict(comment=c["id"],range=[max(a,begin),min(end,b)]))
    regions.sort(key=lambda x:x["range"])
    for u,v in zip(regions,regions[1:]):
        if u["range"][1]>v["range"][0]:
            raise ValueError("overlapping exclusive comments: verify scope")
    return regions

def scope_edits(p,i,d):
    """Preserve all literal context outside a selected span, in its original position."""
    src=strip_id(p["text"],i)
    offset=p["text"].index(src)
    regions=editable_ranges(p,i)
    pieces=d.get("parts")
    if pieces is not None and (not regions or d.get("rewrite") or not isinstance(pieces,list)
            or len(pieces)!=len(regions) or any(not isinstance(s,str) for s in pieces)):
        raise ValueError("parts requires exactly one string per editable range and no rewrite")
    if not regions:return []
    bounds=[offset]+[n for r in regions for n in r["range"]]+[offset+len(src)]
    fixed=[p["text"][a:b] for a,b in zip(bounds[::2],bounds[1::2])]
    if pieces is None:
        dst=d["rewrite"]
        if not dst.startswith(fixed[0]) or not dst.endswith(fixed[-1]):
            raise ValueError("text outside the editor's selection changed; restore the surrounding text or supply parts")
        start=len(fixed[0])
        pieces=[]
        for pos,separator in enumerate(fixed[1:],1):
            if pos==len(regions):end=len(dst)-len(separator)
            elif not separator or dst[start:].count(separator)!=1:
                raise ValueError("ambiguous boundary between selections; use parts in source order")
            else:end=dst.find(separator,start)
            if end<start:raise ValueError("missing read-only text between selections")
            pieces.append(dst[start:end]);start=end+len(separator)
    joined=fixed[0]
    for r,piece,tail in zip(regions,pieces,fixed[1:]):
        a,b=r["range"]
        r["target"]=[len(joined),len(joined)+len(piece)]
        r["source_text"]=p["text"][a:b]
        joined+=piece+tail
    if d.get("rewrite") and d["rewrite"]!=joined:
        raise ValueError("selection assembly mismatch")
    d["rewrite"]=joined
    return regions

def commission(doc):
    """Associate real instruction rows via same-row IDs and explicitly named literal columns."""
    groups=defaultdict(dict)
    for p in doc["paras"]:
        if not p["cell"]:continue
        k=p["cell"].rsplit("C",1)
        groups[k[0]].setdefault(k[1],[]).append(p)
    headings={}
    byid=defaultdict(list)
    for row,cells in groups.items():
        table=row.rsplit("R",1)[0]
        labels={col:" ".join(p["text"].strip() for p in ps) for col,ps in cells.items()}
        if any(re.fullmatch(r"(?:编辑|目标|段落)?编号|段号|ID|Edit ID|Edit|Section ID|Target",s,re.I) for s in labels.values()):
            headings[table]=labels
            continue
        head=headings.get(table,{})
        col_ids=[col for col,s in head.items() if re.fullmatch(r"(?:编辑|目标|段落)?编号|段号|ID|Edit ID|Edit|Section ID|Target",s,re.I)]
        refs=row_refs(" ".join(labels.get(c,"") for c in col_ids)) if col_ids else set()
        if not refs:continue
        locks=[]
        for c,label in head.items():
            if not re.fullmatch(r"(?:须|需|请)?(?:逐字保留|锁定原文|原样保留|不得改动|保留原句|锁定文字)(?:内容|片段)?|(?:keep |retain )?verbatim(?: text)?|locked (?:text|wording)",label,re.I):continue
            for p in cells.get(c,[]):
                txt=p["text"].strip()
                if txt and txt not in ("—","-","无","/","N/A"):
                    locks.append(dict(source=p["loc"],text=txt))
        for i in refs:
            byid[i].append(dict(row=row,locations=[p["loc"] for ps in cells.values() for p in ps],locks=locks,request=" · ".join(labels.values())))
    return dict(byid)

def table_locks(instructions,src):
    out=[]
    for entry in instructions:
        for lock in entry["locks"]:
            s=lock["text"]
            if s not in src and s.startswith(("“","「",'"')) and s.endswith(("”","」",'"')):s=s[1:-1]
            if s and s in src:out.append(s)
    return out

def from_comment_locks(p):
    locks=[]
    for mark in p["comments"]:
        note=mark["note"]
        if selects_only(note):continue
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
        if not selected and re.search(r"批注选区|被选文字|选中部分|圈选文字|选区原文|selected text|selected words|annotated span|selection unchanged",note,re.I):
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
