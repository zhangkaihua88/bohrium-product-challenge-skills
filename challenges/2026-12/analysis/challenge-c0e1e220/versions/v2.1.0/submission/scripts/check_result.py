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


def verify(out,r,a,check):
    from scipy import stats
    p=a['plan']
    source,used,log=[table(out/f) for f in ("source_snapshot.csv","cleaned.csv","row_audit.csv")]
    unit,g,v,s=p["uid"],p["group"],p["value"],p["by"]
    check("row accounting",len(log)==len(source)==a["cleaning"]["rows_in"] and
          [int(x['source_row']) for x in log]==list(range(1,len(source)+1)))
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
        check("original fields",all(f in r for f in echo["fields"]))
        check("unchanged evidence",all(hashlib.sha256((out/f).read_bytes()).hexdigest()==h for f,h in manifest['outputs'].items()))
        for k,ref in echo["resolved"].items():
            if isinstance(ref,str) and ref in ("tests","effect_sizes","confidence_intervals","descriptive") and isinstance(r[k],dict):
                check("consistent "+k,all(a[ref].get(key)==value for key,value in r[k].items()))
        if "cleaned_table" in a and a.get("descriptive"):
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

