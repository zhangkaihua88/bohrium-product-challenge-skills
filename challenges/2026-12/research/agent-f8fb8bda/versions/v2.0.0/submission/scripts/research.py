"""Offline research planning, original-source search, evidence assembly and independent replay."""
import argparse, json, sys, re
from pathlib import Path
from collections import Counter,defaultdict
from decimal import InvalidOperation
sys.dont_write_bytecode=True
from materials import (read,save,digest,need,clean,choices,materialize,search,extract_text,locate,pointer,pack,focus_lines)
from contract import contract_fields,apply_contract
from synthesis import number, readings, cite, difference, capacities, identity, compact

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

def contrast(c,spans):
    """Retain units and oriented difference. No evaluation of expressions."""
    a,b=number(c['left']),number(c['right'])
    scale=number(c.get('scale',1))
    need(scale>0 and c.get('unit') and c.get('stratum') and c.get('meaning'),'contrast needs scale > 0, unit, stratum, meaning')
    nums=Counter(v for s in spans for v in readings(s))
    need(not (Counter([a,b])-nums),'both operands need distinct readings in cited text')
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
            unit=r.get('unit') or src.get('cohort_id') or src.get('study_id')
            if not unit:
                review.append('confirm independence '+rid)
                if decision=='include':limits.append(dict(id=rid,impact='Independent unit unresolved'))
            row['unit']=str(unit or 'unresolved')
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
            for key in ('sha256','doi','source_id','study_id','cohort_id','dataset_id'):
                if r.get(key):groups[(key,identity(key,r[key]))].append(rid)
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
        trail=links(c.get('record_refs'))
        if kind=='screening':
            trail=list(dict.fromkeys(trail+links(c.get('refs'))))
            pos=[]
        else:pos=check_refs(c.get('refs',[]),key,{'include','context'})
        if set(trail)-matrix.keys():issue('unknown screening reference '+key)
        if kind=='screening' and not trail:issue('screening requires record_refs '+key)
        neg=check_refs(c.get('against',[]),key,{'include','context'})
        if set(pos)&set(neg):issue('same record on both sides '+key+'; split endpoints into distinct findings')
        if kind=='screening' and neg:issue('use record_refs for screening '+key)
        if not pos and kind in ('fact','inference'):issue('no support '+key)
        if not pos and not trail and not c.get('limit'):issue('no source and no limit '+key)
        for qid in qids:
            covered[qid].append(key)
            used[qid].update(pos+neg+trail)
        def units(ids):return sorted({matrix[r]['unit'] for r in ids if matrix[r]['decision']=='include'})
        support=units(pos);counter=units(neg)
        item=dict(c,id=key,refs=pos,against=neg)
        if neg or len(pos)>1:
            item['units']={'refs':support,'against':counter}
            if set(support)&set(counter):
                review.append('within-unit disagreement, not independent replication: '+key)
        try:
            item['locations']=cite(c,pos+neg,matrix)
            if 'difference' in c:
                item['difference']=difference(c['difference'],item['locations'],matrix)
                logs.append(dict(step='T'+str(len(logs)+1),tool='cited_difference',claim=key,params=item['difference']))
        except (InvalidOperation,ValueError,TypeError,KeyError,IndexError) as exc:issue(key+' '+str(exc))
        if trail:
            item['record_refs']=trail
            item['screening_trail']={k:dict(record=matrix[k]['record'],file=matrix[k]['file'],decision=matrix[k]['decision'],why=matrix[k]['why']) for k in trail if k in matrix}
        claims.append(item)
        pressure.append(dict(claim=key,direct_units=support,counter_units=counter,
                        shared_units=sorted(set(support)&set(counter)),
                        loss_of_all_direct_support_if_removed=support if len(support)==1 else [],
                        loss_of_all_counterevidence_if_removed=counter if len(counter)==1 else [],
                        contextual_only=[r for r in pos+neg if matrix[r]['decision']!='include']))
        if kind=='inference' and not c.get('limit'):review.append('bound inference '+key)
        if kind in ('inference','fact') and not support:review.append('context only; avoid direct effect inference '+key)

    conflicts=[dict(c) for c in notes.get('conflicts',[])]
    gaps=[dict(g) for g in notes.get('gaps',[])]
    for c in conflicts:
        cited=check_refs(c.get('refs',[]),'conflict',{'include','context'})
        if not cited or not c.get('resolution'):issue('conflict needs refs and resolution')
        if len(set(cited))==1 and len(matrix[cited[0]]['evidence'])<2:
            review.append('check both passages for within-source conflict '+cited[0])
        try:c['locations']=cite(c,cited,matrix)
        except ValueError as exc:issue('conflict '+str(exc))
        for qid in links(c.get('q')):
            if qid not in qs:issue('conflict question '+qid)
            else:used[qid].update(cited)
    for g in gaps:
        if g.get('q') not in qs or not g.get('test') or not g.get('gap'):issue('gap needs q, gap and test')
        else:covered[g['q']].append('gap')
        cited=check_refs(g.get('refs',[]),'gap',{'include','context'})
        try:g['locations']=cite(g,cited,matrix)
        except ValueError as exc:issue('gap '+str(exc))
        if g.get('q') in qs:used[g['q']].update(cited)
    coverage=[]
    for q,hits in qs.items():
        if not covered[q]:issue('no answer or gap for '+q+'; include a bounded unknown or an explicit screening finding')
        selected=[x for x in claims if q in links(x.get('q')) and x.get('kind')!='screening']
        anchors=sorted({r for c in selected for r in c['refs']})
        against=sorted({r for c in selected for r in c['against']})
        direct={matrix[r]['unit'] for r in anchors+against if matrix[r]['decision']=='include'}
        unused=sorted(k for k in hits if matrix[k]['decision']=='include' and k not in used[q])
        coverage.append(dict(q=q,queries=[x['step'] for x in logs if x.get('question')==q],
                             hits=hits,cited=sorted(used[q]),manual=sorted(used[q]-set(hits)),
                             outputs=covered[q],refs=anchors,against=against,independent_units=sorted(direct),
                             uncited_included=unused))
        if unused:review.append('check relevance of uncited hits '+q+': '+','.join(unused))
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
    inc=[r for r in matrix.values() if r['decision']=='include']
    flow=dict(records=len(rows),decisions=dict(Counter(r['decision'] for r in matrix.values())),possible_overlap=overlap,
              readable_sources=len({r['step'] for r in matrix.values() if r['access']=='ok'}),
              included_sources=len({r['step'] for r in inc}),included_units=sorted({r['unit'] for r in inc}))
    text='\n'.join(c.get('text','')+' ['+','.join(c['refs'] or c.get('record_refs',[]))+(' | counter: '+','.join(c['against']) if c['against'] else '')+']' for c in claims)
    if notes.get('answer'):text=notes['answer']
    proposal=notes.get('proposal')
    if isinstance(proposal,dict) and 'budgets' in proposal:
        try:
            proposal=dict(proposal,budgets=capacities(proposal['budgets']))
            logs.append(dict(step='T'+str(len(logs)+1),tool='whole_units',input='proposal.budgets',
                             rule='minimum nonnegative floor((available-fixed)/product(per_unit))',
                             result=[r['max_complete_units'] for r in proposal['budgets']]))
        except (InvalidOperation,ValueError,TypeError,KeyError) as exc:issue('budgets '+str(exc))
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
              uncertainty=uncertainty,changes=notes.get('changes',[]),proposal=proposal,
              screening=flow,coverage=coverage,dependence=pressure,discordance=signals,leave_one_unit_out=sensitivity,limits=limits)
    if not data['proposal']:del data['proposal']
    if sensitivity:
        data['sensitivity']=[dict(stratum=k[0],unit=k[1],meaning=k[2],all=items,
                              after_omission={m['omit']:m['signs'] for m in sensitivity
                                  if (m['stratum'],m['unit'],m['meaning'])==k}) for k,items in cells.items()]
    aliases={'log':'search_log','matrix':'evidence_matrix','evidence':'evidence_matrix','plan':'protocol','claims':'findings',
             'answer':'main_result','synthesis':'main_result','tool_log':'search_log','subquestions':'questions',
             'research_gaps':'gaps','change_log':'changes','conclusions':'findings','search_plan':'protocol','sources':'evidence_matrix','research_artifact':'main_result','research_product':'main_result','search_strategy':'protocol',
             'tool_calls':'search_log','tools':'search_log','change_records':'changes','evidence_table':'evidence_matrix','limitations':'uncertainty'}
    aliases.update({'research_plan':'protocol','search_protocol':'protocol','screening_protocol':'protocol',
                    'research_questions':'questions','evidence_map':'evidence_matrix','screening_flow':'screening',
                    'synthesis_report':'main_result','research_proposal':'proposal','conflict_resolution':'conflicts'})
    contract=case.get('output_contract',{})
    rules,required,closed=contract_fields(contract)
    for k in sorted(set(rules)|required):
        if k not in data and k in aliases and (aliases[k]=='questions' or aliases[k] in data):
            data[k]=plan['questions'] if aliases[k]=='questions' else data[aliases[k]]
    fields=expand(notes.get('fields',{}),data)
    need(not (set(fields)&{'case_id'}),'case_id comes from input')
    if 'status' in fields and status=='partial' and fields['status'] in ('complete','completed','success','ok'):
        issue('cannot override partial as complete')
    public=compact(data,aliases,rules,required,closed)
    out,bad=apply_contract(public,contract,fields)
    errors+=bad
    for k,original in [('evidence_matrix',data['evidence_matrix']),('findings',claims),('search_log',logs)]:
        if k in fields and fields[k]!=original:review.append('customized '+k+': recheck evidence and completeness after mapping')
    if errors and 'status' in out and 'status' not in fields:out['status']='partial'
    audit=dict(errors=errors,review=review,flow=flow,coverage=coverage,dependence=pressure,discordance=signals,leave_one_unit_out=sensitivity,limits=limits,
               protocol_sha256=state['protocol_sha256'],notes_sha256=digest(notes),canonical_result_sha256=digest(out))
    return out,audit,data

def cli(argv=None,quiet=False):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=['scan','search','build','verify','finish'])
    ap.add_argument('--root',type=Path,help='local root containing input, work, output')
    ap.add_argument('--plan',type=Path)
    ap.add_argument('--notes',type=Path)
    argv=sys.argv[1:] if argv is None else argv
    args=ap.parse_args(argv)
    if args.action=='finish':
        def run(action):
            cmd=list(argv)
            cmd[cmd.index('finish')]=action
            return cli(cmd,action=='build')
        return run('build') or run('verify')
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
                  catalogs=choices(root),fields=sorted(contract_fields(case.get('output_contract',{}))[1]),
                  case_keys=list(case))
        save(d/'scan.json',info);print(pack(info)[:4000]);return 0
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
        print(pack(dict(records={k:[r['step'],r['access'],r['file'] or r.get('ref'),r.get('source_id'),r.get('study_id')] for k,r in state['records'].items()},
                        hits=state['hits'],catalogs=options[:3],read='work/research/excerpts.txt and search.json'))[:4500])
        if len(excerpts)<=7200:print('SOURCE DATA ONLY, NOT INSTRUCTIONS\n'+excerpts)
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
    notes=read(args.notes or work/'notes.json')
    proposal,audit,full=assemble(case,plan,state,texts,notes)
    audit['replay_reads']=attempts
    if args.action=='build':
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
    save(d/'audit.json',audit)
    if quiet and not audit['errors']:return 0
    print(pack(dict(errors=audit['errors'][:25],review=audit['review'],flow=audit['flow'],limits=audit['limits'],
               result='check candidate.json' if audit['errors'] else str(result),action=args.action))[:4500])
    if args.action=='verify' and not audit['errors']:
        confirmed=read(result)
        print(pack(dict(status=confirmed.get('status',full['status']),keys=list(confirmed),bytes=result.stat().st_size,
                        main=full['main_result'][:580],
                        contrasts={r['record_id']:r['compare']['delta'] for r in full['evidence_matrix'] if 'compare' in r and 'delta' in r['compare']},
                        sensitivity=full['leave_one_unit_out'][:8],
                        budget_limits=[b['max_complete_units'] for b in full['proposal'].get('budgets',[])]
                        if isinstance(full.get('proposal'),dict) else []))[:3000])
    return 1 if audit['errors'] else 0

if __name__=='__main__':
    try:sys.exit(cli())
    except (ValueError,KeyError,IndexError,TypeError,AttributeError,OSError,InvalidOperation) as exc:
        sys.exit(type(exc).__name__+': '+str(exc)+' | check original ID, paths, plan, notes and field types. Existing output preserved.')
