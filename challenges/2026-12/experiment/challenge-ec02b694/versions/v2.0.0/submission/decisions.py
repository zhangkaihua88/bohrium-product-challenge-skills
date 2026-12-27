"""Matched software benchmark tables -> a compact, conditional decision. Standard library only."""
import csv
from collections import defaultdict
from math import ceil, lcm
from pathlib import Path
from ledger import Ledger, clean, q, need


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


def paired(source, key, block, metric, ref, groups, *, where=None, higher=True):
    """Average technical replicates in each block before computing paired improvement (%)."""
    filename, rows = table(source)
    groups = list(groups)
    need(groups and len(groups)==len(set(groups)) and ref is not None, "specify distinct comparison blocks")
    obs, provenance, skipped = defaultdict(list), defaultdict(list), []
    for loc, row in rows:
        if any(row[k]!=v for k,v in (where or {}).items()) or row[block] not in groups:
            skipped.append(loc)
            continue
        tag = row[key],row[block]
        need(tag[0] not in (None,""), "blank setting")
        provenance[tag].append(loc)
        try:
            obs[tag].append(q(row[metric]))
        except (ValueError, ZeroDivisionError):
            obs[tag].append(None)
    def mean(k, g):
        xs = obs.get((k,g),[])
        return sum(xs) / len(xs) if xs and None not in xs else None
    baseline = {g:mean(ref,g) for g in groups}
    def report(k):
        gain, missing, lines, means = {}, [], {}, {}
        for g in groups:
            mark, base = mean(k,g),baseline[g]
            lines[g] = provenance.get((k,g),[])
            means[g] = mark
            gain[g] = None
            if base is None or base <= 0 or mark is None:
                missing.append(g)
            else:
                gain[g] = (mark - base) * (100 if higher else -100) / base
        return dict(gain_pct=gain, mean=means, missing=missing, rows=lines,
                    one_reading=[g for g in groups if len(lines[g])==1 and means[g] is not None])
    evidence = dict(file=filename, metric=metric, higher=higher, filter=where or {}, block=block,
                    baseline=ref, control_means=baseline, control_rows={g:provenance.get((ref,g),[]) for g in groups},
                    skipped_rows=skipped)
    return report, evidence


def choose(source, key, versions, measures, minimum, windows, fixed, budget, *, unit, currency,
           extra=0, validation=None):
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
        score = None if data["missing"] else min(data["gain_pct"].values())
        log = Ledger()
        log.item("fixed",1,row[fixed],filename)
        durations, slack, bills, paid = {}, {}, {}, {}
        for col,width,lot,rate in windows:
            length = q(row[col]) + delta
            need(q(row[col])>=0, "negative original duration")
            log.item("window."+col,length,rate,filename,lot=lot,unit=unit)
            line = log.charges["window."+col]
            durations[col] = length
            slack[col] = q(width)-length
            paid[col] = line["qty_to_next_block"]
            bills[col] = line["billed"]
            if slack[col]<0:
                bad.append("window."+col)
        if log.total>cap:
            bad.append("budget")
        p={n:v for n,v in row.items() if n not in {key, fixed, "_row",*durations}}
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
    if shock:
        changed = {k:assess(k,shock) for k in index}
        plan["stress"] = dict(extra_per_window=shock, **ranking(changed),
            audit={k:dict(cost=d["cost"],fail=d["fail"]) for k,d in changed.items()})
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
            least = audit[backup]["cost"] + (ceil(both/q(lot))-audit[backup]["blocks"][col])*q(rate)
            plan["after_first"]=dict(lead=lead,backup=backup,combined_first_duration=both,
                first_window_slack=q(width)-both,cost_lower_bound=least,
                ruled_out=both>q(width) or least>cap,
                note="首选已耗首窗时再跑完整备选。按可共用计费块、忽略首选固定费估下界。若不能排除仍须另核实。")
    else:
        changes.update({name:{"hold":audit[k]["fail"]} for name,k in versions.items() if k in index})
    plan["validation"] = validation or "锁定候选和同环境对照，在保留的新独立区组按原门槛复验。未给判据先确认。"
    plan["stop"] = "扰动重排仅供开跑前选点。无解、记录异常或余量不足即停。失败后保留记录，重核已消耗资源、新留出集和授权，禁止直接追加备选。"
    status = "computed" if order["best"] else "infeasible"
    if invalid or not any(d["worst_pct"] is not None for d in audit.values()):
        status = "partial"
    return clean(dict(status=status, audit=audit, plan=plan, changes=changes,
        sources={"trials":history, "settings":filename,"aggregation":"所列行先取组内均值，与同组正对照均值比较百分比。one_reading 组内只有一次测量，无法估计组内波动。"},
        uncertainty="仅限所列点与历史区组。缺测不外推。最差组增幅不是置信下界，拟定费用和档期须确认，尚无留出结果。"))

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
