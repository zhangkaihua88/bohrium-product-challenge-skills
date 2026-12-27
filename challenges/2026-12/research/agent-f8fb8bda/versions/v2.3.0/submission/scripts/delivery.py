"""Preserve the decision-bearing sentences when a case permits few output fields."""
import re
from collections import defaultdict
from materials import digest, need, locate
from contract import apply_contract, contract_fields


def bounded_text(text, records, claims, conflicts, gaps):
    """Do not lose qualifications, dissent or follow-up when a strict schema hides annexes."""
    extra = []
    def add(item, field, label=''):
        s = item.get(field)
        if not s or not isinstance(s, str) or s in text or any(s in old for old in extra):
            return
        refs = list(dict.fromkeys((item.get('refs') or [])+(item.get('against') or [])))
        cites = ' ['+', '.join(refs)+']' if refs else ''
        extra.append((label+' ' if label else '')+s+cites)
    if not records.intersection({'findings','claims','conclusions'}):
        for c in claims:
            add(c,'limit')
    if 'conflicts' not in records:
        for c in conflicts:
            add(c,'resolution')
    if not records.intersection({'gaps','research_gaps'}):
        for g in gaps:
            add(g,'gap',g.get('q',''))
            add(g,'test')
    return '\n\n'.join([text]+extra)


def sections(body, ids, issues):
    if isinstance(body,str):
        return [('memo',body.strip())] if body.strip() else []
    need(isinstance(body,dict),'main_result needs prose or {question ID: paragraph}')
    need(not set(body)-set(ids),'unknown question IDs '+str(set(body)-set(ids)))
    for q in ids:
        if not str(body.get(q,'') or '').strip():issues.append('Unanswered '+q)
    need(all(isinstance(s,str) for s in body.values()),'each answer must be prose')
    return [(q,s.strip()) for q,s in body.items() if s.strip()]


def compile_memo(case,plan,state,texts,draft):
    body=dict(draft)
    rows=state['records']
    errors=[];review=[];limits=[]
    parts=sections(body.pop('main_result',''),state['hits'],limits)
    need(parts,'write at least one answer')
    reasons=body.pop('evidence_matrix',{})
    if isinstance(reasons,list):
        mapped={r.get('record_id',r.get('id')):r for r in reasons}
        need(len(mapped)==len(reasons),'duplicate matrix ID')
        reasons=mapped
    need(isinstance(reasons,dict),'supply a reason for each record ID')
    need(not set(reasons)-set(rows),'unknown evidence rows '+str(set(reasons)-set(rows)))
    located=defaultdict(list)
    links=defaultdict(list)
    by_location=defaultdict(list)
    # A citation is [ID], [ID:L3-4] or [ID:p5:L8]. Lines belong to the specified source.
    for q,answer in parts:
        for token in re.findall(r'\[([^\[\]\n]+)\]',answer):
            for ref in re.split(r'[,，;；]\s*',token):
                ref=ref.strip()
                key=ref
                m=None if key in rows else re.fullmatch(r'(.+?):(?:(p\d+):)?[Ll]?(\d+)(?:-[Ll]?(\d+))?',ref)
                if m:key=m[1]
                if key not in rows:
                    if m:errors.append('wrong citation '+ref)
                    elif ref and ' ' not in ref:review.append('check bracketed token '+ref)
                    continue
                if q not in links[key]:links[key].append(q)
                if m:
                    loc={'at':m[2] or 'text','line':int(m[3]),'end_line':int(m[4] or m[3])}
                    if loc not in located[key]:located[key].append(loc)
                    by_location[(key,loc['at'],loc['line'],loc['end_line'])].append(q)
        if not any(q in qs for qs in links.values()):review.append('check evidence for '+q)

    matrix=[]
    for rid,src in rows.items():
        r=reasons.get(rid,'')
        if isinstance(r,str):r={'reason':r}
        if isinstance(r,list):
            need(r,'empty row '+rid)
            r={'reason':r[0],'quotes':r[1:]}
        r=dict(r)
        why=r.pop('reason',r.pop('why',''))
        if not why:limits.append('Missing screening reason '+rid)
        requested=r.pop('quotes',r.pop('quote',[]))
        picks=located[rid]+(requested if isinstance(requested,list) else [requested])
        blocks=texts[src['step']]
        if src['access']!='ok':
            limits.append(rid+' '+src['access'])
        elif not picks:
            # Small sources can be quoted exactly without copying them into the draft.
            subset={k:v for k,v in blocks.items() if k.rsplit('/',1)[-1] not in
                    ('source_id','record_id','id','doi','url','pmid','study_id')}
            if sum(len(s) for s in subset.values())<=420 and len(subset)<=10:
                for at,s in subset.items():
                    lines=[i for i,v in enumerate(s.split('\n'),1) if v.strip()]
                    if lines:picks.append({'at':at,'line':lines[0],'end_line':lines[-1]})
        evidence=[]
        for item in picks:
            try:
                span=locate(src,blocks,item)
                anchor=(rid,span['at'],*span['lines'])
                if anchor in by_location:span['cited_in']=list(dict.fromkeys(by_location[anchor]))
                if isinstance(item,dict) and item.get('table'):span['table']=item['table']
                if span not in evidence:evidence.append(span)
            except (KeyError,TypeError,ValueError) as err:errors.append(rid+' '+str(err))
        if not evidence and src['access']=='ok' and links[rid]:
            errors.append(rid+' needs exact lines or a short contiguous quotation')
        row=dict(r,record_id=rid,source=src['file'] or src.get('ref') or src.get('record'),
                 reason=why,cited_in=links[rid],evidence=evidence)
        for key in ('source_id','study_id','doi','year','title','record'):
            if src.get(key) is not None:row[key]=src[key]
        matrix.append(row)

    protocol=dict(plan)
    protocol['questions']=[]
    for q in plan['questions']:
        key=q['id']
        claim=dict(q)
        for i,(qid,_) in enumerate(parts,1):
            if qid==key or qid=='memo':
                claim.update(answer_block=i,record_refs=[r for r in rows if qid in links[r]])
        claim['steps']=[x['step'] for x in state['log'] if x.get('question')==key]
        protocol['questions'].append(claim)
    if len(parts)==1 and parts[0][0]=='memo':
        review.append('Free-form memo: check manually that each subquestion is answered.')
    log=[{k:v for k,v in entry.items() if k!='first_match_per_group' and v is not None} for entry in state['log']]
    for call in body.pop('tools',[]):
        need(isinstance(call,dict) and all(k in call for k in ('tool','input','status','result')),'tools require tool,input,status,result')
        log.append(dict(call,reported_by='agent'))
    if not rows:limits.append('No source records')
    if not body.get('uncertainty'):limits.append('Uncertainty not yet stated')
    if body.pop('case_id',case['case_id'])!=case['case_id']:errors.append('case_id changed')
    body.pop('replace_partial',None)
    status=body.pop('status','complete')
    if limits or errors:status='partial'
    body.setdefault('changes',['Searched the supplied records and attached original excerpts.'])
    body.setdefault('uncertainty',[])
    if isinstance(body['uncertainty'],list):body['uncertainty']=body['uncertainty']+limits
    if isinstance(body.get('protocol'),dict):protocol={**body.pop('protocol'),**protocol}
    body.setdefault('protocol',protocol)
    body.setdefault('search_log',log)
    memo='\n\n'.join(s for _,s in parts)
    data=dict(case_id=case['case_id'],status=status,main_result=memo,evidence_matrix=matrix,**body)
    contract=case.get('output_contract',{})
    rules,required,closed=contract_fields(contract)
    for alias,orig in [('answer','main_result'),('research_artifact','main_result'),('synthesis','main_result'),
                       ('research_product','main_result'),('plan','protocol'),('search_plan','protocol'),
                       ('sources','evidence_matrix'),('evidence','evidence_matrix'),('matrix','evidence_matrix'),
                       ('tool_log','search_log')]:
        if alias in rules or alias in required:data.setdefault(alias,data[orig])
    final,bad=apply_contract(data,contract,{})
    # Safe, readable checkpoint when an agent has not yet answered all questions.
    pending={k for k in required if k not in data and final.get(k) is None}
    for problem in bad:
        name=problem.split(':',1)[0]
        if limits and name in pending:
            review.append(problem)
        else:errors.append(problem)
    if limits and pending and isinstance(final.get('uncertainty'),list):
        final['uncertainty'].append('Pending contract fields: '+', '.join(sorted(pending)))
    audit=dict(errors=errors,review=review,limits=limits,flow={'records':len(rows),'answer_blocks':len(parts)},
               protocol_sha256=state['protocol_sha256'],notes_sha256=digest(draft),canonical_result_sha256=digest(final))
    return final,audit,data
