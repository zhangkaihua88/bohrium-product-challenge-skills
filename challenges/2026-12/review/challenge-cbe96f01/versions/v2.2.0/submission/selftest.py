"""Run local, network-free regression checks. No manuscript or answer generation."""
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory

here = Path(__file__).resolve().parent


def run(root):
    work, out = root/'w', root/'out'
    example = here/'example'
    original = example/'input'
    sample = example/'sample.json'
    draft = work/'draft.json'

    def call(action, source=original, failure=None, extra=()):
        cmd = [sys.executable,'-B','-X','utf8',str(here/'audit.py'),action,
               '-i',str(source),'-w',str(work),'-o',str(out),'--strict',*extra]
        r = subprocess.run(cmd, text=True, encoding='utf8',capture_output=True,timeout=30)
        if failure is None:
            assert r.returncode == 0, r.stdout+r.stderr
        else:
            assert r.returncode != 0 and failure in (r.stdout+r.stderr), r.stdout+r.stderr
        return r.stdout

    def save(p,x):
        p.write_text(json.dumps(x,ensure_ascii=False), encoding='utf8')

    call('index')
    raw = sample.read_text('utf8')
    draft.write_text(raw,encoding='utf8')
    call('finish',extra=['--record'])
    clean = (out/'result.json').read_bytes()
    assert json.loads(clean)['findings'][0]['evidence'][0].startswith('draft.txt L2')
    assert json.loads(clean)['findings'][0]['evidence'][2]=='records.txt L2 “干燥试样未纳入本试验。”'
    assert json.loads((out/'run.json').read_bytes())['bindings']==6
    fast=root/'fresh'
    fast.mkdir()
    (fast/'draft.json').write_text(raw.replace('{{D3.2|','{{records.txt|'),encoding='utf8')
    call('finish',extra=['-w',str(fast)])
    assert clean==(out/'result.json').read_bytes()
    for old,new,error in [
        ('{{D2.2}}','{{D2.2|提高了 80%}}','not verbatim'),
        ('{{D2.2}}','{{D9.500}}','unknown span'),
        ('demo-shale','other','case_id mismatch'),
        ('"impact":','"effect":','missing impact'),
        ('"sources":','"status":"ok","sources":','duplicate JSON field')
    ]:
        draft.write_text(raw.replace(old,new),encoding='utf8')
        call('finish',failure=error)
        assert clean==(out/'result.json').read_bytes()
    print('example, six bindings, five invalid drafts and rollback OK')
    src=root/'in'
    src.mkdir()
    save(src/'case.json',dict(case_id='x',output_contract=dict(type='object',
        required=['id','quote'],properties=dict(id=dict(type='string',pattern='^F[0-9]+$'),
        quote=dict(type='string',minLength=12)))))
    (src/'paper.txt').write_text('One panel was missing.\n\nTwo runs failed [2–4].\n',encoding='utf8')
    call('index',src)
    assert '[3] calls=D2.2' in (work/'links.txt').read_text('utf8')
    save(draft,dict(case_id='x',id='F1',quote='{{q:D2.1-2}}'))
    call('finish',src,'split at blank line')
    save(draft,dict(case_id='x',id='wrong',quote='made up'))
    msg=call('finish',src,'checks pending')
    assert all(w in msg for w in ('pattern mismatch','minLength','literal quote'))
    save(draft,dict(case_id='x',id='F1',quote='{{q:D2.2}}'))
    call('finish',src)
    (src/'paper.txt').write_text('Updated.',encoding='utf8')
    call('finish',src,'input/version changed')
    print('citation range, paragraph gap, literal quote, schema constraints and stale input OK')
    (src/'paper.txt').write_text('Unrelated preface. The switch did not reduce line noise. Next sentence.\n'
                                 'Noise fell by 6.2% in mode C only.\n'
                                 'A second switch was considered.',encoding='utf8')
    save(src/'case.json',dict(case_id='scope',output_contract=['case_id','evidence']))
    call('index',src)
    save(draft,dict(case_id='scope',evidence=['{{D2.1|reduce line noise}}','{{D2|6.2%}}','{{q:D2.2|6.2%}}']))
    call('finish',src)
    text=json.loads((out/'result.json').read_bytes())['evidence']
    assert text==['paper.txt L1 “The switch did not reduce line noise.”',
                  'paper.txt L2 “Noise fell by 6.2% in mode C only.”','6.2%']
    save(draft,dict(case_id='scope',evidence=['{{D2|switch}}']))
    call('finish',src,'2 rows')
    print('negation, trailing condition, exact substring and ambiguous search OK')


if __name__=='__main__':
    workspace = Path(sys.argv[1] if len(sys.argv)>1 else 'work')
    workspace.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=workspace) as d:
        run(Path(d))
