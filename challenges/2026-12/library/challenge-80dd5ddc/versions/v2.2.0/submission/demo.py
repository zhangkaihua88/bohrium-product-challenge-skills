"""Run with python -B -X utf8 skill/demo.py work/fresh-example."""
import sys
from pathlib import Path
from kb import main, read, write, dump, replay, sha


def run(folder):
    src,out=folder/'records',folder/'delivery'
    src.mkdir(parents=True)
    table='|sample|film|signal_mV|\n|---|---|---|\n|X90|red|2|\n|X9|red|6.4|\n'
    write(src/'a.md',table)
    write(src/'copy.md',table)
    write(src/'b.csv','sample,film,signal_mV,note\nX9,red,6.7,"second\nreadout"\n')
    write(src/'closed.txt','unavailable')
    write(src/'cal.bak','settings saved\n')
    write(src/'note.txt','A replaces the old scale.\n')
    case={'case_id':'demo','questions':[{'qid':n,'question':q} for n,q in
          [('A','X9 red signal from A'),('B','X9 red signal combined'),('C','stable after weeks?')]]}
    pick={'files':['a.md','copy.md'],'field':'signal_mV','where':{'sample':'X9','film':'red'}}
    draft={'case_id':'demo','status':'partial','answers':[
        {'qid':'A','$read':pick},
        {'qid':'B','$read':dict(pick,files=['a.md','b.csv'])},
        {'qid':'C','answer':'获准的短期读数不能证明数周稳定性。','limits':'需纵向记录。','evidence':[]}],
        'changes':{'$refs':['note.txt#L1']}}
    write(folder/'draft.json',dump(draft))
    write(folder/'case.json',dump(case))
    sys.argv=['kb.py','batch',str(src),str(out),'--case',str(folder/'case.json'),
              '--draft',str(folder/'draft.json'),'--deny','closed.txt','--prefer','a.md',
              '--restore','restored/config.txt=cal.bak']
    main()
    r=read(out/'result.json')
    assert '6.4' in r['answers'][0]['answer'] and len(r['answers'][0]['evidence'])==2
    assert '6.7' in r['answers'][1]['answer'] and len(r['answers'][1]['evidence'])==5
    assert sha((out/'restored/config.txt').read_bytes())==sha((src/'cal.bak').read_bytes())
    replay(src,out,case)
    print('PASS: records, aliases, conflict, recovery and replay')


if __name__=='__main__':
    run(Path(sys.argv[1]))
