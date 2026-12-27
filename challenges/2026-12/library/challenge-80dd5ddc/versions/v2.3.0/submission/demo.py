"""Offline, synthetic example. Use a fresh directory."""
import sys
from pathlib import Path
from kb import build, dump, read, registry, replay, write

def demo(folder):
    src,out=folder/'records',folder/'delivery'
    src.mkdir(parents=True)
    write(src/'key.txt','Ivory is sample PR91.\n')
    write(src/'runs.tsv','sample\trun\nPR91\tZX34\n')
    write(src/'data/a.csv','run,loss_dB\nZX34,6.2\n')
    write(src/'data/b.csv','run,loss_dB\nZX34,5.1\n')
    write(src/'register.csv','path,version,status,valid_from,valid_to\ndata/a.csv,R1,obsolete,2025-01-01,2025-02-28\ndata/b.csv,R2,current,2025-03-01,2025-12-31\n')
    write(src/'settings.bak','angle 42')
    q='Ivory 2025-02-20'
    case={'case_id':'example','questions':[{'qid':'A','question':q}]}
    write(folder/'case.json',dump(case))
    policy={'restore':{'recovered/settings.txt':'settings.bak'}}
    registry(src,'register.csv',policy)
    b=build(src,out,policy)
    leads=b.search('A',q)['linked']
    chain=next(r['chain'] for r in leads if r.get('window')=='inside')
    assert len(chain)==3
    m=b.measure({'files':'data/*.csv','field':'loss_dB','where':{'run':'ZX34'},'as_of':'2025-02-20'})
    assert m['value']=='6.2'
    row=lambda path,line:next(x['n'] for x in b.rows if x['path']==path and x['loc']==line)
    result={'case_id':'example','status':'complete','answers':[{'qid':'A',
      'answer':'Ivory 对应 PR91 [1]，该样品测量编号为 ZX34 [2]。2 月 20 日适用 R1 [3]，损耗为 '+m['value']+' dB [4–5]。',
      'evidence':b.refs(*chain[:2],row('register.csv','L2'))+m['evidence']}]}
    b.publish(result,case)
    replay(src,out,case)
    assert read(out/'result.json')==result

if __name__=='__main__':
    demo(Path(sys.argv[1]))
