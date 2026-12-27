"""Synthetic fixture, executable usage example and regressions. Only writes in NEW_ROOT."""
import json
from pathlib import Path
import shutil
import sys

import library
from vault import dump, read, hashfile, require, check, restore
from handoff import make


def reject(label, fn):
    try:
        fn()
    except (ValueError, OSError, KeyError) as e:
        print('rejected',label,str(e)[:120])
    else:
        raise AssertionError(label)


def run(out):
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    src,store = out/'inbox', out/'shelf'
    (src/'empty').mkdir(parents=True)
    note = 'Register R2 replaces R1 in the local inventory. No claim of publisher revision.'
    content = 'Title: Synthetic sensor log\nA ceramic probe was calibrated at 21 C.\n'
    files = {'A/记录.txt':content,'备份/并非新版.txt':content,'B/记录.txt':'Silica gel mass: 8 g.\n',
             'admin/R1.md':'old shelf number 103\n','admin/R2.md':'new shelf number 203\n',
             'admin/notice.txt':note+'\n',
             'metadata.csv':'record,path,series,subject,alias\nM1,A/记录.txt,S1,calibration,alpha|白盒\n'
                            'M2,B/记录.txt,S2,mass,bravo\n'}
    for path,body in files.items():
        p = src/path
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(body.encode())
    case = dict(case_id='synthetic-sensor',output_contract={
        'type':'object','required':['case_id','status','records','answers','sources','limits'],
        'properties':{'case_id':{'type':'string'},'status':{'enum':['complete','partial']},
                      'records':{'type':'array'},'answers':{'type':'array','minItems':1,'items':{
                          'type':'object','required':['qid','answer','evidence']}},
                      'sources':{'type':'array'},'limits':{'type':'array'}}})
    dump(out/'case.json',case)
    proof = dict(id='M1',page=1,line=2,quote='A ceramic probe was calibrated at 21 C.')
    recipe = dict(case_id=case['case_id'],include=['.'],controls=['metadata.csv','admin/notice.txt'],
                  tables=[dict(path='metadata.csv',map=dict(id='record',path='path',doc_id='series',aliases='alias'),
                               fields=dict(topic='subject'))],
                  records=[dict(id='M1',path='A/记录.txt',role='primary',target='S1/raw.txt'),
                           dict(id='M2',path='B/记录.txt',role='primary'),
                           dict(path='备份/并非新版.txt',role='backup',doc_id='S1'),
                           dict(path='missing/sensor.txt',id='rescued',role='alias',doc_id='S1',
                                expected_sha256=hashfile(src/'A/记录.txt'),recover_from='备份/并非新版.txt',
                                target='S1/returned.txt',source='demo known hash for recovery exercise'),
                           dict(path='admin/R1.md',role='administrative',id='R1',doc_id='register'),
                           dict(path='admin/R2.md',role='administrative',id='R2',doc_id='register')],
                  versions=[{'from':'R1','to':'R2','scope':'administrative',
                             'source':dict(path='admin/notice.txt',line=1,quote=note)}],
                  queries=[dict(id='a',query='白盒',scope='alias'),dict(id='b',terms=['probe','21 C'],mode='all',
                           scope='text',roles=['primary']),dict(id='c',query='8 g',scope='text'),
                           dict(id='d',query='quantum flux',scope='text')])
    dump(out/'recipe.json',recipe)
    summary = library.build(src,recipe,store)
    require(summary['files']==7 and summary['unique_contents']==6 and not summary['issues'],summary)
    q = read(store/'searches.json')
    require([s['documents'] for s in q]==[['S1'],['S1'],['S2'],[]],'search recall')
    require(not any(s['path_baseline'] for s in q),'path comparison')
    manifest = read(store/'manifest.json')
    require(len(manifest['different_bytes_same_name'])==len(manifest['equal_bytes'])==1,'groups')
    require(read(store/'relations.json')['edges'][0]['status']=='documented','edge')
    require((store/'data/S1/returned.txt').read_bytes()==content.encode(),'recovery')
    report = library.audit(store,out/'rebuilt.json')
    dump(out/'audit.json',report)
    back = restore(store,out/'restored')
    dump(out/'restore.json',back)
    require(back['counts']==7 and (out/'restored/empty').is_dir(),'lost tree')
    for path in files:
        require((out/'restored'/path).read_bytes()==(src/path).read_bytes(),path)
    spec = dict(evidence=[proof],result={
        'status':'complete','records':{'$use':['records']},
        'answers':[dict(qid='Q1',answer='21 C',evidence={'$use':['evidence',0]})],
        'sources':{'$use':['evidence']},'limits':['Synthetic demonstration. No publisher revision inferred.']},
        coverage=[dict(field='answers',id='qid',expected=['Q1']),dict(field='$searches',id='id',expected=list('abcd'))],
        artifacts=['shelf/data/S1/returned.txt','shelf/index.json','audit.json','restore.json'])
    dump(out/'bindings.json',spec)
    receipt = make(case,store,spec,out/'result.json')
    dump(out/'checks.json',receipt)
    print('Synthetic example',summary['files'],'files',summary['unique_contents'],'contents',
          back['counts'],'restored; document hits', [s['documents'] for s in q])
    reject('existing restore target',lambda:restore(store,out/'restored'))
    reject('existing result',lambda:make(case,store,spec,out/'result.json'))
    reject('absent contract fields',lambda:make(case,store,dict(spec,result={}),out/'reject.json'))
    reject('wrong evidence',lambda:make(case,store,dict(spec,evidence=[dict(proof,line=1)]),out/'reject.json'))
    reject('wrong IDs',lambda:make(case,store,dict(spec,coverage=[dict(field='answers',id='qid',expected=['Q2'])]),out/'reject.json'))
    bad = dict(recipe,records=[dict(path='A/记录.txt',target='../escape')])
    reject('path violation',lambda:library.build(src,bad,out/'escape'))
    damaged = out/'test-damage'
    shutil.copytree(store,damaged)
    (damaged/'index.json').unlink()
    reject('lost index',lambda:check(damaged))
    library.recover_index(damaged,out/'recovered-index.json')
    require((out/'recovered-index.json').read_bytes()==(store/'index.json').read_bytes(),'index loss')
    (damaged/'data/S1/raw.txt').write_bytes(b'altered')
    reject('source drift',lambda:library.recover_index(damaged,out/'bad-index.json'))
    require(hashfile(out/'result.json')==receipt['sha256'],'prior result unexpectedly changed')
    # Check the Agent-facing API on the same data and verify no-evidence sentinels.
    from transfer import transfer, answer, finish
    export = out/'delivery'
    packet = transfer(src,export,recipe,export/'original',{'rescued':'verified/copy.txt'})
    require((export/'verified/copy.txt').read_bytes()==content.encode(),'copy missing')
    require(all((export/r['target']).is_file() for r in packet['inventory']),'relative targets')
    q1 = answer(packet,'Q1','21 C','M1',1,2,proof['quote'])
    val = read(out/'result.json')
    val['answers'].append(dict(qid='Q2',answer='unknown',evidence=None))
    val['answers'][0]['evidence'] = q1
    cov = [('answers','qid',['Q1','Q2'])]
    missing = [('answers','qid','Q2',dict(answer='unknown',evidence=None))]
    finish(case,val,export/'result.json',coverage=cov,missing=missing)
    val['answers'][1]['evidence'] = 'no data'
    reject('incorrect null convention',lambda:finish(case,val,export/'rejected.json',coverage=cov,missing=missing))
    print('PASS; example files in',out)


if __name__=='__main__':
    run(Path(sys.argv[1]))
