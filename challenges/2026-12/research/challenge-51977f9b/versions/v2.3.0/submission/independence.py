"""Audit partially reused samples in one claim. No pooling, ranking or automatic eligibility."""
from collections import defaultdict
from itertools import combinations
from pathlib import Path
import argparse

from material import at, child, compact, document, ensure, locate, matrix, summary
from datetime import datetime, timezone

def _select(ids, shared):
    """Small sets: exact enumeration by descending cardinality; larger sets: valid bounds."""
    keys = sorted(ids)
    common = {i:set() for i in keys}
    for i,j in shared:
        if i in common and j in common:
            common[i].add(j)
            common[j].add(i)
    if not any(common.values()):
        return {"count":len(keys),"witness":keys}
    if len(keys)<=18:
        for n in range(len(keys),0,-1):
            for group in combinations(keys,n):
                if all(j not in common[i] for i,j in combinations(group,2)):
                    return {"count":n,"witness":list(group)}
    subset=[]
    for i in sorted(keys,key=lambda x:len(common[x])):
        if common[i].isdisjoint(subset):subset.append(i)
    return {"count":None,"witness":subset,"bounds":[len(subset),len(keys)]}

def audit(root,rows,ids,omitted,field):
    """A complete common ID namespace is a precondition, not inferred from similar titles."""
    if not field:return None
    chosen=sorted(set(ids))
    ensure(not set(chosen)-rows.keys(), "使用题录键，检查未知 ID")
    path=field if field.startswith("/") else child("",field)
    batches={}; refs={}; missing=[]; families=defaultdict(list)
    for key in chosen:
        info=rows[key]["meta"]
        values=[]
        for route in dict.fromkeys((info.get("source"),info["row"])):
            if not route:continue
            loc,obj=locate(root,route)
            try:v=at(obj,path)
            except (KeyError,IndexError,TypeError):continue
            if isinstance(v,list) and v and all(type(z) in (str,int) and str(z).strip().casefold()
                    not in ("","-","n/a","none","null","unknown","na","未知","未报","?") for z in v):
                values.append((loc+path,set(str(z).strip() for z in v)))
        if not values or any(v[1]!=values[0][1] for v in values):
            missing.append(key)
            continue
        refs[key],batches[key]=values[0]
        for z in batches[key]:families[z].append(key)
    edges={}
    for batch,group in sorted(families.items()):
        for a,b in combinations(group,2):
            edges.setdefault((a,b),[]).append(batch)
    active=set(batches)
    return dict(field=field,locations=refs,unknown=missing,
                overlaps=[{"reports":list(k),"shared":v} for k,v in edges.items()],
                all=_select(active,edges),without_H=_select(active-set(omitted),edges),
                scope="只计已提供清单，需核实编号同域、清单完整及研究版本。未报不推定独立。")

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("--field",help="Complete comparable identifier list on each report")
    cli.add_argument("--use",nargs="+",help="Eligible primary report keys for one specific claim")
    cli.add_argument("--omit",nargs="*",default=[])
    cli.add_argument("--records",default="/records")
    cli.add_argument("--sources")
    args=cli.parse_args()
    root=args.root.resolve()
    c=document(root,"case.json")
    protocol=c.get("protocol",{})
    query=protocol.get("search",{}) if isinstance(protocol,dict) else {}
    terms=query.get("terms",{}) if isinstance(query,dict) else {}
    if not isinstance(terms,dict) or not all(isinstance(g,list) and g and all(isinstance(s,str) and s.strip() for s in g) for g in terms.values()):
        terms={}
    plan=dict(records=args.records,fields=query.get("fields",["title","abstract"]) if isinstance(query,dict) else ["title","abstract"],terms=terms)
    if args.sources or "sources" in c:plan["sources"]=args.sources or "/sources"
    rows,orphans=matrix(root,plan)
    db,hints=summary(rows)
    expr=" AND ".join("("+" OR ".join(compact(t) for t in g)+")" for g in terms.values()) or "*"
    result={"snapshot_utc":datetime.now(timezone.utc).date().isoformat(),"query":expr,
            "fields":plan["fields"],"terms":terms or "仅枚举","databases":db,
            "unmatched_sources":orphans,"possible_duplicates":hints}
    if args.use:
        ensure(args.field and set(args.omit)<=set(args.use),"需提供 --field，且 --omit 只能从 --use 中选择")
        ensure(len(args.use)==len(set(args.use)),"同一行不应重复计数")
        result["support"]=audit(root,rows,args.use,args.omit,args.field)
    print(compact(result))

if __name__=="__main__":
    try:main()
    except (KeyError,ValueError,OSError,IndexError,TypeError) as exc:
        raise SystemExit(str(exc))
