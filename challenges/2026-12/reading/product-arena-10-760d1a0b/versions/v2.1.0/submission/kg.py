"""Local CLI; no service or external installation required."""
import argparse,json,sys
from pathlib import Path
import xml.etree.ElementTree as ET
import corpus
from corpus import read,packed,write,digest,pointer,flat
from engine import compile_graph,demand
from search import execute,query,verify_hits
from notes import annotate
from viewer import reader,overview
from deliver import assemble,report,graphml

def changes(g,prev):
    diff={}
    for key in ['nodes','edges']:
        old={x['id']:x for x in prev[key]}
        cur={x['id']:x for x in g[key]}
        demand(not old.keys()-cur.keys(),'append only: missing '+key+' '+str(old.keys()-cur.keys()))
        for i,n in old.items():
            if key=='nodes':
                demand(n['label']==cur[i]['label'] and n['type']==cur[i]['type'] and
                       set(n['evidence_ids'])<=set(cur[i]['evidence_ids']),'node changed identity '+i)
            else:
                demand(all(n[k]==cur[i][k] for k in ('source','target','relation','mode','evidence_ids','qualifiers')),'changed existing edge '+i)
        diff['new_'+key]=sorted(cur.keys()-old.keys())
        # Adding a combined index can change file/pointer without changing a scientific assertion.
        def substantive(x):
            return {k:v for k,v in x.items() if k!='evidence'}
        diff['updated_'+key]=sorted(i for i in old if substantive(cur[i])!=substantive(old[i]))
    for k in ('alignment','conflicts'):
        prior=[(x['decision'],x['left'],x['right']) for x in prev[k]]
        diff['new_'+k]=[{n:x[n] for n in ('decision','left','right','reason')} for x in g[k] if (x['decision'],x['left'],x['right']) not in prior]
    return diff

def prepare(root,plan,layout=None,previous=None):
    data=corpus.inspect(root,layout)
    case=data[0]
    plan=annotate(data,plan)
    g=compile_graph(data,plan)
    for k in ('changes','uncertainty','limits'):
        demand(isinstance(plan.get(k,[]),list) and all(isinstance(x,str) for x in plan.get(k,[])),k+' must be a string list')
    if previous is not None:
        g['delta']=changes(g,previous)
    qs=execute(g,plan.get('queries',[]))
    result,audit=assemble(case,g,qs,plan)
    documents={'graph.json':packed(g)+'\n','queries.json':packed(qs)+'\n','graph.graphml':graphml(g),'report.md':report(g,qs,audit)}
    documents['read.html']=reader(g,qs,result)
    documents['query.py']=corpus.load(Path(__file__).with_name('search.py'))
    preview=overview(g)
    if preview:
        documents['graph.png']=preview
        if isinstance(result.get('artifacts'),dict) and 'artifacts' not in plan.get('fields',{}):
            result['artifacts']['preview']='graph.png'
    audit['preview']='graph.png' if preview else 'optional PNG not available'
    audit['sha256']={k:digest(v.encode() if isinstance(v,str) else v) for k,v in documents.items()}
    documents['audit.json']=json.dumps(audit,ensure_ascii=False,indent=2)+'\n'
    documents['result.json']=packed(result)+'\n'
    return documents,audit

def verify(root,out,documents):
    """Resolve each final evidence row directly from its original JSON pointer."""
    out=Path(out)
    g=read(out/'graph.json')
    cache={}
    for ev in g['evidence']:
        fn=ev['file']
        demand(fn in g['input_sha256'] and (Path(root)/fn).resolve().is_relative_to(Path(root).resolve()),'unexpected evidence path')
        if fn not in cache:cache[fn]=read(Path(root)/fn)
        value=pointer(cache[fn],ev['pointer'])
        choices=value.values() if isinstance(value,dict) else [value]
        text=next((v for v in choices if isinstance(v,str) and v[ev['start']:ev['end']]==ev['quote']),None)
        demand(text is not None,'evidence mismatch '+ev['id'])
        for loc in ev.get('parallel_locations',[]):
            name=loc['file']
            demand(name in g['input_sha256'] and (Path(root)/name).resolve().is_relative_to(Path(root).resolve()),'unregistered file')
            if name not in cache:cache[name]=read(Path(root)/name)
            witness=pointer(cache[name],loc['pointer'])
            values=witness.values() if isinstance(witness,dict) else [witness]
            demand(any(isinstance(v,str) and flat(v)==flat(text) for v in values),'original and index disagree '+ev['id'])
        if 'mention' in ev:
            pos=ev['mention_start']-ev['start']
            demand(ev['quote'][pos:pos+len(ev['mention'])]==ev['mention'],'mention mismatch')
    for saved in read(out/'queries.json'):
        verify_hits(saved)
        demand(saved==query(g,saved['query']),'query replay differs')
    x=ET.parse(out/'graph.graphml').getroot()
    for what in ('node','edge'):
        rows=x.findall('.//{*}'+what)
        demand([json.loads(n.find('{*}data[@key="record"]').text) for n in rows]==g[what+'s'],'GraphML differs')
    for name,expected in documents.items():
        demand((out/name).read_bytes()==(expected.encode() if isinstance(expected,str) else expected),'edited or stale file: '+name)

def produce(root,plan,out,layout=None,previous=None,check=False,replace=False):
    out=Path(out)
    root=Path(root)
    demand(not out.resolve().is_relative_to(root.resolve()),'write to a separate output directory')
    docs,audit=prepare(root,plan,layout,previous)
    if not check:
        if (out/'result.json').exists() and not replace:
            prior=read(out/'audit.json') if (out/'audit.json').exists() else {}
            demand(prior.get('case_id')==audit['case_id'],'different case or existing result; choose a new directory')
            demand(not (prior.get('status')=='success' and audit['status']!='success'),'refusing to downgrade existing result')
            demand(not audit['contract_errors'] or prior.get('contract_errors'),'would drop contract coverage')
        # Check serialization up front; each replacement is atomic. Replace result.json last.
        for name,text in docs.items():
            if name.endswith('.json'):json.loads(text)
            if name.endswith('.graphml'):ET.fromstring(text)
        for name,text in docs.items():
            if isinstance(text,bytes):
                tmp=out/(name+'.new')
                tmp.write_bytes(text); tmp.replace(out/name)
            else:write(out/name,text)
    verify(root,out,docs)
    return audit

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    sub=cli.add_subparsers(dest='cmd',required=True)
    for k in ('index','build','check'):
        p=sub.add_parser(k)
        p.add_argument('input',type=Path)
        if k!='index':
            p.add_argument('plan',type=Path)
            p.add_argument('--previous',type=Path)
        if k=='build':p.add_argument('--replace',action='store_true',help='explicitly accept replacing a better or unrelated result')
        p.add_argument('out',type=Path)
        p.add_argument('--layout',type=Path)
    p=sub.add_parser('ask')
    p.add_argument('graph',type=Path)
    p.add_argument('spec',type=Path,help='JSON question object or list')
    args=cli.parse_args()
    if args.cmd=='ask':
        q=read(args.spec)
        print(packed(execute(read(args.graph),q if isinstance(q,list) else [q])))
        return 0
    layout=read(args.layout) if args.layout else None
    if args.cmd=='index':
        corpus.index(args.input,args.out,layout)
        return 0
    audit=produce(args.input,read(args.plan),args.out,layout,read(args.previous) if args.previous else None,
                  check=args.cmd=='check',replace=getattr(args,'replace',False))
    print(packed({k:v for k,v in audit.items() if k!='sha256'}))
    for q in read(args.out/'queries.json')[:6]:
        print(q['question']+'  '+q['answer'][:320])
    return 2 if audit['contract_errors'] else 0

if __name__=='__main__':
    try:
        sys.exit(main())
    except (ValueError,KeyError,TypeError,OSError,IndexError,AttributeError,ET.ParseError) as exc:
        print('Cannot finish. Check source / annotation / output: '+str(exc),file=sys.stderr)
        sys.exit(1)
