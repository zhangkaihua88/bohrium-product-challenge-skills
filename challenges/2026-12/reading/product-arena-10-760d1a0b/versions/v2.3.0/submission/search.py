"""Query the materialized graph, never a plan's proposed answers."""
import json
from pathlib import Path

def demand(ok,msg):
    if not ok:raise ValueError(msg)
def key(s):return ' '.join(str(s).split()).casefold()
def packed(o):return json.dumps(o,ensure_ascii=False,separators=(',',':'))
def contains(test,actual):
    return actual in test if isinstance(test,list) else actual==test

def query(graph,spec):
    nodes={x['id']:x for x in graph['nodes']}
    edges={x['id']:x for x in graph['edges']}
    proof={x['id']:x for x in graph['evidence']}
    canonical={m['id']:n['id'] for n in nodes.values() for m in n['mentions']}
    kind=spec.get('kind','edges')
    demand(spec.get('question','').strip(),'query needs a real question')
    options={
        'edges':{'from','to','touches','relation','source_id','mode','qualifiers','type','term','condition','sample','metric'},
        'shared':{'type','term','relation','mode'},'resolve':{'term','source_id','type'},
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
        return all(k not in spec or contains(spec[k],e[k]) for k in ('source_id','mode','relation'))
    def labels(n,s):
        return [name for m in n['mentions'] if not s or m['source_id']==s for name in m['names']]
    def matches(n,s,term):
        return any(key(t)==key(term) for t in labels(n,s))
    def bound(k):
        n=spec.get(k)
        if n in canonical:return canonical[n]
        found=[i for i,row in nodes.items() if matches(row,spec.get('source_id'),n)]
        demand(len(found)==1,'unknown or ambiguous endpoint '+str(n)+'; use resolve, source_id or node id')
        return found[0]
    blocked=[]
    if kind=='edges':
        for k in ('from','to','touches'):
            if k in spec: bound(k)
        for eid,e in edges.items():
            if 'term' in spec and not any(matches(nodes[e[k]],e['source_id'],spec['term']) for k in ('source','target')) and not any(key(v)==key(spec['term']) for v in e['qualifiers'].values()):continue
            if not all(k not in spec or contains(spec[k],e['qualifiers'].get(k)) for k in ('sample','condition','metric')):continue
            if 'from' in spec and e['source']!=bound('from'):continue
            if 'to' in spec and e['target']!=bound('to'):continue
            if 'touches' in spec and bound('touches') not in (e['source'],e['target']):continue
            if 'type' in spec and spec['type'] not in (nodes[e['source']]['type'],nodes[e['target']]['type']):continue
            if not all(e['qualifiers'].get(k)==v for k,v in spec.get('qualifiers',{}).items()):continue
            if not allow(e):
                if (spec.get('mode')=='direct' and e['mode']!='direct' and
                    all(k not in spec or contains(spec[k],e[k]) for k in ('source_id','relation'))):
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
            scope=n['source_ids'] if kind=='shared' else sorted({m['source_id'] for m in ms})
            nearby=[e for e in edges.values() if e['source_id'] in scope and n['id'] in (e['source'],e['target'])]
            if kind=='shared' and ('relation' in spec or 'mode' in spec):
                focused=[e for e in nearby if allow(e)]
                if set(e['source_id'] for e in focused)!=set(scope):
                    for e in nearby:
                        if not allow(e):blocked.append(answer(e['id']));ps.extend(e['evidence_ids'])
                    continue
                nearby=focused
            addn(n['id'])
            ids=list(dict.fromkeys(p for m in (n['mentions'] if kind=='shared' else ms) for p in m['proof']))
            ps.extend(ids)
            for rel in nearby:adde(rel['id'])
            rows.append(dict(node_id=n['id'],label=n['label'],type=n['type'],mentions=ms,
                             source_ids=scope,roles={s:sorted({e['mode'] for e in nearby if e['source_id']==s}) for s in scope},evidence_ids=ids))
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
        skipped=[]
        def scope_ok(route,vertex_list):
            # A common technique can connect observations of several specimens even in ONE study.
            for field in ('sample','dataset','condition','population','horizon','protocol'):
                values={key(edges[r]['qualifiers'][field]) for r in route if edges[r]['qualifiers'].get(field)}
                if len(values)>1:return False
            for tag in ('sample','dataset','population'):
                items=[nodes[k] for k in vertex_list if nodes[k]['type']==tag]
                if not items:continue
                for r in route:
                    edge=edges[r]
                    sample=edge['qualifiers'].get(tag)
                    if sample and not any(matches(n,edge['source_id'],sample) for n in items):return False
                    if len(route)>1 and not sample and not any(n['id'] in (edge['source'],edge['target']) for n in items):
                        if not any(any(str(lab) in edge['quote'] for lab in labels(n,edge['source_id'])) for n in items):return False
            return True
        paths=[(start,[],[start],spec.get('source_id'))]
        for step in spec['steps']:
            future=[]
            x,y=('target','source') if step.startswith('^') else ('source','target')
            for current,trail,vis,s in paths:
                for eid,e in edges.items():
                    if (e[x]==current and e[y] not in vis and e['relation']==step.lstrip('^') and
                        (not s or e['source_id']==s) and e['mode']==spec.get('mode','direct')):
                        if not scope_ok(trail+[eid],vis+[e[y]]):
                            skipped.append(eid)
                            continue
                        future.append((e[y],trail+[eid],vis+[e[y]],e['source_id']))
                        demand(len(future)<=5000,'narrow path query')
            paths=future
        for end,trail,vis,s in paths:
            if stop and end!=stop:continue
            rows.append(dict(source_id=s,node_ids=vis,hops=[answer(t) for t in trail]))
            for eid in trail:adde(eid)
        if skipped:
            notes.append('未沿用样本不明或条件不匹配的路径。核对相关边 '+', '.join(dict.fromkeys(skipped)))
        notes.append('每条路径局限同一论文。连通不足以证明因果或传递关系。')
    if not rows:
        notes.append('已核验的子图中没有符合筛选条件的记录；不能据此推断文献或现实中不存在')
    if blocked:
        notes.append('另有非直接证据，已单列排除，不能据此作肯定回答')
    if any(edges[e]['mode']!='direct' for e in es):
        notes.append('逐行阅读 mode，否定、转述、假设及解释不能充当直接肯定事实')
    for c in graph['conflicts']:
        if c['left'] in es or c['right'] in es:
            notes.append(c['left']+' / '+c['right']+' '+c['decision']+' '+c['reason'])
    def statement(r):
        if 'edge_id' in r:
            return ' '.join([r['source_id']+'#'+r['paragraph_id'],'['+r['mode']+']',r['from'],'→',r['relation'],'→',r['to'],
                             ' · '.join(k+'='+v for k,v in r['qualifiers'].items())]).strip()
        if 'hops' in r:return ' | '.join(statement(h) for h in r['hops'])
        if 'node_id' in r:
            return r['label']+' · '+', '.join(s+' ['+'/'.join(modes)+']' for s,modes in r['roles'].items())+' ('+r['type']+')'
        return r['decision']+' · '+r['reason']
    short=('当前图无支持记录。' if not rows else '\n'.join(statement(r) for r in rows))
    return dict(question=spec['question'],query=spec,status=('ambiguous' if kind=='resolve' and len(rows)>1 else 'answered') if rows else 'unknown',
                count=len(rows),edge_count=len(es),answer=short,results=rows,subgraph={'node_ids':ns,'edge_ids':es},evidence=[proof[i] for i in dict.fromkeys(ps)],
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
    import argparse
    p=argparse.ArgumentParser(description='Re-run saved questions or ask the local graph.')
    p.add_argument('spec',nargs='?',help='JSON file with one question or an array')
    for k in ('source','term','kind','relation','mode','sample','metric','condition','type','from','to','steps','question'):
        p.add_argument('--'+k)
    here=Path(__file__).resolve().parent
    a={k:v for k,v in vars(p.parse_args()).items() if v is not None}
    read=lambda f:json.loads(Path(f).read_text(encoding='utf-8-sig'))
    graph=read(here/'graph.json')
    if 'spec' in a:
        q=read(a['spec'])
        result=execute(graph,q if isinstance(q,list) else [q])
    elif a:
        if 'source' in a:a['source_id']=a.pop('source')
        if 'relation' in a:a['relation']=a['relation'].split(',')
        if 'steps' in a:a.update(kind='path',steps=a['steps'].split(','))
        a.setdefault('question','查询 '+packed(a))
        result=[query(graph,a)]
    else:
        prior=read(here/'queries.json')
        result=execute(graph,[item['query'] for item in prior])
        demand(result==prior,'saved answer differs from graph')
    print(packed(result))
