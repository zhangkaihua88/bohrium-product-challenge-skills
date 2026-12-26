"""A staged local reader. Hashes document the order of releases through this reader."""
from material import at, compact, document, ensure, first, inventory, locate, read, sha, write, anchor
from datetime import datetime, timezone

def clock():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")

def digest(v):
    return sha(compact(v).encode("utf8"))

# Never echo whole nested case objects as planning instructions.
def control(v):
    if isinstance(v, dict):
        return {k: control(value) for k, value in v.items() if k.casefold() not in
                ("records", "reports", "papers", "sources", "materials", "articles",
                 "body", "abstract", "full", "fulltext", "text", "results", "evidence", "files")}
    if isinstance(v,list):
        return [control(x) for x in v]
    return v

def setup(root,work,case,argv):
    """Turn supplied structured terms and criteria into a plan; never infer them from records."""
    target=work/"plan.json"
    if target.exists():
        previous=read(target)
        for field,value in (("records",argv.records),("sources",argv.sources)):
            if value:
                ensure(previous.get(field)==value,f"{field} 与已登记方案不符，请另建版本")
        if argv.gate:
            side,unit,cutoff,need,design=argv.gate
            ensure(previous.get("gate")==dict(side=side,unit=unit,lower=float(cutoff),need=int(need),design=design),
                   "门槛条件与已登记方案不符，请另建版本")
        if argv.full_required:
            ensure(previous.get("full_required"),"全文要求与方案不符，请另建版本")
        return True
    p=control(case.get("protocol") or case.get("screening_protocol") or {})
    if not isinstance(p, dict):
        return False
    search=p.get("search") or case.get("search_protocol") or p
    if not isinstance(search,dict):
        return False
    proposal=dict(version=p.get("version","1"),
        question=first(case, ["question","research_question","objective"],p.get("question")),
        scope=first(p,["scope","limits"],case.get("scope")), fields=search.get("fields"),
        terms=search.get("terms"), rules=p.get("rules"),
        synthesis=first(p,["synthesis","decision","analysis"]))
    for k in ("full_required","priority","quality_scale","rule_stage"):
        if k in p:proposal[k]=p[k]
    if not all(proposal.get(k) for k in ("question","scope","terms","fields","rules","synthesis")):
        return False
    if not isinstance(proposal["terms"],dict) or not isinstance(proposal["rules"],dict):
        return False
    if argv.records:
        proposal["records"]=argv.records
    elif "records" not in case:
        return False
    else:
        proposal["records"]="/records"
    if argv.sources or "sources" in case:
        proposal["sources"]=argv.sources or "/sources"
    if argv.full_required:
        proposal["full_required"]=True
    if argv.gate:
        # Paths/units are given as strings, so no platform-dependent JSON quoting is needed.
        side,unit,cutoff,need,design=argv.gate
        proposal["gate"]=dict(side=side,unit=unit,lower=float(cutoff),need=int(need),design=design)
    elif p.get("gate"):
        proposal["gate"]=p["gate"]
    print("采用任务书给出的方案，请核实原条件", compact(proposal)[:2800])
    write(target,proposal)
    return True

def register(work,root,plan,case):
    p=work/"pre.json"
    record=dict(case_id=case["case_id"],plan_hash=digest(plan),
                task_protocol_hash=digest(case.get("protocol")), files=inventory(root))
    if p.exists():
        prior=read(p)
        ensure(prior["basis"]==record and prior["sha256"]==digest(record),"材料或规则已变，另建版本和工作目录重筛")
        return prior
    ensure(not any((work/k).exists() for k in ("round1.json","picks.json","lock.json","review.json")),
           "已有旧判定，无法补签预设方案；保留旧工作，另建目录并如实说明")
    prior=dict(basis=record, sha256=digest(record), registered_utc=clock())
    write(p,prior)
    return prior

def titles(root,rows):
    keep=("title","abstract","year","language","lang","doi","pmid","author","authors","type",
          "publication_type","keywords","题名","标题","摘要","年份","文献类型")
    for k,row in rows.items():
        m=row["meta"]
        info=dict(database=m["database"],source_id=m["source_id"],hit=row["matched"])
        for key in ("row","source"):
            if key in m:
                raw=locate(root,m[key])[1]
                for f in keep:
                    if f in raw and f not in info and isinstance(raw[f],(str,int,float)):
                        info[f]=raw[f]
        yield k,info

def publish_titles(root,work,out,case,rows,header,plan,hints):
    safe={key:v for key,v in hints.items() if key.split("=",1)[0] in ("title","doi","pmid","source_id")}
    sheet=dict(titles(root,rows))
    write(work/"titles.json",sheet)
    if not (out/"result.json").exists():
        partial=dict(case_id=case["case_id"],status="partial",protocol={**plan,**header},
                     flow={"records":len(rows)},screening=[],evidence=[],quality=[],
                     synthesis={},uncertainty=["仅完成方案与检索，尚未完成两轮筛选。"],changes=[])
        write(out/"result.json",partial)
    print("已注册并检索。仅题录，完整列表见 titles.json。重复线索",compact(safe)[:700])
    print(compact(sheet)[:8500])

def first_pass(work,root,rows,plan,header,release=False):
    title=read(work/"round1.json")
    ensure(set(title)==set(rows),f"round1 需逐行填写：{sorted(set(title)^set(rows))[:20]}")
    active=[]
    for k,p in title.items():
        ensure(isinstance(p,list) and len(p) in (2,4,5),f"{k} 题录决定格式有误")
        if len(p)==2:
            active.append(k)
            why,q=p
        else:
            flag,rule,why,q=p[:4]
            ensure(rule in plan["rules"] and ((flag=="T" and len(p)==4) or
                   (flag=="D" and len(p)==5 and p[4] in rows and (len(title[p[4]])!=5))),
                   f"{k} 需 T 或 D，且重复项指向保留行")
        ensure(why, f"{k} 初筛必须有理由")
        anchor(root,rows[k]["meta"],q,(),"title",plan["fields"])
    basis={"lock":header["sha256"],"title_decisions":title}
    seal=work/"round1-lock.json"
    if seal.exists():
        old=read(seal)
        ensure(old["basis"]==basis and old["sha256"]==digest(basis),"初筛已变，请留痕另开版本复核")
    else:
        ensure(release and not (work/"picks.json").exists(),"先执行 full 冻结初筛再填写复筛")
        old=dict(basis=basis,sha256=digest(basis),sealed_utc=clock())
        write(seal,old)
    header["stages"]=dict(protocol_utc=read(work/"pre.json")["registered_utc"],
        before_full_utc=old["sealed_utc"],title_sha256=old["sha256"],
        note="脚本内先登记再展示题录，初筛锁定后展示复筛材料；外部已阅情况见变更记录。")
    if release:
        abstracts={"title","abstract","database","keywords","题名","摘要"}
        packet={}
        for k in active:
            m=rows[k]["meta"]
            packet[k]={}
            for part in ["row","source"]:
                if part in m:
                    loc,obj=locate(root,m[part])
                    packet[k][loc]={key:val for key,val in obj.items() if key not in abstracts}
        write(work/"bodies.json",packet)
        print("已锁定初筛。复筛行",compact(active))
        print("原件字段见 bodies.json，另核附件及正文可得性。",compact(packet)[:12500])
    return title

def expand(rows,title,picks):
    manual=picks.get("screen",{})
    active={k for k,v in title.items() if len(v)==2}
    ensure(set(manual)==active,f"screen 只填已进入复筛的行：差异 {sorted(set(manual)^active)}")
    out={}
    for k in rows:
        if k in active:
            a=manual[k]
            ensure(len(a) in (4,5) and a[0] in ("F","I","U","P","V"),f"{k} 复筛格式不对")
            out[k]=a[:2]+title[k]+a[2:]
        else:
            out[k]=title[k]
    return {**picks,"screen":out}
