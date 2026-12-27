"""One-pass local evidence preparation. Scientific conclusions are written in the case's own format."""
import argparse, re, sys
from pathlib import Path
from collections import defaultdict
from decimal import Decimal, InvalidOperation
sys.dont_write_bytecode=True
from materials import read, save, pack, need, clean, get, materialize, search, lineage, extract_text, focus_lines
from contract import apply_contract

def pair(data,args):
    if args.delta:
        left,right=args.delta
    else:
        pairs=[]
        for k in data:
            m=re.fullmatch(r'(baseline|control|reference|before)(_.+)?',k,re.I)
            if m:
                tails=[s+(m[2] or '') for s in ('treated','treatment','test','after','candidate','intervention')]
                pairs.extend((k,t) for t in data if t.lower() in [s.lower() for s in tails])
        if len(pairs)!=1:return
        left,right=pairs[0]
    try:
        a,b=(Decimal(str(data[k]).strip().replace('−','-')) for k in (left,right))
        if a.is_finite() and b.is_finite():
            return {'formula':left+' - '+right,'delta':float(a-b)}
    except (KeyError,InvalidOperation):pass

def fields(data,names):
    return {k:data[k] for k in names if isinstance(data.get(k),(str,int,float)) and str(data[k]).strip()}

def original(src,blocks,data,queries):
    if not src['file'] and isinstance(data,dict):
        # Exact field values, including numerical cells. Copy no long bodies.
        facts={k:v for k,v in data.items() if type(v) in (str,int,float) and 0<len(str(v))<=210}
        if len(pack(facts))<=900 and any(k not in ('id','record_id','source_id','doi','title','year') for k in facts):
            return {'values':facts}
    # Candidate passages are navigation only. Keep positions tied to extracted text.
    windows=[]
    for loc,value in blocks.items():
        for i,line in enumerate(value.splitlines(),1):
            if not line.strip():continue
            hits=sum(any(t in clean(line).casefold() for t in group) for group in queries)
            windows.append((-hits,len(windows),{'at':loc,'line':i,'quote':line[:260]}))
    top=sorted(windows)[:3]
    return {'passages':[v for _,_,v in sorted(top,key=lambda w:w[1])],'partial_view':len(top)<len(windows) or any(len(w[2]['quote'])>=260 for w in top)}

def profiles(rows,minimum=None):
    cells=defaultdict(list)
    for r in rows:
        if r.get('disposition')=='primary' and r.get('unit') and r.get('comparison'):
            c=r['comparison']
            cells[pack([r['stratum'],c['formula']])].append(r)
    out=[]
    for group in cells.values():
        by_unit=defaultdict(list)
        for r in group:by_unit[r['unit']].append(r)
        def span(keys):
            d=[r['comparison']['delta'] for k in keys for r in by_unit[k]]
            return [min(d),max(d)] if d else None
        obj=dict(stratum=group[0]['stratum'],formula=group[0]['comparison']['formula'],
                 units={k:[r['record_id'] for r in v] for k,v in by_unit.items()},
                 n_units=len(by_unit),units_after_removal=len(by_unit)-1,
                 range=span(by_unit),range_without={k:span(by_unit.keys()-{k}) for k in by_unit})
        if minimum is not None:
            obj['minimum']=minimum
            obj['meets_all_readings']=[k for k in by_unit if span([k])[0]>=minimum]
            obj['below_all_readings']=[k for k in by_unit if span([k])[1]<minimum]
            obj['mixed']=[k for k in by_unit if span([k])[0]<minimum<=span([k])[1]]
            obj['passing_count_without']={k:len(set(obj['meets_all_readings'])-{k}) for k in by_unit}
        out.append(obj)
    return out

def make(args):
    base=args.root or Path('/app')
    root=(base/'input' if args.root else Path('/input')).resolve()
    case=read(root/'case.json')
    work=base/'work';work.mkdir(parents=True,exist_ok=True)
    if args.q:
        qs=[]
        for i,a in enumerate(args.q+args.then,1):
            need(len(a)>=2,'Each question takes a question and one or more search groups.')
            q=dict(id='Q'+str(i),ask=a[0],find=a[1:])
            if i>len(args.q):q['after']=[x['id'] for x in qs[:len(args.q)]]
            qs.append(q)
        plan=dict(rules=args.rules,questions=qs,stop='Exhaust supplied sources and check misses. Bound unresolved questions.')
    else:plan=read(work/'plan.json')
    for key in ('catalog','sources'):
        if getattr(args,key):plan[key]=getattr(args,key)
    save(work/'plan.json',plan)
    rows,texts,log,opts=materialize(root,plan)
    # Include field names in a table search. Do not change source passages.
    indexes={sid:{k:((k.rsplit('/',1)[-1]+' ') if '#' in k else '')+v for k,v in b.items()}
             for sid,b in texts.items()}
    hits=search(plan,rows,indexes,log)
    newer,ambiguous=lineage(rows)
    terms=[g for x in log for g in x.get('groups',[])]
    matrix=[];memo={}
    for rid,src in rows.items():
        obj=get(root,src['ref'],memo) if src.get('ref') else {}
        if not isinstance(obj,dict):obj={}
        raw={**obj,**src}
        unit=fields(raw,[args.unit] if args.unit else ['cohort_id','batch_id','lot','trial_id','study_id','dataset_id','run'])
        role=next(iter(fields(raw,['kind','publication_type','study_type','type','status']).values()),'')
        label=str(role).strip().casefold()
        if src['access']!='ok':decision,why='missing',src['access']
        elif rid in ambiguous:decision,why='review','Ambiguous or unavailable correction. Resolve before counting.'
        elif rid in newer:decision,why='superseded','Replaced by '+newer[rid]
        elif raw.get('duplicate_of'):decision,why='duplicate','Repeat of '+str(raw['duplicate_of'])
        elif label in ('extract','summary','review','reprint','secondary','duplicate','摘要','综述','转引','转载'):
            decision,why='secondary',str(role)+' is not a new measurement'
        elif label in ('prediction','model','modelled','simulation','simulation study','forecast','protocol','proposal','planned','模拟','预测','计划'):
            decision,why='indirect',str(role)+' is not a direct observation'
        elif label in ('primary','measurement','test','measured','observation','correction','corrected','experiment','实测','原始','更正'):
            decision,why='primary',str(role)+' in the declared unit; check whether conditions match'
        else:decision,why='review','Confirm design, eligibility and independence in source'
        if args.only and decision in ('primary','review'):
            for k,v in args.only:
                if k not in obj:decision,why='review','Missing restriction field '+k;break
                if str(obj[k])!=v:decision,why='out_of_scope',k+'='+str(obj[k])+' outside '+v;break
        dimensions=args.by or [k for k in obj if re.match(r'^(design|method|candidate|material|model|arm|group|endpoint|temperature|time|duration|power|load|condition|setting|dataset)(_|$)',k,re.I)]
        record=dict(record_id=rid,locator=src['file'] or src.get('ref') or src['record'],disposition=decision,reason=why,
                    retrieved_for=[key for key,items in hits.items() if rid in items])
        if unit:record['unit']=str(next(iter(unit.values())))
        if src.get('source_id'):record['source_id']=src['source_id']
        if rid in newer:record['current']=newer[rid]
        if src['access']=='ok':
            record.update(original(src,texts[src['step']],obj,terms))
            delta=pair(obj,args)
            if delta:
                record.update(comparison=delta,stratum=fields(obj,dimensions))
                if decision=='primary':
                    why=str(role)+': '+delta['formula']+' = '+str(delta['delta'])
                    if args.minimum is not None:why+=(' meets ' if delta['delta']>=args.minimum else ' below ')+str(args.minimum)
                    record['reason']=why
        matrix.append(record)
    logs=[{k:v for k,v in e.items() if k!='first_match_per_group' and v is not None} for e in log]
    plan['selection']={'only':args.only,'pair':args.delta or 'unique same-suffix reference and treatment columns',
                       'strata':args.by or 'recorded conditions','unit':args.unit or 'declared sample identifiers'}
    plan['selection'].update(minimum=args.minimum,search_in='text, or field name and value for tables')
    data=dict(case_id=case['case_id'],status='partial',protocol=plan,search_log=logs,
              evidence_matrix=matrix,comparisons=profiles(matrix,args.minimum),
              uncertainty=['Screening, conclusions and eligibility still require review.'],
              changes=['Read source fields, checked explicit revisions and grouped declared units.'])
    save(work/'review.json',data)
    save(work/'retrieval.json',dict(records=rows,hits=hits,log=log,catalogs=opts))
    (work/'originals.txt').write_text(extract_text(texts),encoding='utf8')
    (work/'focus.txt').write_text(focus_lines(texts,log),encoding='utf8')
    target=base/'output/result.json'
    if not target.exists():save(target,apply_contract(data,case.get('output_contract',{}),{})[0])
    print('Source data only. Review before deciding. Replace provisional status and uncertainty.')
    print(pack(dict(hits=hits,superseded=newer,resolve=sorted(ambiguous),comparisons=data['comparisons']))[:2600])
    for item in matrix:
        print(pack(item)[:1200])
    print('Use work/review.json for the native report. Check work/originals.txt and work/focus.txt if excerpts are incomplete.')

if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--root',type=Path)
    cli.add_argument('--rules',default='Review supplied originals, check revisions and avoid double counting.')
    cli.add_argument('--q',action='append',nargs='+',default=[])
    cli.add_argument('--then',action='append',nargs='+',default=[])
    for field in ('catalog','sources','unit'):cli.add_argument('--'+field)
    cli.add_argument('--only',action='append',nargs=2,default=[])
    cli.add_argument('--delta',nargs=2)
    cli.add_argument('--minimum',type=float,help='inclusive lower bound on first minus second, if specified by the task')
    cli.add_argument('--by',nargs='+')
    try:make(cli.parse_args())
    except (OSError,KeyError,ValueError,TypeError,IndexError) as exc:sys.exit(str(exc)+' | Check input directory and field names. Existing output preserved.')
