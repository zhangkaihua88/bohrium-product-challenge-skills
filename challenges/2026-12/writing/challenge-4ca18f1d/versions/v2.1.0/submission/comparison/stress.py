"""Self-contained counterexamples. No writes to input. Run from Skill root with Python 3.9+."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
import tempfile,shutil,json
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from porelex import batch,run,read,validate,lookup,encode
def save(path,obj):path.write_bytes(encode(obj))
def expect(value,name):
    if not value:raise RuntimeError(name)
    print('PASS',name)
def stress(tmp):
    original=ROOT/'public'
    batch(original,tmp/'output','offline self-test')
    base=tmp/'output/C03'
    for case in ('C01','C02','C03'):
        o=tmp/'output'/case
        expect(all((o/f).read_bytes()==(ROOT/'records'/case/f).read_bytes() for f in ['terms.json','pending.json','evidence.json','sources.json','changes.json','summary.md']),case+' replay')
    expect(lookup(base,'L51')['matches']==lookup(base,'pore size distributions')['matches']==lookup(base,'L50')['matches'] and len(lookup(base,'L51')['matches'])==1,'retired ID and spelling')
    for k,sid,eid,value,term in [
        ('conflict','SH','SH-3','微孔（< 20 nm），介孔（2~ 50 nm）','L10'),
        ('swap','SH','SH-2','0-4 nm mesopores and micropores','L10'),
        ('keyword','S05806','S05806-1','specific surface area','L40'),
        ('no-temperature','ISO','ISO-3','at constant pressure','L60'),
        ('geometry','SH','SH-3','微孔半径小于 2 nm','L10'),
        ('unavailable','A00161','A00161-1',None,'loop')]:
        d=tmp/k
        shutil.copytree(original,d)
        (d/'manifest.json').unlink()
        path=d/'materials/sources.json'
        obj=read(path)
        src=next(x for x in obj['sources'] if x['source_id']==sid)
        if value is None:src['access_status']='access_failed'
        else:next(x for x in src['excerpts'] if x['excerpt_id']==eid)['quote']=value
        save(path,obj)
        out=tmp/('result-'+k)
        run(d/'cases/C03/input.json',out,'synthetic input test')
        pending=read(out/'pending.json')['terms']
        expect(any(x['term_id']==term or x.get('concept')==term for x in pending),k)
        if value is None:expect(not any(e['source_id']==sid for e in read(out/'evidence.json')['evidence']),'no citation from unavailable source')
    d=tmp/'again'
    shutil.copytree(original,d)
    (d/'manifest.json').unlink()
    lib=read(base/'terms.json')
    lib['pending']=read(base/'pending.json')['terms']
    save(d/'materials/existing-library.json',lib)
    shutil.copyfile(base/'evidence.json',d/'materials/existing-evidence.json')
    out=tmp/'next'
    run(d/'cases/C03/input.json',out,'repeat')
    expect(not read(out/'changes.json')['changes'] and read(out/'terms.json')==read(base/'terms.json'),'repeat update')
    # Incremental revision with a second engineering sense. A once-safe alias must be retired.
    expect([t['term_id'] for t in lookup(base,'SSA')['matches']]==['L40'],'unique abbreviation')
    psd=lookup(base,'PSD')
    expect(not psd['matches'] and {x['expansion'] for a in psd['alternatives'] for x in a['readings']}=={'pore size distribution','particle size distribution'},'ambiguous initials have both expansions')
    update=tmp/'issue'
    update.mkdir()
    shutil.copytree(base,update/'previous')
    source=read(original/'materials/sources.json')
    new=dict(source_id='radio',work_id='radio-1',citation='Synthetic engineering glossary',language='en',url='urn:sample:radio',
             access_status='read',reading_scope='figure caption',excerpts=[dict(excerpt_id='wave',locator='Diagram 7',quote='A solid-state amplifier (SSA) is shown on the right.')])
    source['sources'].append(new)
    save(update/'sources.json',source)
    save(update/'requests.json',{'requests':[{'request_id':'U1','action':'mapping','term_ids':['L40'],'request':'核对缩写在另一种语境中能否沿用。'}]})
    spec=read(original/'cases/C03/input.json')
    run_spec={k:spec[k] for k in ('domain','subfield','mode','target_term_count')}
    run_spec.update(previous_output='previous',source_index='sources.json',change_requests='requests.json')
    save(update/'input.json',run_spec)
    second=update/'edition2'
    run(update/'input.json',second,'synthetic update')
    result=lookup(second,'SSA')
    expect(not result['matches'] and {x['excerpt_id'] for x in result['evidence']}=={'NANO-1','wave'},'withdraw alias after new ambiguity')
    diff=read(second/'changes.json')['changes']
    expect([c['term_id'] for c in diff]==['L40'] and 'SSA' in diff[0]['before']['aliases'] and 'SSA' not in diff[0]['after']['aliases'],'only the affected row changes')
    expect(read(base/'terms.json')['merged_ids']==read(second/'terms.json')['merged_ids'] and read(base/'pending.json')['terms']==read(second/'pending.json')['terms'],'retain pending and retired identifiers')
    run_spec['previous_output']='edition2'
    save(update/'input.json',run_spec)
    run(update/'input.json',update/'edition3','unchanged input')
    expect(not read(update/'edition3/changes.json')['changes'] and read(update/'edition3/terms.json')==read(second/'terms.json'),'no second amendment')
    expect(not any(x.get('parallel_group') for src in read(original/'materials/sources.json')['sources'] for x in src['excerpts']), 'public material has no supplied pairing tags')
    expect(all(t['usage_pairs'] and t.get('example',{}).get('origin')=='editorial' for t in read(base/'terms.json')['terms']), 'each term has a linked example')
    expect(lookup(base,'average pore volume')['matches'][0]['term_id']=='L30' and lookup(base,'average pore volume')['mode']=='collocation','retrieve qualified usage')
    expect(lookup(base,'The working pore volume remains uncertain.')['matches'][0]['status']=='pending','prefer unresolved longer form in context')
    for loc in ('Fig. 8(b), caption','Fig. 8(c), caption'):
        folder=tmp/('panel-'+loc[7])
        folder.mkdir()
        src=read(original/'materials/sources.json')
        item=next(x for x in src['sources'] if x['source_id']=='CF')
        for x in item['excerpts']:
            if x['excerpt_id']=='CF-3':x['locator']='图8(b) 中文图题'
            if x['excerpt_id']=='CF-4':x['locator']=loc
        save(folder/'sources.json',src)
        save(folder/'input.json',dict(mode='build',themes=['孔径分布'],source_index='sources.json'))
        run(folder/'input.json',folder/'out','panel check')
        expect(bool(read(folder/'out/terms.json')['terms'])==('(b)' in loc),'same versus adjacent panel '+loc)
    for k in ('quote','locator','term_id'):
        copy=tmp/('tamper-'+k)
        shutil.copytree(base,copy)
        ev=read(copy/'evidence.json')
        ev['evidence'][0][k]='altered'
        save(copy/'evidence.json',ev)
        snap=read(copy/'raw/snapshot.json')
        snap['evidence']=ev
        save(copy/'raw/snapshot.json',snap)
        try:validate(original/'cases/C03/input.json',copy)
        except ValueError:expect(True,'detect changed '+k+' and changed snapshot')
        else:raise RuntimeError(k)
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d:stress(Path(d))

