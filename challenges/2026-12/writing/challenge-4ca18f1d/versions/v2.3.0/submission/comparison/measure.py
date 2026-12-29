"""Re-run all three author cases and audit the two recorded conditions, offline."""
import csv,io,json,sys,hashlib,argparse,tempfile,re
from pathlib import Path
S=Path(__file__).resolve().parents[1]
sys.dont_write_bytecode=True
sys.path[:0]=[str(S),str(S/'scripts')]
from porelex import batch,validate,lookup
from reader import render
P=S/'public';C=S/'records/C03'
CASES=('C01','C02','C03')
SEVEN=('terms.json','pending.json','sources.json','evidence.json','changes.json','summary.md','run-log.json')
def read(p):return json.loads(p.read_bytes().decode('utf-8-sig'))
def digest(b):return hashlib.sha256(b).hexdigest()
def require(ok,message):
    if not ok:raise ValueError(message)
def key(x):return x.get('source_id'),x.get('excerpt_id')
def signature(x):
    return digest(json.dumps([x.get('quote'),x.get('locator')],ensure_ascii=False,separators=(',',':')).encode('utf8'))
def refs(obj):
    return {(s['source_id'],x['excerpt_id']):signature(x) for s in obj['sources'] if s.get('access_status')=='read' for x in s.get('excerpts',[])}
def project(out):
    """Minimal projection of a native delivery. Excerpt text and locators have one shared fingerprint."""
    sources=read(out/'sources.json');final=refs(sources)
    table=read(out/'terms.json');edits=read(out/'changes.json')
    redirects=table.get('merged_ids') or {t['term_id']:t['merged_into'] for t in table.get('retired_terms',[])}
    replies={r['request_id']:r['status'] for r in edits.get('requests',edits.get('request_results',[]))}
    indirect={tid:[q for ref in c['evidence_refs'] for q in ref['excerpt_ids'] if (ref['source_id'],q) in final]
              for c in edits['changes'] if c.get('action')=='mapping' and c.get('evidence_refs') for tid in c.get('term_ids',[])}
    
    entries=read(out/'terms.json')['terms']+read(out/'pending.json')['terms']
    records=[{k:e.get(k) for k in ('term_id','zh','en','status','evidence_ids')} for e in entries]
    links=[]
    for e in read(out/'evidence.json')['evidence']:
        row={k:e.get(k) for k in ('evidence_id','term_id','source_id','excerpt_id','support_type')}
        row.update(in_evidence=signature(e),in_sources=final.get(key(e)))
        if e.get('excerpt_id') in ('AT-1','PAC-3','S05804-1') and e.get('support_type')=='definition':
            row['qualification']=e.get('concept_note')
        links.append(row)
    pending_next={e['term_id']:e['next_step'] for e in entries if e.get('next_step')}
    return dict(entries=records,links=links,redirects=redirects,replies=replies,pending_next=pending_next,
                indirect_mapping=indirect,source_count=len(sources['sources']),work_count=len({a['work_id'] for a in sources['sources']}))

# Benchmarks below are tied only to the frozen cases. No production code imports this module.
# An aligned pair can support more than one noun. Its location must be relevant to that noun.
MAP={
'micropore':[['SH-1','SH-2']], 'mesopore':[['SH-1','SH-2']],
'pore volume':[['CF-1','CF-2'],['WOOD-1','WOOD-2']],
'specific surface area':[['CF-1','CF-2']], 'pore size distribution':[['CF-3','CF-4']],
'adsorption isotherm':[['SW-1','SW-2']], 'adsorption hysteresis loop':[['SH-4','SH-5']]}
def label(t):
    s=' '.join((t.get('en') or '').casefold().replace('-',' ').split())
    if s.endswith('s'):s=s[:-1]
    return {'hysteresis loop':'adsorption hysteresis loop','gas adsorption isotherm':'adsorption isotherm'}.get(s,s)
def report(projection,anchors):
    source=read(P/'materials/sources.json');original=refs(source)
    groups={}
    for s in source['sources']:
        for x in s['excerpts']:
            if x.get('parallel_group'):
                groups.setdefault((s['source_id'],x['parallel_group']),set()).add(x['excerpt_id'])
    for pairs in MAP.values():
        for pair in pairs:require(set(pair) in groups.values(),'unknown aligned position')
    ev={e['evidence_id']:e for e in projection['links']}
    exact={i for i,e in ev.items() if key(e) in original and original[key(e)]==e['in_evidence']==e['in_sources']}
    active=[t for t in projection['entries'] if t['status']=='collected']
    pairs=[];definitions=[];duplicates=0;used=set();missing={};unclassified=[]
    export_pairs=[];contrast_rows=[]
    # Exploratory export audit. Counts what a consumer gets from a bare role filter.
    # Notes can explicitly exclude a meaning even when its row appears in this view.
    contrast={'pore volume':{'S05804-1','PAC-3'},'adsorption isotherm':{'AT-1'}}
    for t in projection['entries']:
        tid=t['term_id'];name=label(t)
        good=[ev[i] for i in t['evidence_ids'] or [] if i in exact and ev[i]['term_id']==tid]
        used.update(e['evidence_id'] for e in good)
        if t not in active:continue
        locations={e['excerpt_id'] for e in good}
        duplicates+=len(good)-len({key(e) for e in good})
        if name not in MAP:unclassified.append(tid)
        mapping={e['excerpt_id'] for e in good if e['support_type']=='bilingual_mapping'}
        if any(set(pair)<=mapping for pair in MAP.get(name,[])):export_pairs.append(tid)
        contrast_rows.extend(e['excerpt_id'] for e in good if e['support_type']=='definition' and e['excerpt_id'] in contrast.get(name,set()))
        if any(set(pair)<=locations for pair in MAP.get(name,[])):pairs.append(tid)
        if name in anchors and set(anchors[name])<=locations:definitions.append(tid)
        if tid not in pairs or tid not in definitions:
            others=set(projection['indirect_mapping'].get(tid,[]))
            missing[tid]=dict(pair_not_reached=tid not in pairs,definition_not_reached=sorted(set(anchors.get(name,[]))-locations),
                              pair_in_change_references=any(set(p)<=others for p in MAP.get(name,[])))
    return dict(replies=len(projection['replies']),redirects=projection['redirects'],
                sources=projection['source_count'],works=projection['work_count'],
                collected=len(active),pending=len(projection['entries'])-len(active),evidence=len(projection['links']),exact=len(exact),
                linked_exact=len(used),both_languages=len(pairs),definition_coordinates=len(definitions),
                duplicate_term_location=duplicates,gaps=missing,other_headwords=unclassified,
                role_filter_only=dict(mapping_pairs=len(export_pairs),contrast_in_definitions=sorted(contrast_rows)))

def make_csv(case):
    body=io.StringIO(newline='')
    writer=csv.writer(body,lineterminator='\r\n')
    writer.writerow(['稳定编号','中文','英文','别名或复数','简义','使用边界','双语摘录号','定义摘录号','其他依据','旧号','词表版本','整理状态','审定状态'])
    table=read(case/'terms.json');ev={e['evidence_id']:e for e in read(case/'evidence.json')['evidence']}
    for t in table['terms']:
        def group(role):
            return ' / '.join(dict.fromkeys(ev[i]['excerpt_id'] for i in t['evidence_ids'] if ev[i]['support_type']==role))
        writer.writerow([t['term_id'],t['zh'],t['en'],' / '.join(t['aliases']),t['definition'],t['usage_boundary'],
                         group('bilingual_mapping'),group('definition'),group('term_usage'),
                         ' / '.join(i for i,to in table['merged_ids'].items() if to==t['term_id']),table['library_version'],t['status'],t['review_status']])
    return body.getvalue().encode('utf-8-sig')

def complete(paths):
    return set(SEVEN)<=set(paths) and any(k.startswith('raw/') for k in paths)

def observed(arm):
    files=arm['production']
    enough=complete(files)
    require(enough==(arm['seconds_to_files'] is not None),'capture time inconsistent')
    require(arm['input_unchanged'],'input changed')
    require(arm['steps']<=40,'step limit exceeded')
    require(not enough or arm['seconds_to_files']<=1200,'late delivery')
    return dict(model_verified=arm['model_verified'],files=sum(k in files for k in SEVEN),raw=any(k.startswith('raw/') for k in files),exit=arm['exit'],
                tools=arm['tools'],seconds_to_files=arm['seconds_to_files'],python_bytes_in_work=arm['work_python_bytes'])

def check():
    data=read(S/'comparison/paired.json')
    require(digest((P/'manifest.json').read_bytes())==data['manifest_sha256'],'wrong public version')
    known=read(P/'manifest.json')['sha256']
    for f,h in known.items():require(digest((P/f).read_bytes())==h,'input mismatch '+f)
    for f,h in data['loaded_sha256'].items():require(digest((S/f).read_bytes())==h,'loaded code mismatch '+f)
    require(data['timeout_seconds']==1200 and data['step_budget']==40,'different budget')
    require(set(data['cases'])==set(CASES),'missing case')
    result={}
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)/'replay'
        batch(P,root,'offline replay')
        for key in CASES:
            pair=data['cases'][key];base,skill=pair['base'],pair['skill']
            case=S/'records'/key
            files=pair['case_files']
            require(sorted(files)==sorted(k for k in known if k.startswith('common/') or k in
                ['cases/'+key+'/input.json','materials/sources.json']+(
                ['materials/brief.json'] if key=='C02' else ['materials/existing-library.json','materials/existing-evidence.json']+
                (['materials/change-requests.json'] if key=='C03' else []))),'case input isolation')
            require(all(known[f]==h for f,h in files.items()),'case input differs')
            require(base['task_sha256']==skill['task_sha256'] and base['input_hashes']==files==skill['input_hashes'],'arms differ')
            require(all(digest((case/k).read_bytes())==h for k,h in pair['records_sha256'].items()),'record mismatch')
            validate(P/'cases'/key/'input.json',case)
            require(all((root/key/k).read_bytes()==(case/k).read_bytes() for k in SEVEN if k!='run-log.json'),'fresh replay differs')
            rows={}
            for condition,arm in [('base',base),('skill',skill)]:
                metrics=observed(arm)
                if complete(arm['production']):
                    if condition=='base':projection=arm['projection']
                    else:
                        require(arm['production']==pair['records_sha256'],'skill delivery differs from saved records')
                        projection=project(case)
                    metrics['links']=report(projection,data['anchors'])
                rows[condition]=metrics
            valid=all(a['model_verified'] and a['exit']=='completed' and complete(a['production']) for a in [base,skill])
            rows['complete_pair']=valid
            if valid:
                a=rows['base'];b=rows['skill']
                rows['skill_minus_base']=dict(tools=b['tools']-a['tools'],seconds_to_files=round(b['seconds_to_files']-a['seconds_to_files'],3),
                    paired_terms=b['links']['both_languages']-a['links']['both_languages'],
                    definitions=b['links']['definition_coordinates']-a['links']['definition_coordinates'])
            result[key]=rows
        require(lookup(root/'C03','L51')['matches']==lookup(root/'C03','L50')['matches'],'old ID redirect')
        require(make_csv(root/'C03')==(S/'writing.csv').read_bytes(),'editor copy no longer current')
        require(render(root/'C03').encode('utf8')==(S/'glossary.html').read_bytes(),'reader no longer current')
    return dict(cases=result,replay_equal=True,csv_current=True,reader_current=True)

if __name__=='__main__':
    a=argparse.ArgumentParser()
    a.add_argument('--csv',type=Path,help='export an editable extract of the collected terms')
    a.add_argument('--case',type=Path,default=C)
    opts=a.parse_args()
    if opts.csv:
        with opts.csv.open('xb') as f:f.write(make_csv(opts.case))
    else:print(json.dumps(check(),indent=2,ensure_ascii=False))
