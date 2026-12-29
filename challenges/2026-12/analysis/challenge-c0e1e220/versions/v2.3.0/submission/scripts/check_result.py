"""Re-read delivered values, without importing the runner or its calculations."""
from pathlib import Path
import argparse
import csv
import hashlib
import json
import math
import statistics
import sys
from collections import defaultdict


def table(file):
    with file.open(encoding="utf-8-sig",newline="") as f:
        return list(csv.DictReader(f))


def number(s):
    if "," in s and "." not in s and len(s.rsplit(",",1)[-1])!=3:
        return float(s.replace(",","."))
    return float(s.replace(",",""))


def close(a,b):
    return math.isclose(float(a),float(b),rel_tol=2e-8,abs_tol=1e-10)


def family_check(a,expected,check):
    from scipy import stats
    items=a.get("comparisons") or []
    if not items:
        check("partial summary without comparisons",a.get("status")!="success")
        return
    ref=a["plan"].get("reference")
    m=len(items)
    if ref is not None:
        check("reference family",set((e['first'],e['second']) for e in items)=={(k,ref) for k in expected if k!=ref} and m==len(expected)-1)
    raw=[]
    qualifies=[]
    for e in items:
        first,second=e["first"],e["second"]
        n,x,s=expected[first]
        k,y,u=expected[second]
        if not (s and u) or min(n,k)<3:
            check("unavailable test",e.get('p_value') is None)
            continue
        t,p=stats.ttest_ind_from_stats(x,s,n,y,u,k,equal_var=False)
        a1=s**2/n
        a2=u**2/k
        total=a1+a2
        df=1/((a1/total)**2/(n-1)+(a2/total)**2/(k-1))
        lo,hi=stats.t.interval(1-.05/m,df,loc=x-y,scale=math.sqrt(total))
        ci=e["simultaneous_ci95"]
        check("contrast "+first+" / "+second,all(close(v,z) for v,z in zip(
            (x-y,t,df,lo,hi),(e["estimate"],e["statistic"],e["df"],ci["low"],ci["high"])))
            and math.isclose(e['p_value'],p,rel_tol=2e-7,abs_tol=1e-300))
        raw.append((float(p),e))
        if e.get("margin") is not None:
            ok=hi<-e["margin"] if e["better"]=="lower" else lo>e["margin"]
            check("margin "+first,e["clears_margin"]==bool(ok))
            if ok:
                qualifies.append(first)
    for p,e in raw:
        adj=min(1.,max(z*(m-sum(q<z for q,_ in raw)) for z,_ in raw if z<=p))
        check("adjusted "+e["first"],math.isclose(adj,e['p_holm'],rel_tol=2e-7,abs_tol=1e-300))
    if a.get("decision") and a["status"]=="success":
        check("whole-interval decision",set(qualifies)==set(a["decision"]["recommended"]))


def verify_endpoints(out,r,a,check):
    from scipy import stats
    source=table(out/"source_snapshot.csv")
    log=table(out/"row_audit.csv")
    used=table(out/"cleaned.csv")
    plan=a["plan"]
    master=a["results"]
    checks=[]
    pvals={}
    pairs=table(out/"pairs.csv") if a.get("pairs") else []
    if isinstance(r.get("results"),dict):
        check("result projection",all(master[k]==v for k,v in r["results"].items()))
    check("outcomes",set(master)==set(plan["outcomes"]))
    check("audit rows",len(log)==len(source)*len(master))
    if plan.get("paired") and pairs:
        check("pair count",len(pairs)==sum(row["descriptive"].get("n_pairs",0) for row in a["endpoints"].values()))
    for name,item in master.items():
        z=a["endpoints"][name]
        audit=[row for row in log if row["outcome"]==name]
        clean=[row for row in used if row["outcome"]==name]
        check(name+" lineage",[int(x["source_row"]) for x in audit]==list(range(1,len(source)+1)))
        sources=defaultdict(list)
        for i,rec in enumerate(audit):
            if rec["action"]=="included":
                sources[int(rec['clean_row'])].append(source[i])
            if rec["action"]=="repeat_export":
                check(name+" re-export",source[i]==source[int(rec["copy_of"])-1])
        check(name+" clean mapping",set(sources)==set(range(1,len(clean)+1)))
        raw={}
        for i,cell in enumerate(clean,1):
            uid=plan['uid']
            src=sources[i]
            check(name+" values "+str(i),int(cell["row"])==i and
              all((not uid or cell['id']==e[uid].strip()) and cell["group"]==e[plan["group"]].strip() for e in src)
              and close(statistics.fmean(number(e[name]) for e in src),float(cell["value"])))
            raw.setdefault(cell["group"],{})[cell["id"]]=float(cell["value"])
        if item.get("p_value") is None:
            check(name+" unavailable",a["status"]!="success")
            continue
        order=z["tests"].get("group_order",plan["order"])
        xs=[list(raw[k].values()) for k in order]
        delta=None
        if plan['paired']:
            first,second=(raw[k] for k in order)
            diffs={u:v-second[u] for u,v in first.items()}
            presented={e['id']:e for e in pairs if e["outcome"]==name}
            check(name+" ids",set(first)==set(second)==set(presented) and len(first)==item["n"])
            check(name+" paired values",all(close(presented[u]["difference"],v)
              and close(presented[u]["first_mean"],first[u]) and close(presented[u]["second_mean"],second[u])
              and presented[u]["first"]==order[0] and presented[u]["second"]==order[1] for u,v in diffs.items()))
            d=list(diffs.values())
            stat,pv=stats.ttest_1samp(d,0.)
            delta,se,df=statistics.fmean(d),statistics.stdev(d)/math.sqrt(len(d)),len(d)-1
            check(name+" standardized",close(item["effect_sizes"]["cohens_dz"],delta/statistics.stdev(d)))
        elif item["method"]=="Welch t":
            stat,pv=stats.ttest_ind(*xs,equal_var=False)
            delta=statistics.fmean(xs[0])-statistics.fmean(xs[1])
            w=[statistics.variance(x)/len(x) for x in xs]
            se,df=math.sqrt(sum(w)),sum(w)**2/sum(v*v/(len(x)-1) for x,v in zip(xs,w))
        elif item['method']=="Mann-Whitney U":
            stat,pv=stats.mannwhitneyu(*xs,alternative="two-sided")
        elif item['method']=="Kruskal-Wallis":
            stat,pv=stats.kruskal(*xs)
        elif item['method']=="Welch ANOVA":
            try:
                stat,pv=stats.f_oneway(*xs,equal_var=False)
            except TypeError:
                stat=item['statistic']
                pv=stats.f.sf(stat,*item['df'])
        else:
            stat,pv=stats.f_oneway(*xs)
        check(name+" test",close(stat,item['statistic']) and math.isclose(item["p_value"],pv,rel_tol=1e-7,abs_tol=1e-300))
        pvals[name]=float(pv)
        if delta is not None:
            lower,upper=stats.t.interval(.95,df,loc=delta,scale=se)
            check(name+" interval",all(close(x,y) for x,y in zip((lower,upper,df,delta),(*item["ci95"],item["df"],item["estimate"]))))
            rule=plan.get("limits",{}).get(name)
            if rule:
                passed=upper<rule["value"] if rule["endpoint"]=="high" else lower>rule["value"]
                checks.append(bool(passed))
                check(name+" criterion",bool(passed)==item["criterion"]["met"])
    for name,pv in pvals.items():
        expected=min(1,max(x*(len(master)-sum(v<x for v in pvals.values())) for x in pvals.values() if x<=pv))
        check(name+" Holm",math.isclose(master[name]["p_holm"],expected,rel_tol=1e-7,abs_tol=1e-300))
    if a.get("decision") and a["decision"].get("all_met") is not None:
        check("combined decision",len(checks)==len(master) and all(checks)==a["decision"]["all_met"])



def verify(out,r,a,check):
    from scipy import stats
    p=a['plan']
    source,used,log=[table(out/f) for f in ("source_snapshot.csv","cleaned.csv","row_audit.csv")]
    unit,g,v,s=p["uid"],p["group"],p["value"],p["by"]
    check("row accounting",len(log)==len(source)==a["cleaning"]["rows_in"] and
          [int(x['source_row']) for x in log]==list(range(1,len(source)+1)))
    if p.get("summary"):
        index=[int(e["source_row"]) for e in used]
        check("summary accounting",index==[i+1 for i,e in enumerate(log) if e["action"] in ("included","mean_only")])
        sets=defaultdict(list)
        for rec,i in zip(used,index):
            raw=source[i-1]
            size=int(number(raw[p['count']]))
            mean=number(raw[v])
            sd=None if not rec['sample_sd'] else float(rec['sample_sd'])
            if sd is not None and size>1:
                ref=number(raw[p['spread']])*(math.sqrt(size) if p['sem'] else 1)
                check("spread "+str(i),close(sd,ref))
            check("source "+str(i),size==int(rec['n']) and close(mean,rec['mean']) and rec['group']==raw[g].strip())
            sets[rec['group']].append((size,mean,sd))
        expected={}
        for k,blocks in sets.items():
            # Recover total moments about a fixed origin rather than the combined mean.
            origin=blocks[0][1]
            count=sum(z[0] for z in blocks)
            shift=math.fsum(n*(mean-origin) for n,mean,sd in blocks)/count
            spread=None
            if count>1 and all(z[2] is not None for z in blocks):
                moment=math.fsum((n-1)*sd*sd+n*(mean-origin)**2 for n,mean,sd in blocks)
                spread=math.sqrt(max(0.,moment-count*shift*shift)/(count-1))
            expected[k]=(count,origin+shift,spread)
            desc=a["descriptive"]["groups"][k]
            check("aggregate "+k,desc["n"]==count and close(desc["mean"],origin+shift) and
                      (close(spread,desc["sd"]) if spread is not None else desc["sd"] is None))
        check("sample count",a["sample_size"]==sum(z[0] for z in expected.values()))
        family_check(a,expected,check)
        return
    mapping=defaultdict(list)
    for i,x in enumerate(log):
        if x["action"]=="included":
            mapping[int(x["clean_row"])].append(source[i])
        if x["action"]=="repeat_export":
            check("identical export",source[i]==source[int(x['copy_of'])-1])
    check("clean lineage",set(mapping)==set(range(1,len(used)+1)))
    if p["kind"]=="categorical":
        return
    def recovered(i,row):
        linked=mapping[i]
        keys=[c for c in [unit,g,s] if c]
        return all(x[k].strip()==row[k] for x in linked for k in keys) and all(
            close(statistics.fmean(number(t[c]) for t in linked),row[c]) for c in (v,p['value2']) if c)
    check("raw to clean",all(recovered(i,x) for i,x in enumerate(used,1)))
    if p["kind"]!="compare":
        return
    labels=p['order']
    groups=[[float(y[v]) for y in used if y[g]==k] for k in labels]
    desc=a['descriptive']['groups']
    check("group summaries",all(desc[k]['n']==len(x) and (not x or close(desc[k]['mean'],statistics.fmean(x)))
           and (len(x)<2 or close(desc[k]['sd'],statistics.stdev(x))) for k,x in zip(labels,groups)))
    if p.get('reference') is not None:
        family_check(a,{k:(len(x),statistics.fmean(x),statistics.stdev(x) if len(x)>1 else None)
                        for k,x in zip(labels,groups) if x},check)
        return
    t=a["tests"]
    if t.get("p_value") is None:
        return
    method=t["method"]
    delta=None
    if s:
        check("unique statistical units",not unit or len({x[unit] for x in used})==len(used))
        recheck=[]
        diff=[]
        actual={x['stratum']:x for x in table(out/"strata.csv")}
        for key,w in p["mix"].items():
            x,y=([float(z[v]) for z in used if z[g]==k and z[s]==key] for k in labels)
            effect=statistics.fmean(x)-statistics.fmean(y)
            check("stratum "+key,close(actual[key]["difference"],effect) and close(actual[key]["weight"],w))
            diff.append(w*effect)
            recheck.extend((w**2*statistics.variance(z)/len(z),len(z)-1) for z in [x,y])
        delta=math.fsum(diff)
        se=math.sqrt(math.fsum(z for z,_ in recheck))
        df=1/math.fsum((z/se**2)**2/f for z,f in recheck)
        stat=delta/se
        prob=2*stats.t.sf(abs(stat),df)
    elif p["paired"]:
        one,two=({x[unit]:float(x[v]) for x in used if x[g]==k} for k in labels)
        check("complete pairs",set(one)==set(two) and len(one)==a["sample_size"]==len(used)/2)
        d=[x-two[k] for k,x in one.items()]
        delta,df,se=statistics.fmean(d),len(d)-1,statistics.stdev(d)/math.sqrt(len(d))
        stat,prob=stats.ttest_1samp(d,0)
    elif method=="Welch t":
        stat,prob=stats.ttest_ind(*groups,equal_var=False)
        delta=statistics.fmean(groups[0])-statistics.fmean(groups[1])
        z=[statistics.variance(x)/len(x) for x in groups]
        se=math.sqrt(sum(z))
        df=sum(z)**2/sum(w*w/(len(x)-1) for w,x in zip(z,groups))
    elif "ANOVA" in method:
        if method.startswith("Welch"):
            try:
                stat,prob=stats.f_oneway(*groups,equal_var=False)
            except TypeError:
                stat=t["statistic"]
                prob=stats.f.sf(stat,*t["df"])
        else:
            stat,prob=stats.f_oneway(*groups)
    elif method=="Mann-Whitney U":
        stat,prob=stats.mannwhitneyu(*groups,alternative="two-sided")
    else:
        stat,prob=stats.kruskal(*groups)
    check("main statistic",close(t['statistic'],stat))
    check("main probability",math.isclose(prob,t['p_value'],rel_tol=1e-7,abs_tol=1e-300))
    if delta is not None:
        c=a["confidence_intervals"]["difference_ci95"]
        half=stats.t.ppf(.975,df)*se
        check("signed contrast",close(delta,c["estimate"]) and close(delta,a["effect_sizes"]["mean_difference"]))
        check("interval and df",close(t["df"],df) and close(c["low"],delta-half) and close(c["high"],delta+half))
    if a.get("posthoc"):
        items=table(out/"pairwise.csv")
        m=len(items)
        check("complete family",m==len(labels)*(len(labels)-1)//2)
        raw=[float(x['p_value']) for x in items]
        def holm(p0):
            return min(1,max(v*sum(q>=v for q in raw) for v in raw if v<=p0))
        check("Holm adjustment",all(close(x["p_holm"],holm(w)) for x,w in zip(items,raw)))


def main(argv=None):
    cli=argparse.ArgumentParser()
    cli.add_argument("--out",type=Path,default=Path("/app/output"))
    cli.add_argument("--result",type=Path)
    args=cli.parse_args(argv)
    out=args.out
    errors=[]
    checked=[]
    def check(name,test):
        checked.append(name)
        if not test:
            errors.append(name)
    def load(path):
        return json.loads(path.read_text(encoding="utf-8-sig"))
    try:
        r=load(args.result or out/"result.json")
        a=load(out/"analysis.json")
        manifest=load(out/"run-manifest.json")
        echo=a["output_contract_echo"]
        check("case identity",r["case_id"]==a["case_id"]==manifest["case_id"])
        check("required values",not echo['missing_required'])
        if isinstance(r.get("comparisons"),list):
            check("delivered contrasts",r["comparisons"]==a.get("comparisons"))
        if isinstance(r.get("decision"),dict):
            check("delivered decision",r["decision"]==a.get("decision"))
        check("original fields",all(f in r for f in echo["fields"]))
        check("unchanged evidence",all(hashlib.sha256((out/f).read_bytes()).hexdigest()==h for f,h in manifest['outputs'].items()))
        for k,ref in echo["resolved"].items():
            if isinstance(ref,str) and ref in ("tests","effect_sizes","confidence_intervals","descriptive") and isinstance(r[k],dict):
                check("consistent "+k,all(a[ref].get(key)==value for key,value in r[k].items()))
        if "cleaned_table" in a and a.get("descriptive"):
            if a.get("plan",{}).get("multi"):
                verify_endpoints(out,r,a,check)
            else:
                verify(out,r,a,check)
        else:
            check("analysis available",False)
    except Exception as exc:
        errors.append(f"{type(exc).__name__}: {exc}")
    record=dict(failures=len(errors),total_checks=len(checked),checks=checked,errors=errors)
    (out/"independent-check.json").write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding="utf8")
    print("Readback:",errors if errors else f"{len(checked)} checks passed")
    return 1 if errors else 0

if __name__=="__main__":
    sys.exit(main())

