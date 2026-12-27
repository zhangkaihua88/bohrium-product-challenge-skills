"""Reproducible reading ledger. See SKILL.md for the one-command build."""
from pathlib import Path, PurePosixPath
import sqlite3, hashlib, csv, io, json, re, os, stat, argparse, shutil, sys
import fnmatch
from collections import defaultdict
from readers import extract
from lookup import norm, connect, lookup, whole_number_boundaries, flatten, audit_result
from provenance import target_selectors, annotation_fields, registered_names, resolve, reconcile

VERSION = "2.1.0"
LIMIT = 128*1024*1024
def sha(b):return hashlib.sha256(b).hexdigest()
def js(v):return json.dumps(v,ensure_ascii=False,sort_keys=True)
def dump(path,v):path.write_text(json.dumps(v,indent=2,ensure_ascii=False)+"\n","utf8")
def load(path):return json.loads(path.read_text("utf-8-sig"))
def first(r,*keys,default=""):
    for k in keys:
        if k in r and r[k] is not None and r[k]!="":return r[k]
    return default
def array(v):
    if isinstance(v,list):return v
    return [x.strip() for x in re.split("[;,|，；]",str(v or "")) if x.strip()]
def stable(*values):return sha(js(values).encode())[:20]
def relname(raw):
    s=str(raw or "").replace("\\","/")
    p=PurePosixPath(s)
    if not p.parts or p.is_absolute() or ".." in p.parts or ":" in s or "\0" in s:raise ValueError("unsafe or missing relative path")
    return str(p)
def joined(base,raw):
    x=relname(raw)
    return (base.rstrip("/")+"/" if base else "")+x
def denied(r):
    return r.get("readable") is False or r.get("can_read") is False or bool(
        re.search(r"no[-_ ]?read|forbidden|denied|restricted|private|blocked|unreadable|禁读|禁止读|无权限|不可读|受限|^none$|^false$",
        norm(first(r,"permission","access","permissions","权限"))))
def pathof(r):
    return first(r,"path","file_path","relative_path","source_path","original_path","file","filename","source","路径","文件")
def meta(r):
    return dict(doc_id=str(first(r,"doc_id","document_id","work_id","family_id","paper_id","item_id","文献号")),
        title=first(r,"title","name","标题"),version=str(first(r,"version","revision","edition","version_id","版本")),
        status=first(r,"status","version_status","role","state","状态"),
        source=first(r,"url","doi","origin","provenance","source_url","来源"),
        permission=first(r,"permission","access","permissions","权限"),
        expected_sha256=str(first(r,"expected_sha256","sha256","file_sha256","SHA256")).lower().removeprefix("sha256:"),
        author=first(r,"authors","author","creator","作者"),date=first(r,"date","created","year","issued","日期"),
        tags=array(first(r,"tags","labels","标签")))
def parse_sidecar(path,data):
    s=data.decode("utf-8-sig")
    ext=Path(path).suffix.lower()
    if ext in (".csv",".tsv"):return list(csv.DictReader(io.StringIO(s),delimiter="," if ext==".csv" else "\t"))
    if ext in (".ndjson",".jsonl"):return [json.loads(line) for line in s.splitlines() if line.strip()]
    return json.loads(s)

def catalog_rows(data, role):
    groups={"files":"documents","documents":"documents","library":"documents","materials":"documents",
            "records":"documents","metadata":"documents","items":"documents","versions":"documents",
            "marks":"marks","annotations":"marks","highlights":"marks","notes":"marks"}
    if isinstance(data,list):
        for i,row in enumerate(data):
            if isinstance(row,dict):yield role,row,"/"+str(i)
    elif isinstance(data,dict):
        if pathof(data) or (role=="marks" and data.get("target")):
            yield role,data,""
        for key,v in data.items():
            if key in groups and isinstance(v,(list,dict)):
                nested=role if key in ("items","records") and role in ("marks","documents") else groups[key]
                for target,row,ref in catalog_rows(v,nested):yield target,row,"/"+key+ref

def span(text,a,b):
    return dict(start=a,end=b,line=text.count("\n",0,a)+1,line_end=text.count("\n",0,max(a,b-1))+1,
                exact=text[a:b],prefix=text[max(0,a-36):a],suffix=text[b:b+36])

def compact(s):
    # Fold whitespace only. Preserve digits, case, punctuation, and token boundaries.
    idx=[]; chars=[]
    for m in re.finditer(r"\s+|\S",s):
        idx.append(m.span())
        chars.append(" " if m[0].isspace() else m[0])
    return "".join(chars),idx

def continuous(layout,first,last):
    """Check physical continuation within a text block; reject column/section jumps."""
    if not layout or first==last:return True
    if not (1<=first<last<=len(layout)):return False
    for i in range(first,last):
        k,(x1,y1,x2,y2)=layout[i-1]
        j,(a1,b1,a2,b2)=layout[i]
        if j!=k or b1<=y1 or min(a2,x2)<=max(a1,x1) or b1-y2>1.8*max(b2-b1,y2-y1):return False
    return True

def candidates(pages,quote,prefix="",suffix="",layout=None):
    if not isinstance(quote,str) or not quote.strip():return []
    out=[]
    needle=re.sub(r"\s+"," ",quote)
    left=re.sub(r"\s+"," ",prefix or "")
    right=re.sub(r"\s+"," ",suffix or "")
    for n,text in enumerate(pages,1):
        if needle not in text and not re.search(r"\s",needle) and not layout:continue
        flat,idx=compact(text)
        forms=[(flat,idx)]
        if layout and re.search(r"[\u00adﬀﬁﬂﬃﬄ]|-\s*\n",text):
            forms.append(flatten(text,mapping=True))
        seen=set()
        for view,offsets in forms:
            start=0
            while (i:=view.find(needle,start))!=-1:
                start=i+1
                j=i+len(needle)
                a,b=offsets[i][0],offsets[j-1][1]
                if (a,b) in seen or not whole_number_boundaries(text,a,b):continue
                if (i and offsets[i-1]==offsets[i]) or (j<len(offsets) and offsets[j]==offsets[j-1]):continue
                seen.add((a,b))
                raw=text[a:b]
                method="exact" if raw==quote else "whitespace" if re.sub(r"\s+"," ",raw)==needle else "pdf_wrap"
                out.append(dict(page=n,**span(text,a,b),method=method,
                              context_ok=view[:i].endswith(left) and view[j:].startswith(right)))
                if len(out)>=101:return out
    return out

def selector(mark):
    raw=first(mark,"quote","exact","highlight","selected_text","annotationText","excerpt","原文","引文")
    if isinstance(raw,dict): return raw
    target=mark.get("target",{})
    if isinstance(target,list):target=target[0] if target else {}
    selectors=target.get("selector",[]) if isinstance(target,dict) else []
    for sel in selectors if isinstance(selectors,list) else [selectors]:
        if isinstance(sel,dict) and sel.get("type")=="TextQuoteSelector":
            return dict(exact=sel.get("exact"),prefix=sel.get("prefix",mark.get("prefix")),suffix=sel.get("suffix",mark.get("suffix")),
                        conflict=bool(raw and raw!=sel.get("exact")))
    return dict(exact=raw,prefix=mark.get("prefix"),suffix=mark.get("suffix"))

def locate(mark,pages,native,ocr_pages,unit,layout=None):
    state,hits,alternatives=locate_text(mark,pages,native,ocr_pages,unit,layout)
    if layout:
        for h in hits+alternatives:
            lines=layout.get(str(h['page']),[])
            if lines and h['line_end']<=len(lines):
                h['rects']=[box for _,box in lines[h["line"]-1:h['line_end']]]
                if not native and h in hits and not continuous(lines,h["line"],h["line_end"]):
                    return "layout_conflict",[],hits
    return state,hits,alternatives

def locate_text(mark,pages,native,ocr_pages,unit,layout):
    def num(k):
        v=mark.get(k)
        if v in (None,""):return None
        try:return int(v)
        except (ValueError,TypeError):return -1
    page,line=num("page"),num("line")
    if page is None and num("pageIndex") is not None:page=num("pageIndex")+1
    sel=selector(mark)
    q=sel.get("exact")
    if native:
        page=page or 1
        hits=[dict(page=page,**span(pages[page-1],a,b),method="native") for a,b in mark["spans"]]
        if not hits:return "no_text_target",[],[]
        if mark.get("incomplete"):return "partial_geometry",[],hits
    else:
        if not isinstance(q,str) or not q.strip():return "no_quote",[],[]
        if sel.get("conflict"):return "selector_conflict",[],[]
        _,pos=target_selectors(mark)
        if pos is not None:
            # A stale position is a conflict, never permission to silently jump to another occurrence.
            start,end=pos
            n=page if page is not None else (1 if len(pages)==1 else None)
            if n is None or n<1 or n>len(pages) or (page is not None and unit!="page"):
                return "locator_conflict",[],[]
            text=pages[n-1]
            squash=lambda s:re.sub(r"\s+"," ",s or "")
            if not (whole_number_boundaries(text,start,end) and squash(text[start:end])==squash(q)
                    and squash(text[:start]).endswith(squash(sel.get("prefix")))
                    and squash(text[end:]).startswith(squash(sel.get("suffix")))
                    and (line is None or text.count("\n",0,start)+1==line)):
                return "locator_conflict",[],candidates(pages,q)[:6]
            item=dict(page=n,**span(text,start,end),method="position_and_quote")
            if str(n) in ocr_pages:return "ocr_review",[],[item]
            return "anchored",[item],[]
        hits=candidates(pages,q,sel.get("prefix"),sel.get("suffix"),layout)
        if not hits:return "quote_absent",[],[]
        if len(hits)>100:return "too_many_matches",[],hits[:10]
        good=[h for h in hits if h["context_ok"] and
            (page is None or (unit=="page" and h["page"]==page)) and (line is None or h["line"]==line)]
        if not good:return "locator_conflict",[],hits[:10]
        if len(good)!=1:return "ambiguous",[],good[:10]
        hits=good
    if any(str(x["page"]) in ocr_pages for x in hits):return "ocr_review",[],hits
    return "anchored",hits,[]

def record_text(r):
    note=r.get("note",{})
    return norm(" ".join(str(v or "") for v in (r.get("text"),r.get("comment"),note.get("agent_summary"),note.get("use"),
        r.get("declared_quote"),r.get("context"),
        r["path"],r["doc_id"],r["version"],r["title"],r.get("author"),r.get("date"),r.get("tags"),
        r.get("mark_id"),r.get("color_meaning"),r.get("type"),r.get("source"),r.get("aliases"))))

def build_index(dest,docs,pages,cards):
    db=dest/"index.sqlite"
    c=sqlite3.connect(db)
    c.execute("CREATE TABLE records(id INTEGER PRIMARY KEY, kind, doc, version, review, search, payload)")
    c.execute("CREATE INDEX scope ON records(doc,version,kind,review)")
    c.execute("CREATE TABLE locations(path TEXT,page INTEGER,line INTEGER,record INTEGER)")
    c.execute("CREATE INDEX page_line ON locations(path,line,page)")
    def add(kind,d,text,review,**more):
        row={k:d.get(k,"") for k in ("doc_id","path","status","version","title","author","date","tags","sha256","source","aliases","doi")}
        row.update(kind=kind,text=text,review=bool(review),current_uncertain=bool(d.get("current_uncertain")),**more)
        search=record_text(row) if kind!="passage" else norm(text)
        if row.get("continuation"):search+=" "+flatten(text+"\n"+row["continuation"])
        if kind=="document" and row["doi"]:search+=" "+norm(row["doi"])
        cursor=c.execute("INSERT INTO records(kind,doc,version,review,search,payload) VALUES(?,?,?,?,?,?)",
                  (kind,row["doc_id"],row["version"],int(review),search,js(row)))
        if kind=="passage":
            c.execute("INSERT INTO locations VALUES(?,?,?,?)",(row["path"],row["page"],row["line"],cursor.lastrowid))
    for path,d in docs.items():
        if d["state"] not in ("read","recovered","partial"):continue
        suspect=bool(d.get("identity_conflict"))
        add("document",d,"",suspect)
        for n,text in enumerate(pages.get(path,[]),1):
            pos=0
            lines=text.split("\n")
            layout=d.get("parser",{}).get("layout",{}).get(str(n),[])
            for line,raw_line in enumerate(lines,1):
                s=raw_line.removesuffix("\r")
                extra={}
                if layout and line<len(lines) and len(s)<800 and continuous(layout,line,line+1):
                    extra["continuation"]=lines[line][:800].removesuffix("\r")
                for cut in range(0,len(s),800):
                    if s[cut:cut+800].strip():
                        add("passage",d,s[cut:cut+800],suspect or str(n) in d.get("parser",{}).get("ocr",{}),
                            page=n if d["unit"]=="page" else None,line=line,start=pos+cut,end=pos+cut+len(s[cut:cut+800]),**extra)
                pos+=len(raw_line)+1
    for card in cards:
        d=docs.get(card["path"],dict(path=card["path"]))
        context=" ".join(a["prefix"].split("\n")[-1][-24:]+a["exact"]+a["suffix"].split("\n")[0][:24] for a in card["anchors"])
        add("card",d,card["evidence"],card["state"]!="anchored",context=context,current_copy=d.get("current_copy"),
            declared_quote=selector(card["original"]).get("exact") or None,**{k:card[k] for k in
            ("mark_id","id","author","date","tags","comment","note","anchors","color_meaning","type","state","origin")})
    mode="filtered scan"
    try:
        c.execute("CREATE VIRTUAL TABLE grams USING fts5(search, tokenize='trigram')")
        c.execute("INSERT INTO grams(rowid,search) SELECT id, search FROM records")
        mode="FTS5 trigram"
    except sqlite3.OperationalError:
        c.execute("DROP TABLE IF EXISTS grams")
    count=dict(c.execute("SELECT kind, COUNT(*) FROM records GROUP BY kind"))
    c.commit()
    c.close()
    shutil.copyfile(Path(__file__).with_name("lookup.py"),dest/"lookup.py")
    return dict(engine=mode,sqlite=sqlite3.sqlite_version,rows=count,file="index.sqlite",sha256=sha(db.read_bytes()))

def build(root,dest,plan,restore=False,mirror=False,ocr=None):
    root,dest=Path(root).resolve(strict=True),Path(dest).resolve()
    if not root.is_dir() or dest==root or root in dest.parents or dest in root.parents:
        raise ValueError("input and output must be separate trees")
    if dest.exists() and any(dest.iterdir()):raise ValueError("use a fresh output directory")
    dest.mkdir(parents=True,exist_ok=True)
    files,controls,docs,pages={},set(),{},{}
    dirs,ops,issues,edges,annotations=[],[],[],[],[]
    case={}
    denied_globs=list(plan.get("deny",[]))
    if not isinstance(plan.get("deny",[]),list):raise ValueError("deny must be a list")
    def refuse(path):
        return any(fnmatch.fnmatchcase(path.casefold(),x.casefold()) or
                   path.casefold().startswith(x.casefold().rstrip("/")+"/") for x in denied_globs)
    def event(path,reason,remedy="核对登记、权限与原件，在新目录重新运行"):
        issues.append(dict(path=path,issue=reason,recovery=remedy))
    def walk(folder):
        for e in sorted(folder.iterdir(),key=lambda p:p.name):
            p=e.relative_to(root).as_posix()
            try:
                st=e.lstat()
                if e.is_symlink() or (hasattr(e,"is_junction") and e.is_junction()) or not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
                    files[p]=dict(path=p,state="skipped_link_or_special")
                    event(p,"special file or link","确认实际授权原件，不追踪链接")
                elif stat.S_ISDIR(st.st_mode):
                    dirs.append(dict(path=p,mode=stat.filemode(st.st_mode)))
                    if refuse(p):event(p,"directory denied")
                    else:walk(e)
                else:
                    files[p]=dict(path=p,bytes=st.st_size,mode=stat.filemode(st.st_mode),state="pending")
            except OSError as exc:
                event(p,type(exc).__name__)
                files[p]=dict(path=p,state="unreadable")
    walk(root)
    def read(path):
        row=files[path]
        try:
            if row["state"]!="pending":return None
            if refuse(path):
                row["state"]="denied"
                event(path,"denied","申请授权，未读正文、未计算哈希")
                return None
            if row["bytes"]>LIMIT:raise ValueError("size limit")
            data=(root/path).read_bytes()
            row.update(sha256=sha(data),state="read")
            return data
        except Exception as exc:
            row["state"]="failed"
            event(path,str(exc))
    declarations=defaultdict(list)
    def add_rows(data,role,origin,base=""):
        before=sum(len(xs) for xs in declarations.values())+len(annotations)
        for group,row,ref in catalog_rows(data,role):
            provenance=dict(file=origin,pointer=ref)
            if group=="marks":
                annotations.append((row,provenance,False,base))
                continue
            if not pathof(row):continue
            try: path=joined(base,pathof(row))
            except ValueError as exc:
                event(origin,str(exc)+" "+ref);continue
            if denied(row):denied_globs.append(path)
            declarations[path].append(dict(fields=row,origin=provenance))
        return sum(len(xs) for xs in declarations.values())+len(annotations)-before
    add_rows(plan,"documents","plan.json")
    explicit=plan.get("sidecars",{})
    resources={}
    for p in files:
        file=Path(p)
        if p in explicit:resources[p]=explicit[p]
        elif p in ("case.json","task.md"):resources[p]="case" if p=="case.json" else "instructions"
        elif plan.get("auto",True) and file.suffix.lower() in (".csv",".tsv",".json",".ndjson",".jsonl"):
            if re.search(r"annot|mark|highlight|^(reading[-_])?(notes?|comments?)$|批注|划线|摘录",file.stem,re.I):resources[p]="marks"
            elif re.search(r"manifest|catalog|registr|metadata|inventory|file_list|versions|清单|元数据|登记",file.stem,re.I):resources[p]="documents"
    for p in set(explicit)-files.keys():event(p,"missing sidecar")
    for p,role in sorted(resources.items(),key=lambda x:({"case":0,"documents":1,"marks":2}.get(x[1],3),x[0])):
        if role=="content":continue
        controls.add(p)
        files[p]["role"]=role
        data=read(p)
        if data is None or role=="instructions":continue
        try:
            obj=parse_sidecar(p,data)
            if role=="case":
                case=obj
                if not plan.get("auto",True):continue
            count=add_rows(obj,role,p,plan.get("bases",{}).get(p,""))
            files[p]["imported"]=count
            if not count and role!="case":event(p,"unmapped sidecar","读原字段，设置 sidecars 或在 plan 中映射行")
        except Exception as exc:event(p,"sidecar "+str(exc))
    palette=plan.get("legend",{})
    for p in sorted((set(files)|set(declarations))-controls):
        f=files.get(p,dict(path=p,state="missing"))
        refs=declarations.get(p,[])
        md=meta({})
        conflicts=[]
        aliases=[]
        for source in refs:
            fields=source["fields"]
            aliases+=array(first(fields,"aliases","alias"))
            for k,value in meta(fields).items():
                if value:
                    if md[k] and md[k]!=value and k in ("version","doc_id","expected_sha256","status"):
                        conflicts.append(k)
                    md[k]=value
        md["status"]=plan.get("status_map",{}).get(str(md["status"]),md["status"])
        docs[p]=d=dict(**md,path=p,declarations=refs,aliases=aliases,original_state="absent" if p not in files else "present",
                      identity_conflict=conflicts)
        if conflicts:event(p,"metadata conflict "+str(conflicts))
        if p in files:data=read(p)
        else:
            data=None
            if refuse(p):f.update(state="denied");event(p,"missing and restricted")
        d.update(f)
        if data is not None and d["expected_sha256"] and sha(data)!=d["expected_sha256"]:
            d["identity_conflict"].append("sha256")
            event(p,"digest mismatch","隔离待核，不作恢复源或已证实锚点")
        if data is not None:ops.append(dict(action="read",path=p,sha256=d["sha256"],bytes=len(data)))
    byhash=defaultdict(list)
    for p,d in docs.items():
        if d.get("sha256") and not d["identity_conflict"]:byhash[d["sha256"]].append(p)
    families=defaultdict(list)
    for p,d in docs.items():
        if d["doc_id"]:families[d["doc_id"]].append(p)
    for doc_id,paths in families.items():
        active=[p for p in paths if norm(docs[p]["status"]) in ("current","active","latest","现行","当前","有效")]
        unknown=[p for p in paths if p not in active and norm(docs[p]["status"]) not in
                 ("alias","duplicate","copy","obsolete","superseded","archived","withdrawn","retired","historical","旧版","历史","过期","撤回","副本","别名")]
        if unknown and len(paths)>1:
            event(doc_id,"ambiguous_version_status "+str(unknown),"核实管理说明后用 status_map 映射，未澄清前不进 --current")
            for p in paths:docs[p]["current_uncertain"]=True
        if len({(docs[p]["version"],docs[p].get("sha256")) for p in active})>1:
            event(doc_id,"multiple current records","按管理说明核查，禁止按时间或文件名替代")
            for p in active:docs[p]["identity_conflict"].append("multiple_current")
        for p in paths:
            if p==paths[0]:continue
            before=docs[paths[0]]
            edges.append(dict(type="same_declared_work",left=paths[0],right=p,doc_id=doc_id,
                versions=[before["version"],docs[p]["version"]],statuses=[before["status"],docs[p]["status"]],
                basis=[x["origin"] for key in (paths[0],p) for x in docs[key]["declarations"]],
                scope="administrative, not a claim about scientific revision"))
    native_owners={}
    parsed={}
    for p,d in docs.items():
        if d["state"]=="missing":
            sources=[s for s in byhash[d["expected_sha256"]] if not docs[s]["identity_conflict"]]
            if restore and sources and not d["identity_conflict"]:
                d.update(recovered_from=sources[0],state="recovered",sha256=d["expected_sha256"])
            else:
                event(p,"missing","核查同哈希副本与复制授权，必要时加 --restore")
                continue
        if d["state"] not in ("read","recovered"):continue
        source=d.get("recovered_from",p)
        try:
            data=(root/source).read_bytes()
            if sha(data)!=d["sha256"]:raise ValueError("changed since inventory")
            if d.get("recovered_from") or (mirror and not d["identity_conflict"]):
                target=dest/"library"/p
                target.parent.mkdir(exist_ok=True,parents=True)
                with target.open("xb") as f:f.write(data)
                if sha(target.read_bytes())!=d["sha256"]:raise ValueError("copy digest mismatch")
                d.update(output=target.relative_to(dest).as_posix(),bytes=len(data))
                ops.append(dict(action="restore" if source!=p else "mirror",source=source,path=p,target=d["output"],
                    before="absent",sha256=d["sha256"],verified=True,undo="remove this derived copy only"))
                if source!=p:edges.append(dict(type="recovered_from",left=p,right=source,basis=d["sha256"]))
            suffix=Path(p).suffix.lower()
            key=(d["sha256"],suffix)
            if key not in parsed:parsed[key]=extract(data,suffix,ocr)
            texts,marks,warnings,parser=parsed[key]
            unit="page" if "PDF" in parser["engine"] or parser["engine"]=="pdftotext" or len(texts)>1 else "stream"
            if not any(t.strip() for t in texts):warnings.append("no extractable text")
            pages[p]=texts
            d.update(parser=parser,unit=unit,segments=len(texts),native_annotations=len(marks),
                     streams=[sha(s.encode()) for s in texts])
            if texts and ("PDF" in parser["engine"] or parser["engine"]=="pdftotext"):
                doi_line=re.search(r"(?im)^[ \t]*DOI\s*:\s*(?:https?://(?:dx\.)?doi\.org/)?(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)[ \t]*$",texts[0][:3200])
                if doi_line:
                    d.update(doi=doi_line[1].rstrip(".,;").lower(),doi_basis=dict(page=1,line=texts[0].count("\n",0,doi_line.start())+1))
                if not d.get("author") and parser.get("metadata",{}).get("author"):d.update(author=parser["metadata"]["author"])
            if not d["title"]:
                title=parser.get("metadata",{}).get("title")
                heading=re.search(r"^#\s+(.+)",texts[0] if texts else "",re.M)
                if title or heading:
                    d.update(title=title or heading[1],title_basis="embedded" if title else "heading")
            if warnings:d.update(state="partial")
            for warning in warnings:event(p,warning,"检查页面、软件与原图，按需补映射")
            for i,m in enumerate(marks):
                native_key=(d["sha256"],i)
                if native_key in native_owners:
                    native_owners[native_key].setdefault("identical_copies",[]).append(p)
                    continue
                origin=dict(file=p,native=i)
                native_owners[native_key]=origin
                annotations.append((dict(**m,path=p),origin,True,""))
        except Exception as exc:
            d.update(state="failed")
            event(p,str(exc),"检查文件、加密与读取组件，保留哈希，重拿授权原件")
    seen={}
    for p,d in docs.items():
        h=d.get("sha256")
        if not h:continue
        if h in seen:edges.append(dict(type="same_bytes",left=seen[h],right=p,basis=h,
                                        scope="not independent evidence; do not merge reader marks"))
        else:seen[h]=p
    reconcile(families,docs,pages,edges,event)
    names=registered_names(docs)
    # Only an explicitly requested, unique source excerpt can become a new card.
    for j,req in enumerate(plan.get("queries",[])):
        if not req.get("capture"):continue
        key=str(req.get("id",j))
        phrase=req["capture"] if isinstance(req["capture"],str) else req.get("query","")
        if not phrase or not isinstance(phrase,str) or len(phrase.strip())<3:
            event(key,"capture needs an exact phrase");continue
        choices=[]
        for p,texts in pages.items():
            d=docs[p]
            if d["identity_conflict"] or d.get("current_uncertain") or d["parser"].get("ocr"):continue
            if req.get("doc") and str(req["doc"])!=d["doc_id"]:continue
            if req.get("version") and str(req["version"])!=d["version"]:continue
            if req.get("source") and req["source"]!=p:continue
            if req.get("current") and norm(d["status"]) not in ("current","active","latest","现行","当前","有效"):continue
            if d.get("current_copy") and not req.get("source"):continue
            matches=candidates(texts,phrase,layout=d["parser"].get("layout"))
            for h in matches:
                choices.append((p,h))
        if len(choices)!=1:
            event(key,"capture: "+str(len(choices))+" matches","给出实际路径和更具体的短引，勿把问题当作原文")
            continue
        p,h=choices[0]
        mark=dict(id="excerpt-"+key,type="agent_excerpt",path=p,quote=phrase,
                  purpose=req.get("purpose","本次选取"),query_id=key)
        if docs[p]["unit"]=="page":mark["page"]=h["page"]
        annotations.append((mark,dict(file="plan.json",pointer="/queries/"+str(j)),False,""))
    cards=[]
    bymark=defaultdict(list)
    for mark,origin,native,base in annotations:
        label=first(mark,"mark_id","id","annotation_id","key","source_id")
        key=stable({k:v for k,v in origin.items() if k!="identical_copies"},mark)
        mark_id=str(label or key)
        try:
            p=joined(base,pathof(mark))
        except ValueError:
            p=""
        binding={}
        problem=None
        if not native:
            p,problem,binding=resolve(mark,p,pathof(mark),docs,names,base,meta(mark))
        d=docs.get(p,{})
        anchor,near=[],[]
        if problem:state=problem
        elif p not in pages:state="target_"+d.get("state","unresolved")
        elif d.get("identity_conflict") or any(meta(mark)[k] and meta(mark)[k]!=d[k] for k in ("version","doc_id")):
            state="identity_conflict"
        elif meta(mark)["expected_sha256"] and meta(mark)["expected_sha256"]!=d["sha256"]:state="digest_conflict"
        else:
            try:state,anchor,near=locate(mark,pages[p],native,d["parser"].get("ocr",{}),d["unit"],d["parser"].get("layout"))
            except Exception as exc:
                state="bad_selector"
                event(p,str(exc))
        for a in anchor+near:
            if d.get("unit")!="page":a.update(segment=a.pop("page"))
        evidence=" … ".join(x["exact"] for x in anchor)
        also=[]
        quote=selector(mark).get("exact") or evidence
        if d.get("doc_id") and quote and p in pages and not d.get("identity_conflict") and not problem:
            for alt in families[d["doc_id"]]:
                if (alt not in pages or docs[alt].get("sha256")==d.get("sha256") or
                    docs[alt]["identity_conflict"]):continue
                found=candidates(pages[alt],quote)
                for item in found[:4]:
                    if docs[alt]["unit"]!="page":item.update(segment=item.pop("page"))
                also.append(dict(path=alt,version=docs[alt]["version"],matches=found[:4],
                    occurrences_capped=len(found),use="review_only; no transfer"))
        if state!="anchored":event(p or mark_id,mark_id+" "+state,"复核原版本、页图或上下文，不移挂")
        color=first(mark,"color","annotationColor","颜色",default=None)
        comment=first(mark,"comment","annotationComment","note","body","text","批注",default=None)
        tags=[t.get("tag") if isinstance(t,dict) else t for t in meta(mark)["tags"]]
        author,tags,comment=annotation_fields(mark,meta(mark)["author"],tags,comment)
        review=plan.get("reviews",{}).get(mark_id,{})
        note=dict(use=first(review,"purpose",default=first(mark,"purpose","category",default=palette.get(str(color),"摘录"))) if evidence else "待核",
                  excerpt=evidence or None, reader_view=comment,
                  agent_summary=review.get("summary",mark.get("agent_summary") if origin["file"]=="plan.json" else None) if evidence else None,
                  follow_up=review.get("follow_up"),
                  limit="读者意见独立保留，未证明作者认同。如跨版本使用须重核。")
        card=dict(id=key,mark_id=mark_id,origin=origin,path=p,doc_id=d.get("doc_id"),version=d.get("version"),
            sha256=d.get("sha256"),state=state,author=author,date=meta(mark)["date"],binding=binding,current_copy=d.get("current_copy"),
            type=first(mark,"type","annotationType","kind","类型",default="unknown"),tags=tags,color=color,
            color_meaning=palette.get(str(color)),comment=comment,original=mark,anchors=anchor,evidence=evidence,
            candidates=near,other_versions=also,note=note)
        cards.append(card)
        bymark[mark_id].append(card)
    for ident,rows in bymark.items():
        if len(rows)>1:
            event(ident,"duplicate mark id","按 id 和来源分别核对，保留各自记录")
            for row in rows:
                row["note"].update(agent_summary=None,follow_up=None)
    for link in plan.get("links",[]):
        try:
            a,b=[bymark[str(link[k])] for k in ("left","right")]
            if len(a)!=1 or len(b)!=1 or a==b or not link.get("basis") or not link.get("type"):raise ValueError()
            if any(row[0]["state"]!="anchored" for row in (a,b)):raise ValueError()
            if a[0]["sha256"]==b[0]["sha256"]:raise ValueError()
            edges.append(dict(type=link["type"],left=a[0]["id"],right=b[0]["id"],basis=link["basis"],
                              asserted_by="plan",evidence=[a[0]["evidence"],b[0]["evidence"]]))
        except (KeyError,ValueError):
            event(str(link),"invalid or unverified relation","检查双端批注、引文、异源性与关系理由")
    if not pages:event("library","no readable content")
    idx=build_index(dest,docs,pages,cards)
    ops.append(dict(action="build_index",**idx))
    if not cards:ops.append(dict(action="no_marks_detected",limit="未检测到批注，不保证未标记或未另行导出"))
    dump(dest/"plan.json",plan)
    manifest=dict(case_id=case.get("case_id"),status="partial" if issues else "processed",
        version=VERSION,python=sys.version.split()[0],options=dict(restore=restore,mirror=mirror,ocr=ocr),
        implementation={f:sha(Path(__file__).with_name(f).read_bytes()) for f in ("ledger.py","lookup.py","readers.py","provenance.py","finish.py")},
        plan_sha256=sha((dest/"plan.json").read_bytes()),directories=dirs,inputs=list(files.values()),
        inventory=list(docs.values()),cards=cards,edges=edges,index=idx,operations=ops,issues=issues)
    dump(dest/"ledger.json",manifest)
    print(js(dict(case_id=manifest["case_id"],status=manifest["status"],inventory=len(docs),
        index=idx["rows"],issues=len(issues),review=sum(x["state"]!="anchored" for x in cards),
        contract=keys_for(case),next="inspect brief.json and hits.json, then audit handover")))
    return manifest

def keys_for(case):
    rule=case.get("output_contract",{})
    if isinstance(rule,list):return [x if isinstance(x,str) else x.get("name",x.get("field")) for x in rule if isinstance(x,(str,dict))]
    if not isinstance(rule,dict):return []
    for k in ("required_fields","required_top_level_fields","required_keys","required","fields"):
        if isinstance(rule.get(k),list):return keys_for({"output_contract":rule[k]})
    if isinstance(rule.get("properties"),dict):return list(rule["properties"])
    return list(rule)

def brief(book):
    """A small projection for adapting the actual contract. Full originals stay in work."""
    def slim(a,*fields):
        return {k:a[k] for k in fields if a.get(k) not in (None,"",[],{})}
    records=[]
    for d in book["inventory"]:
        row=slim(d,"path","title","doc_id","version","status","permission","mode","author","date","tags",
                 "source","aliases","sha256","expected_sha256","bytes","state","original_state","recovered_from",
                 "output","identity_conflict","current_uncertain","current_copy","unit","segments","doi","doi_basis")
        if d.get("declarations"):row["metadata_refs"]=[x["origin"] for x in d["declarations"]]
        records.append(row)
    cards=[]
    for card in book["cards"]:
        row=slim(card,"id","mark_id","path","doc_id","version","origin","state","author","date","type","color",
                 "color_meaning","tags","comment","evidence","binding","current_copy")
        row["note"]=slim(card["note"],"use","agent_summary","follow_up")
        if not card["anchors"]:row["declared_quote"]=selector(card["original"]).get("exact")
        row["location"]=slim(card["original"],"page","line","paragraph","rect","vertices","xref","prefix","suffix")
        for field in ("anchors","candidates"):
            if card.get(field):row[field]=[slim(a,"page","segment","line","line_end","start","end","method","rects") for a in card[field]]
        if card.get("other_versions"):
            row["other_versions"]=[dict(path=x["path"],version=x["version"],review_only=True,
                lines=[slim(y,"page","segment","line","start","end") for y in x["matches"]]) for x in card["other_versions"] if x["matches"]]
        cards.append(row)
    return dict(case_id=book["case_id"],inventory=records,cards=cards,
        **{k:book[k] for k in ("version","index","edges","operations","issues","status")})

def handover(dest,output,book):
    """Export just the working index, retrieval command and authorized copies."""
    output=Path(output).resolve()
    if output.exists() and any(output.iterdir()):raise ValueError("handover requires an unused directory")
    output.mkdir(parents=True,exist_ok=True)
    records=[("lookup.py",book["implementation"]["lookup.py"]),("index.sqlite",book["index"]["sha256"])]
    records += [(x["output"],x["sha256"]) for x in book["inventory"] if x.get("output")]
    for rel,h in records:
        out=output/rel
        out.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(dest/rel,out)
        if sha(out.read_bytes())!=h:raise ValueError("handover digest mismatch: "+rel)
    print(js(dict(verified_handover_files=len(records))))

def contract_check(case,result):
    errors=[]
    if not isinstance(result,dict):return ["expected object"]
    schema=case.get("output_contract",{})
    properties=schema.get("properties",schema) if isinstance(schema,dict) else {}
    types={"object":dict,"array":list,"string":str,"integer":int,"number":(int,float),"boolean":bool,"null":type(None)}
    if "case_id" not in result or result["case_id"]!=case.get("case_id"):errors.append("case_id missing/mismatch")
    for key in keys_for(case):
        if key and key not in result:errors.append("missing "+str(key))
        if key not in result:continue
        spec=properties.get(key)
        kind=spec.get("type") if isinstance(spec,dict) else spec
        if isinstance(kind,str):
            match=re.match(r"^\s*([a-z]+)(?:\s|，|,|:|：|$)",kind.strip().lower())
            token=match[1] if match else ""
            if token in types and (not isinstance(result[key],types[token]) or
                (token in ("integer","number") and isinstance(result[key],bool))):
                errors.append("wrong type "+str(key)+" expected "+token)
    return errors

def verify(dest,root=None,result=None,handover_dir=None):
    dest=Path(dest)
    book=load(dest/"ledger.json")
    errors=[]
    def test(good,label):
        if not good:errors.append(str(label))
    def read_safe(base,path):
        base=Path(base).resolve()
        f=base/relname(path)
        if not f.resolve().is_relative_to(base) or f.is_symlink():raise ValueError("unsafe verifier path")
        return f.read_bytes()
    checked=0
    if root:
        for row in sorted(book["inputs"],key=lambda r:0 if r.get("role") else 1):
            if row.get("sha256"):
                try:
                    ok=sha(read_safe(root,row["path"]))==row["sha256"]
                    test(ok,"input drift "+row["path"])
                    if row.get("role") and not ok:raise ValueError("permissions/metadata changed; review before re-reading")
                    checked+=1
                except OSError as err:
                    if row.get("role"):raise ValueError("reassess access first") from err
                    errors.append(str(err))
    test(sha(read_safe(dest,"index.sqlite"))==book["index"]["sha256"],"index hash")
    test(sha(read_safe(dest,"lookup.py"))==book["implementation"]["lookup.py"],"lookup hash")
    test(sha(read_safe(dest,"plan.json"))==book["plan_sha256"],"plan hash")
    if handover_dir:
        test(sha(read_safe(handover_dir,"index.sqlite"))==book["index"]["sha256"],"published index drift")
        test(sha(read_safe(handover_dir,"lookup.py"))==book["implementation"]["lookup.py"],"published lookup drift")
    for d in book["inventory"]:
        if d.get("output"):test(sha(read_safe(dest,d["output"]))==d["sha256"],"copy "+d["path"])
        if handover_dir and d.get("output"):test(sha(read_safe(handover_dir,d["output"]))==d["sha256"],"published copy "+d["path"])
    c=connect(dest/"index.sqlite")
    test(c.execute("pragma integrity_check").fetchone()[0]=="ok","sqlite integrity")
    test(dict(c.execute("select kind,count(*) from records group by kind"))==book["index"]["rows"],"row counts")
    rows={json.loads(row[0])["id"]:json.loads(row[0]) for row in c.execute("select payload from records where kind='card'")}
    c.close()
    test(len(rows)==len(book["cards"]),"card coverage")
    bypath={d["path"]:d for d in book["inventory"]}
    cache={}
    spans=0
    for card in book["cards"]:
        p=card["path"]
        row=rows.get(card["id"],{})
        test(all(row.get(k)==card.get(k) for k in ("path","anchors","state","note","mark_id")),"index card "+card["id"])
        test(bool(card["anchors"])==(card["state"]=="anchored"),"anchor state "+card["id"])
        if not card["anchors"]:continue
        d=bypath[p]
        test(card["sha256"]==d["sha256"],"source identity "+p)
        if not (root or d.get("output")):continue
        cache_key=(d["sha256"],Path(p).suffix.lower())
        if cache_key not in cache:
            raw=read_safe(dest,d["output"]) if d.get("output") else read_safe(root,p)
            texts=extract(raw,Path(p).suffix.lower())[0]
            cache[cache_key]=texts
        for a in card["anchors"]:
            t=cache[cache_key][a.get("page",a.get("segment",1))-1]
            test(all(a[k]==v for k,v in span(t,a["start"],a["end"]).items()),"anchor drift "+card["id"])
            spans+=1
        test(card["evidence"]==" … ".join(a["exact"] for a in card["anchors"]),"excerpt drift")
    if result:
        if not root:raise ValueError("--result needs --root")
        payload=load(Path(result))
        errors.extend(contract_check(load(Path(root)/"case.json"),payload))
        if isinstance(payload,dict):
            errors.extend(audit_result(Path(handover_dir or dest)/"index.sqlite",payload)["errors"])
    print(js(dict(valid=not errors,errors=errors,checked_input_hashes=checked,
        replayed_spans=spans,cards=len(rows),scope="integrity, standard positions and top-level fields, inspect semantics manually")))
    return not errors

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    sub=ap.add_subparsers(dest="action",required=True)
    view=sub.add_parser("inspect",help="read work order, list names or preview selected authorized text files")
    view.add_argument("root",type=Path)
    view.add_argument("--show",nargs="+",help="explicitly authorized text paths, relative to root")
    view.add_argument("--limit",type=int,default=5000)
    make=sub.add_parser("build")
    make.add_argument("root",type=Path); make.add_argument("dest",type=Path)
    make.add_argument("--plan",type=Path);make.add_argument("--ocr",metavar="LANG")
    make.add_argument("--result",type=Path,help="also assemble and verify a standard result from --reply or plan.reply")
    make.add_argument("--reply",type=Path,help="reviewed fields and answers, used with --result")
    make.add_argument("--restore",action="store_true",help="recover declared missing paths by registered SHA256")
    make.add_argument("--overview",action="store_true",help="print compact card and query evidence without a separate read")
    make.add_argument("--handover",type=Path,help="export only independent index, query tool and authorized copies")
    make.add_argument("--mirror",action="store_true",help="copy authorized readable documents too")
    check=sub.add_parser("verify")
    check.add_argument("dest",type=Path)
    check.add_argument("--handover",dest="handover_dir",type=Path)
    check.add_argument("--root",type=Path);check.add_argument("--result",type=Path)
    args=vars(ap.parse_args())
    action=args.pop("action")
    if action=="inspect":
        root=args["root"].resolve()
        if not args["show"]:
            for parent,dirs,files in os.walk(root,followlinks=False):
                dirs[:]=[name for name in dirs if not getattr(Path(parent,name),"is_junction",lambda:False)()]
                print(js([Path(parent,f).relative_to(root).as_posix() for f in sorted(files)]))
        for path in args["show"] or ("task.md","case.json"):
            p=root/relname(path)
            if p.is_symlink() or not p.resolve().is_relative_to(root) or not p.is_file():
                print(js(dict(path=path,unavailable=True)))
                continue
            try:
                cap=max(1,min(50000,args["limit"]))
                with p.open(encoding="utf-8-sig",newline="") as f:text=f.read(cap+1)
                print(js(dict(path=path,truncated=len(text)>cap)))
                print("\n".join(f"{n}  {line}" for n,line in enumerate(text[:cap].splitlines(),1)))
            except (OSError,UnicodeError) as err:print(js(dict(path=path,unavailable=type(err).__name__)))
    elif action=="build":
        output=args.pop("result")
        reply=args.pop("reply")
        if reply and not output:raise ValueError("--reply needs --result")
        overview=args.pop("overview")
        args["plan"]=load(args["plan"]) if args["plan"] else {}
        export=args.pop("handover")
        if export:
            for directory in (args["root"].resolve(),args["dest"].resolve()):
                if export.resolve()==directory or directory in export.resolve().parents or export.resolve() in directory.parents:
                    raise ValueError("handover path must be separate")
        book=build(**args)
        report=brief(book)
        dump(args["dest"]/"brief.json",report)
        if export:handover(args["dest"],export,book)
        if overview:
            print(js(dict(inventory=[{k:d.get(k) for k in ("path","doc_id","version","status","state","output")} for d in report["inventory"]],
                          cards=[{k:v for k,v in c.items() if k in ("mark_id","path","state","anchors","evidence","candidates","other_versions")} for c in report["cards"]],issues=report["issues"])))
        hits=[]
        for item in args["plan"].get("queries",[]):
            opts={k:v for k,v in item.items() if k in ("query","tag","doc","version","source","author","since","until","kind","current","include_review","any_term","limit")}
            result=lookup((export or args["dest"])/"index.sqlite",**opts)
            hits.append(dict(id=item.get("id"),filters=item,**result))
            if overview:print(js(dict(id=item.get("id"),total=result["total"],hits=[
                [x["path"],x.get("mark_id"),x.get("line"),x["text"][:130]] for x in result["hits"][:8]])))
        if hits:dump(args["dest"]/"hits.json",hits)
        if output:
            from finish import finish
            fields=load(reply) if reply else args["plan"].get("reply",{})
            finish(args["dest"],args["root"],output,fields,export)
    elif not verify(**args):raise SystemExit(1)
if __name__=="__main__":main()



