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
        ('calibration','ISO','ISO-3','The test balance was kept at constant temperature.','L60'),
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
    history=read(base/'changes.json')['old_evidence_checks']
    expect(any(x['state']=='matched' and x['assessment']=='other_domain' for x in history),'same words, different discipline')
    expect(any(x['state']=='matched' and x['assessment']=='wrong_basis' for x in history),'same words, wrong denominator')
    expect(any(x['state']=='unmatched' and x['resolved_id']=='L50' for x in history),'retain mismatched historical location after merge')
    rows=read(base/'evidence.json')['evidence']
    expect([x['excerpt_id'] for x in rows if x['term_id']=='L30' and x['support_type']=='definition']==['WRI-1'],'pore volume distinguished from its mass-specific form')
    result=lookup(base,'porosity')
    expect(not result['matches'] and result['corrections'][0]['now']=='pore volume','retired translation is never a synonym')
    revised=tmp/'new-work'
    shutil.copytree(d,revised)
    changed=read(revised/'materials/sources.json')
    item=next(x for x in changed['sources'] if x['source_id']=='S05806')
    item.update(doi='',work_id='revision-fixture',url='urn:revision-fixture',citation='Synthetic metadata change')
    save(revised/'materials/sources.json',changed)
    run(revised/'cases/C03/input.json',tmp/'new-version','test only')
    updates=read(tmp/'new-version/changes.json')['changes']
    expect([c['term_id'] for c in updates]==['L40'] and updates[0]['evidence_delta']['removed'] and updates[0]['evidence_delta']['added'],'only the citation-dependent term changes')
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

    after=lookup(out,'porosity')
    target={x['evidence_id'] for x in after['evidence']}
    expect(after['corrections'][0]['now']=='pore volume' and set(after['corrections'][0]['evidence_ids'])<=target,'old correction survives repeat')
    report=lookup(out,'孔容（porosity）为 0.46 cm³/g。\n比表面积（specific surface area）为 37 cm³/g。\n孔容下降了 4%。\n工作孔容。')
    expect([(r['line'],r['column'],r['term_id'],r['code']) for r in report['notices']]==[(1,1,'L30','mapping'),(2,1,'L40','area_basis'),(4,1,'N9','pending')],'line and column, bilingual, unit, relative change, pending')
    expect(not lookup(out,'孔隙率（porosity）为 40%，孔容 0.80 cm³/g，比表面积 95 m²/g。')['notices'],'ordinary units are not flagged')
    spec=dict(case_id='delta',mode='maintain',previous_output='next',change_requests='requests.json',source_delta='delta.json')
    save(tmp/'input.json',spec);save(tmp/'requests.json',dict(requests=[]))
    save(tmp/'delta.json',dict(sources=[dict(source_id='S05806',quote_allowed=False)]))
    masked=tmp/'masked'
    run(tmp/'input.json',masked,'test')
    detail=read(masked/'changes.json')
    expect([r['term_id'] for r in detail['changes']]==['L40'] and {x['term_id'] for x in read(masked/'pending.json')['terms']}=={'L40','N9'},'one permission change, only affected term leaves working set')
    phrase=next(x['quote'] for x in rows if x['source_id']=='S05806')
    expect(not any(phrase in p.read_text('utf8') for p in masked.rglob('*') if p.is_file()),'withdrawn quotation absent throughout new output')
    spec['previous_output']='masked';save(tmp/'input.json',spec)
    save(tmp/'delta.json',dict(sources=[]))
    step=tmp/'still-masked'
    run(tmp/'input.json',step,'test')
    expect(not any(phrase in p.read_text('utf8') for p in step.rglob('*') if p.is_file()) and not read(step/'changes.json')['changes'],'empty delta cannot restore discarded content')
    spec['previous_output']='still-masked';save(tmp/'input.json',spec)
    save(tmp/'delta.json',dict(sources=[s for s in read(original/'materials/sources.json')['sources'] if s['source_id']=='S05806']))
    restored=tmp/'restored'
    run(tmp/'input.json',restored,'test')
    index=lambda p:{t['term_id']:t for t in read(p/'terms.json')['terms']}
    expect(index(restored)==index(base) and [r['term_id'] for r in read(restored/'changes.json')['changes']]==['L40'],'restore by supplying a new approved card and keep IDs')

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d:stress(Path(d))

