"""Small deterministic synthetic examples. Offline standard library only."""
from __future__ import annotations
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import argparse, math, json
from records import dump, summary, grid, book, num, table, column, ci
from curves import metrics, load_trace, join, screen
from sheets import compare, series, profile
from splits import paired, classification, experiment
from contrast import sensor,paired_table
from links import classify_event,index_events,coverage

def check_all(work):
    count=0
    def verify(value):
        nonlocal count
        assert value,'failed check '+str(count+1)
        count+=1
    def invalid(fn):
        try: fn()
        except (ValueError,KeyError): verify(True)
        else: raise AssertionError('accepted invalid data')
    work=Path(work)
    work.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=work) as tmp:
        t=Path(tmp)
        f=t/'run.tsv'
        f.write_text('mm\tmN\n0\t100\n1\t2100\n2\t4100\n3\t3100\n','utf8')
        v=load_trace(f,1,2,2,unit_row=1,yunits={'mN':.001},mode='x',window=[0,2],zero='first')
        verify(math.isclose(v['K'],2) and math.isclose(v['P'],4))
        verify(math.isclose(v['W_peak'],4) and math.isclose(v['W_all'],7.5) and v['peak_line']==4)
        invalid(lambda:load_trace(f,unit_row=1,yunits={'N':1}))
        f.write_text('mm;y\n0;0\n1;>10\n2;12\n3;9\n','utf8')
        bad=load_trace(f,start=2)
        verify('hold' in bad['flags'] and bad['limit_markers']==[3] and 'K' not in bad)
        m=metrics([0,1,2,1],[0,-3,-3,-2],[6,7,8,9],sign=-1)
        verify(m['peak_line']==7 and set(m['flags'])=={'tied_max','x_reversal'})
        verify(metrics([0,1,2],[0,2,4],[3,4,5],window=[5,6])['K'] is None)
        links=join([('id/1.txt',{}),('id/10.txt',{}),('id/02.txt',{})],[{'join':'1.txt'},{'join':'2.txt'},{'join':'10.txt'},{'join':'10.txt'}])
        verify([r['link'] for r in links]==['matched','ambiguous','file_only','registry_only'])
        def probe(vals):
            return screen([dict(file=str(i),link='matched',a=a) for i,a in enumerate(vals)],[],'a')[0]
        verify(probe([1,2,3,4,20])['candidates']==['4'])
        verify(probe([1,1,1,1,20])['rule']=='review only' and probe([1,2,3,20])['rule']=='review only')
        sh=dict(name='Signal',state='visible',merged=[],hidden_rows=[],cells=[[1,1,'s',None,''],[1,2,'mV',None,''],[2,1,0,None,''],[2,2,3,None,''],[3,1,1,None,''],[3,2,6,None,''],[4,1,2,None,''],[4,2,None,'=B3*2',''],[5,1,3,None,''],[5,2,18,None,'']])
        s=series(sh,'A','B',2,5,'s','mV',step_cut=2)
        verify(s['n']==3 and s['change']==15 and len(s['all_steps'])==1 and s['exceeds_step'][0]['dy']==3)
        verify(profile(sh)['no_cache']==['B4'])
        verify(compare(sh,'B3',.006,'demo p1','mV','V',0)['status']=='units_unresolved')
        verify(compare(sh,'B3',.006,'demo p1','mV','V',0,factor=.001)['status']=='within')
        verify(compare(sh,'B4',.006,'demo p1','mV','V',0)['status']=='non_numeric_or_missing')
        verify(num('>1') is None and num('NaN') is None and num('−1,2',',')==-1.2 and ci(column(705))==705)
        pairs=paired([dict(split=i,method=m,value=x) for i,d in enumerate([1,1,1,1,-5]) for m,x in [('u',10),('v',10+d)]])
        verify(pairs['summary']['B_minus_A']['mean']==-.2 and pairs['paired'][4]['flips_sign'])
        verify(math.isclose(sum(pairs['descriptive_SS'].values()),sum((v-9.9)**2 for v in [10]*5+[11]*4+[5])))
        invalid(lambda:paired([dict(split=0,method='u',value=1)]*2,['u','v']))
        class Constant:
            def __init__(self,answer): self.answer=answer
            def fit(self,x,y): self.ready=True
            def predict(self,x): return [self.answer for _ in x] if self.ready else []
            def __repr__(self): return 'Constant('+str(self.answer)+')'
        fs={'u':lambda:Constant(0),'v':lambda:Constant(1)}
        preds=experiment([[0],[1],[2],[3]],[0,1,1,0],[(0,[0,1],[2,3]),(1,[0,3],[1,2])],fs,t)
        verify(preds['unique_test_ids']==3 and preds['appearances']==4 and preds['test_overlaps'][0]['shared']==1)
        verify(preds['recurrent']==[dict(id='2',method='u',errors=2,exposures=2)])
        invalid(lambda:experiment([[0],[1]],[0,1],[(1,[0],[0,1])],fs,t))
        verify((t/'predictions.csv').is_file())
        xy=[0,1,2,3,4]; force=[0,2,4,6,5]
        capped=metrics(xy,force,xy,window=[0,2],saturation=6)
        verify(capped['K']==2 and 'K' not in capped['held'] and 'P' in capped['held'])
        verify('K' in metrics(xy,force,xy,window=[.2,.8],mode='fraction',saturation=6)['held'])
        verify('K' in metrics(xy,force,xy,window=[0,3],saturation=6)['held'])
        sh['cells'].append([6,1,4,None,'']);sh['cells'].append([6,2,'<2',None,''])
        censor=series(sh,'A','B',2,6,'s','mV')
        verify(censor['change'] is None and censor['change_bounds']['high']==-1 and censor['change_bounds']['high_open'])
        sh['cells'].append([7,2,1.8e-12,None,''])
        verify(compare(sh,'B7',1.5e-12,'demo','F','F',1e-14)['status']=='check')
        example=t/'test.csv'
        example.write_text('sample,group,speed,reading,unit\ne,a,1,2,V\nf,a,2,4,V\ng,b,1,2400,mV\n','utf8')
        check=sensor(example)
        verify(check['equal_levels'] is None and check['missing_levels']==['2'] and math.isclose(check['shared_only'],.4))
        obs=[dict(split=i,id='same',truth=0,A=1,B=0) for i in range(4)]
        obs.extend(dict(split=4,id=str(j),truth=0,A=0,B=1) for j in range(8))
        d=classification(obs)['accuracy_estimands']
        verify(d['direction_changes'] and d['split_equal']==.6 and d['exposure_equal']==-1/3 and d['id_equal']==-7/9)
        window=dict(run='turn',channel='02',start='2025-01-05T23:59:59Z',end='2025-01-06T00:00:00Z',ref='bench:L5')
        record=dict(run='turn',channel='02',timestamp='2025-01-06T08:00:00+08:00',jitter_ms=0,ref='timer:L2')
        verify(classify_event(window,record)['state']=='outside')
        verify(classify_event(window,dict(record,jitter_ms=1))['state']=='boundary')
        center=dict(record,timestamp='2025-01-06T07:59:59.500+08:00')
        verify(classify_event(window,center)['state']=='inside')
        verify(classify_event(window,dict(center,channel='2'))['state']=='other')
        verify(classify_event(window,dict(center,timestamp='2025-01-05T23:59:59'))['state']=='unknown')
        verify(index_events([window,dict(window,ref='bench:L6')],[center])[0]['state']=='ambiguous')
        slot=dict(window,host='main')
        a=dict(record,timestamp='2025-01-05T23:59:58.990Z',host='main',duration_ms=60,event='stall',event_id='a')
        b=dict(a,timestamp='2025-01-05T23:59:59.010Z',event_id='b',ref='timer:L3')
        data=[a,b,dict(b,ref='timer:L4'),dict(b,event_id='c',host='replica',ref='timer:L5'),dict(center,ref='timer:L6',host='main')]
        link=index_events([slot],data)
        audit=coverage([slot],data,link,{})
        total=audit['windows'][slot['ref']]
        verify(link[0]['state']=='overlap' and link[0]['links'][0]['clip_us']==[0,50000])
        verify(link[2]['repeat_of']==b['ref'] and link[3]['state']=='other')
        verify(total['union_ms']==70 and total['overlap_ms']==40)
        verify(audit['unquantified']==['timer:L6'])
        conflict=[a,dict(a,duration_ms=999,ref='timer:L7')]
        clash=index_events([slot],conflict)
        verify(coverage([slot],conflict,clash,{})['unquantified']==['timer:L2','timer:L7'])
        verify(classify_event(slot,dict(a,duration_ms=10))['state']=='outside')
        h='batch pair_id arm repeat order value unit error_mV'.split()
        cells=['m k p 1 1 1 V 1','m k p 2 2 1004 mV 1','m k q 1 3 1008 mV 1',
               'n k q 1 1 220 mV 1','n k p 1 2 224 mV 1','m j p 1 4 1 V 1','n j q 1 3 1 V 1']
        repeated_rows=[(1,h)]+[(i,line.split()) for i,line in enumerate(cells,2)]
        summary=paired_table(repeated_rows,'test!R',target='mV')
        verify(summary['n_keys']==4 and summary['n_complete']==2)
        verify(summary['batch_equal']['delta']==1 and summary['batch_equal']['bounds']==[-1,3])
        verify(summary['sequence_confounded_with_batch'] and summary['repeat_conflicts'][0]['gap']==2)
        verify(summary['without_flagged_pairs'] is None and len(summary['incomplete'])==2)
        verify(summary['leave_batch_out_detail']==[dict(exclude='m',retain=['n'],delta=-4),dict(exclude='n',retain=['m'],delta=6)])
        verify(paired_table(repeated_rows[:-3],'test!R')['batch_equal']['delta'] is None)
        a=[dict(file=str(i),sample='one' if i<4 else 'two',link='matched',value=v) for i,v in enumerate([1,2,3,4,25])]
        check=screen(a,[],'value')[0]
        verify(check['sample_keys']==2 and check['sample_equal_mean']==13.75 and not check['candidates'])
    result={'synthetic_checks':count,'K':round(v['K'],6),'P':round(v['P'],6),'W_peak':round(v['W_peak'],6),'no_cache':profile(sh)['no_cache'],'mean_B_minus_A':pairs['summary']['B_minus_A']['mean'],'sign_flip_without_split':pairs['paired'][4]['split']}
    dump(work/'selftest.json',result)
    print(json.dumps(result))
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('work',nargs='?',default='work')
    check_all(p.parse_args().work)

