"""Small synthetic handover demonstration. Choose a fresh folder."""
from pathlib import Path
from kb import Book, build, read, replay, write


def demo(folder):
    src,out=folder/'records',folder/'delivery'
    src.mkdir(parents=True)
    text='# Polarimeter note\nAt 18 °C the birefrin-\ngence signal was 0.72 mV.\n'
    write(src/'note.md',text)
    write(src/'copy.md',text)
    write(src/'old.txt','At 18 °C the signal was 0.68 mV.\n')
    write(src/'change.txt','Sheet B replaces sheet A after recalibration.\n')
    write(src/'closed.txt','unavailable record\n')
    policy={'prefer':['note.md'],'deny':['closed.txt'],
            'meta':{'note.md':{'version':'B'},'old.txt':{'version':'A'}},
            'restore':{'restored/reference.md':'note.md'}}
    b=build(src,out,policy)
    assert b.by_path['copy.md']['canonical']=='note.md'
    assert 'sha256' not in b.by_path['closed.txt']
    r=b.search('temperature','signal 18 mV')
    assert {'note.md','old.txt'} <= {b.row(h['n'])['path'] for h in r['top']}
    gap=b.search('split','birefringence')['top'][0]['parts']
    assert len(gap)==2 and all('birefringence' not in b.row(n)['text'] for n in gap)
    assert b.search('duration','durability weeks')['body_hits']==0
    where={x['path']:x['n'] for x in b.rows}
    result={'case_id':'synthetic','status':'partial','answers':[
        {'id':'temperature','answer':'18 °C 时 B 表为 0.72 mV，重校后取代 A 表的 0.68 mV。',
         'evidence':b.refs(*gap,where['change.txt'],where['old.txt'])},
        {'id':'duration','answer':'可读材料不能说明数周稳定性，需获准的纵向记录。','evidence':[]}]}
    report=b.publish(result)
    assert report['checked_citations']==4
    log=(out/'kb/search.jsonl').read_bytes()
    assert b.search('followup','signal',only='*.md',show=False)['body_hits']==1
    assert (out/'kb/search.jsonl').read_bytes()==log
    clean=(out/'result.json').read_bytes()
    result['answers'][0]['evidence'][1]['quote']='0.73 mV'
    try:
        b.publish(result)
    except ValueError:
        assert (out/'result.json').read_bytes()==clean
    else:
        raise AssertionError('false quotation accepted')
    replay(src,out)
    print('PASS: cross-line word, 4 anchors, duplicate, denial, recovery, refusal, forged quote')


def tables(folder):
    src,out=folder/'tables',folder/'report'
    write(src/'current.csv','sample,film,signal_mV\nX9,green,8.4\nX90,red,2.0\nX9,red,6.4\n')
    write(src/'mirror.csv',(src/'current.csv').read_text('utf8'))
    write(src/'past.csv','sample,film,signal_mV\nX9,red,5.5\n')
    write(src/'second.csv','sample,film,signal_mV\nX9,red,6.7\n')
    write(src/'bibliography.txt','X9 red signal current reading in mV, citation list.\n')
    b=build(src,out,{'prefer':['current.csv'],'meta':{
        'current.csv':{'version':'3','status':'current'},'past.csv':{'version':'2','status':'obsolete'},
        'second.csv':{'version':'independent','status':'signed'},'bibliography.txt':{'role':'bibliography'}}})
    q='X9 red signal current'
    case={'case_id':'example','questions':[{'qid':'x','question':q}]}
    r=b.search('x',q)
    assert b.row(r['top'][0]['n'])['text']=='X9,red,6.4'
    spec={'files':['current.csv','mirror.csv','past.csv'],'field':'signal_mV','where':{'sample':'X9','film':'red'}}
    good=b.measure(spec)
    assert good['value']=='6.4' and good['matched_rows']==1
    assert b.measure(dict(spec,mode='history'))['value']=='5.5'
    joint=b.measure(dict(spec,files='*.csv'))
    assert joint['state']=='conflict' and joint['value'] is None
    assert b.measure(dict(spec,where={'sample':'X900'}))['state']=='no_matching_value'
    result={'case_id':'example','status':'partial','answers':[{
        'qid':'x','answer':'当前表 6.4 mV，另一签字表 6.7 mV，冲突待核。','measure':joint}]}
    b.publish(result,case)
    before=(out/'result.json').read_bytes()
    stale=b.measure(dict(spec,mode='history'))
    try:
        b.publish({'case_id':'example','answers':[{'qid':'x','answer':'Current 5.5 mV','evidence':stale['evidence']}]},case)
    except ValueError:
        assert (out/'result.json').read_bytes()==before
    else:
        raise AssertionError('obsolete source accepted')
    replay(src,out,case)
    print('PASS: exact row and header, alias, historical lookup, conflicting values, no match, stale-only rejection')


if __name__=='__main__':
    import sys
    demo(Path(sys.argv[1]))
    tables(Path(sys.argv[1]))
