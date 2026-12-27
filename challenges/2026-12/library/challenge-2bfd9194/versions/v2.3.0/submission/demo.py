"""Self-contained invented work order. Only run in a new folder."""
import sys
from pathlib import Path
from transfer import transfer, receive, finish
from vault import dump,hashfile,require


def example(root):
    src=root/'batch'
    root.mkdir(parents=True)
    src.mkdir()
    (src/'dir').mkdir()
    for name,content in [('sample','old export'),('backup','Run Q\nTemperature = 18 K\n'),('notes','B replaces A for storage only'),('A','shelf 1'),('B','shelf 2')]:
        (src/name).write_bytes(content.encode())
    pin=hashfile(src/'backup')
    (src/'catalog.csv').write_bytes(('id,raw,aka,expected\nT,sample,legacy,'+pin+'\n').encode())
    rules=dict(case_id='local-example',include=['.'],registered_only=True,auto_recover=True,
       tables=[dict(path='catalog.csv',map=dict(id='id',doc_id='id',path='raw',aliases='aka',expected_sha256='expected'))],
       controls=['A','B','notes'],handover='active',
       versions=[{'from':'A','to':'B','scope':'administrative','source':{'path':'notes','line':1,'quote':'B replaces A for storage only'}}],
       queries=[dict(scope='alias',query='legacy'),dict(scope='text',query='Temperature')])
    dump(root/'rules.json',rules)
    out=root/'send'
    p=transfer(src,out,rules,out/'before')
    require(hashfile(out/'active/sample')==pin and hashfile(out/'before/sample')==hashfile(src/'sample'),'wrong bytes')
    require(p['relations']['edges'][0]['status']=='documented','bad relation')
    hit=p['searches'][1]['hits'][0]
    require(hit['source']=='backup' and hit['evidence'][0]['line']==2,'bad citation')
    result=dict(case_id=rules['case_id'],status=p['report']['status'],answer=hit['evidence'][0]['quote'],evidence=hit)
    finish(dict(case_id=rules['case_id'],output_contract=['case_id','answer','evidence','status']),result,out/'result.json')
    q=receive(out/'shelf',p['report']['seal_sha256'],root/'recipient')
    require(q['searches']==p['searches'] and (root/'recipient/before/dir').is_dir(),'replay mismatch')
    print('Example verified:',len(p['inventory']),'source files;',result['answer'])


if __name__=='__main__':
    example(Path(sys.argv[1]))
