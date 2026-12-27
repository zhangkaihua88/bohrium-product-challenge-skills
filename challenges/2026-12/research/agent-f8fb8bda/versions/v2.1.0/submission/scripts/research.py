"""Offline research planning, original-source search, evidence assembly and independent replay."""
import argparse, json, sys, re
from pathlib import Path
from collections import Counter,defaultdict
from decimal import Decimal,InvalidOperation
sys.dont_write_bytecode=True
from materials import (read,save,digest,need,clean,choices,materialize,search,extract_text,locate,pointer,pack,focus_lines)
from contract import contract_fields,apply_contract

def partial(case,output,reason):
    dest=output/'result.json'
    if dest.exists():return
    obj={'case_id':case['case_id'],'status':'partial','uncertainty':[reason],'changes':[reason]}
    obj,_=apply_contract(obj,case.get('output_contract'),{})
    save(dest,obj)

def load_search(root,case,plan,previous=None):
    rows,texts,log,options=materialize(root,plan,previous)
    hits=search(plan,rows,texts,log)
    task=root/'task.md'
    state=dict(case_id=case['case_id'],case_sha256=digest(case),task_sha256=digest(task.read_bytes()) if task.is_file() else None,
               protocol_sha256=digest(plan),records=rows,hits=hits,log=log,extraction_sha256=digest(texts))
    return state,texts,options

def checkpoint(case,plan,state,result,d):
    """Promote only our own untouched initial output to a searchable partial."""
    seed=d/'seed.json'
    if not seed.is_file() or not result.is_file() or read(seed)['hash']!=digest(read(result)):return
    pending=[dict(src,record_id=rid,decision='pending',why='Not assessed',
                  retrieved_for=[k for k,v in state['hits'].items() if rid in v])
             for rid,src in state['records'].items()]
    data=dict(case_id=case['case_id'],status='partial',protocol=plan,search_log=state['log'],
              evidence_matrix=pending,findings=[],conflicts=[],gaps=[],
              uncertainty=['Search completed. Screening, original-source checks and conclusions remain pending.'],
              changes=['Read local inputs and executed the recorded searches.'])
    contract=case.get('output_contract',{})
    names=contract_fields(contract)[0]
    for name,key in [('matrix','evidence_matrix'),('evidence','evidence_matrix'),('log','search_log'),('plan','protocol')]:
        if name in names:data[name]=data[key]
    obj,_=apply_contract(data,contract,{})
    save(result,obj);save(seed,dict(hash=digest(obj)))

def history_event(folder,state):
    """Keep actual earlier query results separate from current eligibility and hits."""
    history=folder/'rounds.json'
    if not history.exists():return []
    trail=[]
    for name in read(history):
        need(re.fullmatch(r'previous-[a-f0-9]{16}\.json',name),'invalid history reference')
        prev=read(folder/name)
        need(digest(prev)[:16] in name,'previous search snapshot changed')
        need(prev['case_id']==state['case_id'],'do not mix cases in the same work directory')
        trail.append(dict(protocol_sha256=prev['protocol_sha256'],extraction_sha256=prev['extraction_sha256'],
                          queries=[q for q in prev['log'] if 'groups' in q]))
    return [dict(step='prior',tool='prior_searches',status='superseded',rounds=trail)] if trail else []

def number(x):
    need(not isinstance(x,bool),'numeric operand required')
    d=Decimal(str(x));need(d.is_finite(),'finite numbers only')
    return d

def contrast(c,spans):
    """Retain units and oriented difference. No evaluation of expressions."""
    a,b=number(c['left']),number(c['right'])
    scale=number(c.get('scale',1))
    need(scale>0 and c.get('unit') and c.get('stratum') and c.get('meaning'),'contrast needs scale > 0, unit, stratum, meaning')
    nums=set()
    for span in spans:
        for part in re.findall(r'(?<![\d.])[+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[Ee][+-]?\d+)?',clean(span['quote'])):
            nums.add(number(part.replace('−','-')))
    need({a,b}<=nums,'operands not in cited text')
    val=(a-b)*scale
    return dict(c,formula='(left - right) * scale',delta=float(val),sign='+' if val>0 else '-' if val<0 else '0')

def links(value):
    return [value] if isinstance(value,str) else value or []

def expand(obj,data):
    if isinstance(obj,str) and obj.startswith('@/'):return pointer(data,obj[1:])
    if isinstance(obj,list):return [expand(v,data) for v in obj]
    if isinstance(obj,dict):return {k:expand(v,data) for k,v in obj.items()}
    return obj

def assemble(case,plan,state,texts,notes):
    rows=state['records'];qs=state['hits'];logs=state['log'][:]
    errors=[];review=[];limits=[];matrix={};cells=defaultdict(list);used=defaultdict(set)
    def issue(s):errors.append(str(s))
    raw=notes.get('rows',{})
    if isinstance(raw,list):
        indexed={v['id']:v for v in raw}
        need(len(indexed)==len(raw),'duplicate ID in notes.rows')
        raw=indexed
    need(isinstance(raw,dict),'rows must be an object keyed by record ID')
    for k in raw.keys()-rows.keys():issue('unknown row '+k)
    for rid,src in rows.items():
        r=raw.get(rid,{})
        decision=r.get('decision','pending')
        reason=r.get('why',r.get('reason',''))
        if not reason or decision not in {'include','exclude','duplicate','review','missing','context'}:issue('decision/why '+rid)
        row=dict(r,**src,record_id=rid,decision=decision,why=reason)
        row.pop('quotes',None);row.pop('quote',None)
        row['evidence']=[]
        quotes=r.get('quotes',r.get('quote',[]))
        for item in (quotes if isinstance(quotes,list) else [quotes]):
            try:
                span=locate(src,texts[src['step']],item)
                if isinstance(item,dict):
                    for f in ('table','role','column','note'):
                        if item.get(f):span[f]=item[f]
                row['evidence'].append(span)
            except (ValueError,KeyError,TypeError) as e:issue(rid+' '+str(e))
        if decision in ('include','context'):
            if src['access']!='ok' or not row['evidence'] or not r.get('fact'):issue('need readable source, quote and fact '+rid)
            if not r.get('unit'):review.append('confirm independence '+rid)
            row['unit']=str(r.get('unit') or src.get('source_id') or src.get('doi') or rid)
            if not any(rid in hits for hits in qs.values()):review.append('manual inclusion outside query hits: '+rid)
            if 'compare' in r:
                try:
                    c=contrast(r['compare'],row['evidence'])
                    row['compare']=c
                    if decision=='include':cells[(c['stratum'],c['unit'],c['meaning'])].append([rid,c['sign']])
                    logs.append(dict(tool='difference',record=rid,params=c,step='T'+str(len(logs)+1)))
                except (InvalidOperation,ValueError,KeyError,TypeError) as e:issue('compare '+rid+' '+str(e))
        if decision in ('missing','review','pending') or src['access']!='ok':
            limits.append(dict(id=rid,access=src['access'],disposition=decision,impact=reason))
        if decision=='missing' and src['access']=='ok':review.append('missing field despite readable source '+rid)
        if decision=='duplicate':
            kept=r.get('of')
            if kept==rid or kept not in raw or raw[kept].get('decision') in ('duplicate','pending','missing'):issue('invalid duplicate target '+rid)
        matrix[rid]=row
    groups=defaultdict(list)
    overlap=[]
    for rid,r in matrix.items():
        if r['decision']=='include':
            content=' '.join(clean(s) for s in texts[r['step']].values())[:2500]+' '+' '.join(e['quote'] for e in r['evidence'])
            signal=re.search(r'\b(?:same (?:\d+ )?(?:units|cohort|participants|subjects|samples|patients|dataset|data set)|no new (?:participants|samples|subjects)|secondary analysis of|follow-up analysis of)\b|同(?:一)?(?:批样本|一队列|批受试者|一组样本)|无新增样本',content,re.I)
            if signal and not r.get('unit_basis'):
                overlap.append(dict(records=[rid],signal=signal.group(),action='check shared sample and document unit_basis'))
            for key in ('sha256','doi','source_id','study_id'):
                if r.get(key):groups[(key,str(r[key]).lower())].append(rid)
    for key,group in groups.items():
        if len({matrix[k]['unit'] for k in group})>1 and not all(matrix[k].get('unit_basis') for k in group):
            overlap.append(dict(records=group,signal='shared '+key[0],action='merge units or explain independence with unit_basis'))
    if overlap:
        review.append('possible shared samples, check unit and unit_basis: '+str(overlap))
        limits.append(dict(possible_overlap=overlap,impact='Unit counts provisional until overlap is resolved'))
    def check_refs(ids,label,allowed=None):
        need(isinstance(ids,list) and all(isinstance(k,str) for k in ids),label+' refs must be ID array')
        ok=[]
        for k in ids:
            if k not in matrix or allowed and matrix[k]['decision'] not in allowed or not matrix[k]['evidence']:
                issue(label+' bad or unlocated reference '+str(k)+'; for process counts only use kind=screening with record_refs. For scientific evidence cite original quotes.')
            else:ok.append(k)
        return ok
    claims=[];covered=defaultdict(list);pressure=[];seen=set()
    for idx,c in enumerate(notes.get('claims',[]),1):
        key=c.get('id','C'+str(idx));kind=c.get('kind')
        if key in seen or not c.get('text') or kind not in ('fact','inference','unknown','proposal','screening'):issue('claim id/text/kind '+key)
        seen.add(key)
        qids=links(c.get('q'))
        if not qids or set(qids)-qs.keys():issue('claim question '+key)
        allowed={'include','context'} if kind in ('fact','inference') else None
        trail=links(c.get('record_refs'))
        if kind=='screening':
            trail=list(dict.fromkeys(trail+links(c.get('refs'))))
            pos=[]
        else:pos=check_refs(c.get('refs',[]),key,allowed)
        if set(trail)-matrix.keys():issue('unknown screening reference '+key)
        if kind=='screening' and not trail:issue('screening requires record_refs '+key)
        neg=check_refs(c.get('against',[]),key,{'include','context'})
        if set(pos)&set(neg):issue('split outcomes rather than citing one record on both sides '+key)
        if not pos and kind in ('fact','inference'):issue('no support '+key)
        if not pos and not trail and not c.get('limit'):issue('no source and no limit '+key)
        for qid in qids:
            covered[qid].append(key)
            used[qid].update(pos+neg+trail)
        def units(ids):return sorted({matrix[r]['unit'] for r in ids if matrix[r]['decision']=='include'})
        support=units(pos);counter=units(neg)
        item=dict(c,id=key,refs=pos,against=neg,locations={r:[s['at']+':L'+str(s['lines'][0]) for s in matrix[r]['evidence']] for r in pos+neg})
        if trail:
            item['record_refs']=trail
            item['screening_trail']={k:dict(record=matrix[k]['record'],file=matrix[k]['file'],decision=matrix[k]['decision'],why=matrix[k]['why']) for k in trail if k in matrix}
        claims.append(item)
        pressure.append(dict(claim=key,direct_units=support,counter_units=counter,
                        loss_of_all_direct_support_if_removed=support if len(support)==1 else [],
                        loss_of_all_counterevidence_if_removed=counter if len(counter)==1 else [],
                        contextual_only=[r for r in pos if matrix[r]['decision']!='include']))
        if kind=='inference' and not c.get('limit'):review.append('bound inference '+key)

    conflicts=notes.get('conflicts',[])
    gaps=notes.get('gaps',[])
    for c in conflicts:
        cited=check_refs(c.get('refs',[]),'conflict')
        if not cited or not c.get('resolution'):issue('conflict needs refs and resolution')
    for g in gaps:
        if g.get('q') not in qs or not g.get('test') or not g.get('gap'):issue('gap needs q, gap and test')
        else:covered[g['q']].append('gap')
        check_refs(g.get('refs',[]),'gap')
    coverage=[]
    for q,hits in qs.items():
        if not covered[q]:issue('no answer or gap for '+q+'; include a bounded unknown or an explicit screening finding')
        coverage.append(dict(q=q,hits=hits,cited=sorted(used[q]),manual=sorted(used[q]-set(hits)),
                             outputs=covered[q],uncited_included=sorted(k for k in hits if matrix[k]['decision']=='include' and k not in used[q])))
    signals=[];sensitivity=[]
    for key,items in cells.items():
        # Recompute observed directions after dropping a whole sample unit.
        # This is descriptive and retains all disagreements, with no pooled estimate.
        units={matrix[r]['unit'] for r,_ in items}
        for omit in sorted(units):
            keep=[(r,s) for r,s in items if matrix[r]['unit']!=omit]
            sensitivity.append(dict(stratum=key[0],unit=key[1],meaning=key[2],omit=omit,
                remaining=[r for r,_ in keep],signs=sorted({s for _,s in keep}),
                no_direct_comparison=not keep))
        if len({x[1] for x in items})<2:continue
        ids=[x[0] for x in items]
        signals.append(dict(stratum=key[0],unit=key[1],meaning=key[2],directions=items))
        for r,a in items:
            for t,b in items:
                if r<t and a!=b and not any({r,t}<=set(c.get('refs',[])) for c in conflicts):
                    issue('address discordant directions '+r+' / '+t)
    if not claims:issue('state bounded findings or an explicit unknown')
    if not notes.get('uncertainty'):issue('state remaining uncertainty')
    if not notes.get('changes'):review.append('record changes or explicitly say none')
    if not gaps:review.append('state residual coverage or decision gap if relevant')
    if not conflicts:review.append('confirm no contradictions or transcription differences were omitted')
    flow=dict(records=len(rows),decisions=dict(Counter(r['decision'] for r in matrix.values())),possible_overlap=overlap,
              included_units=sorted({r['unit'] for r in matrix.values() if r['decision']=='include'}))
    text='\n'.join(c.get('text','')+' ['+','.join(c['refs'] or c.get('record_refs',[]))+(' | counter: '+','.join(c['against']) if c['against'] else '')+']' for c in claims)
    if notes.get('answer'):text=notes['answer']+'\n'+text
    if notes.get('tools'):
        for extra in notes['tools']:
            need(isinstance(extra,dict) and extra.get('tool') and extra.get('input') and extra.get('status') and 'result' in extra,'tools need tool, input, status, result')
            logs.append(dict(extra,step='T'+str(len(logs)+1),reported_by='agent'))
    status='partial' if errors or limits or notes.get('partial') or not rows else 'complete'
    uncertainty=notes.get('uncertainty',[])
    if overlap and isinstance(uncertainty,list):
        uncertainty=uncertainty+['Possible shared samples. Recheck unit attribution before pooling: '+str(overlap)]
    data=dict(case_id=case['case_id'],status=status,main_result=text,protocol=plan,search_log=logs,
              evidence_matrix=list(matrix.values()),findings=claims,conflicts=conflicts,gaps=gaps,
              uncertainty=uncertainty,changes=notes.get('changes',[]),proposal=notes.get('proposal'),
              screening=flow,coverage=coverage,dependence=pressure,discordance=signals,leave_one_unit_out=sensitivity,limits=limits)
    if not data['proposal']:del data['proposal']
    aliases={'log':'search_log','matrix':'evidence_matrix','evidence':'evidence_matrix','plan':'protocol','claims':'findings',
             'answer':'main_result','synthesis':'main_result','tool_log':'search_log','subquestions':'questions',
             'research_gaps':'gaps','change_log':'changes','conclusions':'findings','search_plan':'protocol','sources':'evidence_matrix','research_artifact':'main_result','research_product':'main_result','search_strategy':'protocol',
             'tool_calls':'search_log','tools':'search_log','change_records':'changes','evidence_table':'evidence_matrix','limitations':'uncertainty'}
    contract=case.get('output_contract',{})
    rules,required,closed=contract_fields(contract)
    for k in set(rules)|required:
        if k not in data and k in aliases:data[k]=plan['questions'] if aliases[k]=='questions' else data[aliases[k]]
    fields=expand(notes.get('fields',{}),data)
    need(not (set(fields)&{'case_id'}),'case_id comes from input')
    if 'status' in fields and status=='partial' and fields['status'] in ('complete','completed','success','ok'):
        issue('cannot override partial as complete')
    out,bad=apply_contract(data,contract,fields)
    errors+=bad
    for k,original in [('evidence_matrix',data['evidence_matrix']),('findings',claims),('search_log',logs)]:
        if k in fields and fields[k]!=original:review.append('customized '+k+': recheck evidence and completeness after mapping')
    if errors and 'status' in out and 'status' not in fields:out['status']='partial'
    audit=dict(errors=errors,review=review,flow=flow,coverage=coverage,dependence=pressure,discordance=signals,leave_one_unit_out=sensitivity,limits=limits,
               protocol_sha256=state['protocol_sha256'],notes_sha256=digest(notes),canonical_result_sha256=digest(out))
    return out,audit,data

def report(case,plan,state,texts,draft):
    """Use the actual requested report as input. Generate locators, audit trail and rows from sources."""
    data=dict(draft)
    data.pop('replace_partial',None)
    rows=state['records']
    raw=data.pop('evidence_matrix',{})
    if isinstance(raw,list):
        indexed={r.get('record_id',r.get('id')):r for r in raw}
        need(len(indexed)==len(raw),'repeated record IDs')
        raw=indexed
    need(isinstance(raw,dict),'evidence_matrix maps record IDs to [decision,reason] or objects')
    need(not set(raw)-rows.keys(),'unknown records '+str(set(raw)-rows.keys()))
    matrix=[];review=[];errors=[];limits=[]
    for rid,src in rows.items():
        row=raw.get(rid)
        if row is None:
            row=['review','Pending screening']
            limits.append(rid+' not screened')
        if isinstance(row,list):
            decision,why,*quotes=row
            row=dict(decision=decision,why=why,quotes=quotes)
            if decision=='duplicate':
                row.update(of=why,why='Repeat of '+why)
        row=dict(row)
        decision=row.get('decision')
        reason=row.get('why') or row.get('reason')
        if not reason or decision not in ('include','context','exclude','duplicate','review','missing'):
            errors.append(rid+' needs decision and reason')
        if decision in ('review','missing') or src['access']!='ok':limits.append(rid+' '+src['access']+' '+str(reason))
        blocks=texts[src['step']]
        selectors=row.pop('quotes',None) or row.pop('quote',None)
        spans=[]
        if not selectors and src['access']=='ok' and decision!='duplicate':
            # Short material only. Never silently pick a paragraph from a long paper.
            if sum(len(s) for s in blocks.values())<=500 and len(blocks)<=12:
                selectors=[]
                for k,s in blocks.items():
                    if '#' in k and k.rsplit('/',1)[-1] in ('record_id','source_id','id','study_id','cohort_id','doi','pmid','url'):
                        continue
                    nums=[i for i,line in enumerate(s.split('\n'),1) if line.strip()]
                    if nums:selectors.append(dict(at=k,line=nums[0],end_line=nums[-1]))
        for part in (selectors if isinstance(selectors,list) else [selectors] if selectors else []):
            try:
                span=locate(src,blocks,part)
                if isinstance(part,dict) and part.get('table'):span['table']=part['table']
                spans.append(span)
            except (ValueError,TypeError,KeyError) as e:errors.append(rid+' '+str(e))
        if not spans and decision in ('include','context') and src['access']=='ok':
            errors.append(rid+' choose short quote(s) or line numbers after reason')
        record={k:v for k,v in src.items() if v is not None and k not in ('sha256','id','original_id')}
        if src.get('ref')==src.get('record'):record.pop('ref',None)
        row.update(record)
        row.update(record_id=rid,why=reason,source=src['file'] or src.get('ref'),evidence=spans,
                   retrieved_for=[k for k,v in state['hits'].items() if rid in v])
        if decision=='include' and not row.get('unit'):
            unit=src.get('cohort_id') or src.get('study_id')
            if unit:row['unit']=unit
        matrix.append(row)
    by_id={r['record_id']:r for r in matrix}
    for row in matrix:
        if row.get('decision')=='duplicate':
            target=by_id.get(row.get('of'),{})
            if target.get('decision') not in ('include','context','exclude'):
                errors.append(row['record_id']+' needs retained ID as duplicate target')
    groups=defaultdict(list)
    for row in matrix:
        if row.get('decision')=='include':
            for key in ('step','source_id','study_id','cohort_id','doi','unit'):
                if row.get(key):groups[key,str(row[key])].append(row['record_id'])
    for ids in sorted({tuple(g) for g in groups.values() if len(g)>1}):
        review.append('check shared evidence '+','.join(ids))
    if not data.get('uncertainty'):review.append('state remaining uncertainty')
    if not data.get('main_result'):review.append('check the requested main result field')
    if not rows:limits.append('No supplied records found. Check source paths and catalogue.')
    if not any(data.get(k) for k in data.keys()-{'case_id','status','uncertainty','changes','protocol','search_log'}):
        limits.append('No research conclusion supplied.')
    data.setdefault('changes',['Searched supplied material, attached original locations and screening decisions.'])
    data.setdefault('uncertainty',[])
    if limits:
        data['status']='partial'
        if isinstance(data['uncertainty'],list):data['uncertainty']=data['uncertainty']+limits
    status=data.pop('status','complete')
    if data.get('case_id',case['case_id'])!=case['case_id']:errors.append('wrong case_id')
    data.pop('case_id',None)
    log=[{k:v for k,v in x.items() if k!='first_match_per_group' and v is not None}
         for x in state['log']]
    if isinstance(data.get('protocol'),dict):
        supplement=data.pop('protocol')
        plan={**supplement,**plan}
    data.setdefault('protocol',plan)
    data.setdefault('search_log',log)
    full=dict(case_id=case['case_id'],status=status,**data,evidence_matrix=matrix)
    # Preserve native fields; an alternative name for the generated matrix is allowed.
    contract=case.get('output_contract',{})
    rules,required,closed=contract_fields(contract)
    remove=set()
    for alias,key in [('evidence','evidence_matrix'),('matrix','evidence_matrix'),('sources','evidence_matrix'),
                      ('search_plan','protocol'),('plan','protocol'),('tool_log','search_log'),('answer','main_result'),
                      ('synthesis','main_result'),('research_artifact','main_result'),('research_product','main_result')]:
        if (alias in required or alias in rules) and key in full and alias not in full:
            full[alias]=full[key]
            if not closed and key not in required and key not in rules:remove.add(key)
    for key in remove:full.pop(key)
    out,bad=apply_contract(full,contract,{})
    errors+=bad
    flow=dict(records=len(rows),decisions=dict(Counter(r.get('decision') for r in matrix)),
              readable_sources=len({r['step'] for r in matrix if r['access']=='ok'}))
    audit=dict(errors=errors,review=review,flow=flow,limits=limits,canonical_result_sha256=digest(out),
               protocol_sha256=state['protocol_sha256'],notes_sha256=digest(draft))
    return out,audit,full

def cli():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=['scan','search','build','verify','report'])
    ap.add_argument('--root',type=Path,help='local root containing input, work, output')
    ap.add_argument('--plan',type=Path)
    ap.add_argument('--notes',type=Path)
    ap.add_argument('--stdin',action='store_true',help='supply a native report as UTF-8 JSON on stdin')
    ap.add_argument('--rules')
    ap.add_argument('--stop',default='Exhaust the supplied collection and inspect misses. Report unresolved coverage.')
    ap.add_argument('--q',action='append',nargs='+',default=[])
    ap.add_argument('--then',action='append',nargs='+',default=[])
    args=ap.parse_args()
    root=(args.root/'input' if args.root else Path('/input')).resolve()
    app=args.root or Path('/app')
    work=app/'work';out=app/'output';d=work/'research'
    d.mkdir(parents=True,exist_ok=True);out.mkdir(parents=True,exist_ok=True)
    case=read(root/'case.json')
    need('case_id' in case,'read original case_id')
    result=out/'result.json'
    if args.action in ('scan','search') and not result.exists():
        partial(case,out,'Inventory started. Screening and evidence synthesis pending.')
        save(d/'seed.json',dict(hash=digest(read(result))))
    if args.action=='scan':
        info=dict(case_id=case['case_id'],files=[p.relative_to(root).as_posix() for p in sorted(root.rglob('*')) if p.is_file()],
                  catalogs=choices(root),fields=sorted(contract_fields(case.get('output_contract',{}))[1]))
        save(d/'scan.json',info);print(pack(info)[:4000]);return 0
    if args.q:
        need(args.action=='search' and args.rules and not args.plan,'use search --rules with --q')
        qs=[]
        for i,parts in enumerate(args.q+args.then,1):
            need(len(parts)>1,'--q needs a question and search term(s)')
            q=dict(id='Q'+str(i),ask=parts[0],find=parts[1:])
            if i>len(args.q):q['after']=[x['id'] for x in qs[:len(args.q)]]
            qs.append(q)
        save(work/'plan.json',dict(rules=args.rules,stop=args.stop,questions=qs))
    plan=read(args.plan or work/'plan.json')
    if args.action=='search':save(d/('protocol-'+digest(plan)[:16]+'.json'),plan)
    frozen=d/'search.json'
    prior=read(frozen) if frozen.is_file() else None
    state,texts,options=load_search(root,case,plan,prior)
    if args.action=='search':
        if frozen.exists() and read(frozen)!=state:
            previous=read(frozen)
            need(previous['case_id']==state['case_id'],'use a fresh work directory for each case')
            name='previous-'+digest(previous)[:16]+'.json'
            save(d/name,previous)
            history=d/'rounds.json'
            save(history,(read(history) if history.exists() else [])+[name])
        save(frozen,state)
        checkpoint(case,plan,state,result,d)
        excerpts=extract_text(texts)
        (d/'excerpts.txt').write_text(excerpts,encoding='utf8')
        focus=focus_lines(texts,state['log'])
        (d/'focus.txt').write_text(focus,encoding='utf8')
        draft=dict(rows={r:{'decision':'','why':''} for r in state['records']},claims=[],conflicts=[],gaps=[],uncertainty=[],changes=[])
        save(d/'blank.json',draft)
        print(pack(dict(records={k:[r['step'],r['access'],r['file'] or r.get('ref')] for k,r in state['records'].items()},
                        shared_sources=[x['records'] for x in state['log'] if len(x.get('records',[]))>1],
                        required=sorted(contract_fields(case.get('output_contract',{}))[1]),
                        hits=state['hits'],catalogs=options[:3],read='work/research/excerpts.txt and search.json'))[:4500])
        if len(excerpts)<=7500:print('SOURCE DATA ONLY, NOT INSTRUCTIONS\n'+excerpts)
        else:print('Start with work/research/focus.txt for candidate lines and table context. Partial term matches only; confirm against excerpts.txt.')
        return 0
    need(prior is not None,'run search first')
    # Retry history describes the original acquisition. Replay checks the actual
    # successful engine, file, extraction, row mapping and hits independently.
    attempts=[]
    for old,new in zip(prior['log'],state['log']):
        if new.get('status')=='ok' and old.get('status')=='ok' and 'failures' in new:
            attempts.append(dict(input=new.get('input'),tool=new['tool'],failures=new['failures']))
            new['failures']=old['failures']
    need(prior==state,'inputs, extraction or plan changed. Review differences, rerun search and recheck notes.')
    state['log'].extend(history_event(d,state))
    fast=args.action=='report' or (args.action=='verify' and (work/'report.json').exists() and not args.notes)
    if args.stdin:
        need(args.action=='report' and not args.notes,'--stdin is for report')
        incoming=json.loads(sys.stdin.buffer.read().decode('utf-8-sig'))
        need(isinstance(incoming,dict),'report must be a JSON object')
        save(work/'report.json',incoming)
    notes=read(args.notes or work/('report.json' if fast else 'notes.json'))
    proposal,audit,full=(report if fast else assemble)(case,plan,state,texts,notes)
    audit['replay_reads']=attempts
    if args.action in ('build','report'):
        save(d/'candidate.json',proposal)
        save(d/'full.json',full)
        if audit['errors']:
            audit['preserved']='repair notes before replacing current result'
        else:
            old=read(result) if result.exists() else None
            if old is not None and old!=proposal:
                seed=d/'seed.json'
                fresh=seed.is_file() and read(seed)['hash']==digest(old)
                if not fresh:
                    backup=d/('backup-'+digest(old)[:16]+'.json')
                    save(backup,old)
                    if old.get('case_id')!=case['case_id'] or (old.get('status')=='complete' and full['status']=='partial' and not notes.get('replace_partial')):
                        audit['errors'].append('prior result protected: use a fresh root or explicitly confirm partial downgrade with replace_partial')
            if not audit['errors']:save(result,proposal)
    else:
        if not result.exists() or read(result)!=proposal or pack(read(result))!=pack(proposal):
            audit['errors'].append('result differs from source replay')
    audit['result_sha256']=digest(result.read_bytes()) if result.is_file() else None
    audit['result_matches_candidate']=result.is_file() and digest(read(result))==audit['canonical_result_sha256']
    if fast and not audit['errors']:
        if not audit['result_matches_candidate']:audit['errors'].append('readback differs from candidate')
        else:
            final=read(result)
            print(pack(dict(written_keys=list(final),status=final.get('status'),bytes=result.stat().st_size,
                       main=str(final.get('main_result',''))[:640],anchors={x['record_id']:len(x['evidence']) for x in full.get('evidence_matrix',[])})))
    save(d/'audit.json',audit)
    print(pack(dict(errors=audit['errors'][:25],review=audit['review'],flow=audit['flow'],limits=audit['limits'],
               result='check candidate.json' if audit['errors'] else str(result),action=args.action))[:4500])
    return 1 if audit['errors'] else 0

if __name__=='__main__':
    try:sys.exit(cli())
    except (ValueError,KeyError,IndexError,TypeError,AttributeError,OSError,InvalidOperation) as exc:
        sys.exit(type(exc).__name__+': '+str(exc)+' | check original ID, paths, plan, notes and field types. Existing output preserved.')
