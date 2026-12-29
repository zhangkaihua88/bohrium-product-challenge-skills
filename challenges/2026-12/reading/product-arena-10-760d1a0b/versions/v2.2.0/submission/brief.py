"""Two-paper reading desk. One anchored assertion per decision, with direct original-file rechecks."""
from pathlib import Path
from collections import defaultdict
import argparse, json, re, sys
from corpus import inspect, read, write, packed, pointer, digest, flat
from deliver import keys, schema_issues, bind
from ask import one

def uid(kind,*fields):return kind+digest(packed(fields).encode())[:12]
def short(e):return {k:e[k] for k in ('source_id','paragraph_id','quote')}
def demand(x,why):
    if not x:raise ValueError(why)
def group(n):return n.strip().casefold()
def expansion(name):
    # Parentheses may also be a version, unit or qualifier. Require matching initials.
    m=re.fullmatch(r'(.+?)\s*[(（]([A-Z][A-Z0-9-]{1,12})[)）]',name)
    if m:
        full,abbr=m[1].strip(),m[2]
        initials=''.join(w[0] for w in re.findall('[A-Za-z0-9]+',full)).upper()
        if len(initials)>=2 and initials==abbr and (' ' in full or '-' in full):
            return full,abbr
def version(n):
    m=re.search(r'(?i)\bv(?:ersion)?[\s.-]*\d+(?:\.\d+)*',n)
    return group(m[0]) if m else ''
def occurrence(text,word,start=0):
    demand(isinstance(word,str) and word.strip(),'empty or non-string phrase')
    p=r'\s+'.join(re.escape(k) for k in word.split())
    if re.match('[a-zA-Z0-9]',word):p=r'(?<![a-zA-Z0-9_])'+p
    if re.search('[a-zA-Z0-9]$',word):p+=r'(?![a-zA-Z0-9_])'
    if word[-1].isdigit():p+=r'(?!\.\d)'
    m=re.compile(p).search(text,start)
    if not m and re.fullmatch('[a-zA-Z]+(?:[ -][a-zA-Z]+)+',word):
        alt=word[0].swapcase()+word[1:]
        if start==0 and text.lstrip().startswith(alt):
            return text.index(alt),text.index(alt)+len(alt)
    return m.span() if m else None

def sentences(t):
    begin=0
    for m in re.finditer(r'[。！？]|[!?](?=\s|$)|(?<!Fig)(?<!et al)\.(?=\s+[A-Z0-9]|$)',t):
        if t[begin:m.end()].strip():yield begin,m.end()
        begin=m.end()
        while begin<len(t) and t[begin].isspace():begin+=1
    if t[begin:].strip():yield begin,len(t)
edgecases=re.compile(r'\b(?:except|only case|worse|neither|not|however|limitation|cannot|although|in contrast|none of|future work|outperform\w*)\b|例外|仅限|不及|未测|不能',re.I)
negative=re.compile(r'\b(?:not|no|none|without|never|cannot|neither|failed to|didn.t|doesn.t)\b|未|没有|不支持|不能|并非|无显著',re.I)
def skim(data,terms):
    case,catalog,corpus,issues,*_=data
    print(packed(case))
    print(packed({'papers':catalog,'input_issues':issues[:4]}))
    # Rank sentences independently per paper, allocating space to limitations, not just the most repeated method.
    for s in catalog:
        rows=[]
        for (sid,pid),rec in corpus.items():
            if sid!=s['source_id']:continue
            for a,b in sentences(rec['text']):
                raw=rec['text'][a:b]
                found=sum(group(x) in group(raw) for x in terms)
                caveat=int(bool(edgecases.search(raw)))
                result=int(bool(re.search('result|discussion|conclusion|abstract|方法|结论|结果',rec['section'],re.I)))
                score=3*found+2*caveat+result+int(bool(re.search(r'\d+\s*(?:%|kW|sites|plants|ms)',raw)))
                rows.append((score,caveat,pid,rec['section'],flat(raw)))
        selected=set()
        for requirement,limit in [(True,5),(False,12)]:
            picks=defaultdict(int)
            for i in sorted(range(len(rows)),key=lambda n:-rows[n][0]):
                _,caveat,pid,section,raw=rows[i]
                if (requirement and not caveat) or picks[pid]>=2:continue
                if len(selected)>=limit:break
                selected.add(i);picks[pid]+=1
        print(s['source_id'],'·',len(rows),'sentences · selected excerpts only')
        for i in sorted(selected):
            _,_,pid,section,text=rows[i]
            print(f"{s['source_id']}#{pid}  {section}  {text[:380]}"+('…' if len(text)>380 else ''))

def ground(data,notes):
    case,sources,corpus,issues,hashes,_=data
    rejected=[];warnings=[];nodes={};edges=[];evidence={};alignment=[];reviews=[]
    shared=notes.get('shared',{})
    if isinstance(shared,list):shared={x:'读者据原文确认同一术语，不合并实验实例。' for x in shared}
    types=notes.get('types',{})
    aliases={};records=[];phrases={}
    def record(ref):
        pair=tuple(ref.split('#',1))
        demand(pair in corpus,'unknown source and paragraph '+ref)
        return corpus[pair]
    def proof(r,a,b):
        sid,pid=r['source_id'],r['paragraph_id']
        text=r['text'][a:b]
        demand(0<len(text)<=640,'quotation must be 1–640 characters; provide quote')
        id_=uid('p',sid,pid,a,b,text)
        original=next((l for l in r['locations'] if l['file'].endswith(('primary-material.json','secondary-material.json'))),r['locations'][0])
        return dict(id=id_,source_id=sid,paragraph_id=pid,quote=text,section=r['section'],start=a,end=b,locations=r['locations'],
                    file=r['locations'][0]['file'],pointer=r['locations'][0]['pointer'],original_file=original['file'],page=None)
    def elicit(i,row):
        ref,x,rel,y,*rest=row
        demand(all(isinstance(w,str) and w.strip() for w in (ref,x,rel,y)),'need four literal strings')
        opts=dict(rest[0]) if rest and isinstance(rest[0],dict) else {'condition':rest[0]} if rest else {}
        demand(len(rest)<=1,'use one options object')
        mode=opts.pop('mode','direct')
        quote=opts.pop('quote',None)
        note=opts.pop('note','')
        demand(mode in {'direct','definition','negated','exception','qualified','cited','hypothesis','interpretation','uncertain','derived'},'invalid mode '+str(mode))
        r=record(ref);s=r['source_id'];text=r['text']
        terms=[x,y,*opts.values()]
        if quote is not None:
            f=occurrence(text,quote)
            demand(f,'quote absent at '+ref)
            a,b=f
        else:
            # Locate minimal sentence with both endpoints and every qualifier, retaining negation and author attribution.
            hits=[(a,b) for a,b in sentences(text) if all(occurrence(text[a:b],t) for t in terms)]
            if len(hits)>1:
                raise ValueError('ambiguous sentences in '+ref+', supply quote')
            if not hits:
                demand(all(occurrence(text,t) for t in terms),'phrase absent at '+ref+' '+str([t for t in terms if not occurrence(text,t)]))
                demand(note and len(text)<=640,'endpoints span sentences; explain in note or select quote')
                a,b=0,len(text)
            else:a,b=hits[0]
        snippet=text[a:b]
        spans=[occurrence(snippet,t) for t in terms]
        demand(all(spans),'supply one continuous quote covering both terms and conditions')
        x,y=[snippet[start:end] for start,end in spans[:2]]
        opts={k:snippet[l:h] for k,(l,h) in zip(opts,spans[2:])}
        prefix=re.split(r'(?<=[.?!。！？])\s*',text[max(0,a-100):a])[-1]
        if mode=='negated':demand(negative.search(prefix+snippet) or note,'check negation')
        if mode=='direct' and negative.search(prefix+snippet) and not note:
            mode='uncertain'
            warnings.append(ref+' 含否定线索，复核后填写模式或澄清 note')
        if mode=='direct' and re.search(r'\b(?:might|may|future work|we hypothesize|prior study|previous studies|could)\b|可能|推测|有待',snippet,re.I) and not note:
            mode='uncertain'
            warnings.append(ref+' 有转述或推测线索，请判断证据性质')
        if rel in ('uses','used','使用','采用','measures','measured','测量'):
            left=spans[0][0];right=spans[1][0]
            between=snippet[min(left,right):max(left,right)]
            if re.search(r'\b(?:measured|used|employed)\s+(?:by|at)\b',between,re.I):
                demand(left>right or note,'check passive direction at '+ref)
            elif re.search(r'\b(?:uses?|used|measures?|measured)\b',between,re.I):
                demand(left<right or note,'check active direction at '+ref)
        if re.match(r'^[-+−]?\d',y) and ';' in snippet:
            across=any(occurrence(part,x) and occurrence(part,y) for part in snippet.split(';'))
            demand(across or note,'number belongs to a different clause')
        ev=proof(r,a,b)
        for u,v in [(x,y),(y,x)]:
            phrase=expansion(u)
            if phrase:
                full,alt=phrase
                aliases.setdefault((s,alt),set()).add((full,ev['id']))
                phrases[s,u]=full
            bracket=re.search(re.escape(u)+r'\s*[(（]([A-Za-z][A-Za-z0-9-]{1,12})[)）]',snippet)
            if bracket:
                alt=bracket[1]; initials=''.join(k[0] for k in re.findall('[A-Za-z0-9]+',u)).upper()
                if alt==v and mode=='definition' or initials==alt.upper() and len(initials)>=2 and ' ' in u:
                    aliases.setdefault((s,alt),set()).add((u,ev['id']))
        return dict(i=i,ref=ref,source_id=s,subject=x,object=y,relation=rel,mode=mode,qualifiers=opts,note=note,ev=ev,span=spans[:2])
    for i,row in enumerate(notes.get('facts',[]),1):
        try:
            v=elicit(i,row);records.append(v);evidence[v['ev']['id']]=v['ev']
        except (ValueError,TypeError,AttributeError,IndexError) as exc:
            rejected.append({'fact':i,'why':str(exc)})
    for entry in notes.get('aliases',[]):
        try:
            ref,term,alias,why=entry
            h=elicit('alias',[ref,term,'alias',alias,{'mode':'definition'}])
            ev=h['ev'];evidence[ev['id']]=ev
            demand(why and (version(term)==version(alias) or not version(alias)),'alias version disagreement')
            aliases.setdefault((h['source_id'],h['object']),set()).add((h['subject'],ev['id']))
        except (ValueError,TypeError,AttributeError,IndexError) as exc:rejected.append({'alias':str(entry)[:100],'why':str(exc)})
    # Only original labels receive local aliases. Identical strings across papers remain separate unless explicitly aligned.
    mapping={}
    definitions=defaultdict(set)
    for (_,abbreviation),forms in aliases.items():
        definitions[group(abbreviation)].update(group(long_form) for long_form,_ in forms)
    def label(s,w):
        if (s,w) in phrases:return phrases[s,w]
        meanings=aliases.get((s,w),set())
        distinct={v[0] for v in meanings}
        if len(distinct)==1:return next(iter(distinct))
        if len(distinct)>1:warnings.append(s+' 同篇缩写歧义 '+w+'，请提供完整称谓')
        return w
    def form(s,w):
        base=label(s,w)
        names={group(base)}|{group(a) for (owner,a),vals in aliases.items() if owner==s and any(canon==base for canon,_ in vals)}
        matches=[k for k in shared if group((expansion(k) or (k,))[0]) in names and len(definitions[group(k)])<=1]
        if len(matches)==1:return matches[0]
        return None
    declared=defaultdict(set)
    for name,kind in types.items():
        declared[group((expansion(name) or (name,))[0])].add(kind)
    def typ(w):
        if w in types:return types[w]
        if len(declared[group(w)])==1:return next(iter(declared[group(w)]))
        if re.match(r'^\d',w):
            if re.search(r'\b(?:models?|classifiers?|encoders?|networks?)$',w,re.I):return 'model'
            if re.search(r'\b(?:sensors?|meters?|devices?|probes?|detectors?)$',w,re.I):return 'device'
        if re.match(r'^[-+−]?\d',w):return 'quantity'
        if re.fullmatch('[A-Z]{2,10}',w):return 'term'
        return 'concept'
    def add(w,v,idx):
        s=v['source_id'];base=label(s,w);m=form(s,w)
        kind=types.get(base,types.get(m,typ(base)))
        local=kind in {'sample','dataset','model','instance','result','quantity','population','condition','author','group','experiment','site','device','metric_result'}
        if m and local:
            warnings.append(f'{s} {base} 是具体对象，保留局部编号')
            m=None
        # Distinct measured outcomes stay separate even when a number repeats within a paper.
        suffix=[v['ref'],v['i']] if kind in {'quantity','result','metric_result'} else []
        node_id=uid('n',kind,'*' if m else s,m or base,suffix)
        ev=v['ev'];start,end=v['span'][idx]
        mentioned={'source_id':s,'term':w,'start':ev['start']+start,'end':ev['start']+end,'evidence_id':ev['id']}
        n=nodes.setdefault(node_id,dict(id=node_id,type=kind,label=base,source_ids=[],aliases=[],mentions=[],evidence_ids=[],**short(ev)))
        if s not in n['source_ids']:n['source_ids'].append(s)
        if mentioned not in n['mentions']:n['mentions'].append(mentioned)
        for text in [base,w]:
            if text!=n['label'] and text not in n['aliases']:n['aliases'].append(text)
        if ev['id'] not in n['evidence_ids']:n['evidence_ids'].append(ev['id'])
        mapping[s,w]=mapping[s,base]=node_id
        if m:n['aligned_as']=m
        return node_id
    for f in records:
        s=f['source_id'];x=f['subject'];y=f['object'];ev=f['ev']
        a,b=add(x,f,0),add(y,f,1)
        if a==b:
            if f['mode']=='definition':continue
            rejected.append({'fact':f['i'],'why':'collapsed relation; distinguish these local entities'})
            continue
        edges.append(dict(id='e'+str(f['i']),source=a,target=b,subject=x,relation=f['relation'],object=y,mode=f['mode'],
            strength={'direct':'author_explicit','negated':'explicit_negative','cited':'secondary','definition':'explicit_definition'}.get(f['mode'],f['mode']),
            qualifiers=f['qualifiers'],note=f['note'],evidence_ids=[ev['id']],**short(ev)))
    for (s,alt),candidates in aliases.items():
        if len({k[0] for k in candidates})!=1:continue
        full,ev_id=sorted(candidates)[0]
        n=nodes.get(mapping.get((s,full)))
        if not n:continue
        ev=evidence[ev_id]
        if alt not in n['aliases'] and n['label']!=alt:n['aliases'].append(alt)
        for z in (full,alt):
            if not any(m['term']==z and m['source_id']==s for m in n['mentions']):
                l,h=occurrence(ev['quote'],z)
                n['mentions'].append(dict(term=z,source_id=s,start=ev['start']+l,end=ev['start']+h,evidence_id=ev_id))
            mapping[s,z]=n['id']
        if ev_id not in n['evidence_ids']:n['evidence_ids'].append(ev_id)
        alignment.append(dict(decision='alias',node_id=n['id'],term=full,alias=alt,source_id=s,reason='同篇原文明示全称与简称',evidence_ids=[ev_id]))
    for k,n in nodes.items():
        if len(n['source_ids'])>=2:
            match=n['aligned_as']
            alignment.append(dict(decision='merge',node_id=k,term=n['label'],reason=shared[match],evidence_ids=n['evidence_ids']))
        n['strength']='literal_mention'
    found={group(nodes[item['node_id']]['aligned_as']) for item in alignment if item['decision']=='merge'}
    for term in shared:
        if group(term) not in found:warnings.append(term+' 没有在两篇中获得可合并的证据，保持分开')
    for c in notes.get('separate',[]):
        try:
            sa,x,sb,y,why=c
            a,b=mapping[sa,x],mapping[sb,y]
            demand(a!=b and why,'contradictory alignment; remove shared key')
            alignment.append(dict(decision='separate',node_ids=[a,b],terms=[x,y],reason=why,evidence_ids=list(dict.fromkeys(nodes[a]['evidence_ids']+nodes[b]['evidence_ids']))))
        except (ValueError,TypeError,KeyError) as exc:rejected.append({'separate':str(c)[:100],'why':str(exc)})
    by_name=defaultdict(set)
    for (s,w),k in mapping.items():by_name[group(w)].add(k)
    for w,ids in by_name.items():
        if len(ids)>1 and not any(set(a.get('node_ids',[]))==ids for a in alignment):
            reason='原文全称不同，不能仅按缩写合并。' if len(definitions[w])>1 else '同形称谓不足以推定同一对象，保留其来源与条件。'
            alignment.append(dict(decision='separate',term=w,node_ids=sorted(ids),reason=reason,evidence_ids=list(dict.fromkeys(i for k in sorted(ids) for i in nodes[k]['evidence_ids']))))
    for c in notes.get('conflicts',[]):
        try:
            a,b,k,reason=c;record(a);record(b)
            selected=[z for z in edges if z['source_id']+'#'+z['paragraph_id'] in (a,b)]
            demand({z['source_id']+'#'+z['paragraph_id'] for z in selected}=={a,b},'both sides need recorded edges')
            ids=list(dict.fromkeys(i for z in selected for i in z['evidence_ids']))
            reviews.append(dict(kind=k,reason=reason,edge_ids=[z['id'] for z in selected],evidence_ids=ids,evidence=[short(evidence[i]) for i in ids]))
        except (TypeError,ValueError) as exc:rejected.append({'conflict':str(c)[:100],'why':str(exc)})
    coverage=[]
    for rec in sources:
        s=rec['source_id'];es=[e for e in edges if e['source_id']==s]
        coverage.append(dict(source_id=s,paragraphs=rec['paragraph_count'],cited_paragraphs=len({e['paragraph_id'] for e in evidence.values() if e['source_id']==s}),
                             edges=len(es),nodes=sum(s in n['source_ids'] for n in nodes.values())))
        if not es:warnings.append(s+' 暂无确定关系，请补原文或记录缺口')
    return dict(case_id=case['case_id'],topic=notes.get('topic',case.get('task','文献图谱')),nodes=list(nodes.values()),edges=edges,
                alignment=alignment,conflicts=reviews,sources=sources,evidence=list(evidence.values()),coverage=coverage,
                warnings=list(dict.fromkeys(issues+warnings)),rejected=rejected,input_sha256=hashes)

def pack(data,notes,graph):
    case=data[0]
    questions=notes.get('queries',[])
    answers=[];errors=list(graph['warnings'])+list(notes.get('incomplete',[]))
    for i,spec in enumerate(questions,1):
        try:answers.append(one(graph,spec))
        except (ValueError,TypeError,KeyError) as e:errors.append(f'query {i}: {e}')
    if len(answers)<3:errors.append('实际执行查询不足三项')
    if graph['rejected']:errors.append('有未通过原文检查的标注，见 audit.json/rejected')
    if not graph['edges']:errors.append('没有可验证关系')
    paths={'graph':'graph.json','queries':'queries.json','replay':'ask.py','report':'brief.md','audit':'audit.json'}
    fields=notes.get('fields',{})
    schema=case.get('output_contract') or {}
    spec=keys(schema)
    body={k:graph[k] for k in ('case_id','topic','sources','nodes','edges','evidence','alignment','conflicts','coverage')}
    body.update(query_results=answers,artifacts=paths,uncertainty=list(dict.fromkeys(notes.get('uncertainty',[])+notes.get('limits',[]))),
                change_log=notes.get('change_log',[f"读取 {len(graph['sources'])} 个来源并校验 {len(graph['evidence'])} 个原文位置。记录 {len(graph['alignment'])} 个别名或对齐判断，保留 {len(graph['conflicts'])} 项差异。"]))
    if notes.get('decision'):body['decision']=notes['decision']
    body['status']='undetermined' if not graph['edges'] else ('partial' if errors else 'success')
    body['status_reason']='；'.join(errors) if errors else '已按声明的主题执行记录、定位与查询。'
    envelope=dict(body,graph=graph,answer_index={f'q{i}':row['answer'] for i,row in enumerate(answers,1)})
    aliases={'entities':'nodes','relations':'edges','links':'edges','queries':'query_results','query_answers':'query_results',
        'answers':'query_results','changes':'change_log','change_records':'change_log','evidence_index':'evidence',
        'uncertainties':'uncertainty','limitations':'uncertainty','merge_log':'alignment','alignment_log':'alignment',
        'knowledge_graph':'graph','source_registry':'sources','run_status':'status','graph':'graph','main_result':'graph'}
    for k in spec:
        if k in aliases:body[k]=envelope[aliases[k]]
        elif k not in body and k in notes:body[k]=bind(notes[k],envelope)
    if 'graph' in spec or 'knowledge_graph' in spec:
        for k in ('nodes','edges','evidence','coverage','alignment','conflicts'):
            if k not in spec:body.pop(k,None)
    for k,v in fields.items():
        try:
            if k!='case_id':body[k]=bind(v,envelope)
        except (ValueError,KeyError,IndexError,TypeError):errors.append('fields.'+k+' 引用错误')
    if notes.get('strict_fields') or isinstance(schema,dict) and schema.get('additionalProperties') is False:
        body={k:v for k,v in body.items() if k in spec or k=='case_id'}
    for k,d in spec.items():
        if k not in body:errors.append('缺字段 '+k+'，用 fields 补齐')
        else:errors+=schema_issues(body[k],d,k)
    if errors:
        for k in ('status','run_status'):
            if body.get(k)=='success':body[k]='partial'
        if 'status_reason' in body:body['status_reason']='；'.join(errors)
        if isinstance(body.get('uncertainty'),list):body['uncertainty']+=errors
    audit={'case_id':graph['case_id'],'status':body.get('status','partial' if errors else 'success'),
           'required':list(spec),'issues':errors,'rejected':graph['rejected'],'coverage':graph['coverage'],
           'nodes':len(graph['nodes']),'edges':len(graph['edges']),'quotes':len(graph['evidence']),
           'queries':[[q['status'],q['count']] for q in answers]}
    return body,answers,audit

def handoff(g,notes,qs,audit):
    out=['# '+g['topic'],'','**'+str(audit['status'])+'** · '+str(g['case_id']),'']
    if notes.get('decision'):out+=['## 研究判断','',str(notes['decision']),'']
    out+=['## 文献','']
    for s in g['sources']:
        out.append('- '+s['source_id']+' · '+s.get('title','题名未提供')+' '+s.get('doi',''))
    def links(ids):return ' '.join('[原句 '+k[-5:]+'](#'+k+')' for k in ids)
    for i,q in enumerate(qs,1):
        out+=['',f'## {i}. '+q['question'],'',q['answer'].replace('\n','  \n'),'',
              f"命中 {q['count']} 项，涉及 {q['edge_count']} 条不同边。 "+links([e['id'] for e in q['evidence']])]
        for issue in q['uncertainty']:out.append('- '+issue)
    out+=['','## 对齐与例外','']
    for a in g['alignment']:
        out.append('- '+a['decision']+' · '+a.get('term',' / '.join(a.get('terms',[])))+' '+a.get('alias','')+' · '+a['reason']+' '+links(a['evidence_ids']))
    for c in g['conflicts']:out.append('- '+c['kind']+' · '+c['reason']+' '+links(c['evidence_ids']))
    out+=['','## 仍需核对','']+['- '+s for s in dict.fromkeys(notes.get('uncertainty',[])+notes.get('limits',[])+audit['issues'])]
    out+=['','## 原文证据','']
    for e in g['evidence']:
        out+=['<a id="'+e['id']+'"></a>','',f"**{e['source_id']} · {e['paragraph_id']}**　{e['section']}　[{e['start']}, {e['end']})",'',
              '> '+e['quote'].replace('<','&lt;').replace('>','&gt;').replace('\n','\n> '),'']
    return '\n'.join(out)

def verify(root,g,qs):
    cache={}
    for ev in g['evidence']:
        for i,loc in enumerate(ev['locations']):
            name=loc['file']
            if name not in cache:cache[name]=read(root/name)
            value=pointer(cache[name],loc['pointer'])
            candidates=value.values() if isinstance(value,dict) else [value]
            demand(any(isinstance(v,str) and (v[ev['start']:ev['end']]==ev['quote'] if not i else flat(ev['quote']) in flat(v)) for v in candidates),'original recheck failed '+ev['id'])
    ns={n['id'] for n in g['nodes']}
    for e in g['edges']:
        demand(e['source'] in ns and e['target'] in ns,'missing endpoint')
    for q in qs:demand(q==one(g,q['query']),'query replay mismatch')

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input',type=Path)
    ap.add_argument('notes',nargs='?',type=Path)
    ap.add_argument('out',nargs='?',type=Path)
    ap.add_argument('--find',nargs='*')
    ap.add_argument('--layout',type=Path)
    args=ap.parse_args()
    data=inspect(args.input,read(args.layout) if args.layout else None)
    if args.find is not None or args.notes is None:
        skim(data,args.find or [])
        return 0
    demand(args.out is not None,'supply output directory')
    d=args.out
    demand(not d.resolve().is_relative_to(args.input.resolve()),'write outside input')
    plan=read(args.notes)
    graph=ground(data,plan)
    body,qs,audit=pack(data,plan,graph)
    verify(args.input,graph,qs)
    if (d/'result.json').exists() and audit['issues'] and read(d/'result.json').get('status')=='success':
        print(packed(audit));print('existing success preserved; change output directory for partial result')
        return 2
    docs={'graph.json':packed(graph),'queries.json':packed(qs),'ask.py':Path(__file__).with_name('ask.py').read_text('utf8'),
          'brief.md':handoff(graph,plan,qs,audit),'audit.json':packed(audit),'result.json':packed(body)}
    for k,v in docs.items():write(d/k,v)
    verify(args.input,read(d/'graph.json'),read(d/'queries.json'))
    demand(read(d/'result.json')==body,'result readback failed')
    print(packed(audit))
    for q in qs[:6]:print(q['question'],q['answer'][:500])
    return 2 if audit['issues'] else 0
if __name__=='__main__':
    try:sys.exit(main())
    except (ValueError,OSError,TypeError,KeyError,IndexError) as exc:
        print('Check inputs: '+str(exc),file=sys.stderr);sys.exit(1)

