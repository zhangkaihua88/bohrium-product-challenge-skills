"""Recalculate directly traceable source-to-output links and replay the delivered run with no network."""
from pathlib import Path
import hashlib,json,sys,tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
sys.dont_write_bytecode=True
from porelex import run,lookup,validate
pair=json.loads((ROOT/'comparison/paired.json').read_bytes())
def hashes(files):return {name:hashlib.sha256(data.encode('utf8')).hexdigest() for name,data in files.items()}
def check(condition,msg):
    if not condition:raise ValueError(msg)
check(hashes(pair['inputs'])==pair['input_sha256'],'inputs')
def index(sources):
    return {(s['source_id'],x['excerpt_id']):(x['quote'],x['locator']) for s in sources if s['access_status']=='read' for x in s['excerpts']}
orig=index(json.loads(pair['inputs']['sources.json'])['sources'])
report={}
for side,arm in pair['arms'].items():
    raw=arm['files']
    check(all(arm['output_sha256'][n]==h for n,h in hashes(raw).items()),'delivered bytes')
    data={k[:-5]:json.loads(txt) for k,txt in raw.items() if k.endswith('.json')}
    ev={e['evidence_id']:e for e in data['evidence']['evidence']}
    saved=index(data['sources']['sources'])
    direct={};unlinked=[]
    for t in data['terms']['terms']+data['pending']['terms']:
        links=[]
        for eid in t.get('evidence_ids',[]):
            e=ev[eid]
            key=(e['source_id'],e['excerpt_id'])
            if t['term_id'] not in e.get('term_ids',[e.get('term_id')]):unlinked.append([t['term_id'],eid])
            check(orig[key]==saved[key]==(e['quote'],e['locator']),'altered excerpt')
            links.append(e['excerpt_id'])
        direct[t['term_id']]=links
    report[side]=dict(ready=[[t['zh'],t['en']] for t in data['terms']['terms']],pending=[t['zh'] for t in data['pending']['terms']],
        primary_source_links=direct,reverse_links_missing=unlinked,all_links=sum(map(len,direct.values())),unique_excerpts=len({x for items in direct.values() for x in items}),tool_calls=len(arm['tools']),saved_python_bytes=sum(arm['script_bytes']),
        event_span_s=round(arm['span_ms']/1000,3),budget_ok=len(arm['tools'])<=pair['limit']['agent_tools'] and arm['span_ms']<=pair['limit']['asked_seconds']*1000)
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    for name,txt in pair['inputs'].items():
        check(Path(name).name==name and name.endswith('.json'),'unexpected fixture path')
        (root/name).write_bytes(txt.encode())
    d=root/'output'
    run(root/'input.json',d,'offline replay')
    validate(root/'input.json',d)
    replay={k:(d/k).read_bytes().decode('utf8')==txt for k,txt in pair['arms']['skill']['files'].items()}
    check(all(replay.values()),'replay changed '+str(replay))
    report['replay']=dict(equal=replay,previous_id=lookup(d,'T2')['matches'][0]['term_id'],ambiguity=lookup(d,'PSD').get('alternatives'),ssa=lookup(d,'SSA')['matches'][0]['zh'])
print(json.dumps(report,ensure_ascii=False,indent=2))
