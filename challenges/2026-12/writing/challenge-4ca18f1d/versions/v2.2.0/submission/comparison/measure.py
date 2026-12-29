"""Check C03 against the frozen local sources. Optional --csv writes a fresh editorial extract."""
import csv,io,json,sys,hashlib,argparse,tempfile
from pathlib import Path
S=Path(__file__).resolve().parents[1]
sys.dont_write_bytecode=True
sys.path.insert(0,str(S/'scripts'))
from porelex import run,validate,lookup
P=S/'public';C=S/'records/C03'
def read(p):return json.loads(p.read_bytes())
def digest(b):return hashlib.sha256(b).hexdigest()
def key(x):
    return (x['source_id'],x['excerpt_id'])
def signature(x):
    return digest(json.dumps([x['quote'],x['locator']],ensure_ascii=False,separators=(',',':')).encode('utf8'))
def refs(obj):
    return {(source['source_id'],row['excerpt_id']):signature(row) for source in obj['sources'] if source['access_status']=='read' for row in source['excerpts']}
def project(out):
    final=refs(read(out/'sources.json'))
    terms=read(out/'terms.json')['terms'];pending=read(out/'pending.json')['terms']
    links=[]
    for e in read(out/'evidence.json')['evidence']:
        links.append({**{k:e[k] for k in ('evidence_id','term_id','source_id','excerpt_id','support_type')},'in_evidence':signature(e),'in_sources':final.get(key(e))})
    return dict(entries=[{k:r[k] for k in ('term_id','zh','en','definition','status','evidence_ids')} for r in terms+pending],links=links)
def require(ok,message):
    if not ok:raise ValueError(message)
def report(projection):
    # A repeated entry for the same term at the same location is not a second independent text.
    original=refs(read(P/'materials/sources.json'))
    groups={}
    for s in read(P/'materials/sources.json')['sources']:
        for x in s['excerpts']:
            if x.get('parallel_group'):
                groups.setdefault((s['source_id'],x['parallel_group']),set()).add((s['source_id'],x['excerpt_id']))
    ev={e['evidence_id']:e for e in projection['links']}
    exact={i for i,e in ev.items() if original.get(key(e))==e['in_evidence']==e['in_sources']}
    active=[t for t in projection['entries'] if t['status']=='collected']
    paired=[];missing=[];duplicate=0
    for t in active:
        good=[ev[i] for i in t['evidence_ids'] if i in exact and ev[i]['term_id']==t['term_id']]
        used={key(e) for e in good}
        duplicate+=len(good)-len(used)
        if any(len(pair)==2 and pair<=used for pair in groups.values()):paired.append(t['term_id'])
        else:missing.append(t['term_id'])
    # Inspect the type labels of two negative or narrower readings separately from the prose.
    def definitions(tid):
        return sorted({e['excerpt_id'] for i,e in ev.items() if i in exact and e['term_id']==tid and e['support_type']=='definition'})
    return dict(terms=len(active),pending=len(projection['entries'])-len(active),exact=len(exact),evidence=len(ev),
                both_languages=len(paired),missing_pair=missing,duplicate_for_same_term=duplicate,
                volume_definition=definitions('L30'),isotherm_definition=definitions('L60'))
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
def check():
    data=read(S/'comparison/paired.json')
    for f,h in data['input_sha256'].items():require(digest((P/f).read_bytes())==h,'input mismatch '+f)
    for f,h in data['loaded_sha256'].items():require(digest((S/f).read_bytes())==h,'loaded code mismatch '+f)
    for f,h in data['skill_files'].items():require(digest((C/f).read_bytes())==h,'skill result mismatch '+f)
    with tempfile.TemporaryDirectory() as tmp:
        out=Path(tmp)/'replay';inp=P/'cases/C03/input.json'
        run(inp,out,'offline replay')
        validate(inp,out)
        require(all(digest((out/f).read_bytes())==h for f,h in data['skill_files'].items()),'artifact replay differs')
        require(lookup(out,'L51')['matches']==lookup(out,'L50')['matches'],'retired ID')
        require(make_csv(out)==(S/'writing.csv').read_bytes(),'editor copy no longer current')
    return dict(base=report(data['base_projection']),skill=report(project(C)),replay_equal=True,csv_current=True)
if __name__=='__main__':
    a=argparse.ArgumentParser()
    a.add_argument('--csv',type=Path,help='export a copy of the approved working rows')
    a.add_argument('--case',type=Path,default=C)
    opts=a.parse_args()
    if opts.csv:
        with opts.csv.open('xb') as f:f.write(make_csv(opts.case))
    else:print(json.dumps(check(),indent=2,ensure_ascii=False))
