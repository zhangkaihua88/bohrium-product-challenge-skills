"""Check and revise prospective computational/engineering plans. Python 3.9+, standard library."""
import argparse
from collections import Counter
from copy import deepcopy
import re
from decimal import Decimal
import hashlib
from itertools import product
import json
from pathlib import Path
import subprocess
import tempfile


def num(x):
    """Use decimal strings for exact prices. None is unknown, never zero."""
    v = Decimal(str(x))
    if not v.is_finite():
        raise ValueError("non-finite number")
    return v


def units(quantity, pack=1):
    q, k = num(quantity), num(pack)
    if q < 0 or k <= 0:
        raise ValueError("negative quantity / nonpositive pack")
    a,b=q.as_integer_ratio()
    c,d=k.as_integer_ratio()
    return (a*d+b*c-1)//(b*c)


def clean(v):
    if isinstance(v, Decimal):
        return str(v)
    raise TypeError(type(v).__name__)


def native(value):
    """A JSON-native view after exact checks. Keep text when float would lose a decimal place."""
    if isinstance(value,Decimal):
        if not value.is_finite():
            raise ValueError("nonfinite quantity")
        if value==value.to_integral_value():
            return int(value)
        x=float(value)
        return x if Decimal(str(x))==value else str(value)
    if isinstance(value,dict):
        return {k:native(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):
        return [native(v) for v in value]
    return value


def save(path, data, compact=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(data, ensure_ascii=False, indent=None if compact else 2, allow_nan=False, default=clean,
                     separators=(",",":") if compact else None)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf8") as f:
        f.write(raw + "\n")
    Path(f.name).replace(path)


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def grid(**domains):
    if not domains or any(isinstance(v, (str, bytes)) or not len(v) for v in domains.values()):
        raise ValueError("supply nonempty lists of levels")
    for x in product(*domains.values()):
        yield dict(zip(domains, x))


def interval(a, b):
    if type(a) is not int or type(b) is not int or a >= b:
        raise ValueError("interval requires integer ticks a < b")
    return a, b


def combine(spans):
    """Normalize the union of availability intervals."""
    out = []
    for a,b in sorted(interval(*x) for x in spans):
        if out and out[-1][1] >= a:
            out[-1] = out[-1][0], max(b, out[-1][1])
        else:
            out.append((a,b))
    return out


def free(windows, busy=(), capacity=1, need=1):
    """Maximal free spans. Busy entries are [a,b] or [a,b,load]."""
    if any(type(x) is not int or x <= 0 for x in (capacity, need)):
        raise ValueError("resource capacity and demand must be positive integers")
    changes = Counter()
    for entry in busy:
        a,b = interval(*entry[:2])
        load = 1 if len(entry) == 2 else entry[2]
        if len(entry) not in (2,3) or type(load) is not int or load < 1:
            raise ValueError("invalid reservation")
        changes[a] += load
        changes[b] -= load
    spans = []
    for left,right in combine(windows):
        load = sum(v for k,v in changes.items() if k <= left)
        pts = [left] + sorted(k for k in changes if left < k < right) + [right]
        for a,b in zip(pts,pts[1:]):
            if load + need <= capacity:
                spans.append((a,b))
            load += changes[b]
    return combine(spans)


def intersect(A, B):
    return combine((max(a,c),min(b,d)) for a,b in A for c,d in B if max(a,c)<min(b,d))


class Trial:
    """Create a fresh instance per scenario. One integer clock, one currency per instance."""
    def __init__(self, budget, windows=None, busy=None, capacity=None):
        self.budget = None if budget is None else num(budget)
        self.windows = windows or {}
        self.busy = {k:(list(v) if v is not None else None) for k,v in (busy or {}).items()}
        self.capacity = capacity or {}
        self.items, self.tasks, self.tests, self.unknown = {}, {}, {}, []
        self.total = num(0)
        self.meta = {}
        if self.budget is None:
            self.unknown.append("budget")

    def check(self, label, condition, detail=None):
        if label in self.tests:
            raise ValueError("duplicate constraint " + label)
        if condition is None:
            self.unknown.append(label)
        elif type(condition) is not bool:
            raise ValueError("expected True, False or None for " + label)
        self.tests[label] = dict(ok=condition, detail=detail)
        return condition

    def fee(self, name, qty, rate, pack=None, *, basis=None, policy=None):
        if name in self.items:
            raise ValueError("duplicate fee " + name)
        item = dict(qty=qty, rate=rate, pack=pack, paid_units=None, cost=None)
        if basis:
            item["basis"]=basis
        self.items[name] = item
        if rate is None or qty is None:
            self.unknown.append("price/qty:" + name)
            return
        q, p = num(qty), num(rate)
        if min(q, p) < 0:
            raise ValueError("negative quantity or unit price")
        item["paid_units"] = q if pack is None else units(q, pack)
        item["cost"] = item["paid_units"] * p
        if pack is not None:
            item["unused"]=num(pack)*item["paid_units"]-q
            if item["unused"]>0:
                item["surplus_policy"]=policy if policy is not None else "待确认，费用按整包全额计，未抵扣余量"
        self.total += item["cost"]
        return item["cost"]

    def slot(self, name, duration, resources, start=None, earliest=0, latest=None, after=()):
        """Pinned start, or earliest joint fit if start=None. A task is indivisible."""
        if name in self.tasks:
            raise ValueError("duplicate task " + name)
        if isinstance(resources,str):
            resources = {resources:1}
        if not resources or type(duration) is not int or duration <= 0:
            raise ValueError("supply required resource map and positive integer duration")
        if any(type(t) is not int for t in [earliest,start,latest] if t is not None):
            raise ValueError("integer times required")
        if isinstance(after,str):
            after=(after,)
        if earliest is None or any(self.tasks.get(k,{}).get("end") is None or
                                   self.tests.get("slot:"+k,{}).get("ok") is not True for k in after):
            self.check("precedence:"+name,None,list(after))
            return None
        earliest=max([earliest]+[self.tasks[k]["end"] for k in after])
        joint, missing, limits = None, [], {}
        for key,need in resources.items():
            if self.windows.get(key) is None or self.busy.get(key,[]) is None:
                missing.append(key)
                continue
            spans = free(self.windows[key], self.busy.get(key,()), self.capacity.get(key,1), need)
            limits[key] = spans
            joint = spans if joint is None else intersect(joint,spans)
        choices = [(max(a,earliest), b if latest is None else min(b,latest)) for a,b in joint or []]
        fit = [(a,b) for a,b in choices if b-a>=duration]
        first = fit[0][0] if fit else None
        fixed = start is not None
        begin = start if fixed else (None if missing else first)
        end = None if begin is None else begin + duration
        ok = any(a<=begin and end<=b for a,b in fit) if begin is not None else False
        if missing:
            self.unknown.extend("calendar:"+k for k in missing)
            impossible = ((fixed and begin < earliest) or
                          (latest is not None and (end if fixed else earliest+duration)>latest))
            if not impossible and (joint is None or (ok if fixed else fit)):
                ok = None
        containing = [b-end for a,b in fit if begin is not None and a<=begin and end<=b]
        rec = dict(resources=resources, pinned=fixed, start=begin, end=end, duration=duration,
                   first_fit=first if not missing else None, free=limits, earliest=earliest,
                   latest=latest, slack=min(containing) if containing and not missing else None,
                   longest=max([0]+[b-a for a,b in choices]) if not missing else None)
        if after:
            rec["after"]=list(after)
        if fixed and ok is False:
            clashes=[]
            for res,spans in limits.items():
                if any(a<=begin and end<=b for a,b in spans):
                    continue
                # Report blocked pieces, including closures and over-capacity periods.
                cursor=begin
                for a,b in spans:
                    if b<=cursor or end<=a:
                        continue
                    if a>cursor:
                        clashes.append([res,cursor,a])
                    cursor=max(cursor,b)
                if cursor<end:
                    clashes.append([res,cursor,end])
            if clashes:
                rec["conflicts"]=clashes
        self.tasks[name] = rec
        self.check("slot:"+name,ok)
        # Keep a conflicting pinned reservation visible to later tasks in the same plan.
        if begin is not None:
            for key,need in resources.items():
                if key not in missing:
                    self.busy.setdefault(key,[]).append((begin,end,need))
        return end

    def result(self):
        unknown = list(dict.fromkeys(self.unknown))
        bad = [k for k,v in self.tests.items() if v["ok"] is False]
        if self.budget is not None and self.total > self.budget:
            bad.append("budget")
        complete = bool(self.items) and all(i["cost"] is not None for i in self.items.values())
        if not self.items:
            unknown.append("no cost lines")
        if not self.tasks:
            unknown.append("no schedule")
        return dict(status="infeasible" if bad else ("unknown" if unknown else "fits"),
                    violations=bad, missing=unknown, known_cost=self.total,
                    total=self.total if complete else None, budget=self.budget,
                    margin=self.budget-self.total if self.budget is not None and complete else None,
                    items=deepcopy(self.items), schedule=deepcopy(self.tasks),
                    checks=deepcopy(self.tests), facts=deepcopy(self.meta))


def search(points, evaluate, key, limit=50000):
    """Ascending key(x,record), e.g. (-x['n'], record['total']). Never rank unverified rows."""
    n,ok,unknown = 0,0,0
    failures, best, second, example, truncated = Counter(),None,None,{},False
    edges, ties = {}, 0
    for x in points:
        if n >= limit:
            truncated = True
            break
        n += 1
        r = evaluate(x)
        if isinstance(r,Trial):
            r = r.result()
        if r["status"] != "fits":
            unknown += r["status"] == "unknown"
            # Single-failure witnesses only. These gaps never waive a rule.
            if len(r["violations"])==1 and not r["missing"]:
                reason=r["violations"][0]
                edge=None
                if reason=="budget" and r["margin"] is not None and r["margin"]<0:
                    edge=dict(gap=-r["margin"], cap=r["budget"], required=r["total"])
                if reason.startswith("slot:"):
                    job=r["schedule"].get(reason[5:])
                    if job and job["longest"] is not None:
                        gap=job["duration"]-job["longest"]
                        kind="duration beyond longest free span"
                        if job["pinned"]:
                            blocked=combine((a,b) for _,a,b in job.get("conflicts",[]))
                            gap=sum(b-a for a,b in blocked)
                            kind="blocked time at fixed slot"
                        if gap>0:
                            edge=dict(gap=gap, kind=kind, duration=job["duration"],
                                      longest=job["longest"], pinned=job["pinned"], first_fit=job["first_fit"])
                if edge and (reason not in edges or edge["gap"]<edges[reason]["gap"]):
                    edges[reason]=dict(params=x.copy(),**edge)
            for reason in r["violations"] + r["missing"]:
                failures[reason] += 1
                if len(example)<24:
                    example.setdefault(reason, x.copy())
            continue
        ok += 1
        candidate = dict(params=x.copy(), rank=key(x,r), audit=r)
        if best is None or candidate["rank"] < best["rank"]:
            second, best, ties = best, candidate, 1
        else:
            ties += int(candidate["rank"] == best["rank"])
            if second is None or candidate["rank"] < second["rank"]:
                second = candidate
    if not n:
        raise ValueError("empty search space")
    return dict(checked=n, fits=ok, unknown=unknown, truncated=truncated,
                excluded_counts=dict(failures), witnesses=example, best=best,
                single_violation_edges=edges, top_count=ties,
                next=None if second is None else {k:second[k] for k in ("params","rank")})

def diff(old,new):
    return {k:[old.get(k),new.get(k)] for k in sorted(set(old)|set(new))
            if k not in old or k not in new or old[k]!=new[k]}


def compact(record):
    """Presentation layer. Retain line prices and every failed or unknown constraint."""
    keys=("status","violations","missing","total","budget","known_cost","margin","facts")
    summary={k:record[k] for k in keys}
    summary["costs"]={k:v["cost"] for k,v in record["items"].items()}
    summary["windows"]={k:{s:v[s] for s in ("start","end","duration","longest","first_fit","slack")}
                        for k,v in record["schedule"].items()}
    summary["reasons"]={k:v["detail"] for k,v in record["checks"].items()
                        if v["ok"] is not True and v["detail"] is not None}
    return summary


def compare(originals, audit):
    """Pass fresh copies to the same case-specific audit for both conditions."""
    from copy import deepcopy
    rows=[]
    for original in originals:
        before=compact(audit(deepcopy(original),False))
        after=compact(audit(deepcopy(original),True))
        common={k:before[k] for k in before if k not in ("status","violations","missing") and before[k]==after[k]}
        rows.append(dict(original=original,common=common,
                         before={k:v for k,v in before.items() if k not in common},
                         after={k:v for k,v in after.items() if k not in common}))
    return rows


def replay(record, windows, busy=None, capacity=None):
    """Independent arithmetic and occupancy cross-check for a proposed winner after JSON export."""
    from fractions import Fraction
    problems = []
    charges = Fraction()
    def F(v):
        return Fraction(str(v))
    for label,item in record["items"].items():
        if None in (item["qty"],item["rate"],item["cost"],item["paid_units"]):
            problems.append("incomplete:"+label)
            continue
        q,p=F(item["qty"]), F(item["rate"])
        k=item.get("pack")
        if q<0 or p<0 or (k is not None and F(k)<=0):
            problems.append("terms:"+label)
            continue
        billed=q if k is None else -(-q//F(k))
        if billed!=F(item["paid_units"]) or billed*p!=F(item["cost"]):
            problems.append("charge:"+label)
        if k is not None and "unused" in item and F(item["unused"])!=billed*F(k)-q:
            problems.append("unused:"+label)
        charges+=billed*p
    if not record["items"] or record["total"] is None or charges!=F(record["total"]) or charges!=F(record["known_cost"]):
        problems.append("total")
    if record["budget"] is None or charges>F(record["budget"]):
        problems.append("budget")
    elif record["margin"] is None or F(record["margin"])!=F(record["budget"])-charges:
        problems.append("margin")
    if record["status"]!="fits" or record["missing"] or record["violations"]:
        problems.append("not a verified fit")
    problems += ["rule:"+k for k,v in record["checks"].items() if v["ok"] is not True]
    if not record["schedule"]:
        problems.append("schedule missing")
    use={}
    for name,task in record["schedule"].items():
        a,b=task["start"],task["end"]
        if type(a) is not int or type(b) is not int or a>=b or b-a!=task["duration"]:
            problems.append("duration:"+name)
            continue
        if a<task["earliest"] or (task["latest"] is not None and b>task["latest"]):
            problems.append("window:"+name)
        for k in task.get("after",[]):
            prior=record["schedule"].get(k,{})
            if prior.get("end") is None or prior["end"]>a:
                problems.append("precedence:"+name)
            elif task.get("immediate") and prior["end"]!=a:
                problems.append("gap:"+name)
        if not task["resources"]:
            problems.append("unassigned:"+name)
        for k,need in task["resources"].items():
            if type(need) is not int or need<=0:
                problems.append("demand:"+k)
                continue
            use.setdefault(k,[]).append((a,b,need))
    for k,tasks in use.items():
        w=windows.get(k)
        blocks=(busy or {}).get(k,[])
        if w is None or blocks is None:
            problems.append("unknown:"+k)
            continue
        all_jobs=tasks+[(b[0],b[1],1 if len(b)==2 else b[2]) for b in blocks]
        # At every boundary, evaluate active reservations directly (independent of free()).
        edges=sorted({p for ab in [*w,*all_jobs] for p in ab[:2]})
        for u,v in zip(edges,edges[1:]):
            if not any(a<=u<b for a,b,_ in tasks):
                continue
            if not any(a<=u<b for a,b in w):
                problems.append(f"closed:{k}[{u},{v})")
            if sum(load for a,b,load in all_jobs if a<=u<b)>(capacity or {}).get(k,1):
                problems.append(f"capacity:{k}[{u},{v})")
    return problems


def revision_changes(parent, new, clocks=("start","end"), unit="min", version="r1"):
    """Compute deltas from the same keyed values used by the model, not from prose."""
    fields=diff({k:parent.get(k) for k in new},new)
    moves={}
    for k in clocks:
        if k not in fields or None in fields[k]:
            continue
        a,b=fields[k]
        try:
            delta=num(b)-num(a)
        except (ArithmeticError,ValueError):
            continue
        moves[k]=dict(delta=delta,unit=unit,
                      direction="提前" if delta<0 else ("推迟" if delta>0 else "不变"))
    return dict(parent=parent.get("id"),version=version,fields=fields,time_changes=moves)


def _summary(row):
    data=compact(row)
    data["charges"]={k:{a:b for a,b in item.items() if b is not None or a in ("qty","rate","cost","paid_units")} for k,item in row["items"].items()}
    data.pop("costs")
    if row["total"] is not None:
        data.pop("known_cost")
    for k,task in row["schedule"].items():
        for field in ("resources","after","latest","conflicts","immediate"):
            if task.get(field):
                data["windows"][k][field]=task[field]
    return data


def study(plans,domains,assess,key,calendar,*,parent_id=None,clocks=("start","end"),
          unit="min",limit=50000,version="r1",log=None):
    """Audit a whole set under old/new conditions and verify the new candidate independently."""
    def call(x,phase):
        trial=assess(deepcopy(x),phase)
        return trial.result() if isinstance(trial,Trial) else trial
    if not plans or any(p.get("id") is None for p in plans) or len({p["id"] for p in plans})!=len(plans):
        raise ValueError("need distinct original version IDs")
    if parent_id is not None and not any(p["id"]==parent_id for p in plans):
        raise ValueError("unknown parent")
    sources=[]
    audit=[]
    for p in plans:
        before=call(p,False)
        after=call(p,True)
        sources.append(dict(original=p,before=before,after=after))
        a,b=map(_summary,[before,after])
        common={k:a[k] for k in a if k not in ("status","violations","missing") and a[k]==b.get(k)}
        audit.append(dict(original=p,common=common,before={k:v for k,v in a.items() if k not in common},
                          after={k:v for k,v in b.items() if k not in common}))
    sweep=search(grid(**domains),lambda x:call(x,True),key,limit)
    if log is not None:
        save(log,dict(audits=sources,search=sweep),compact=True)
    winner=sweep["best"]
    short={k:v for k,v in sweep.items() if k not in ("best","witnesses")}
    short["best"]=None
    incomplete=bool(sweep["truncated"] or sweep["unknown"])
    val=dict(search_complete=not incomplete,exclusion_counts_overlap=True)
    missing=sorted({m for source in sources for phase in ("before","after") for m in source[phase]["missing"]})
    if missing:
        val["unconfirmed_originals"]=missing
    answer=dict(status="unknown" if incomplete else "no_fit",audit=audit,revision=short,
                validation=val,changes={"version":version,"reason":"no verified choice"})
    if winner is None:
        return answer
    params=winner["params"]
    record=winner["audit"]
    again=call(params,True)
    alerts=replay(json.loads(json.dumps(record,default=clean)),**calendar)
    if again!=record:
        alerts.append("nonrepeatable audit")
    val.update(replay_ok=not alerts,issues=alerts)
    if alerts:
        answer["status"]="validation_failed"
        return answer
    # A nominated parent is binding. Otherwise prefer an originally viable plan, then fewest changes.
    chosen=min(sources,key=lambda s:((s["original"]["id"]!=parent_id) if parent_id is not None else False,
                 s["before"]["status"]!="fits",sum(s["original"].get(k)!=v for k,v in params.items())))
    change=revision_changes(chosen["original"],params,clocks,unit,version)
    change["parent_rule"]="explicit" if parent_id is not None else "original feasibility, then fewest parameter changes, then input order"
    a=chosen["after"]
    if a["total"] is not None:
        change["cost_delta"]=record["total"]-a["total"]
    for k,value in record["schedule"].items():
        old=a["schedule"].get(k,{})
        timed=revision_changes(old,{f:value[f] for f in ("start","end")},("start","end"),unit)
        if timed["time_changes"]:
            change.setdefault("schedule",{})[k]=timed["time_changes"]
    short["best"]=dict(params=params,rank=winner["rank"],audit=_summary(record))
    answer.update(status="partial" if incomplete else "conditional",changes=change)
    return answer


def defaults():
    local = Path("input").is_dir() and not Path("/input/case.json").exists()
    return (Path("input"),Path("work"),Path("output")) if local else tuple(map(Path,["/input","/app/work","/app/output"]))


def pages(path):
    if path.suffix.lower() == ".pdf":
        p = subprocess.run(["pdftotext","-layout",str(path),"-"],capture_output=True,
                           timeout=35,check=True)
        raw = p.stdout.decode("utf8", errors="replace").split("\f")
        return raw[:-1] if raw and not raw[-1].strip() else raw
    return [path.read_text(encoding="utf-8-sig")]


def cite(rel, quote, page=1, root=None):
    """Exact normalized short quotation confined to one physical page."""
    root = Path(root or defaults()[0]).resolve()
    p = (root/rel).resolve()
    p.relative_to(root)
    key = " ".join(quote.split())
    if not key or type(page) is not int or page<1:
        raise ValueError("need a short quote and a positive physical page number")
    text = pages(p)
    if page>len(text):
        raise ValueError("page outside document")
    lines = text[page-1].splitlines()
    norm = [" ".join(s.split()) for s in lines]
    # One offset per line, not one Python integer per character.
    from bisect import bisect_right
    offsets,ids,chunks=[],[],[]
    size=0
    for i,s in enumerate(norm,1):
        if s:
            offsets.append(size)
            ids.append(i)
            chunks.append(s)
            size+=len(s)+1
    raw=" ".join(chunks)
    left=r"(?<![\d.\-−+])" if key[0].isdigit() else ""
    right=r"(?!\d|\.\d)" if key[-1].isdigit() else ""
    matches=re.finditer(left+re.escape(key)+right,raw)
    first=next(matches,None)
    if first is None:
        raise ValueError("quote not found on this page: "+key[:50])
    pos=first.start()
    return dict(file=str(rel), page=page, lines=[ids[bisect_right(offsets,pos)-1],ids[bisect_right(offsets,pos+len(key)-1)-1]],
                quote=key, occurrences=1+sum(1 for _ in matches), sha256=hashlib.sha256(p.read_bytes()).hexdigest())


def names(contract):
    """Handle field lists, JSON Schema and simple key→instruction mappings conservatively."""
    if isinstance(contract, list):
        keys = []
        for s in contract:
            if isinstance(s, str):
                keys.append(s)
            elif isinstance(s, dict):
                keys.append(s.get("name",s.get("field",s.get("key"))))
        return [k for k in keys if isinstance(k,str) and k]
    if isinstance(contract,dict):
        for k in ("required_fields","required_keys","fields","required","properties"):
            if isinstance(contract.get(k),(list,dict)):
                return names(contract[k])
        return list(contract)
    return []


def _equal(a,b):
    return a==b and isinstance(a,bool)==isinstance(b,bool)


def _validate(v,s,p,errors):
    """Common JSON Schema constraints. No remote references or executed predicates."""
    if not isinstance(s,dict) or len(errors)>=30:
        return
    kinds={"object":dict,"integer":int,"boolean":bool,"string":str,
           "number":(int,float,Decimal),"array":list,"null":type(None)}
    expected=s.get("type")
    types=expected if isinstance(expected,list) else [expected]
    types=[k for k in types if isinstance(k,str) and k in kinds]
    if types and not any(isinstance(v,kinds[k]) and (k=="boolean" or not isinstance(v,bool)) for k in types):
        errors.append("type: "+p)
        return
    if "const" in s and not _equal(v,s["const"]):
        errors.append("const: "+p)
    if isinstance(s.get("enum"),list) and not any(_equal(v,a) for a in s["enum"]):
        errors.append("enum: "+p)
    if isinstance(v,dict):
        fields=s.get("properties",{})
        if not isinstance(fields,dict):
            fields={}
        req=s.get("required",[])
        if isinstance(req,list):
            for k in req:
                if isinstance(k,str) and k not in v:
                    errors.append("required: "+p+"/"+k)
        for k,x in v.items():
            if k in fields:
                _validate(x,fields[k],p+"/"+k,errors)
            elif s.get("additionalProperties") is False:
                errors.append("unexpected: "+p+"/"+k)
    if isinstance(v,(list,str)):
        suffix="Items" if isinstance(v,list) else "Length"
        for op in ("min","max"):
            bound=s.get(op+suffix)
            if type(bound) is int and (len(v)<bound if op=="min" else len(v)>bound):
                errors.append(op+suffix+": "+p)
    if isinstance(v,list):
        if s.get("uniqueItems") is True:
            encoded={json.dumps(x,sort_keys=True,default=clean) for x in v}
            if len(encoded)<len(v):
                errors.append("duplicates: "+p)
        if isinstance(s.get("items"),dict):
            for i,row in enumerate(v):
                _validate(row,s["items"],p+"/"+str(i),errors)
    if type(v) in (int,float,Decimal):
        for op,f in (("minimum", lambda a,b:a<b),("maximum",lambda a,b:a>b),
                     ("exclusiveMinimum",lambda a,b:a<=b),("exclusiveMaximum",lambda a,b:a>=b)):
            if type(s.get(op)) in (int,float) and f(v,s[op]):
                errors.append(op+": "+p)


def verify(result, case=None):
    if case is None:
        case = read(defaults()[0]/"case.json")
    contract=case.get("output_contract",{})
    if not isinstance(result,dict):
        return ["expected a JSON object"]
    problems=[]
    if case.get("case_id") is None or not _equal(case.get("case_id"),result.get("case_id")):
        problems.append("case_id missing or changed")
    schema=contract.get("schema",contract) if isinstance(contract,dict) else contract
    if isinstance(schema,dict) and isinstance(schema.get("properties"),dict):
        _validate(result,schema,"$",problems)
    else:
        for k in names(contract):
            if k not in result or result[k] in (None,"",{}):
                problems.append("absent or empty: "+k)
    return problems


def _materialize(v,schema):
    """Follow numeric schemas without silently rounding precise quantities."""
    if not isinstance(schema,dict):
        schema={}
    if isinstance(v,Decimal):
        typ=schema.get("type")
        if typ in ("number","integer"):
            if v==v.to_integral_value():
                return int(v)
            if typ=="number" and num(float(v))==v:
                return float(v)
        return str(v)
    if isinstance(v,dict):
        props=schema.get("properties")
        props=props if isinstance(props,dict) else {}
        return {k:_materialize(u,props.get(k)) for k,u in v.items()}
    if isinstance(v,(tuple,list)):
        return [_materialize(x,schema.get("items")) for x in v]
    return v


def review_notes(record):
    """Prompts for semantic review, separate from hard failures and contract checks."""
    if not isinstance(record,dict):
        return []
    flags=[]
    text=json.dumps(record,ensure_ascii=False,default=clean).lower()
    validation=record.get("validation")
    if isinstance(validation,dict) and validation.get("unconfirmed_originals"):
        flags.append("原方案未确认项，核对待补报价、规格或依赖 " + str(validation["unconfirmed_originals"])[:220])
    changes=record.get("changes",[])
    for change in changes if isinstance(changes,list) else [changes]:
        if not isinstance(change,dict):
            continue
        fields=change.get("fields",change.get("diff",{}))
        for key,pair in (fields.items() if isinstance(fields,dict) else []):
            if isinstance(pair,(list,tuple)) and len(pair)==2:
                try:
                    delta=num(pair[1])-num(pair[0])
                except (ArithmeticError,ValueError):
                    continue
                if delta:
                    flags.append(f"核实变化方向 {key} {pair[0]} → {pair[1]}，新减旧 = {delta:+}")
    if any(x in text for x in ("退还","退款","不退","结转","可复用","免费","折扣","refund","carry over","carryover")):
        flags.append("逐条查合同中的退款、结转和优惠依据。未约定时不得断言，单列未抵扣情景和待确认项。")
    if any(x in text for x in ("降幅","变化率","比率","相对下降","相对变化","relative change","percent change")):
        flags.append("核对分母为零、缺测或无效时的处理，不得将无法计算写成零效应。")
    return flags[:10]


def finish(result, out=None, case=None):
    """Validate an independent serialization, then atomically publish it."""
    out=Path(out or defaults()[2])
    path=out/"result.json"
    case=read(defaults()[0]/"case.json") if case is None else case
    contract=case.get("output_contract",{})
    schema=contract.get("schema",contract) if isinstance(contract,dict) else {}
    try:
        raw=json.dumps(_materialize(result,schema),ensure_ascii=False,allow_nan=False,separators=(",",":"))
        serialized=json.loads(raw)
        problems=verify(serialized,case)
        if case.get("case_id") is None or not _equal(serialized.get("case_id"),case.get("case_id")):
            print("Rejected case identifier",problems)
            return problems
    except (TypeError,ValueError,ArithmeticError,AttributeError) as exc:
        problems=["invalid candidate: "+str(exc)[:160]]
        print(problems)
        return problems
    for note in review_notes(serialized):
        print("review:",note)
    if path.exists():
        try:
            old=read(path)
            usable=(isinstance(old,dict) and not verify(old,case) and old.get("status") not in ("partial","failed","missing","read_failed"))
        except (ValueError,OSError):
            usable=False
        if usable and (problems or serialized.get("status") in ("partial","failed","missing","read_failed")):
            print("Previous verified result retained.",problems)
            return problems or ["partial cannot replace a verified result"]
    if problems and serialized.get("status") in ("ok","complete","success","ready","conditional","fits"):
        serialized["status"]="partial"
    save(path,serialized,compact=True)
    if read(path)!=serialized:
        raise OSError("result readback differs")
    print("result.json",path.stat().st_size,"bytes, warnings",problems[:12])
    return problems


def start(root,work,out):
    try:
        case = read(root/"case.json")
        if not isinstance(case,dict):
            raise ValueError("expected case object")
    except (ValueError,OSError) as error:
        state = "missing" if isinstance(error,FileNotFoundError) else "read_failed"
        note = {"case_id":None,"status":state,"uncertainty":["case.json: "+type(error).__name__]}
        if not (out/"result.json").exists():
            save(out/"result.json",note)
        save(work/"input_error.json",note)
        print(note)
        return
    work.mkdir(parents=True,exist_ok=True)
    out.mkdir(parents=True,exist_ok=True)
    contract = case.get("output_contract",{})
    print("case_id =",case.get("case_id"),"keys",list(case)[:36])
    print("output_contract =",json.dumps(contract,ensure_ascii=False)[:1400])
    if not (out/"result.json").exists():
        partial = {k:None for k in names(contract)}
        partial.update(case_id=case.get("case_id"),status="partial",
                       uncertainty=["Unreviewed input. No recommendation yet."])
        save(out/"result.json",partial)
    index = []
    remaining=9000
    for p in sorted(root.rglob("*"),key=lambda f:(f.name not in ("case.json","task.md"),str(f))):
        if not p.is_file() or p.is_symlink():
            continue
        rel = p.relative_to(root).as_posix()
        try:
            size=p.stat().st_size
            h=hashlib.sha256()
            with p.open("rb") as stream:
                for piece in iter(lambda:stream.read(1024*1024),b""):
                    h.update(piece)
            item=dict(file=rel,bytes=size,sha256=h.hexdigest())
        except OSError as err:
            index.append(dict(file=rel,error=type(err).__name__))
            continue
        index.append(item)
        if len(index)<=30:
            print("\n",rel,item["bytes"])
        if p.suffix.lower() not in (".txt",".md",".json",".csv",".tsv",".pdf",".yaml",".jsonl",".yml"):
            item["note"]="inspect original using matching reader"
            continue
        try:
            docs = pages(p)
        except (ValueError,OSError,subprocess.SubprocessError) as e:
            item["error"]=type(e).__name__
            print("read failed:",item["error"])
            continue
        item["pages"] = len(docs)
        item["empty_pages"] = [i+1 for i,x in enumerate(docs) if not x.strip()]
        target = work / ("src%03d.txt"%len(index))
        item["text"] = target.name
        buf = "\n".join(f"p{i} L{j} {line}" for i,doc in enumerate(docs,1)
                        for j,line in enumerate(doc.splitlines(),1))
        target.write_text(buf,encoding="utf8")
        if len(index)<=30:
            print(target, len(docs),"page(s), empty",item["empty_pages"][:8])
        cutoff=min(remaining,3800 if rel in ("case.json","task.md") else 620)
        if cutoff:
            print(buf[:cutoff], "…" if len(buf)>cutoff else "")
            remaining-=min(cutoff,len(buf))
    save(work/"index.json",index)
    print("Use full originals. Indexed text previews can be truncated. Partial is not a finished result.")


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode",choices=["start","verify"])
    for arg,path in zip(["input","work","output"],defaults()):
        cli.add_argument("--"+arg,type=Path,default=path)
    args=cli.parse_args()
    if args.mode=="start":
        start(args.input,args.work,args.output)
    else:
        result=read(args.output/"result.json")
        errors=verify(result,read(args.input/"case.json"))
        for note in review_notes(result):
            print("review:",note)
        print("contract warnings",errors[:10])
        raise SystemExit(bool(errors))
