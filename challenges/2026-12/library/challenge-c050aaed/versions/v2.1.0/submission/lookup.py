"""Read the portable ledger database without changing it."""
import argparse
import json
from contextlib import closing
import sqlite3
import hashlib
from pathlib import Path
import re
import unicodedata
from datetime import date as calendar_date

def norm(s):
    return re.sub(r"\s+"," ",unicodedata.normalize("NFKC",str(s)).casefold()).strip()

def flatten(s,mapping=False):
    """Reverse narrow PDF layout changes. Never alter the underlying evidence."""
    pattern=r"(?<=[a-z]{3})-[ \t]*\r?\n[ \t]*(?=[a-z]{3})|\u00ad"
    if not mapping:return norm(re.sub(pattern,"",s))
    chars=[];spans=[]
    for m in re.finditer(pattern+r"|\s+|.",s):
        group=m[0]
        if group=="\u00ad" or (group.startswith("-") and "\n" in group):continue
        expanded=unicodedata.normalize("NFKC",group) if group in "ﬀﬁﬂﬃﬄ" else (" " if group.isspace() else group)
        chars.extend(expanded);spans.extend([m.span()]*len(expanded))
    return "".join(chars),spans

def connect(path):
    return sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True)

def day(value,strict=False):
    match=re.match(r"^(?:D:)?(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?!\d)|^(?:D:)?(\d{4})(\d{2})(\d{2})",str(value))
    if match:
        try:return calendar_date(*(int(i) for i in match.groups() if i)).isoformat()
        except ValueError:pass
    if value and strict:raise ValueError("date must be YYYY-MM-DD")
    return ""

def whole_number_boundaries(text,a,b):
    """A numeric fragment cut out of a longer or signed value cannot support the shorter value."""
    if not (0 <= a < b <= len(text)):return False
    left,right=text[max(a-20,0):a],text[b:b+12]
    if text[a].isdigit() and re.search(r"[\d+\-−﹣－±＋]$|\d[.,]$|(?:[+−±﹣－＋-]|\d[eE])\s+$|\d[eE]$",left):return False
    if text[b-1].isdigit() and re.match(r"\d|[.,]\d|[eE][+\-−]?\d",right):return False
    return True

def matches(term,search):
    if re.fullmatch(r"[+\-−]?\d+(?:[.]\d+)?",term):
        return any(whole_number_boundaries(search,m.start(),m.end()) for m in re.finditer(re.escape(term),search))
    return term in search

def lookup(db, query="", *, tag="", doc="", version="", source="", author="", since="", until="",
           kind="", current=False, include_review=False, any_term=False, limit=12):
    tokens = list(dict.fromkeys(norm(query).split()))
    since,until=day(since,True),day(until,True)
    if since and until and since>until:raise ValueError("since is after until")
    found=[]
    with closing(connect(db)) as c:
        clauses=[]
        params=[]
        # Quoted term trigrams shortlist long literals. Always recheck in Python.
        if len(tokens)<40 and "\x00" not in query and c.execute("SELECT name FROM sqlite_master WHERE name='grams'").fetchone():
            wide=[x for x in tokens if len(x)>=3]
            if wide and (not any_term or len(wide)==len(tokens)):
                clauses.append("id IN (SELECT rowid FROM grams WHERE grams MATCH ?)")
                params.append((" OR " if any_term else " AND ").join('"'+x.replace('"','""')+'"' for x in wide))
        if not include_review: clauses.append("review=0")
        for key,value in [("kind",kind),("doc",doc),("version",version)]:
            if value: clauses.append(key+"=?"); params.append(str(value))
        sql = "SELECT payload,search FROM records"+(" WHERE "+" AND ".join(clauses) if clauses else "")
        for raw,search in c.execute(sql,params):
            r=json.loads(raw)
            if source and not any(norm(source) in norm(x) for x in [r["path"],r.get("current_copy") or "",*r.get("aliases",[])]):continue
            if current and r.get("current_uncertain"):continue
            if current and not r.get("current_copy") and norm(r["status"]) not in {"current","active","latest","现行","当前","有效"}: continue
            if tag and norm(tag) not in map(norm,r.get("tags",[])):continue
            if author and norm(author) not in norm(r.get("author") or ""):continue
            date=day(r.get("date"))
            if (since or until) and not date:continue
            if since and date<since:continue
            if until and date>until:continue
            continuation=r.pop("continuation",None)
            if r["kind"]=="passage":
                search=norm(r["text"])
                select=lambda s:[t for t in tokens if matches(t,s)]
                if tokens and not any_term and continuation and len(select(search))!=len(tokens):
                    # No extra hit when the entire result is already contained in the next line.
                    pair=r["text"]+"\n"+continuation
                    if len(select(norm(continuation)))<len(tokens) and len(select(flatten(pair)))==len(tokens):
                        r.update(text=pair,line_end=r["line"]+1,end=r["start"]+len(pair))
                        search=flatten(pair)
            matched=[t for t in tokens if matches(t,search)]
            if tokens and (not matched or (not any_term and len(matched)<len(tokens))):continue
            score=len(matched)*8+sum(2 for t in matched if t in norm(r.get("text","")))
            score+=3*(r["kind"]=="card")+1*(not r["review"])
            r.update(matched=matched,rank_score=score,body_terms=matched if r["kind"]=="passage" else [t for t in matched if matches(t,norm(r.get("text","")))])
            found.append(r)
    found.sort(key=lambda r:-r["rank_score"])
    return dict(query=query, total=len(found), hits=found[:limit], truncated=max(0,len(found)-limit),
                advice="" if found else "无命中≠不存在，核别名和版本，拆词或 --any，查缺件和 --include-review。")

def audit_result(db,result,root=None):
    """Check supported reference shapes against the shipped data, offline."""
    errors=[]
    checked={"cards":0,"answer_spans":0,"files":0,"inventory":0}
    def problem(message):errors.append(message)
    with closing(connect(db)) as c:
        if c.execute("PRAGMA integrity_check").fetchone()[0]!="ok":problem("sqlite integrity")
        docs={};cards={};ids={}
        for raw, in c.execute("select payload from records where kind in ('document','card')"):
            row=json.loads(raw)
            if row["kind"]=="document":docs[row["path"]]=row
            else:
                cards[row["id"]]=row
                ids.setdefault(row['mark_id'],[]).append(row)
        for r in result.get("inventory",[]) if isinstance(result.get("inventory"),list) else []:
            if not isinstance(r,dict) or r.get("path") not in docs:continue
            d=docs[r["path"]]
            checked['inventory']+=1
            if any(r[k]!=d.get(k) for k in ("sha256","version","doc_id") if k in r):
                problem("different document identity: "+r["path"])
        for pos,r in enumerate(result.get("cards",[]) if isinstance(result.get("cards"),list) else []):
            if not isinstance(r,dict) or "mark_id" not in r or "state" not in r:continue
            row=cards.get(r.get("id"))
            if row is None and "id" not in r and len(ids.get(r["mark_id"],[]))==1:row=ids[r['mark_id']][0]
            checked["cards"]+=1
            if row is None or any(r.get(k)!=row.get(k) for k in ("state","path","mark_id")) or (
                r.get("evidence","")!=row["text"] or len(r.get("anchors",[]))!=len(row["anchors"])):
                problem("card mismatch "+str(pos));continue
            for h,expected in zip(r.get("anchors",[]),row["anchors"]):
                if any(h.get(k)!=expected.get(k) for k in ("start","end","line","line_end","page","segment")):
                    problem("card location "+str(pos))
        for ans in result.get("answers",[]) if isinstance(result.get("answers"),list) else []:
            if not isinstance(ans,dict) or not isinstance(ans.get("evidence"),list):continue
            for e in ans["evidence"]:
                if not isinstance(e,dict) or not {"path","start","end","quote","line"}<=set(e):continue
                p=e["path"]
                checked["answer_spans"]+=1
                if e.get("mark_id"):
                    originals=ids.get(e["mark_id"],[])
                    if len(originals)!=1 or originals[0]["state"]!="anchored" or originals[0]["review"]:
                        problem("invalid supporting marker "+str(e["mark_id"]));continue
                    marker=originals[0]
                    if (p!=marker['path'] or any(marker.get(k)!=e[k] for k in ("sha256","version") if k in e) or
                            not any(h["exact"]==e["quote"] and all(h.get(k)==e.get(k) for k in ("page","line","start","end"))
                                    for h in marker["anchors"])):
                        problem("incorrect marker quote "+str(e['mark_id']))
                    continue
                good=False
                for raw, in c.execute("SELECT r.payload FROM locations l JOIN records r ON l.record=r.id WHERE l.path=? AND l.line=? AND r.review=0",
                                      (p,e["line"])):
                    r=json.loads(raw)
                    if r["page"]!=e.get("page") or any(e.get(k)!=r[k] for k in ("sha256","version") if k in e):continue
                    if not all(type(e[k]) is int for k in ("start","end")):continue
                    i=e["start"]-r["start"];j=e["end"]-r["start"]
                    content=r["text"]
                    if r.get("continuation"):content+="\n"+r["continuation"]
                    if whole_number_boundaries(content,i,j) and content[i:j]==e["quote"]:good=True;break
                if not good:problem(f"unverified quotation {p} line {e['line']}")
    if root and isinstance(result.get('handover'),dict):
        root=Path(root).resolve()
        for item in result["handover"].get("files",[]):
            if not isinstance(item,dict) or not item.get("path") or not item.get("sha256"):continue
            path=(root/item["path"]).resolve()
            checked['files']+=1
            if not path.is_relative_to(root) or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=item["sha256"]:
                problem("handover drift "+item["path"])
    return dict(valid=not errors,errors=errors,checked=checked,scope="recognized identities, positions and bytes; inspect claims manually")

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("query",nargs="?",default="")
    ap.add_argument("--db",default=str(Path(__file__).with_name("index.sqlite")))
    ap.add_argument("--audit",type=Path,help="read back standard result references and file hashes")
    ap.add_argument("--batch",type=Path,help="JSON list of {id, query, optional filters}")
    ap.add_argument("--save",type=Path,help="write an additional, new query evidence file")
    ap.add_argument("--short",action="store_true",help="return concise locations, reader and evidence")
    for opt in ("tag","doc","version","source","author","since","until","kind"):
        ap.add_argument("--"+opt,default="")
    ap.add_argument("--limit",type=int,default=12)
    for opt in ("current","include-review","any"): ap.add_argument("--"+opt,action="store_true")
    args=vars(ap.parse_args())
    audit=args.pop("audit")
    if audit:
        check=audit_result(args["db"],json.loads(audit.read_text("utf-8-sig")),audit.parent)
        print(json.dumps(check,ensure_ascii=False))
        if not check["valid"]:raise SystemExit(1)
        return
    args["any_term"]=args.pop("any")
    batch=args.pop("batch")
    save=args.pop("save")
    short=args.pop("short")
    if batch:
        result=[]
        for item in json.loads(batch.read_text("utf-8-sig")):
            opts={**args,**{k:v for k,v in item.items() if k in args and k!="db"}}
            result.append(dict(id=item["id"],filters=item,**lookup(**opts)))
    else:result=lookup(**args)
    if short:
        for block in result if batch else [result]:
            for i,row in enumerate(block["hits"]):
                if row.get("anchors"):
                    row.update(line=row["anchors"][0].get("line"),page=row["anchors"][0].get("page"))
                block["hits"][i]={k:row[k] for k in ("kind","path","version","current_copy","status","mark_id","page","line","line_end","author","comment","text","state","body_terms","review")
                                  if row.get(k) not in ("",None,[])}
    payload=json.dumps(result,ensure_ascii=False,indent=None if short else 2)
    if save:
        with save.open("x",encoding="utf8") as f:f.write(payload+"\n")
        print(json.dumps([dict(query=r["query"],total=r["total"]) for r in (result if batch else [result])],ensure_ascii=False))
    else:print(payload)

if __name__=="__main__": main()

