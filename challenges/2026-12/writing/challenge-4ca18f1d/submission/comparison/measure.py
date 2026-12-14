"""Recompute direct, linked bilingual coverage on the same frozen extracts. No model or network."""
from pathlib import Path
import json, hashlib, re
from collections import defaultdict
ROOT=Path(__file__).resolve().parents[1]
FILES=['terms.json','pending.json','sources.json','evidence.json','changes.json','run-log.json','summary.md']
def sha(b):return hashlib.sha256(b).hexdigest()
def read(p):return json.loads(p.read_bytes())
def evaluate(run,case,corpus):
    r=run['receipt']
    f=run['files']
    assert all(sha(s.encode())==r['outputs'][case+'/'+k] for k,s in f.items())
    result={'case':case,'model':r['model'],'steps':r['steps'],'tool_calls':len(r['tools']),'seconds':r['seconds'],'stop':r['stop'],'exit':r['exit'],'files':len(f)}
    result['raw_present']=any(k.startswith(case+'/raw/') for k in r['outputs'])
    assert [event['tool'] for event in run['activity']]==r['tools']
    result['edit_calls']=r['tools'].count('edit')
    result['write_calls']=r['tools'].count('write')
    if any(k not in f for k in FILES):return result
    def data(k):return json.loads(f[k+'.json'].lstrip('\ufeff'))
    idx={(s['source_id'],x['excerpt_id']):x for s in corpus if s['access_status']=='read' for x in s['excerpts']}
    displayed={(s['source_id'],x['excerpt_id']):x for s in data('sources')['sources'] for x in s.get('excerpts',[])}
    terms=data('terms')['terms']
    pending=data('pending')['terms']
    ev=data('evidence')['evidence']
    byid={e['evidence_id']:e for e in ev}
    def anchored(e):
        key=e['source_id'],e['excerpt_id']
        return key in idx and key in displayed and all(e[k]==idx[key][k]==displayed[key][k] for k in ('quote','locator'))
    valid=[e for e in ev if anchored(e)]
    reverse=[];supported=[];paired=[];missing=[]
    for t in terms:
        tid=t['term_id']
        rows=[]
        for k in t['evidence_ids']:
            if k in byid and byid[k]['term_id']==tid and byid[k] in valid:rows.append(byid[k])
        if len(rows)==len(t['evidence_ids']) and rows:reverse.append(tid)
        if any(e.get('support_type')=='definition' for e in rows):supported.append(tid)
        groups=defaultdict(set)
        for e in rows:
            sid=e['source_id']
            group=idx[(sid,e['excerpt_id'])].get('parallel_group')
            if not group:continue
            # Distinct original language fragments from the same aligned passage, not labels in notes.
            q=e['quote']
            if re.search('[一-鿿]',q):groups[(sid,group)].add('zh')
            elif re.search('[A-Za-z]{3}',q):groups[(sid,group)].add('en')
        if any(len(g)==2 for g in groups.values()):paired.append(tid)
        else:missing.append(t['zh'])
    result.update(collected=len(terms),pending=len(pending),original_quotes=len(valid),evidence=len(ev),all_links=len(reverse),definition_link=len(supported),linked_pairs=len(paired),without_linked_pair=missing)
    result['observations']={t['zh']:t['en'] for t in terms}
    if case=='C03':
        old=read(ROOT/'public/materials/existing-library.json')
        survivor={t['term_id'] for t in terms+pending}
        result['old_ids_in_new_tables']=sorted(survivor.intersection(t['term_id'] for t in old['terms']+old['pending']))
        result['changes_with_history']=sum(1 for c in data('changes')['changes'] if c.get('before') and c.get('after'))
    return result

def report():
    cases=read(Path(__file__).with_name('paired.json'))
    out=[]
    for p in cases:
        a=p['base']['receipt'];b=p['skill']['receipt']
        assert all(a[k]==b[k] for k in ('model','prompt_sha256','step_budget','wall_budget'))
        assert a['inputs']['input']==b['inputs']['input'] and not a['inputs']['skill'] and b['inputs']['skill']
        assert a['verified'] and b['verified'] and a['unchanged'] and b['unchanged']
        for k,v in a['inputs']['input'].items():assert sha((ROOT/'public'/k).read_bytes())==v,k
        for k,v in b['inputs']['skill'].items():assert sha((ROOT/k).read_bytes())==v,k
        assert sha(p['prompt'].encode())==a['prompt_sha256']
        corpus=read(ROOT/'public/materials/sources.json')['sources']
        x={k:evaluate(p[k],p['case'],corpus) for k in ('base','skill')}
        x['both_completed']=all(r['exit']==0 and not r['stop'] and r['native']['outcome']=='succeeded' and not r['errors'] and r['steps']<=r['step_budget'] and r['seconds']<=r['wall_budget'] for r in (a,b))
        out.append(x)
    return out
if __name__=='__main__':print(json.dumps(report(),ensure_ascii=False,indent=2))
