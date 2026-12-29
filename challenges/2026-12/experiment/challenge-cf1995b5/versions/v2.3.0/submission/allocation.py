"""Synchronous, balanced offline software jobs. Units stay on their assigned machines."""
import csv
from decimal import Decimal
from math import isfinite
from functools import wraps
from pathlib import Path
from collections import Counter
from plan import free, units, num, grid, save, Trial, replay, diff


def bookings(path, columns=("node","begin","end")):
    with Path(path).open(encoding="utf-8-sig",newline="") as f:
        rows=csv.DictReader(f)
        if not set(columns)<=set(rows.fieldnames or []):
            raise ValueError("check calendar column names")
        busy={}
        for row in rows:
            node,a,b=[row[k].strip() for k in columns]
            busy.setdefault(node,[]).append([int(a),int(b)])
        return busy


def eligible(windows,busy):
    if set(busy)-set(windows):
        raise ValueError("reservation references an unlisted node")
    return {node:free(spans,busy.get(node,[])) if spans is not None and busy.get(node,[]) is not None
            else None for node,spans in windows.items()}


def locate(gaps,start,duration,count):
    """A single physical node must span the full half-open interval. No pooled handoff."""
    end=start+duration
    usable={}
    unknown=[]
    for node,spans in gaps.items():
        if spans is None:
            unknown.append(node)
            continue
        for a,b in spans:
            if a<=start and end<=b:
                usable[node]=b-end
                break
    # Largest remaining margin breaks ties between otherwise interchangeable nodes.
    nodes=sorted(usable,key=lambda k:(-usable[k],k))[:count]
    if len(nodes)==count:
        return nodes,min(usable[k] for k in nodes),True
    return nodes,None,None if len(usable)+len(unknown)>=count else False


def _assess(x,options,limits,calendar,extra=None):
    """Return the actual executable profile, or the hypothetical bill and every blocker."""
    n,r,p,start=(x[k] for k in ("n","r","p","start"))
    if any(type(q) is not int or q<=0 for q in (n,r,p)) or type(start) is not int:
        raise ValueError("positive integer n, r, p and integer start required")
    issue=["domain:"+k for k,values in options.items() if x[k] not in values]
    base,each,block,charge,per_input,cap,minutes,fixed,per_test=limits
    workload=2*r*units(n,p)*each
    duration=base+workload
    quanta=units(duration,block)
    stop=start+duration
    cost_parts=dict(fixed=fixed,node=p*quanta*charge if charge is not None else None,
                    inputs=n*per_input if per_input is not None else None,
                    tests=2*n*r*per_test if per_test is not None else None)
    unknown=[k for k,v in cost_parts.items() if v is None]
    minimum=sum((v for v in cost_parts.values() if v is not None),num(0))
    total=None if unknown else minimum
    if cap is None:
        unknown.append("budget")
    elif minimum>cap:
        issue.append("budget")
    if minutes is not None and p*duration>minutes:
        issue.append("node_minutes")
    nodes,slack,ok=locate(calendar,start,duration,p)
    if ok is False:
        issue.append("continuous_nodes")
    if ok is None:
        unknown.append("availability")
    if extra:
        issue.extend(extra(x))
    return dict(state="infeasible" if issue else ("unknown" if unknown else "fits"),
                issues=issue,missing=unknown,interval=[start,stop],duration=duration,
                nodes=nodes,slack=slack,node_minutes=p*duration,billed_blocks=p*quanta,
                cost=total,fees=cost_parts)


def _plain(value):
    """Return numbers for normal prices, exact text for non-roundtrippable decimals."""
    if isinstance(value,Decimal):
        if value==value.to_integral_value():
            return int(value)
        f=float(value)
        return f if isfinite(f) and Decimal(str(f))==value else str(value)
    if isinstance(value,dict):
        return {k:_plain(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):
        return [_plain(v) for v in value]
    return value


def assignment(x,options,limits,calendar,extra=None):
    """Inspect one profile. Expose the same plain JSON values as the complete report."""
    values=list(limits)
    for index in (3,4,5,7,8):
        if values[index] is not None:
            values[index]=num(values[index])
    return _plain(_assess(x,options,values,calendar,extra))


def _portable(fn):
    @wraps(fn)
    def checked(*args,**kwargs):
        return _plain(fn(*args,**kwargs))
    return checked


@_portable
def parallel(plans, domain, *, windows, busy, extra, setup, each, block, charge,
             per_input, cap, minutes=None, fixed=0, per_test=0, rank=None, forbid=None,
             limit=50000, log=None, parent=None, arms=("A","B"), currency="元"):
    """Use actual plan IDs and the finite n/r/p/start domain. No assumed clock origin."""
    if len(arms)!=2 or len(set(arms))!=2:
        raise ValueError("two different comparison labels required")
    if set(domain)!={"n","r","p","start"} or not plans or len({x["id"] for x in plans})!=len(plans):
        raise ValueError("expected unique plan IDs and four finite decision axes")
    if any(type(t) is not int or t<=0 for t in (each,block)) or type(setup) is not int or setup<0:
        raise ValueError("check time units")
    charge,per_input,cap,fixed,per_test=[num(v) if v is not None else None for v in (charge,per_input,cap,fixed,per_test)]
    if any(x is not None and x<0 for x in (charge,per_input,cap,fixed,per_test,minutes)):
        raise ValueError("negative amount")
    if parent is not None and parent not in [x["id"] for x in plans]:
        raise ValueError("parent is not a supplied plan")
    limits=setup,each,block,charge,per_input,cap,minutes,fixed,per_test
    if set(extra)-set(windows) or set(busy)-set(windows):
        raise ValueError("unlisted node in booking file")
    revised={}
    for k in windows:
        prev=busy.get(k,[])
        delta=extra.get(k,[])
        revised[k]=None if prev is None or delta is None else [*prev,*delta]
    before=eligible(windows,busy)
    after=eligible(windows,revised)
    def audit(x,calendar):
        return _assess(x,domain,limits,calendar,forbid)
    def phase(record):
        return {k:record[k] for k in ("state","nodes","issues","missing")}
    versions=[]
    for x in plans:
        a,b=audit(x,before),audit(x,after)
        versions.append(dict(original=x,before=phase(a),after=phase(b),
                             **{k:a[k] for k in ("interval","duration","node_minutes","billed_blocks","fees","cost")}))
    checked=valid=unresolved=0
    failed=Counter()
    winners=[]
    stopped=False
    default=lambda x,y:(-x["n"],-x["r"],y["cost"],x["start"])
    best_by_size={}
    for x in grid(**domain):
        if checked>=limit:
            stopped=True
            break
        checked+=1
        y=audit(x,after)
        if y["state"]!="fits":
            size=x["n"]
            if size not in best_by_size or len(y["issues"])<len(best_by_size[size]["issues"]):
                best_by_size[size]=dict(params=x,issues=y["issues"],missing=y["missing"],cost=y["cost"],
                                         node_minutes=y["node_minutes"],duration=y["duration"],available_nodes=y["nodes"])
            unresolved+=int(y["state"]=="unknown")
            failed.update(y["issues"]+y["missing"])
            continue
        valid+=1
        winners.append(((rank or default)(x,y),x,y))
        winners.sort(key=lambda w:w[0])
        del winners[2:]
    decision=dict(params=None,priority="最大独立数，再最大重复数，再最低费用，最后最早开工" if not rank else "按委托排序，需注明规则")
    validation=dict(checked=checked,feasible=valid,unresolved=unresolved,truncated=stopped,
                    exclusion_counts=dict(failed),counts_can_overlap=True,gaps_after=after)
    note=dict(formula=["wall=setup+ceil(n/p)*2*r*each","node_minutes=p*wall","blocks=p*ceil(wall/block)","total=fixed+blocks*charge+n*per_input+2*n*r*per_test"],
              prices=dict(block=block,charge=charge,per_input=per_input,fixed=fixed,per_test=per_test),
              setup=setup,each=each,cap=cap,minutes=minutes)
    validation["basis"]=note
    if not winners:
        validation["rejected_example"]=next(iter(best_by_size.values()),None)
        if log:
            save(log,dict(versions=versions,validation=validation),compact=True)
        return dict(versions=versions,status="unknown" if stopped or unresolved else "no_fit",
                    decision=decision,protocol={"action":"暂停，逐项复核未满足条件与缺失项。"},validation=validation)
    _,x,y=winners[0]
    n,r,p,s=[x[k] for k in ("n","r","p","start")]
    end=y["interval"][1]
    if not rank and not unresolved and not stopped and max(domain["n"])>n:
        validation["largest_size_rejected_example"]=best_by_size[max(domain["n"])]
        validation["note"]="完成全域检查后，最大规模没有可行排期。举例说明其中一组被拒原因。"
    nodes=y["nodes"]
    jobs={k:range(i+1,n+1,p) for i,k in enumerate(nodes)}
    # Replay independently, billing each reserved host separately before aggregating.
    t=Trial(cap,windows,revised)
    t.slot("batch",y["duration"],{k:1 for k in nodes},start=s,earliest=min(0,s))
    for i,node in enumerate(nodes):
        t.fee("booking"+str(i),y["duration"],charge,block)
    t.fee("inputs",n,per_input)
    t.fee("fixed",1,fixed)
    t.fee("tests",2*n*r,per_test)
    a=t.result()
    alerts=replay(a,windows,revised)
    if a["total"]!=y["cost"] or len(nodes)!=p or sum(map(len,jobs.values()))!=n or len({g.start%p for g in jobs.values()})!=p:
        alerts.append("bill or coverage mismatch")
    if max(s+setup+2*len(group)*r*each for group in jobs.values())!=end:
        alerts.append("release mismatch")
    validation.update(replayed=not alerts,errors=alerts)
    if log:
        save(log,dict(windows=windows,busy=revised,version_rows=versions,replay=a),compact=True)
    if alerts:
        return dict(status="validation_failed",versions=versions,decision=decision,protocol={},validation=validation)
    closest=min(versions,key=lambda row:(parent is not None and row["original"]["id"]!=parent,
        sum(row["original"][k]!=v for k,v in x.items()),row["before"]["state"]!="fits"))
    decision.update(params=x,nodes=nodes,interval=[s,end],duration=y["duration"],node_minutes=y["node_minutes"],
                    billed_blocks=y["billed_blocks"],fees=y["fees"],cost=y["cost"],balance=cap-y["cost"],
                    time_slack=y["slack"],parent=closest["original"]["id"],
                    changes=diff({k:closest["original"][k] for k in x},x))
    if len(winners)>1:
        _,z,w=winners[1]
        decision["next"]=dict(params=z,nodes=w["nodes"],cost=w["cost"],interval=w["interval"])
    rows=[]
    for idx,k in enumerate(nodes):
        for i,ident in enumerate(jobs[k]):
            for j in range(r):
                begin=s+setup+2*each*(r*i+j)
                seq=arms if (idx+i+j)%2==0 else arms[::-1]
                if len(rows)<18:
                    rows.append([k,ident,j+1,*seq,begin,begin+each,begin+2*each])
                else:
                    break
            if len(rows)>=18:
                break
        if len(rows)>=18:
            break
    allocated={k:list(v) if n<=80 else dict(first=v.start if v else None,step=p,count=len(v))
               for k,v in jobs.items()}
    protocol=dict(prepare_all=[s,s+setup],assignment=allocated,
                  columns=["节点","输入序号","重复次序","先测","后测","开始","换版","结束"],
                  pairs=rows,omitted_pairs=n*r-len(rows),
                  schedule_rule="每台按分配表逐项执行。节点、节点内位置、重复按各自顺序从0计索引，表中输入与重复编号从1起，三者之和偶数按给定版本顺序，奇数反向。建议顺序需在读数前确认。",
                  versions=list(arms),
                  first_test=s+setup,unit_time=2*each*r,tests=2*n*r,common_release=end,
                  idle={k:y["duration"]-setup-2*len(g)*r*each for k,g in jobs.items()})
    from billing import recommendation
    decision["currency"]=currency
    decision["recommendation"]=recommendation({"decision":decision,"validation":validation},currency)
    return dict(versions=versions,decision=decision,protocol=protocol,validation=validation,
                status="partial" if stopped or unresolved else "conditional")
