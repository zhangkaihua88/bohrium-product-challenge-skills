"""Fictional instrument run. Generate an editable brief, then correct one chart point."""
import sys, shutil
sys.dont_write_bytecode=True
from studio import *
from motif import fixture

def demo(dest):
    dest=Path(dest).resolve()
    root=dest/'input';work=dest/'work';out=dest/'output'
    need(not root.exists() or (dest/'sample.txt').is_file(),'choose an empty example directory')
    work.mkdir(parents=True,exist_ok=True)
    (dest/'sample.txt').write_text('Synthetic calibration example','utf8')
    fixture(root/'artifacts/target-template.pptx',mark='SENSOR LAB')
    case={'case_id':'SENSOR-DEMO','output_contract':BASIC}
    order={'slide_count':2,'total_seconds':65,'audience':'instrumentation group','mode':'generate'}
    dump(root/'case.json',case)
    dump(root/'artifacts/slide-workorder.json',order)
    material=dict(question='Do the two sensors report the same lag?',design='One pulse per sensor in a controlled tank.',initial='Preliminary Fig. 1. Lag (s), East 2.30 and West 2.55.',limit='No repeat trials or drift estimates.')
    dump(root/'material.json',material)
    initial=dict(mode='generate',audience=order['audience'],count=2,total_seconds=65,pages=[
        dict(layout=1,role='question',claim='Compare two sensor lags',title='Do both sensors report the same lag?',body='A controlled tank test',seconds=20,notes='Each sensor recorded one pulse. We will compare the measured response times.',cite=['m#/question','m#/design']),
        dict(layout=2,role='finding',claim='The west reading exceeded the east reading',title='The west sensor took 0.25 s longer',chart={'rows':[['Sensor','Lag (s)'],['East','2.30'],['West','2.55']],'format':'0.00','source':'Fig. 1, tank trial'},caption='Fig. 1. Each sensor recorded one pulse.',seconds=45,notes='The first record gives a difference of 0.25 seconds, with no repeat measurement.',cite=['m#/initial','m#/design','m#/limit'],derivation='2.55 s − 2.30 s = 0.25 s')])
    dump(work/'plan.json',initial)
    build(root,work,out,case,order)
    original=root/'artifacts/starting-deck.pptx'
    shutil.copyfile(out/'presentation.pptx',original)
    material['final']='Final Fig. 1. Lag (s), East 2.30 and West 2.45. Supersedes the preliminary transcription.'
    dump(root/'material.json',material)
    order.update(mode='edit',protected_slides=[1],editable_slides=[2],task='Correct only the result slide using final measurements.')
    dump(root/'artifacts/slide-workorder.json',order)
    changes=[dict(role='question',claim='Compare the sensor lags',seconds=20,cite=['m#/question','m#/design']),
        dict(role='finding',title='The west sensor took 0.15 s longer',points={'West':'2.45'},seconds=45,
            why='Use the corrected record in the original chart.',notes='Read the two times in seconds. The corrected west measurement is 2.45 s. It exceeds the east reading by 0.15 s. One pulse per sensor cannot establish repeatability.',
            cite=['m#/design','m#/initial','m#/final','m#/limit'],derivation='2.45 s − 2.30 s = 0.15 s',uncertainty='No repeat measurements.')]
    dump(work/'plan.json',changes)
    dump(work/'scaffold.json',outline({'starting-deck':Deck(original).info(),'target-template':Deck(root/'artifacts/target-template.pptx').info()},case,order))
    result=build(root,work,out,case,order)
    deck=Deck(out/'presentation.pptx')
    assert len(deck.pages)==2 and all(deck.notes(p) for p in deck.pages)
    assert len(result['compliance_checks']['preserved'])==1
    change=result['change_log'][1]['data_edits'][0]
    assert (change['before'],change['after'],change['cell'])==('2.55','2.45','B3')
    assert set(Deck(original).data)==set(deck.data)
    print('Native point, original frame, worksheet and locked slide checked. See',out)
if __name__=='__main__':demo(sys.argv[1] if len(sys.argv)>1 else 'work/demo')
