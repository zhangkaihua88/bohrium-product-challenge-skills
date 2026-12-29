"""Query the materialized graph, never a plan's proposed answers."""
from engine import demand, key
from corpus import packed

def query(graph,spec):
    nodes={x['id']:x for x in graph['nodes']}
    edges={x['id']:x for x in graph['edges']}
    proof={x['id']:x for x in graph['evidence']}
    canonical={m['id']:n['id'] for n in nodes.values() for m in n['mentions']}
    kind=spec.get('kind','edges')
    demand(spec.get('question','').strip(),'query needs a real question')
    options={
        'edges':{'from','to','touches','relation','source_id','mode','qualifiers','type'},
        'shared':{'type','term'},'resolve':{'term','source_id','type'},
        'conflicts':{'decision','edge'},'alignment':{'decision','touches'},
        'path':{'from','to','steps','source_id','mode'}
    }
    demand(kind in options,'unknown query kind '+str(kind))
    demand(set(spec)-{'kind','question','id'}<=options[kind],'unknown query filter '+packed(spec))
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
        demand(n in canonical,'unknown endpoint in query '+str(n))
        return canonical[n]
    blocked=[]
    if kind=='edges':
        for k in ('from','to','touches'):
            if k in spec: bound(k)
        for eid,e in edges.items():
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
            rows.append(dict(node_id=n['id'],label=n['label'],type=n['type'],mentions=ms,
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
        paths=[(start,[],[start],spec.get('source_id'))]
        for step in spec['steps']:
            future=[]
            x,y=('target','source') if step.startswith('^') else ('source','target')
            for current,trail,vis,s in paths:
                for eid,e in edges.items():
                    if (e[x]==current and e[y] not in vis and e['relation']==step.lstrip('^') and
                        (not s or e['source_id']==s) and e['mode']==spec.get('mode','direct')):
                        future.append((e[y],trail+[eid],vis+[e[y]],e['source_id']))
                        demand(len(future)<=5000,'narrow path query')
            paths=future
        for end,trail,vis,s in paths:
            if stop and end!=stop:continue
            rows.append(dict(source_id=s,node_ids=vis,hops=[answer(t) for t in trail]))
            for eid in trail:adde(eid)
        notes.append('每条路径局限同一论文；连通不等于同一样本、因果或传递关系，逐跳核对限定条件')
    if not rows:
        notes.append('已核验的子图中没有符合筛选条件的记录；不能据此推断文献或现实中不存在')
    if blocked:
        notes.append('另有非直接证据，已单列排除，不能据此作肯定回答')
    if any(edges[e]['mode']!='direct' for e in es):
        notes.append('逐行阅读 mode，否定、转述、假设及解释不能充当直接肯定事实')
    for c in graph['conflicts']:
        if c['left'] in es or c['right'] in es:
            notes.append(c['left']+' / '+c['right']+' '+c['decision']+' '+c['reason'])
    return dict(question=spec['question'],query=spec,status=('ambiguous' if kind=='resolve' and len(rows)>1 else 'answered') if rows else 'unknown',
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
