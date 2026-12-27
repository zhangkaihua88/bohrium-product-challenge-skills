"""Read the portable ledger database without changing it."""
import argparse
import hashlib
import json
from contextlib import closing
import sqlite3
from pathlib import Path
import re
import unicodedata
from datetime import date as calendar_date

def norm(s):
    return re.sub(r"\s+"," ",unicodedata.normalize("NFKC",str(s)).casefold()).strip()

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

def overlaps(mark,e):
    if mark["state"]!="anchored":return False
    if (mark.get("current_copy") or mark["path"])!=(e.get("current_copy") or e["path"]) and e["path"] not in mark["origin"].get("identical_copies",[]):return False
    return any(e.get("page")==a.get("page") and a["start"]<e["end"] and e["start"]<a["end"] for a in mark["anchors"])

def is_current(r,allow_copy=False):
    return not r.get("current_uncertain") and ((allow_copy and r.get("current_copy")) or norm(r["status"]) in {"current","active","latest","现行","当前","有效"})

def recall(db,query,version,current,limit):
    """Read the saved answers in place. Verify citations against the independent passage index."""
    path=Path(db).resolve()
    report=json.loads((path.parent.parent/"result.json").read_text("utf-8-sig"))
    files=report.get("handover",{}).get("files",[])
    name=path.relative_to(path.parent.parent).as_posix()
    if not any(f.get("path")==name and f.get("sha256")==hashlib.sha256(path.read_bytes()).hexdigest() for f in files):
        raise ValueError("交接索引与 result.json 登记不符，请取回同批交接件")
    entries=[a for a in report.get("answers",[]) if isinstance(a,dict)]
    q=norm(query)
    selected=[a for a in entries if q and q in (norm(a.get("id","")),norm(a.get("question","")))]
    if not selected:selected=[a for a in entries if q in norm(a.get("question",""))]
    def key(r):
        return tuple(r.get(k) or None for k in ("path","doc_id","version","status","current_uncertain","current_copy","page","line"))
    spans={key(e):[] for a in selected for e in a.get("evidence",[])}
    cards=[]
    with closing(connect(path)) as c:
        for raw, in c.execute("SELECT payload FROM records WHERE review=0 AND kind IN ('passage','card')"):
            r=json.loads(raw)
            if r["kind"]=="card":
                if r.get("type")!="agent_excerpt":cards.append(r)
            elif key(r) in spans:spans[key(r)].append(r)
    hits=[]
    for a in selected:
        refs=a.get("evidence",[])
        evidence=[]
        for e in refs:
            matches=[]
            for r in spans[key(e)]:
                i,j=e["start"]-r["start"],e["end"]-r["start"]
                if whole_number_boundaries(r["text"],i,j) and r["text"][i:j]==e["quote"]:matches.append(r)
            if len(matches)!=1:raise ValueError(f'引用与索引不符，请复查 {e["path"]} 行 {e["line"]}')
            if version and e.get("version")!=str(version) or current and not is_current(matches[0],True):continue
            evidence.append(e)
        if (version or current) and not evidence:continue
        fields=("mark_id","type","author","comment","path","version","current_copy","text","tags")
        if not (version or current):fields+=("other_versions",)
        readers=[]
        for r in cards:
            if any(overlaps(r,e) for e in evidence):
                anchors=[{k:h[k] for k in ("page","line","start","end") if k in h} for h in r["anchors"]]
                readers.append(dict(anchors=anchors,**{k:r[k] for k in fields if r.get(k)}))
        hits.append(dict(kind="answer",id=a.get("id"),question=a.get("question"),answer=a.get("answer"),
                         evidence=evidence,readers=readers,checked_quotes=len(refs),omitted=len(refs)-len(evidence)))
    return dict(query=query,total=len(hits),hits=hits[:limit],truncated=max(0,len(hits)-limit),
                advice="保留完整回答，版本条件筛引文及对应批注。仅核引文位置与字面，结论须另核。" if hits else "改用原问题、编号或短语，检查版本范围。")

def lookup(db, query="", *, tag="", doc="", version="", source="", author="", since="", until="",
           kind="", current=False, include_review=False, any_term=False, limit=12):
    if kind=="answer":
        if tag or doc or source or author or since or until or include_review or any_term:
            raise ValueError("回答检索只接受原问题、编号或短语和 --current / --version")
        return recall(db,query,version,current,limit)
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
            origin=r.get("origin",{})
            if source and not any(norm(source) in norm(x) for x in [r["path"],r.get("current_copy") or "",*r.get("aliases",[]),*origin.get("identical_copies",[])]):continue
            if current and not is_current(r,r["kind"]=="card"):continue
            if tag and norm(tag) not in map(norm,r.get("tags",[])):continue
            if author and norm(author) not in norm(r.get("author") or ""):continue
            date=day(r.get("date"))
            if (since or until) and not date:continue
            if since and date<since:continue
            if until and date>until:continue
            matched=[t for t in tokens if matches(t,search)]
            if tokens and (not matched or (not any_term and len(matched)<len(tokens))):continue
            score=len(matched)*8+sum(2 for t in matched if t in norm(r.get("text","")))
            score+=3*(r["kind"]=="card")+1*(not r["review"])
            r.update(matched=matched,rank_score=score,body_terms=[t for t in matched if matches(t,norm(r.get("text","")))])
            found.append(r)
    found.sort(key=lambda r:-r["rank_score"])
    return dict(query=query, total=len(found), hits=found[:limit], truncated=max(0,len(found)-limit),
                advice="" if found else "无命中≠不存在，核别名和版本，拆词或 --any，查缺件和 --include-review。")

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("query",nargs="?",default="")
    ap.add_argument("--db",default=str(Path(__file__).with_name("index.sqlite")))
    ap.add_argument("--batch",type=Path,help="JSON list of {id, query, optional filters}")
    ap.add_argument("--save",type=Path,help="write an additional, new query evidence file")
    ap.add_argument("--short",action="store_true",help="return concise locations, reader and evidence")
    for opt in ("tag","doc","version","source","author","since","until","kind"):
        ap.add_argument("--"+opt,default="")
    ap.add_argument("--limit",type=int,default=12)
    for opt in ("current","include-review","any"): ap.add_argument("--"+opt,action="store_true")
    args=vars(ap.parse_args())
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
                if row["kind"]=="answer":continue
                if row.get("anchors"):
                    row.update(line=row["anchors"][0].get("line"),page=row["anchors"][0].get("page"))
                block["hits"][i]={k:row[k] for k in ("kind","path","version","current_copy","status","mark_id","page","line","author","comment","text","state","body_terms","review","other_versions")
                                  if row.get(k) not in ("",None,[])}
    payload=json.dumps(result,ensure_ascii=False,indent=None if short else 2)
    if save:
        with save.open("x",encoding="utf8") as f:f.write(payload+"\n")
        print(json.dumps([dict(query=r["query"],total=r["total"]) for r in (result if batch else [result])],ensure_ascii=False))
    else:print(payload)

if __name__=="__main__": main()

