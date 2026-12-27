"""Recalculate the two C02 outputs against the same original documents. Completely offline."""
import json,hashlib,sys,tempfile,re
from pathlib import Path
S=Path(__file__).resolve().parents[1]
sys.dont_write_bytecode=True
sys.path.insert(0,str(S/'scripts'))
from porelex import run,validate
P=S/'public'; data=json.loads((S/'comparison/paired.json').read_bytes())
def sha(b):return hashlib.sha256(b).hexdigest()
def require(ok,msg):
    if not ok:raise ValueError(msg)
def index(d):
    return {(s['source_id'],x['excerpt_id']):(x['quote'],x['locator']) for s in d['sources'] if s.get('access_status')=='read' for x in s['excerpts']}
for n,h in data['input_sha256'].items():
    require(sha((P/n).read_bytes())==h,'input mismatch '+n)
for f,h in data['loaded_files'].items():
    require(sha((S/f).read_bytes())==h,'runtime mismatch '+f)
orig=index(json.loads((P/'materials/sources.json').read_bytes()))
def examine(arm):
    obj={}
    for filename in data['non_dynamic']:
        b=arm['files'][filename].encode('utf8') if filename in arm.get('files',{}) else (S/'records/C02'/filename).read_bytes()
        require(sha(b)==arm['output_sha256'][filename],'delivered file mismatch '+filename)
        if filename.endswith('.json'):obj[filename[:-5]]=json.loads(b)
    saved=index(obj['sources']);ev={e['evidence_id']:e for e in obj['evidence']['evidence']}
    ready=obj['terms']['terms'];pending=obj['pending']['terms']
    exact=0;bidirectional=[];missing=[]
    for eid,e in ev.items():
        origin=orig.get((e['source_id'],e['excerpt_id']))
        if origin and origin==saved.get((e['source_id'],e['excerpt_id']))==(e['quote'],e['locator']):exact+=1
    supported=[];headwords=[];typed=[]
    for t in ready+pending:
        linked=[]
        for eid in t['evidence_ids']:
            if eid in ev and ev[eid]['term_id']==t['term_id']:
                bidirectional.append(eid)
                e=ev[eid]
                if (e['quote'],e['locator'])==orig.get((e['source_id'],e['excerpt_id'])):linked.append(e)
            else:missing.append([t['term_id'],eid])
        if t not in ready:continue
        # Manually reviewed pairs of locations only. No skill-internal alignment algorithm is used here.
        lookup={(e['source_id'],e['excerpt_id']):e for e in linked}
        hits=[]
        for sid,zh,en in data['parallel_locations']:
            if (sid,zh) in lookup and (sid,en) in lookup:
                hits.append((lookup[sid,zh],lookup[sid,en]))
        if hits:supported.append(t['term_id'])
        if any(t['zh'].strip() in z['quote'] and re.search(r'(?<![a-z])'+re.escape(t['en'].strip())+r's?(?![a-z])',e['quote'],re.I) for z,e in hits):
            headwords.append(t['term_id'])
        if any(z['support_type']==e['support_type']=='bilingual_mapping' for z,e in hits):typed.append(t['term_id'])
    required=set(data['non_dynamic']+['run-log.json'])
    if 'cutoff' in arm:
        obs=arm['cutoff']
        require(obs['tool8_end_ms']<=obs['snapshot_verified_ms'] and (obs['tool9_start_ms'] is None or obs['snapshot_verified_ms']<obs['tool9_start_ms']),'snapshot timing')
    final=arm.get('completed_session',arm)
    return dict(collected=len(ready),present_at_limit=len(required & set(arm['output_sha256'])),missing_at_limit=sorted(required-set(arm['output_sha256'])),final_tool_count=len(final['tools']),
        final_span_seconds=round(final['span_ms']/1000.,3),final_files=len(required & set(final['output_sha256'])),finished_within_limit=len(final['tools'])<=data['budget']['tools'] and final['span_ms']<=data['budget']['seconds']*1000,pending=len(pending),headwords=[[t['zh'],t['en']] for t in ready],evidence_records=len(ev),
        exact_quote_locator=exact,bidirectional=len(bidirectional),missing=missing,linked_parallel=len(supported),literal_headword_pair=len(headwords),
        primary_pair_not_literal=[r['term_id'] for r in ready if r['term_id'] not in headwords],
        explicit_bilingual_type=len(typed),tool_calls=len(arm['tools']),event_span_seconds=round(arm['span_ms']/1000,3),
        python_saved_bytes=sum(arm['saved_python_files']),within_prompt_limits=len(arm['tools'])<=data['budget']['tools'] and arm['span_ms']<=data['budget']['seconds']*1000)
metrics={k:examine(v) for k,v in data['arms'].items()}
with tempfile.TemporaryDirectory() as tmp:
    out=Path(tmp)/'case'
    case=P/'cases/C02/input.json'
    run(case,out,'local artifact replay')
    validate(case,out)
    metrics['replay_equal']=all(sha((out/f).read_bytes())==data['arms']['skill']['output_sha256'][f] for f in data['non_dynamic'])
print(json.dumps(metrics,ensure_ascii=False,indent=2))
