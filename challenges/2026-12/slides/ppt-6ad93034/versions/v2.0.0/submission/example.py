"""Build and test an original, fictional presentation. Never read the competition input."""
import sys
sys.dont_write_bytecode=True
from studio import *
from motif import fixture
import csv

def demo(dest):
    dest=Path(dest).resolve();root=dest/'input';work=dest/'work';out=dest/'output'
    need(not root.exists() or (dest/'sample.txt').is_file(),'choose an empty example destination')
    work.mkdir(parents=True,exist_ok=True)
    (dest/'sample.txt').write_text('Fictional example for Research Slide Studio','utf8')
    fixture(root/'artifacts/target-template.pptx')
    case={'case_id':'SAMPLE-TIDE','output_contract':BASIC}
    order={'slide_count':3,'total_seconds':90,'mode':'generate'}
    dump(root/'case.json',case)
    dump(root/'artifacts/slide-workorder.json',order)
    dump(root/'material.json',dict(question='Does the sensor lag differ across runs?',design='Controlled tank. One timed pulse in each run.',observed='Table 1. Pulse lag (s): East 2.30, West 2.55.',limit='No replicates or drift estimates. Repeat with sensors exchanged.'))
    rows=[['Run','Pulse lag (s)'],['East','2.30'],['West','2.55']]
    with (root/'timing.csv').open('w',encoding='utf-8',newline='') as f:csv.writer(f).writerows(rows)
    plan=dict(mode='generate',audience='engineering lab',count=3,total_seconds=90,pages=[
        dict(layout=1,role='question',claim='Compare sensor lag',title='How long did each sensor take to respond?',body='A paired tank demonstration',seconds=20,notes='We timed one pulse per run in a controlled tank. We will compare the two recorded lags.',cite=['m#/question','m#/design']),
        dict(layout=2,role='result',claim='The west run had a longer lag',title='The west run recorded a longer lag',table='timing.csv',caption='Table 1. Pulse tests in a controlled tank.',body=['A difference of 0.25 s','One pulse per run leaves repeatability unknown.'],derivation='2.55 s - 2.30 s = 0.25 s',seconds=40,notes='Compare both times in seconds. Could we expect the same difference after swapping sensors?',cite=['m#/observed','m#/design','m#/limit']),
        dict(layout=2,role='limits',claim='Drift remains unknown',title='One pulse cannot establish repeatability',body=['Neither run included a repeat measurement.','A repeat test could exchange the sensors to check for drift.'],seconds=30,notes='We need repeat measurements before treating either lag as typical.',cite=['m#/limit'],uncertainty='No drift estimate')])
    dump(work/'plan.json',plan)
    result=build(root,work,out,case,order)
    d=Deck(out/'presentation.pptx')
    assert len(d.pages)==3 and all(d.notes(f) for f in d.pages)
    page=d.info()['slides'][1]
    assert page['shapes'][1]['rows']==rows
    assert any('0.25 s' in x['text'].replace('\u00a0',' ') for x in page['shapes'] if x['type']=='sp')
    assert [s['at'] for s in result['content_map'][1]['sources'] if s['at'].startswith('timing.csv')]==['timing.csv#L1','timing.csv#L2','timing.csv#L3']
    for key,val in [('count',4),('total_seconds',85)]:
        try:constraints({**plan,key:val},order)
        except ValueError:pass
        else:raise RuntimeError(key+' not checked')
    src=index(root)[0]
    aliases=[{'cite':['m#/observed']},{'cite':['material.json#/observed']}]
    warnings=[]
    refs=evidence({'pages':aliases},src,warnings)
    assert refs[0]==refs[1] and not warnings
    check=quantitative({'table':[['Run','lag'],['East','2.03']],'cite':['material.json#/observed']},src)
    assert check['data_without_literal_match']==['2.03']
    print('Three slides and native notes, table values, two rejection cases, equivalent source pointers and a transposed figure checked.')
    return result
if __name__=='__main__':demo(sys.argv[1] if len(sys.argv)>1 else 'work/example')
