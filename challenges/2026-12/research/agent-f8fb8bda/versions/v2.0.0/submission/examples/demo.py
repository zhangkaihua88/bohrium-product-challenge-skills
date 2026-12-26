"""Small invented readings for exercising the full offline workflow in a new directory."""
import json
import subprocess
import sys
from pathlib import Path

tool = Path(__file__).resolve().parents[1] / 'scripts/research.py'
root = Path(sys.argv[1]).resolve()
root.mkdir(parents=True, exist_ok=False)


def write(name, value):
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2), encoding='utf8')


def run(action):
    subprocess.run([sys.executable, '-B', '-X', 'utf8', str(tool), action, '--root', str(root)], check=True)


write('input/task.md', 'Does an insert consistently raise output at 20 C? Plan a confirmation with 16 rig-hours including 4 h setup. Each complete pair takes 2 h per condition. Local records only.')
write('input/case.json', dict(case_id='invented-rigs', records=[
    dict(record_id='R1', source_id='N'), dict(record_id='R2', source_id='S'), dict(record_id='R3', source_id='N')],
    output_contract=['case_id', 'main_result', 'evidence_matrix', 'findings', 'proposal', 'uncertainty', 'status', 'changes']))
write('input/sources.json', {'S': 'Rig S. 20 C. insert 3 W vs control 4 W.\nMeter drift suspected.',
                             'N': 'Rig N. 20 C. insert 5 W vs control 4 W.\nCalibration current.'})
run('scan')
write('work/plan.json', dict(rules='Local paired rig readings only at 20 C. One entry per test; flag meter bias.',
    stop='Exhaust all entries including misses; flag missing drift estimates after the bias search.',
    questions=[dict(id='Q1', ask='Is insert minus control positive in each rig at 20 C?', find=['insert', 'control']),
               dict(id='Q2', ask='Does the Q1 sign depend on meter quality?', after=['Q1'], find=['drift|calibration'])]))
run('search')


def pair(unit, value, status):
    return dict(decision='include', why='paired at 20 C', unit=unit, quotes=[1, 2],
                fact=dict(insert_W=value, control_W=4, calibration=status),
                compare=dict(left=value, right=4, unit='W', stratum='20 C', meaning='insert minus control'))


write('work/notes.json', dict(
    answer='Do not assume a consistent gain. Rig N gained 1 W [R1], S lost 1 W [R2]. Verify meter bias before scaling.',
    rows={'R1': pair('N', 5, 'current'), 'R2': pair('S', 3, 'suspect'),
          'R3': dict(decision='duplicate', why='same source N and reading', of='R1')},
    claims=[dict(q='Q1', kind='fact', refs=['R1'], against=['R2'], spans={'R1': 1, 'R2': 1},
                 text='The gain in N reverses in S. Insert readings differ by 2 W across rigs.',
                 difference=dict(left=['R1', 1, 5], right=['R2', 1, 3], meaning='insert in N minus insert in S', unit='W')),
            dict(q='Q2', kind='inference', refs=['R1'], against=['R2'], text='A robust gain cannot be inferred.',
                 limit='Each rig has one comparison. Drift in S is possible but unquantified.')],
    conflicts=[dict(q='Q1', refs=['R1','R2'], resolution='Opposite directions at 20 C. Excluding S leaves one positive rig without replication.')],
    gaps=[dict(q='Q2', refs=['R2'], spans={'R2': 2}, gap='Drift magnitude absent in these reports.', test='Calibrate and repeat at the same load.')],
    proposal=dict(design='Proposed only. Randomize order in new rigs, record paired changes at 20 C. Hold if signs diverge again.',
                  budgets=[dict(scenario='base', unit='paired rig', target=3,
                                resources=[dict(name='rig hours', available=16, fixed=4, per_unit=[2,2])])]),
    uncertainty=['No variability estimates or drift magnitude.'], changes=['Paired readings converted to signed differences; repeated export linked.']))
run('finish')
result = json.loads((root / 'output/result.json').read_text(encoding='utf8'))
assert result['status']=='complete'
assert result['proposal']['budgets'][0]['max_complete_units']==3
assert result['findings'][0]['difference']['delta']==2
assert result['screening']['readable_sources']==2
assert result['sensitivity'][0]['after_omission']=={'N':['-'], 'S':['+']}
print(result['main_result'])
