"""Run a synthetic example in a new, isolated directory. This is not a contest answer."""
from pathlib import Path
import json,subprocess,sys
script=Path(__file__).resolve().parents[1]/'scripts/research.py'
root=Path(sys.argv[1]).resolve()
root.mkdir(parents=True,exist_ok=False)
def write(path,v):
    p=root/path
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text((v if isinstance(v,str) else json.dumps(v,ensure_ascii=False,indent=2))+'\n',encoding='utf8')
def run(action):
    subprocess.run([sys.executable,'-X','utf8',str(script),action,'--root',str(root)],check=True)
write('input/task.md','Synthetic example. Does the insert raise output consistently? Use both local reports only. The contract lists required fields. Additional diagnostic fields are welcome.')
write('input/case.json',dict(case_id='synthetic-demo',records=[dict(id='X',file='x.txt'),dict(id='Y',file='y.txt')],
    output_contract=['case_id','status','main_result','evidence_matrix','uncertainty','changes']))
write('input/x.txt','Rig X. 20 C. insert 5 W vs control 4 W.\nCalibration current.')
write('input/y.txt','Rig Y. 20 C. insert 3 W vs control 4 W.\nMeter drift suspected.')
run('scan')
write('work/plan.json',dict(rules='Use both supplied paired readings at 20 C. Treat each rig as a unit.',
    stop='Read all reports, check dissent and missing calibration. No external inference.',
    questions=[dict(id='Q1',ask='Insert minus control output at 20 C?',find=['insert','control']),
               dict(id='Q2',after=['Q1'],ask='Could drift explain Q1 differences?',find=['drift|calibration'])]))
run('search')
def paired(unit,value,quote,bias):
    return dict(decision='include',unit=unit,why='paired at 20 C',quotes=[quote,bias],
        fact=dict(output_W=value,control_W=4,calibration=bias),
        compare=dict(left=value,right=4,unit='W',stratum='20 C',meaning='insert - control'))
write('work/notes.json',dict(rows={
    'X':paired('rig X',5,'insert 5 W vs control 4 W','Calibration current.'),
    'Y':paired('rig Y',3,'insert 3 W vs control 4 W','Meter drift suspected.')},
    claims=[dict(q='Q1',kind='fact',text='Rig X gained 1 W at 20 C.',refs=['X']),
            dict(q='Q1',kind='fact',text='Rig Y lost 1 W at 20 C.',refs=['Y']),
            dict(q='Q2',kind='inference',text='The positive finding is isolated and consistency remains unresolved.',refs=['X'],against=['Y'],limit='Only one reading per rig. Suspected drift cannot be quantified.')],
    conflicts=[dict(refs=['X','Y'],resolution='Opposite directions at 20 C. Removing Y for suspected drift leaves only X and no replication.')],
    gaps=[dict(q='Q2',refs=['Y'],gap='No calibrated repeat on Y in the two records.',test='Recalibrate and repeat under the same load.')],
    uncertainty=['No repeated trials or drift magnitude.'],changes=['Converted paired readings to signed differences.']))
run('build')
run('verify')
print(json.loads((root/'output/result.json').read_text(encoding='utf8'))['main_result'])
