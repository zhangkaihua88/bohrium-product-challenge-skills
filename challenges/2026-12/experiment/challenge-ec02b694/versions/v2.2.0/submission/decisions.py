"""Matched software benchmark tables -> a compact, conditional decision. Standard library only."""
import csv
from collections import defaultdict
from math import ceil, lcm
from pathlib import Path
from ledger import Ledger, clean, q, need, OPS


def table(source):
    """A path to a UTF-8 CSV/TSV, or prepared row dictionaries with optional '_row' locators."""
    if isinstance(source, (str, Path)):
        path = Path(source)
        with path.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, delimiter="\t" if path.suffix.lower()==".tsv" else ",")
            names = reader.fieldnames or []
            need(names and len(set(names)) == len(names), "missing or duplicate headers")
            out = []
            for row in reader:
                need(None not in row and None not in row.values(), "ragged table")
                out.append((reader.line_num, row))
        return path.name, out
    return "records", [(d.get("_row",i),d) for i,d in enumerate(source,1)]


def paired(source, key, block, metric, ref, groups, *, where=None, higher=True, within=None):
    """Collapse technical repeats first. Optionally pair on an additional required stratum."""
    filename, rows = table(source)
    groups = list(groups)
    need(groups and len(groups)==len(set(groups)) and ref is not None, "specify distinct comparison blocks")
    need(type(higher) is bool, "use higher=True for throughput or False for latency")
    if within is None:
        axis, levels = None, [None]
    else:
        axis, levels = within
        levels = list(levels)
        need(axis and levels and len(levels)==len(set(levels)) and axis!=block, "need distinct strata")
    obs, lines, skipped = defaultdict(list), defaultdict(list), []
    for loc, row in rows:
        level = row[axis] if axis else None
        if any(row[k]!=v for k,v in (where or {}).items()) or row[block] not in groups or level not in levels:
            skipped.append(loc)
            continue
        tag = row[key],row[block],level
        need(tag[0] not in (None,""), "blank setting")
        lines[tag].append(loc)
        try:
            x = q(row[metric])
        except (ValueError, ZeroDivisionError):
            x = None
        obs[tag].append(x)
    def mean(k, g, level):
        xs = obs.get((k,g,level),[])
        return sum(xs) / len(xs) if xs and None not in xs else None
    def project(k,fn):
        return {g:([fn(k,g,z) for z in levels] if axis else fn(k,g,None)) for g in groups}
    def records(k,g,z):
        return lines.get((k,g,z),[])
    def report(k):
        gain, missing, single, holes, detail = {}, [], [], [], {}
        for g in groups:
            effects=[]
            for z in levels:
                value,base = mean(k,g,z),mean(ref,g,z)
                if len(records(k,g,z))==1 and value is not None:
                    single.append([g,z] if axis else g)
                if base is None or base<=0 or value is None:
                    reason = "reference" if base is None or base<=0 else "invalid" if records(k,g,z) else "absent"
                    holes.append([g,z,reason])
                    effects.append(None)
                else:
                    effects.append((value-base) * (100 if higher else -100) / base)
            if None in effects:
                gain[g]=None
                missing.append(g)
            else:
                gain[g]=sum(effects)/len(effects)
            detail[g]=effects
        out=dict(gain_pct=gain, mean=project(k,mean), missing=missing, rows=project(k,records),
                 one_reading=single)
        if axis:
            out.update(by_round_pct=detail,unresolved=holes)
        return out
    evidence = dict(file=filename, metric=metric, higher=higher, filter=where or {}, block=block,
                    baseline=ref, control_means=project(ref,mean), control_rows=project(ref,records),
                    skipped_rows=skipped)
    if axis:
        evidence.update(within=axis, order=levels, aggregation="每格内合并复测，匹配同轮对照，各轮增幅等权。")
    return report, evidence


def _review(audit, order, hist, floor, cap, charge, bounds):
    """One integer observation, optional contractual bounds. Not an imputation or forecast."""
    from math import floor as down
    fee = q(charge)
    low,high = bounds
    need(fee>=0 and type(low) is int and low>=0 and (high is None or type(high) is int and high>=low),
         "need nonnegative charge and nonnegative integer search bounds")
    need(hist.get("order"),"specify within=(column, round IDs) before evaluating one missing cell")
    info=dict(fee=fee,integer_domain=[low,high],eligible_checks=[],blocked={},
              scope="只评估查回一条缺失整数记录。查费对所有后续选择均收取，需有独立可用时段。")
    if not order["best"]:
        return dict(info,action="hold",reason="没有可保留的现首选，不能按保底规则放行。")
    winner=order["best"][0]
    current=audit[winner]
    required=current["worst_pct"]
    retain=current["cost"]+fee
    info.update(keep=order["best"],keep_total=retain)
    if retain>cap:
        return dict(info,action="skip",reason="查后即使保留现首选也会超支。")
    rising=hist["higher"]
    levels=hist["order"]
    for k,d in audit.items():
        holes=d["unresolved"]
        if not holes:
            continue
        if len(holes)!=1 or holes[0][2]!="absent":
            info["blocked"][k]="一条记录不足，或须先核实对照及异常记录。"
            continue
        group,level,_=holes[0]
        if any(reason!="missing."+str(group) for reason in d["fail"]) or d["cost"]+fee>cap:
            info["blocked"][k]="独立硬门槛或查后预算限制。"
            continue
        # Unchanged checks cap the achievable worst-group performance.
        strict=d["cost"]>=current["cost"]
        fixed=[v for v in d["gain_pct"].values() if v is not None]
        def wins(score):
            return score>=floor and (score>required or score==required and not strict)
        if fixed and not wins(min(fixed)):
            info["blocked"][k]="其余已知组限制最差增幅，查回也无法严格取代首选。"
            continue
        base=hist["control_means"][group][levels.index(level)]
        others=sum(x for x in d["by_round_pct"][group] if x is not None)
        boundary=base*(1+(len(levels)*required-others)*q(1,100 if rising else -100))
        min_boundary=base*(1+(len(levels)*floor-others)*q(1,100 if rising else -100))
        if rising:
            qualified=max(low,ceil(min_boundary))
            target=max(low,down(boundary)+1 if strict else ceil(boundary))
        else:
            qualified=down(min_boundary)
            target=ceil(boundary)-1 if strict else down(boundary)
            if high is not None:
                target=min(target,high)
                qualified=min(qualified,high)
        if target<low or (high is not None and target>high):
            info["blocked"][k]="切换阈值在允许范围外。"
            continue
        def trial(value):
            if value<low or high is not None and value>high:
                return None
            gain=(others+(value-base)*(100 if rising else -100)/base)/len(levels)
            worst=min([gain]+fixed)
            equal=worst==required and d["cost"]==current["cost"]
            take=wins(worst)
            total = d["cost"]+fee if take else retain
            return dict(value=value, worst_pct=worst, selected=[k] if take else order["best"]+([k] if equal else []),
                        total=total,remaining=cap-total)
        yes, no = trial(target),trial(target-1 if rising else target+1)
        need(yes["selected"]==[k] and (not no or no["selected"]!=[k]),"threshold verification failed")
        # A decision can stay unchanged when membership or a lower rank changes.
        # Keep full tied tiers on short lists. Avoid quadratic output on large grids.
        funded = sorted(((-row["worst_pct"],row["cost"]),name) for name,row in audit.items()
                        if not row["fail"] and row["cost"]+fee<=cap)
        detail = len(funded) <= 20
        relevant = sorted({key for key,_ in funded}) if detail else []
        cuts={low}
        for point in [floor]+[-key[0] for key in relevant]:
            x0=base*(1+(len(levels)*point-others)*q(1,100 if rising else -100))
            cuts.update(y for y in (down(x0),down(x0)+1) if y>=low and (high is None or y<=high))
        pieces=[]
        starts=sorted(cuts) if detail else []
        for i,start in enumerate(starts):
            end=starts[i+1]-1 if i+1<len(starts) else high
            score=trial(start)["worst_pct"]
            known=[(key,name) for key,name in funded if key in relevant]
            if score>=floor:
                known.append(((-score,d["cost"]),k))
            keys=sorted(set(pair for pair,_ in known))
            tiers=[sorted(name for pair,name in known if pair==target_key) for target_key in keys]
            lead=tiers[0]
            if pieces and pieces[-1]["tiers"]==tiers:
                pieces[-1]["hi"]=end
            else:
                pieces.append(dict(lo=start,hi=end,best=lead,backup=tiers[1] if len(tiers)>1 else [],
                                   tiers=tiers,total=audit[lead[0]]["cost"]+fee))
        info["eligible_checks"].append(dict(setting=k,group=group,round=level,reference=base,
            after_query=pieces if detail else None,
            target_pct=required, strict=strict, criterion=">=" if rising else "<=", threshold=target,
            qualified=qualified, other_rounds_sum_pct=others, n_rounds=len(levels),
            switch=yes,neighbor=no))
    n=len(info["eligible_checks"])
    return dict(info,action="skip" if not n else "check" if n==1 else "choose_one",
                reason="只列足以改变首选且查后可保底的条件，不推测缺失值或成功概率。")


def _spec(domain, forbid, limits):
    axes = dict(domain or {})
    need(all(isinstance(v,(tuple,list,range)) and v for v in axes.values()),"use nonempty discrete axes")
    numeric={k for k,vs in axes.items() if all(not isinstance(v,str) for v in vs)}
    def value(k,x):
        if x is None or str(x).strip()=="":
            return None
        if k not in numeric:
            return str(x).strip()
        try:
            return q(x)
        except (ValueError,TypeError,ArithmeticError):
            return None
    allowed={k:{value(k,v) for v in vs} for k,vs in axes.items()}
    need(all(None not in v for v in allowed.values()),"empty level")
    patterns=[{k:value(k,x) for k,x in row.items()} for row in forbid]
    need(all(row and set(row)<=set(axes) and None not in row.values() for row in patterns),
         "name forbidden combinations using the declared parameter axes")
    def check(row):
        params={k:value(k,row[k]) for k in axes}
        failures=["domain."+k for k,x in params.items() if x not in allowed[k]]
        for i,test in enumerate(patterns,1):
            if all(params[k]==v for k,v in test.items()):
                failures.append("forbidden."+str(i))
        for col,op,bound in limits:
            try:
                x=q(row[col])
            except (ValueError,TypeError,ArithmeticError):
                failures.append("unknown."+col)
            else:
                need(op in OPS,"invalid resource relation")
                if not OPS[op](x,q(bound)):
                    failures.append("limit."+col)
        return failures
    return value,check


def _align(log, catalog, key, ref, fields, value):
    """Join actual settings, not mutable display IDs. Keep source line identities."""
    def coordinates(row):
        return tuple(value(field,row[field]) for field in fields)
    pool=defaultdict(list)
    named={}
    for _,row in catalog:
        point=row[key]
        need(point!=ref and point not in named,"duplicate or reserved setting ID")
        named[point]=coordinates(row)
        if None not in named[point]:
            pool[named[point]].append(point)
    data,conflicts,unused=[],[],[]
    for line,row in table(log)[1]:
        label=row[key]
        if label==ref:
            data.append(dict(row,_row=line))
            continue
        signature=coordinates(row)
        if label in named and named[label]!=signature:
            conflicts.append(dict(row=line,id=label,actual={k:row[k] for k in fields}))
        matches=pool.get(signature,[])
        if not matches:
            unused.append(line)
        for identity in matches:
            entry=dict(row,_row=line)
            entry[key]=identity
            data.append(entry)
    return data,dict(fields=list(fields),conflicting_IDs=conflicts,unmatched=unused)


def _probe(audit, order, windows, cap, floor, upper, booked):
    """One optional unmeasured setting. Pooled screening, one locked holdout, per-setting flat fees."""
    need(len(windows)==2, "pooled screen requires two separate windows")
    if not order["best"]:
        return dict(action="hold",reason="没有达标且已测的参照点，先补基准或重核约束。")
    if len(order["best"])>1:
        return dict(action="confirm_tie",anchors=order["best"],reason="并列主选先按授权规则确定一个锚点。")
    anchor=order["best"][0]
    incumbent=audit[anchor]
    (s,ws,bs,rs),(h,wh,bh,rh)=windows
    comparisons={}
    for name,row in audit.items():
        if not row["missing"] or any(not f.startswith("missing.") for f in row["fail"]):
            continue
        screen=incumbent["duration"][s]+row["duration"][s]
        holds=[incumbent["duration"][h],row["duration"][h]]
        reserve=max(holds)
        blocks=[ceil((q(ws) if booked else screen)/q(bs)),ceil((q(wh) if booked else reserve)/q(bh))]
        fixed=incumbent["fixed"]+row["fixed"]
        first=blocks[0]*q(rs)+fixed
        cost=first+blocks[1]*q(rh)
        slack={s:q(ws)-screen,h:q(wh)-reserve,"budget":cap-cost}
        bad=[k for k,v in slack.items() if v<0]
        comparisons[name]=dict(duration={s:screen,h:reserve},blocks=blocks,fixed=fixed,cost=cost,
            slack=slack,fail=bad,if_locked={k:first+ceil((q(wh) if booked else t)/q(bh))*q(rh) for k,t in zip([anchor,name],holds)})
    ok=[k for k,d in comparisons.items() if not d["fail"]]
    cheapest=min((comparisons[n]["cost"] for n in ok),default=None)
    chosen=[k for k in ok if comparisons[k]["cost"]==cheapest]
    result=dict(anchor=anchor,action="select_one" if chosen else "anchor_only",
                candidates=comparisons,choice=chosen,rule="在可行组合中先比含预留的总价，仅选一个探索点。")
    if chosen:
        target=incumbent["worst_pct"]
        result["switch_if_measured"]={k:dict(minimum_pct=floor,maximum_pct=upper,
                 worst_op=">=" if audit[k]["cost"]<incumbent["cost"] else ">",
                 vs_observed_pct=target) for k in chosen}
        result["gate"]="仅是初筛候选，非已测改进。锁定前同口径复测两者。全组均达标且按最差组改善、再独立费用严格胜出才换选。"
    return result


def choose(source, key, versions, measures, minimum, windows, fixed, budget, *, unit, currency,
           extra=0, validation=None, review_cost=None, review_bounds=(0,None),
           domain=None, forbid=(), limits=(), upper=None, explore=False, booked=False):
    """Use when every point has named full-duration columns, one fixed charge and non-overlapping windows.
    Each window is (duration field, available duration, block size, price per started block).
    The only ranking here is highest worst-block gain, then lowest cost, retaining ties.
    """
    filename, rows = table(source)
    report, history = measures
    cap, floor, shock = map(q, (budget,minimum,extra))
    windows = [tuple(w) for w in windows]
    need(cap>=0 and shock>=0 and unit and currency and rows and windows,"check quantities and units")
    need(all(len(w)==4 and q(w[1])>0 and q(w[2])>0 for w in windows),"invalid booking")
    need(len({w[0] for w in windows})==len(windows),"duplicate duration fields")
    index = {row[key]:(loc,row) for loc,row in rows}
    need(len(index)==len(rows) and all(isinstance(k,str) and k.strip() for k in index),
         "need unique, nonempty text setting IDs")
    _,validate=_spec(domain,forbid,limits)
    if upper is not None:
        upper=q(upper)
        need(upper>=floor and review_cost is None, "check target bounds. Query algebra assumes no upper gain limit.")
    need(not(explore and review_cost is not None),"choose pooled trial or record retrieval, not both")
    aliases = defaultdict(list)
    for name,point in versions.items():
        aliases[point].append(name)
    invalid = {v:p for v,p in versions.items() if p not in index}
    stats = {k:report(k) for k in index}
    def assess(k, delta):
        loc, row = index[k]
        data = stats[k]
        bad = ["missing."+str(g) for g in data["missing"]]
        for g,value in data["gain_pct"].items():
            if value is not None and value < floor:
                bad.append("below."+str(g))
            if upper is not None and value is not None and value>upper:
                bad.append("above."+str(g))
        bad.extend(validate(row))
        score = None if data["missing"] else min(data["gain_pct"].values())
        log = Ledger()
        log.item("fixed",1,row[fixed],filename)
        durations, slack, bills, paid = {}, {}, {}, {}
        for col,width,lot,rate in windows:
            length = q(row[col]) + delta
            need(q(row[col])>=0, "negative original duration")
            log.item("window."+col,q(width) if booked else length,rate,filename,lot=lot,unit=unit)
            line = log.charges["window."+col]
            durations[col] = length
            slack[col] = q(width)-length
            paid[col] = line["billed"]*q(lot)-length
            bills[col] = line["billed"]
            if slack[col]<0:
                bad.append("window."+col)
        if log.total>cap:
            bad.append("budget")
        p={n:v for n,v in row.items() if n not in {key, fixed, "_row",*durations}}
        data=dict(data)
        if domain:
            p={field:row[field] for field in domain}
        if limits:
            data["resources"]={col:row[col] for col,_,_ in limits}
        return dict(versions=aliases[k], p=p, source_row=loc, **data, worst_pct=score,
                    duration=durations, blocks=bills, fixed=q(row[fixed]), cost=log.total, fail=bad,
                    slack=dict(window=slack, paid=paid, budget=cap-log.total))

    def ranking(audit):
        def order(k):
            return -audit[k]["worst_pct"],audit[k]["cost"]
        keys = sorted((k for k in audit if not audit[k]["fail"]),key=order)
        best = [k for k in keys if order(k)==order(keys[0])]
        remaining = keys[len(best):]
        backup = [k for k in remaining if order(k)==order(remaining[0])]
        return dict(best=best, backup=backup, eligible=len(keys), total=len(audit))
    audit = {k:assess(k,q(0)) for k in index}
    order = ranking(audit)
    plan = dict(**order, rule="max min(gain_pct), then min cost", minimum_pct=floor, cap=cap,
                currency=currency, time_unit=unit, windows=windows)
    if domain or forbid or limits:
        plan["constraints"]=dict(domain={k:list(v) for k,v in (domain or {}).items()},forbidden=forbid,limits=limits)
    if upper is not None:
        plan["maximum_pct"]=upper
    if explore:
        plan["explore"]=_probe(audit,order,windows,cap,floor,upper,booked)
    if review_cost is not None:
        plan["review"]=_review(audit,order,history,floor,cap,review_cost,review_bounds)
        plan["review"]["timing"]="查费另计一次，按原占用推演。扰动或改价时须先更新原表再判断。"
    if shock:
        changed = {k:assess(k,shock) for k in index}
        plan["stress"] = dict(extra_per_window=shock, **ranking(changed),
            audit={k:dict(cost=d["cost"],fail=d["fail"]) for k,d in changed.items()})
        if explore:
            plan["stress"]["explore"]=_probe(changed,ranking(changed),windows,cap,floor,upper,booked)
    changes = {v:{"unknown_setting":k} for v,k in invalid.items()}
    if order["best"]:
        lead=order["best"][0]
        best=audit[lead]
        def diff(old):
            a = audit[old]
            return dict(original=old,to=lead,cost_delta=best["cost"]-a["cost"],
                        gain_delta_pp=None if a["worst_pct"] is None else best["worst_pct"]-a["worst_pct"],
                        parameters={k:[a["p"].get(k),v] for k,v in best['p'].items() if v!=a["p"].get(k)})
        changes.update({name:diff(k) for name,k in versions.items() if k in index})
        # Joint overrun: the first unaffordable block may precede the window boundary.
        def reserve(row):
            if booked:
                return min(row["slack"]["window"].values())
            t = row["duration"]
            terms = [(t[c],q(b),q(rate)) for c,w,b,rate in windows]
            scale = lcm(*(x.denominator for term in terms for x in term[:2]),
                        *(q(w[1]).denominator for w in windows))
            low, high = 0, int(min(row["slack"]["window"].values())*scale)
            while low<high:
                mid=(low+high+1)//2
                cost=row["fixed"] + sum(ceil((d+q(mid,scale))/b)*rate for d,b,rate in terms)
                if cost<=cap:
                    low=mid
                else:
                    high=mid-1
            return q(low,scale)
        plan["common_extra_max"]={k:reserve(audit[k]) for k in order["best"]+order["backup"]}
        if order["backup"]:
            backup=order["backup"][0]
            plan["best_minus_backup"]=diff(backup)
            # Optimistic lower bound if the chosen point has used its first window.
            # Ignore sunk fixed charges and permit reuse of residual paid blocks.
            col,width,lot,rate = windows[0]
            both = best["duration"][col]+audit[backup]["duration"][col]
            least = audit[backup]["cost"]
            if not booked:
                least += (ceil(both/q(lot))-audit[backup]["blocks"][col])*q(rate)
            plan["after_first"]=dict(lead=lead,backup=backup,combined_first_duration=both,
                first_window_slack=q(width)-both,cost_lower_bound=least,
                ruled_out=both>q(width) or least>cap,
                note="首选已耗首窗时再跑完整备选。按可共用计费块、忽略首选固定费估下界。若不能排除仍须另核实。")
    else:
        changes.update({name:{"hold":audit[k]["fail"]} for name,k in versions.items() if k in index})
    plan["validation"] = validation or "锁定候选和同环境对照，在保留的新独立区组按原门槛复验。未给判据先确认。"
    plan["stop"] = "扰动重排仅供开跑前选点。无解、记录异常或余量不足即停。失败后保留记录，重核已消耗资源、新留出集和授权，禁止直接追加备选。"
    status = "computed" if order["best"] else "infeasible"
    if invalid or (not order["best"] and any(d["missing"] for d in audit.values())):
        status = "partial"
    return clean(dict(status=status, audit=audit, plan=plan, changes=changes,
        sources={"trials":history,"settings":filename,
                 "aggregation":history.get("aggregation","各组先平均，比较同组正对照。")+"one_reading 标识仅一次记录。"},
        uncertainty="仅限所列点与历史区组。缺测不外推。最差组增幅仅为观测量，拟定费用和档期须确认，尚无留出结果。"))

def plan_tables(log, settings, key, group, metric, reference, groups, versions, minimum,
                windows, fixed, budget, *, unit, currency, validation, clauses,
                higher=True, within=None, where=None, extra=0, review_cost=None,
                review_bounds=(0,None), domain=None, forbid=(), limits=(), upper=None,
                explore=False, identity=None, billing="used"):
    """One call returns all decision fields, retaining the original source & case reference."""
    from caseio import paths, read, locate
    root,_,_=paths()
    request=read(locate(root,"case.json"))
    source=locate(root,log)
    catalog=locate(root,settings)
    fields=list(domain or {}) if identity is None else list(identity)
    if fields:
        value,_=_spec(domain,forbid,limits)
        source,alignment=_align(source,table(catalog)[1],key,reference,fields,value)
    obs=paired(source,key,group,metric,reference,groups,within=within,higher=higher,where=where)
    need(billing in ("used","reserved","compare"),"billing must be used, reserved or compare")
    def evaluate(booked):
        return choose(catalog,key,versions,obs,minimum,windows,fixed,budget,
                      unit=unit,currency=currency,validation=validation,extra=extra,
                      review_cost=review_cost,review_bounds=review_bounds,domain=domain,
                      forbid=forbid,limits=limits,upper=upper,explore=explore,booked=booked)
    data=evaluate(billing=="reserved")
    if billing=="compare":
        alt=evaluate(True)
        plan=alt["plan"]
        compare=dict(basis="另按整窗预订比较，请先确认收费口径。主表按占用计块。",
                     cost={k:d["cost"] for k,d in alt["audit"].items()},
                     best=plan["best"],backup=plan["backup"])
        if explore:
            combo=plan["explore"]
            compare["joint"]={k:d["cost"] for k,d in combo.get("candidates",{}).items()}
            compare["choice"]=combo.get("choice",[])
        if review_cost is not None:
            compare["review"]=plan["review"]
        data["plan"]["full_window"]=compare
    if fields:
        data["sources"]["identity"]=alignment
        data["plan"]["evidence"]="按所列配置列联合匹配。未测点只能建议初筛，已淘汰点的观测仍保留。"
        for row in data["audit"].values():
            row.pop("one_reading",None)
        data["sources"]["aggregation"]="同组复测先平均，再与同条件正基准比较。单条记录不能估计波动。"
    if explore:
        # The solo emergency fallback assumes independent full runs. It does not
        # authorize a second holdout in the pooled-screen design.
        data["plan"].pop("after_first",None)
        data["plan"].pop("common_extra_max",None)
        data["plan"]["stop"]="预算或窗口不足则勿追加。初筛失败保留记录，锁定后只验一版，未达门槛即停，不重用留出数据。"
        data["plan"]["explore"]["reserve_rule"]="初筛合并，验证取最大，固定费逐版加一次。"
        for version,change in data["changes"].items():
            original=versions[version]
            if original in data["audit"]:
                change["disposition"]=("初筛待测" if original in data["plan"]["explore"].get("choice",[]) else
                    "当前主选" if original in data["plan"]["best"] else "暂不采用" if data["audit"][original]["fail"] else "可选")
    data["case_id"]=request["case_id"]
    data["sources"]["rules"]=clauses
    data["sources"]["settings"]=settings
    data["sources"]["trials"]["file"]=log
    data["plan"]["formula"]="各窗占用除块长分别向上取整，乘各窗单价再加固定费一次。若查档则两种结果均计查费。"
    if billing=="reserved":
        data["plan"]["formula"]="独立报价按整窗分别向上取整块，乘单价加固定费一次。超窗不可执行。"
    elif explore:
        data["plan"]["formula"]="独立价按各窗预计占用逐窗向上计块，乘单价后加该版固定费一次。"
    return data


def demo():
    # Synthetic software latency example. Values describe no real deployment.
    points=[dict(id="s",run=10,verify=5,fee=2),dict(id="t",run=7,verify=4,fee=2),
            dict(id="u",run=5,verify=3,fee=2)]
    data=[dict(id=k,group=g,time=v) for k,l,r in
          (("base",100,200),("s",80,180),("t",92,184),("u",75,None))
          for g,v in zip(("L","R"),(l,r)) if v is not None]
    m=paired(data,"id","group","time","base",["L","R"],higher=False)
    answer=choose(points,"id",{"a":"s","b":"t","c":"u"},m,5,
                  [("run",15,5,4),("verify",10,5,4)],"fee",18,unit="min",currency="CNY",extra=2)
    proof=answer["plan"]
    need(proof["best"]==["s"] and proof["stress"]["best"]==["t"],"check scenario")
    need(answer["audit"]["u"]["worst_pct"] is None and proof["after_first"]["ruled_out"],"check support")
    return answer


if __name__=="__main__":
    import json
    print(json.dumps(demo(),ensure_ascii=False))
