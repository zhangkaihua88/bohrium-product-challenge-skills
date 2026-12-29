"""Run saved filters or new questions against graph.json in the same folder."""
import json
from pathlib import Path

def one(g,q):
    nodes={n['id']:n for n in g['nodes']}
    if isinstance(q,str):q={'question':q}
    if not isinstance(q,dict) or not q.get('question'):raise ValueError('each query needs question')
    kind=q.get('kind','edges')
    options={'kind','question','source_id','term','relation','from','to','mode','condition','type','id'}
    if set(q)-options:raise ValueError('unsupported filters '+str(sorted(set(q)-options)))
    if kind not in ('edges','shared','alias','conflicts','resolve'):raise ValueError('kind '+str(kind))
    def accept(k,v):
        return k not in q or v in (q[k] if isinstance(q[k],list) else [q[k]])
    def names(k,s):
        n=nodes[k]
        return {m['term'] for m in n['mentions'] if m['source_id']==s}|{k}
    def hits(k,node,s):
        return k not in q or any(accept(k,a) for a in names(node,s))
    def permitted(e):
        s=e['source_id']
        a,b=e['source'],e['target']
        terms=names(a,s)|names(b,s)|set(e['qualifiers'].values())
        return (accept('source_id',s) and accept('relation',e['relation']) and hits('from',a,s) and hits('to',b,s)
                and ('type' not in q or accept('type',nodes[a]['type']) or accept('type',nodes[b]['type']))
                and ('term' not in q or any(accept('term',t) for t in terms))
                and ('condition' not in q or any(accept('condition',t) for t in e['qualifiers'].values())))
    selected=[]; omitted=[]; ns=[]; eid=[]; supports=[]; lines=[]
    def add(ids,what):
        for k in ids:
            if k not in what:what.append(k)
    def cite(item):add(item['evidence_ids'],supports)
    if kind=='conflicts':
        for x in g['conflicts']:
            if any(accept('source_id',e['source_id']) for e in x['evidence']):
                selected.append({k:x[k] for k in ('reason','kind','evidence_ids')})
                cite(x);lines.append(x['kind']+' · '+x['reason'])
                for k in x.get('edge_ids',[]):
                    e=next(z for z in g['edges'] if z['id']==k)
                    add([e['source'],e['target']],ns);add([k],eid)
    elif kind in ('shared','resolve','alias') and 'relation' not in q and 'mode' not in q:
        for k,n in nodes.items():
            if kind=='shared' and len(n['source_ids'])<2:continue
            if not accept('type',n['type']):continue
            if kind=='alias' and len(n['aliases'])==0:continue
            scope=[s for s in n['source_ids'] if accept('source_id',s) and hits('term',k,s)]
            if not scope:continue
            shown=n['source_ids'] if kind=='shared' else scope
            local=[m for m in n['mentions'] if m['source_id'] in shown]
            local_ids=list(dict.fromkeys(m['evidence_id'] for m in local))
            add([k],ns);add(local_ids,supports)
            incident=[]
            for e in g['edges']:
                if k in (e['source'],e['target']) and e['source_id'] in shown:
                    add([e['id']],incident)
                    add([e['id']],eid);add([e['source'],e['target']],ns);cite(e)
            selected.append({'node_id':k,'term':n['label'],'source_ids':shown,'aliases':sorted({m['term'] for m in local if m['term']!=n['label']}),
                             'evidence_ids':local_ids,'incident_edge_ids':incident})
            lines.append(n['label']+' · '+', '.join(shown))
    else:
        candidates=[e for e in g['edges'] if permitted(e)]
        def key(e):return e['source'],e['relation'],e['target'],e['mode']
        source_groups={}
        for e in candidates:source_groups.setdefault(key(e),set()).add(e['source_id'])
        for e in candidates:
            if kind=='shared' and len(source_groups[key(e)])<2:continue
            if not accept('mode',e['mode']):
                omitted.append({'edge_id':e['id'],'mode':e['mode'],'reason':'证据性质不符','evidence_ids':e['evidence_ids']})
                continue
            add([e['id']],eid);add([e['source'],e['target']],ns);cite(e)
            a,b=e['subject'],e['object']
            selected.append({'edge_id':e['id'],**{k:e[k] for k in ('subject','relation','object','mode','source_id','paragraph_id','qualifiers','evidence_ids','note')}})
            sc=' · '.join(str(k)+'='+v for k,v in e['qualifiers'].items())
            lines.append(f"{e['source_id']}#{e['paragraph_id']} [{e['mode']}] {a} → {e['relation']} → {b}"+(' · '+sc if sc else '')+(' · '+e['note'] if e['note'] else ''))
    # Only link off-scope evidence when explaining an empty answer or a named term.
    if not selected or 'term' in q:
        for item in omitted:cite(item)
    proof={x['id']:x for x in g['evidence']}
    status='unknown' if not selected else 'ambiguous' if kind=='resolve' and len(selected)>1 else 'answered'
    limits=[]
    if not selected:limits.append('图内无满足条件的证据，须区别未收录、未报告和明确否定。')
    if omitted:limits.append('排除项另列，不能作为所问性质的证明。')
    if kind=='shared':limits.append('共用指称不证明样本、运行条件或拟合参数相同。')
    if status=='ambiguous':limits.append('同名命中多个对象，限制来源后再查。')
    for d in g['conflicts']:
        if set(eid)&set(d['edge_ids']):limits.append(d['reason'])
    if any(r.get('mode') in ('negated','hypothesis','cited','exception','qualified') for r in selected):
        limits.append('区分否定、条件例外、推测和引用，不宜概括为普遍肯定。')
    return {'question':q['question'],'query':q,'status':status,'answer':'\n'.join(lines) or '当前子图不支持肯定回答。',
        'count':len(selected),'edge_count':len(eid),'results':selected,'subgraph':{'node_ids':ns,'edge_ids':eid},
        'evidence':[proof[k] for k in supports],'excluded':omitted,'uncertainty':list(dict.fromkeys(limits))}

if __name__=='__main__':
    import sys
    read=lambda path:json.loads(Path(path).read_text(encoding='utf-8-sig'))
    base=Path(__file__).resolve().parent
    graph=read(base/'graph.json')
    if len(sys.argv)>1:
        q=read(sys.argv[1]);q=q if isinstance(q,list) else [q]
        out=[one(graph,a) for a in q]
    else:
        saved=read(base/'queries.json')
        out=[one(graph,x['query']) for x in saved]
        if out!=saved:raise ValueError('stored queries differ')
    print(json.dumps(out,ensure_ascii=False))
