"""Query the materialized graph, never a plan's proposed answers."""
import json,re
def demand(ok,message):
    if not ok:raise ValueError(message)
def key(text):
    return ' '.join(text.split()).casefold()
def packed(data):
    return json.dumps(data,ensure_ascii=False,separators=(',',':'))

SCOPES=('sample','specimen','group','batch','population','dataset','run','condition','temperature','time','load','model_instance','test_set')

def scope(e,nodes):
    """Separate local experiments even when a method is shared within the paper."""
    q={k:v for k,v in e['qualifiers'].items() if k in SCOPES}
    if 'specimen' in q:q.setdefault('sample',q.pop('specimen'))
    for end in ('source','target'):
        n=nodes[e[end]]
        if n['type'] in {'sample','group','population','dataset','model_instance'}:
            q.setdefault(n['type'],n['label'])
            q['local_'+n['type']]=n['id']
    return q

def answer_text(kind,rows):
    if not rows:return '当前子图没有符合条件的证据，不能据此判否。'
    def fact(h):
        q=', '.join(k+'='+v for k,v in h['qualifiers'].items())
        return (h['source_id']+'#'+h['paragraph_id']+' '+h['from']+' → '+h['relation']+' → '+h['to']+
                ' ['+h['mode']+']'+(' ('+q+')' if q else ''))
    lines=[]
    for row in rows:
        if kind=='path':lines.append(' / '.join(fact(h) for h in row['hops']))
        elif kind=='edges':lines.append(fact(row))
        elif kind in ('resolve','shared'):
            modes=sorted({h['relation']+' ['+h['mode']+']' for h in row.get('usage',[])})
            context='；另见 '+', '.join(row['other_sources'])+' 的同一概念，未将此缩写外推至该处' if row.get('other_sources') else ''
            lines.append(','.join(row['source_ids'])+' '+row['label']+' ('+row['type']+')'+(' · '+', '.join(modes) if modes else '')+context)
        else:lines.append(row['left']+' / '+row['right']+' '+row['decision']+' '+row['reason'])
    return '\n'.join(lines[:8])+('\n其余见 results' if len(lines)>8 else '')

def hit_summary(count,edge_ids):
    return f"命中 {count} 项结果，涉及 {len(edge_ids)} 条不同边（{', '.join(edge_ids) or '无'}）。"

def verify_hits(q):
    """Reconstruct the returned edge set from rows, without counting excluded evidence."""
    kind=q['query'].get('kind','edges')
    if kind=='shared' and 'relation' in q['query']:kind='edges'
    ids=[]
    for r in q['results']:
        if kind=='edges':ids.append(r['edge_id'])
        elif kind=='path':ids.extend(h['edge_id'] for h in r['hops'])
        elif kind=='resolve':ids.extend(h['edge_id'] for h in r['usage'])
        elif kind=='conflicts':ids.extend((r['left'],r['right']))
    ids=list(dict.fromkeys(ids))
    summary=hit_summary(len(q['results']),ids)
    demand(ids==q['subgraph']['edge_ids'] and len(ids)==q['edge_count'] and
           q['count']==len(q['results']) and q['hit_summary']==summary and
           q['answer']==summary+'\n'+answer_text(kind,q['results']),'query replay: narrative differs from rows')

def query(graph,spec):
    nodes={x['id']:x for x in graph['nodes']}
    edges={x['id']:x for x in graph['edges']}
    proof={x['id']:x for x in graph['evidence']}
    canonical={m['id']:n['id'] for n in nodes.values() for m in n['mentions']}
    kind=spec.get('kind','edges')
    demand(spec.get('question','').strip(),'query needs a real question')
    options={
        'edges':{'from','to','touches','relation','source_id','mode','qualifiers','type'},
        'shared':{'type','term','relation','mode'},'resolve':{'term','source_id','type'},
        'conflicts':{'decision','edge'},'alignment':{'decision','touches'},
        'path':{'from','to','steps','source_id','mode','qualifiers'}
    }
    demand(kind in options,'unknown query kind '+str(kind))
    demand(set(spec)-{'kind','question','id'}<=options[kind],'unknown query filter '+packed(spec))
    common=set()
    shared_relation=kind=='shared' and 'relation' in spec
    def triple(e):return (e['source'],e['relation'],e['target'],e['mode'])
    if shared_relation:
        sources={}
        for e in edges.values():sources.setdefault(triple(e),set()).add(e['source_id'])
        common={t for t,group in sources.items() if len(group)>=2}
        kind='edges'
    elif kind=='shared':demand('mode' not in spec,'specify a shared relation before filtering its mode')
    ns,es,ps,rows,notes=[],[],[],[],[]
    def addn(n):
        if n not in ns:
            ns.append(n)
    def adde(e):
        if e not in es:
            es.append(e)
            for k in ['source','target']:
                addn(edges[e][k])
            ps.extend(edges[e]['evidence_ids'])
    def answer(e):
        e=edges[e]
        return {'edge_id':e['id'],'from':nodes[e['source']]['label'],'relation':e['relation'],'to':nodes[e['target']]['label'],
                'source_id':e['source_id'],'paragraph_id':e['paragraph_id'],'mode':e['mode'],'qualifiers':e['qualifiers'],
                'evidence_ids':e['evidence_ids']}
    def allow(e):
        return all(k not in spec or e[k]==spec[k] for k in ('source_id','mode','relation'))
    def bound(k):
        n=spec.get(k)
        if n in canonical:return canonical[n]
        match={a['id'] for a in nodes.values() for m in a['mentions']
               if (n in m['names'] or any(t==n+' ('+abbr+')' and re.fullmatch('[A-Z0-9-]{2,10}',abbr)
                    for t in m['names'] for abbr in m['names'])) and ('source_id' not in spec or m['source_id']==spec['source_id'])}
        demand(len(match)==1,'unknown/ambiguous endpoint; specify source_id or ID: '+str(n))
        return next(iter(match))
    blocked=[]
    if kind=='edges':
        for k in ('from','to','touches'):
            if k in spec: bound(k)
        for eid,e in edges.items():
            if shared_relation and triple(e) not in common:continue
            if 'term' in spec and not any(key(spec['term'])==key(t) for k in (e['source'],e['target']) for t in [nodes[k]['label']]+nodes[k]['aliases']):continue
            if 'from' in spec and e['source']!=bound('from'):continue
            if 'to' in spec and e['target']!=bound('to'):continue
            if 'touches' in spec and bound('touches') not in (e['source'],e['target']):continue
            if 'type' in spec and spec['type'] not in (nodes[e['source']]['type'],nodes[e['target']]['type']):continue
            if not all(e['qualifiers'].get(k)==v for k,v in spec.get('qualifiers',{}).items()):continue
            if not allow(e):
                if (spec.get('mode')=='direct' and e['mode']!='direct' and
                    all(k not in spec or e[k]==spec[k] for k in ('source_id','relation'))):
                    blocked.append(answer(eid))
                    ps.extend(e['evidence_ids'])
                continue
            adde(eid)
            rows.append(answer(eid))
    elif kind in ('resolve','shared'):
        if kind=='resolve':
            demand(spec.get('term','').strip(),'search term required')
        for n in nodes.values():
            if kind=='shared' and len(n['source_ids'])<2:continue
            if spec.get('type') and n['type']!=spec['type']:continue
            ms=[m for m in n['mentions'] if (not spec.get('source_id') or spec['source_id']==m['source_id']) and
                ('term' not in spec or any(key(t)==key(spec['term']) for t in m['names']))]
            if not ms:continue
            addn(n['id'])
            ids=list(dict.fromkeys(p for m in (n['mentions'] if kind=='shared' else ms) for p in m['proof']))
            ps.extend(ids)
            usage=[]
            if kind=='resolve':
                locals_={m['id'] for m in ms}
                for eid,e in edges.items():
                    if e['local_source'] in locals_ or e['local_target'] in locals_:
                        usage.append(answer(eid))
                        adde(eid)
            other=[]
            if kind=='resolve' and 'source_id' not in spec:
                other=sorted(set(n['source_ids'])-{m['source_id'] for m in ms})
                ps.extend(i for m in n['mentions'] if m['source_id'] in other for i in m['proof'])
            rows.append(dict(node_id=n['id'],label=n['label'],type=n['type'],mentions=ms,usage=usage,other_sources=other,
                             source_ids=n['source_ids'] if kind=='shared' else sorted({m['source_id'] for m in ms}),evidence_ids=ids))
        if kind=='resolve' and len(rows)>1:
            notes.append('多义命中，须指定来源和局部定义；禁止自动合并')
        if kind=='shared' and rows:
            notes.append('仅说明术语对齐；各篇实验、数值和样本独立')
    elif kind in ('alignment','conflicts'):
        for d in graph[kind]:
            if 'decision' in spec and d['decision']!=spec['decision']:continue
            if 'edge' in spec and spec['edge'] not in (d['left'],d['right']):continue
            if kind=='alignment':
                ids=[canonical[d['left']]]
                if d['decision']!='alias':ids.append(canonical[d['right']])
                if 'touches' in spec and bound('touches') not in ids:continue
                for n in ids:addn(n)
            else:
                adde(d['left'])
                adde(d['right'])
            rows.append({k:v for k,v in d.items() if k!='evidence'})
            ps.extend(d['evidence_ids'])
    else:
        demand(isinstance(spec.get('steps'),list) and 1<=len(spec['steps'])<=4,'path needs 1 to 4 predicates, prefix ^ for inverse')
        start=bound('from')
        stop=bound('to') if 'to' in spec else None
        paths=[(start,[],[start],spec.get('source_id'),{})]
        rejected=0
        for step in spec['steps']:
            future=[]
            x,y=('target','source') if step.startswith('^') else ('source','target')
            for current,trail,vis,s,binding in paths:
                for eid,e in edges.items():
                    if (e[x]==current and e[y] not in vis and e['relation']==step.lstrip('^') and
                        (not s or e['source_id']==s) and e['mode']==spec.get('mode','direct')):
                        here=scope(e,nodes)
                        if any(k in binding and binding[k]!=v for k,v in here.items()):
                            rejected+=1
                            continue
                        future.append((e[y],trail+[eid],vis+[e[y]],e['source_id'],{**binding,**here}))
                        demand(len(future)<=5000,'narrow path query')
            paths=future
        for end,trail,vis,s,binding in paths:
            if stop and end!=stop:continue
            if not all(binding.get(k)==v for k,v in spec.get('qualifiers',{}).items()):continue
            rows.append(dict(source_id=s,node_ids=vis,scope=binding,hops=[answer(t) for t in trail]))
            for eid in trail:adde(eid)
        if rejected:notes.append(f'排除 {rejected} 次样本或实验条件不一致的连接。')
        notes.append('每条路径局限同一论文。未标出的条件可能不同，连通不能用作因果或传递推断。')
    if not rows:
        notes.append('已核验的子图中没有符合筛选条件的记录；不能据此推断文献或现实中不存在')
    if blocked:
        notes.append('另有非直接证据，已单列排除，不能据此作肯定回答')
    if any(edges[e]['mode']!='direct' for e in es):
        notes.append('逐行阅读 mode，否定、转述、假设及解释不能充当直接肯定事实')
    for c in graph['conflicts']:
        if c['left'] in es or c['right'] in es:
            notes.append(c['left']+' / '+c['right']+' '+c['decision']+' '+c['reason'])
    summary=hit_summary(len(rows),es)
    return dict(question=spec['question'],query=spec,edge_count=len(es),hit_summary=summary,
                answer=summary+'\n'+answer_text(kind,rows),status=('ambiguous' if kind=='resolve' and len(rows)>1 else 'answered') if rows else 'unknown',
                count=len(rows),results=rows,subgraph={'node_ids':ns,'edge_ids':es},evidence=[proof[i] for i in dict.fromkeys(ps)],
                excluded=blocked,uncertainty=notes)

def execute(graph,specs):
    demand(isinstance(specs,list),'queries must be a list')
    seen=set()
    out=[]
    for s in specs:
        token=tuple((k,packed(s[k])) for k in sorted(s) if k not in ('question','id'))
        demand(token not in seen,'duplicate query, change predicates or filters')
        seen.add(token)
        out.append(query(graph,s))
    return out

if __name__=='__main__':
    from pathlib import Path
    import sys
    home=Path(__file__).resolve().parent
    def read(path):return json.loads(path.read_text('utf-8-sig'))
    graph=read(home/'graph.json')
    if len(sys.argv)==1:
        before=read(home/'queries.json')
        result=execute(graph,[q['query'] for q in before])
        demand(before==result,'query replay differs from delivery')
    else:
        spec=read(Path(sys.argv[1]))
        result=execute(graph,spec if isinstance(spec,list) else [spec])
    for q in result:verify_hits(q)
    print(packed(result))
