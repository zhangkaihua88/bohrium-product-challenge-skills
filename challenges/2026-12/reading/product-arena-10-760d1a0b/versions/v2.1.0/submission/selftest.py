"""Run on the synthetic data only, in a specified scratch directory."""
import sys,tempfile
from pathlib import Path
from copy import deepcopy
from corpus import read,dump,inspect,packed
from kg import produce
from search import query
from engine import compile_graph,demand

def run(work):
    example=Path(__file__).resolve().parent/'examples'
    root=example/'input'
    plan=read(example/'plan.json')
    data=inspect(root)
    out=work/'result'
    a=produce(root,plan,out)
    g=read(out/'graph.json')
    q=read(out/'queries.json')
    results=[]
    def yes(ok,name):
        demand(ok,name)
        results.append(name)
    yes(a['status']=='success' and len(g['nodes'])==8 and len(g['edges'])==7,'materialized')
    yes(len(g['evidence'])==19 and all(e['page'] is None for e in g['evidence']),'19 real paragraph anchors')
    yes([q1['count'] for q1 in q]==[3,1,2,1,0,1],'six query counts')
    yes(q[2]['status']=='ambiguous' and q[4]['excluded'][0]['edge_id']=='a4' and q[4]['status']=='unknown','polarity and homonym')
    yes(q[3]['subgraph']['edge_ids']==['a2','a3'],'conflicting values kept')
    b=query(g,{'question':'B 的薄膜与哪些读数相连','kind':'path','from':'filmB','steps':['^applied_to','measures']})
    yes(b['count']==1 and b['subgraph']['edge_ids']==['b1','b2'],'no crossing papers on merged node')
    # A naive case-folded lookup would conflate these two names.
    def ids(term):
        return {n['id'] for n in g['nodes'] if term in [n['label']]+n['aliases']}
    yes(ids('IR')=={'imA','res'} and ids('film F')=={'filmA','filmB'},'two false joins prevented')
    before=(out/'result.json').read_bytes()
    def reject(name,fn,why):
        try:fn()
        except ValueError as e:
            yes(why in str(e),name)
            return
        raise ValueError('should reject '+name)
    def corrupt(where,value):
        test=deepcopy(plan)
        test[where[0]][where[1]][where[2]]=value
        return test
    reject('wrong source',lambda:produce(root,corrupt(('edges',0,4),'B#p1'),out),'no literal')
    reject('invented value',lambda:produce(root,corrupt(('edges',1,7),{'value':'100 mV'}),out),'qualifier')
    reject('masked speculation',lambda:produce(root,corrupt(('edges',3,6),'direct'),out),'attribution')
    reject('forced specimen merge',lambda:produce(root,corrupt(('align',1,0),'merge'),out),'same-type')
    reject('edge uses foreign alias',lambda:produce(root,corrupt(('edges',4,1),'imA'),out),'local endpoint')
    t=deepcopy(plan)
    t['edges'][1][1],t['edges'][1][3]='hiA','imA'
    reject('reversed active verb',lambda:produce(root,t,out),'direction')
    t=deepcopy(plan)
    t['queries'].append(dict(t['queries'][0],question='another wording'))
    reject('duplicate query',lambda:produce(root,t,out),'duplicate query')
    yes((out/'result.json').read_bytes()==before,'preserve good result on invalid update')
    produce(root,plan,out,check=True)
    bad=deepcopy(q)
    bad[0]['count']=999
    dump(out/'queries.json',bad)
    reject('tampered query',lambda:produce(root,plan,out,check=True),'replay')
    produce(root,plan,out)
    yes((out/'result.json').read_bytes()==before,'deterministic rebuild')
    single=work/'one'
    dump(single/'case.json',read(root/'case.json'))
    dump(single/'primary-material.json',read(root/'primary-material.json'))
    first=deepcopy(plan)
    first.update(nodes=plan['nodes'][:5],aliases=plan['aliases'][:1],edges=plan['edges'][:4],align=[],conflicts=plan['conflicts'][:1])
    old=compile_graph(inspect(single),first)
    yes(bool(old['input_warnings']),'missing second paper')
    produce(root,plan,work/'incremental',previous=old)
    diff=read(work/'incremental'/'graph.json')['delta']
    yes(diff['new_edges']==['b1','b2','b3'] and diff['updated_nodes']==['imA'],'append-only update')
    print(packed({'passed':len(results),'checks':results}))

if __name__=='__main__':
    folder=Path(sys.argv[1])
    folder.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        run(Path(tmp))
