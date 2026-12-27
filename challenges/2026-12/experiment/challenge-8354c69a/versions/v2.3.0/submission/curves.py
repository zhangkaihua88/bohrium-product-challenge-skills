"""Explicit offline curve extraction. No inferred units, no MATLAB execution."""
from __future__ import annotations
import argparse,json,math,re,sys
from collections import defaultdict, Counter
from pathlib import Path
from statistics import median
from records import table,num,sheet,grid,write_rows,dump,summary,sha

def fit(x,y):
    if len(x)<2: return {'n_fit':len(x),'K':None}
    mx,my=sum(x)/len(x),sum(y)/len(y)
    den=sum((u-mx)**2 for u in x)
    if den<=0: return {'n_fit':len(x),'K':None}
    k=sum((u-mx)*(v-my) for u,v in zip(x,y))/den; bias=my-k*mx
    rss=sum((v-k*u-bias)**2 for u,v in zip(x,y)); tss=sum((v-my)**2 for v in y)
    return dict(n_fit=len(x),K=k,intercept=bias,R2=1-rss/tss if tss>0 else None)

def metrics(x,y,lines,mode='x',window=None,zero='none',sign=1,offset_x=0,prepeak=False,saturation=None,low_open=False,high_open=False):
    """Already in target units. mode x, fraction (of peak y), index (1-based position), or none."""
    if len(x)!=len(y) or len(y)!=len(lines) or len(y)<2: raise ValueError('fewer than two complete points or lengths differ')
    if sign not in (1,-1): raise ValueError('sign must be 1 or -1')
    base={'none':0,'first':y[0]}.get(zero,zero)
    if not isinstance(base,(int,float)): raise ValueError('zero must be first, none or numeric value')
    x=[a-offset_x for a in x]; raw=y; y=[sign*(a-base) for a in y]
    p=max(y); j=y.index(p)
    dx=[v-u for u,v in zip(x,x[1:])]
    areas=[d*(u+v)/2 for d,u,v in zip(dx,y,y[1:])]
    qc=[]
    if j==len(y)-1: qc.append('peak_at_end')
    if j==0: qc.append('peak_at_start')
    if y.count(p)>1: qc.append('tied_max')
    if min(dx)<0: qc.append('x_reversal')
    if 0 in dx: qc.append('x_tie')
    hits=[i for i,v in enumerate(raw) if saturation is not None and v>=saturation]
    if hits: qc.append('at_or_above_limit')
    delta=[y[i+1]-y[i] for i in range(len(y)-1)]
    a=delta.index(min(delta))
    out=dict(n=len(y),first_line=lines[0],last_line=lines[-1],x_first=x[0],x_last=x[-1],y_zero=base,P=p,x_at_P=x[j],peak_line=lines[j],max_ties=y.count(p),W_peak=sum(areas[:j]),W_all=sum(areas),x_reversals=sum(d<0 for d in dx),min_dy=delta[a],step_lines=[lines[a],lines[a+1]],flags=qc)
    # A capped maximum cannot supply an exact maximum or work to the true peak.
    # Keep raw P and W as observations; conclusions carry separate validity by estimand.
    reasons={}
    if hits or j in (0,len(y)-1):
        reason='range_limit' if hits else 'endpoint_maximum'
        reasons.update(P=reason,W_peak=reason)
    if hits: reasons['W_all']='range_limit'
    out['held']=reasons
    out['limit_lines']=[lines[t] for t in hits]
    out['P_lower_bound']=p if ('P' not in reasons or (sign==1 and (not hits or zero!='first' or 0 not in hits))) else None
    if mode=='none' or window is None: return out
    lo,hi=window
    if not lo<hi: raise ValueError('invalid fit range')
    if mode=='fraction':
        if p<=0: raise ValueError('non-positive peak for fraction')
        u=[v/p for v in y]
    elif mode=='x': u=x
    elif mode=='index': u=list(range(1,len(y)+1))
    else: raise ValueError('invalid mode')
    use=[i for i,v in enumerate(u) if (v>lo if low_open else v>=lo) and (v<hi if high_open else v<=hi) and (not prepeak or i<=j)]
    out.update(fit([x[i] for i in use],[y[i] for i in use]))
    out.update(fit_first=lines[use[0]] if use else None,fit_last=lines[use[-1]] if use else None)
    if out['K'] is None: qc.append('no_fit')
    if any(t in use for t in hits) or (hits and mode=='fraction') or (hits and prepeak and use and max(use)>=min(hits)):
        reasons['K']='range_limit_affects_fit'
    if mode=='fraction' and 'P' in reasons: reasons['K']='window_depends_on_unresolved_peak'
    if out['K'] is None: reasons['K']='no_fit'
    if len(use)==2: qc.append('two_point_fit')
    if use and use[-1]-use[0]+1!=len(use): qc.append('disjoint_window')
    return out

def load_trace(path, x=1,y=2,start=None, end=None, sep=None,decimal='.',encoding=None,unit_row=None, xunits=None,yunits=None,allow_gaps=False,**method):
    rows,sep,enc=table(path,sep,encoding)
    if min(x,y)<1 or x==y: raise ValueError('two distinct positive column numbers required')
    if start and end and end<start: raise ValueError('end precedes start')
    if decimal not in ('.',','): raise ValueError('decimal must be . or ,')
    def field(r,k): return r[k-1].strip() if k<=len(r) else ''
    def conversion(k,units):
        if not units: return '[source]',1.
        if unit_row is None: raise ValueError('supply unit_row for exact unit header matching')
        h=field(dict(rows).get(unit_row,[]),k)
        if h not in units: raise ValueError(f'unmapped column {k} header {h!r}')
        if num(units[h]) is None or num(units[h])<=0: raise ValueError('unit scale must be positive and finite')
        return h,float(units[h])
    xu,xs=conversion(x,xunits); yu,ys=conversion(y,yunits)
    xs0=[];ys0=[];ls=[];bad=[];marks=[]
    for i,r in rows:
        if (start and i<start) or (end and i>end): continue
        left,right=field(r,x),field(r,y)
        a,b=num(left,decimal),num(right,decimal)
        if a is None or b is None:
            if start or ls or a is not None or b is not None:
                bad.append(i)
                if re.search(r'(?:[<>≤≥]|over|sat|OL\b|range)',right,re.I): marks.append(i)
            continue
        xs0.append(a*xs);ys0.append(b*ys);ls.append(i)
    out=dict(encoding=enc,x_header=xu,x_factor=xs,y_header=yu,y_factor=ys,non_numeric_count=len(bad),bad_lines=bad[:8],limit_markers=marks[:8])
    internal=[i for i in bad if ls and i<ls[-1]]
    if (internal or marks) and not allow_gaps:
        return dict(out,error='invalid or missing rows; inspect before computing across gaps',flags=['hold'],n=len(ls))
    out.update(metrics(xs0,ys0,ls,**method))
    if bad:
        out['flags'].append('non_numeric_or_gap')
        if internal or marks:
            out['held'].update({k:'gap_or_censor' for k in ('P','K','W_peak','W_all')})
            out['P_lower_bound']=None
    return out

def key(v,style):
    if v is None: return None
    if type(v) is float and v.is_integer(): v=int(v)
    s=str(v).strip().replace('\\','/')
    if not s: return None
    if style=='stem': return Path(s).stem
    if style=='name': return Path(s).name
    if style=='path': return s
    raise ValueError('key must be stem, name or path')

def join(paths, meta_rows,style='name'):
    """[(relative path, attributes)] times table rows; keep ambiguous keys, never pick one."""
    mm=defaultdict(list); ff=Counter(key(p,style) for p,v in paths)
    for r in meta_rows: mm[key(r['join'],style)].append(r)
    rows=[]
    for p,v in paths:
        k=key(p,style); hits=mm.get(k,[])
        status='ambiguous' if len(hits)>1 or ff[k]>1 else 'matched' if hits else 'file_only'
        h=hits[0] if status=='matched' else {'candidates':[r.get('row') for r in hits]}
        rows.append({**h,'file':p,'link':status,**v})
    for k,rs in mm.items():
        if not k or not ff[k]:
            for r in rs: rows.append(dict(r,link='registry_only' if k else 'missing_key'))
    return rows

def screen(rows,by,metric,min_n=5,z_cut=3.5):
    """Candidate list. Full-group median and MAD. Return missing and small-group counts too."""
    groups=defaultdict(list)
    for row in rows:
        if row['link']=='matched' and row.get(metric) is not None and all(row.get(c) not in ('',None) for c in by):
            groups[tuple(row[c] for c in by)].append(row)
    out=[]
    for g,raw in groups.items():
        data=[r for r in raw if metric not in r.get('held',{})]
        obs=[r[metric] for r in raw]; xs=[r[metric] for r in data]
        s=summary(xs); scale=s.get('mad',0)*1.4826
        s.update(observed_n=len(raw),observed_mean=sum(obs)/len(obs),
                 held_files=[r['file'] for r in raw if metric in r.get('held',{})])
        if metric=='P':
            lower=[r.get('P_lower_bound',r['P']) for r in raw]
            s['mean_interval']=[sum(lower)/len(lower) if None not in lower else None,None if s['held_files'] else s['mean']]
            s['scope']='matched numeric traces only, not all registered specimens'
        # Multiple files may be reads of one specimen. Raw file statistics remain descriptive.
        ids=defaultdict(list)
        for r in data:
            if r.get('sample') not in (None,''):ids[(r.get('batch'),r['sample'])].append(r[metric])
        repeated=any(len(v)>1 for v in ids.values())
        if ids:
            s['sample_keys']=len(ids)
            s['sample_equal_mean']=sum(sum(v)/len(v) for v in ids.values())/len(ids) if sum(map(len,ids.values()))==len(data) else None
        s['repeat_review']=repeated or any('sample' in item and item.get('sample') in (None,'') for item in data)
        repeated=s['repeat_review']
        s.update(group=dict(zip(by,g)),metric=metric,rule='review only' if s['n']<min_n or not scale or repeated else f'|robust z|>{z_cut}',candidates=[])
        for r in data:
            delta=r[metric]-s['median']
            r[metric+'_delta']=delta
            if s['n']>=min_n and scale and not repeated:
                z=delta/scale
                r[metric+'_z']=z
                if abs(z)>z_cut: s['candidates'].append(r['file'])
        out.append(s)
    return out

def run(root,out,plan):
    root=Path(root);out=Path(out)
    if root.resolve()==out.resolve(): raise ValueError('use a separate work directory')
    paths=sorted(p for p in root.glob(plan['pattern']) if p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(root.resolve()))
    if not paths: raise ValueError('no curves matched pattern')
    data=[]
    for p in paths:
        try: v=load_trace(p,**plan['method'])
        except Exception as e: v=dict(error=str(e)[:180],flags=['hold'])
        data.append((p.relative_to(root).as_posix(),v))
    r=plan.get('registry');meta=[]
    if r:
        if not (root/r['book']).resolve().is_relative_to(root.resolve()): raise ValueError('registry outside input')
        reserved={'file','row','link','candidates'}|{k for _,v in data for k in v}
        if 'join' not in r['columns'] or reserved.intersection(r['columns']): raise ValueError('supply join and use distinct column names for metadata')
        g=grid(sheet(root/r['book'],r['sheet']))
        for i,row in sorted(g.items()):
            if i<r['first'] or i>r.get('last',10**8): continue
            rec={k:row.get(v) for k,v in r['columns'].items()}
            if any(v is not None for v in rec.values()): meta.append(dict(rec,row=i))
    rows=join(data,meta,plan.get('key','name'))
    if 'log' in plan:
        log=plan['log']
        lp=root/log['book']
        if not lp.resolve().is_relative_to(root.resolve()): raise ValueError('log outside input')
        lookup=defaultdict(list)
        gridlog=grid(sheet(lp,log['sheet']))
        header=gridlog.get(log['first']-1,{})
        named={str(title).strip().lower():letter for letter,title in header.items()}
        named.update(log.get('columns',{}))
        active=bool(r and {'run','channel','start','end'}<=set(r['columns']) and {'run','channel','timestamp'}<=set(named))
        from links import classify_event
        for rowno,fields in gridlog.items():
            if rowno<log['first'] or rowno>log.get('last',10**8): continue
            event_key=key(fields.get(log['join']),plan.get('key','name'))
            if event_key:
                lookup[event_key].append(dict(row=rowno,values={c:fields.get(c) for c in log['values']}))
        for r0 in rows:
            name0=key(r0.get('file') or r0.get('join'),plan.get('key','name'))
            hits=lookup.get(name0,[])
            if not active:
                r0['log_rows']=hits
                if hits:r0['log_scope']='filename only'
                continue
            r0.update(log_rows=[],log_review=[],log_scope='run/channel, shared host keys and [start,end)')
            for h in hits:
                ev={k:gridlog[h['row']].get(col) for k,col in named.items() if k in ('run','channel','timestamp','jitter_ms','duration_ms','host','machine','device','request_id')}
                verdict=classify_event(r0,ev) if r0['link']=='matched' else dict(state='unknown',why='file identity unresolved')
                field='log_rows' if verdict['state']=='inside' else 'log_review'
                r0[field].append(dict(h,**verdict))
    for f in plan.get('compare',[]):
        for row in rows:
            u=num(row.get(f['metric']));v=num(row.get(f['against']))
            if u is None or v is None: continue
            k=f['metric']+'_minus_'+f['against'];row[k]=u-v
            if 'abs_gt' in f:
                tol=f['abs_gt']
                # No unit-independent absolute floor for very small quantities.
                row[k+'_flag']=None if f['metric'] in row.get('held',{}) else abs(u-v)>tol+4*max(math.ulp(abs(z)) for z in (u,v,tol))
    stats=[]
    if 'by' in plan:
        for m in plan.get('metrics',['K','P','W_peak']):
            stats+=screen(rows,plan['by'],m,plan.get('min_n',5),plan.get('z_cut',3.5))
    counters=dict(files=len(paths),registry=len(meta),link=dict(Counter(row['link'] for row in rows)),flags=dict(Counter(f for row in rows for f in row.get('flags',[]))),errors=sum('error' in row for row in rows))
    if 'log' in plan:
        used={key(r.get('file') or r.get('join'),plan.get('key','name')) for r in rows}
        counters['log_unmatched']=[k for k in lookup if k not in used]
        if active:
            counters['time_evidence']=dict(Counter(z['state'] for rr in rows for col in ('log_rows','log_review') for z in rr[col]))
    if 'by' in plan:
        counters['excluded_from_groups']=sum(r['link']!='matched' or any(r.get(k) in (None,'') for k in plan['by']) for r in rows)
    counts=Counter(str(r['sample']) for r in rows if r.get('sample') not in ('',None))
    counters['repeated_sample_keys']={k:v for k,v in counts.items() if v>1}
    contrasts=[]
    for metric in dict.fromkeys(s['metric'] for s in stats):
        ss=[s for s in stats if s['metric']==metric]
        if len(ss)!=2: continue
        a,b=ss
        rec=dict(metric=metric,A=a['group'],B=b['group'],observed_B_minus_A=b['observed_mean']-a['observed_mean'],
                 resolved_B_minus_A=b['mean']-a['mean'] if a['n'] and b['n'] else None)
        if metric=='P':
            al,au=a['mean_interval'];bl,bu=b['mean_interval']
            lo=bl-au if bl is not None and au is not None else None
            hi=bu-al if bu is not None and al is not None else None
            rec.update(bound_B_minus_A=[lo,hi],direction=('higher' if lo is not None and lo>0 else 'lower' if hi is not None and hi<0 else 'equal' if lo==hi==0 else 'unresolved'))
        if a['repeat_review'] or b['repeat_review']:
            rec['scope']='raw files, repeat weighting; do not infer independent anomaly or group effect'
            if 'direction' in rec:rec['file_mean_direction']=rec.pop('direction')
            if all(s.get('sample_equal_mean') is not None for s in (a,b)):
                rec['sample_equal_B_minus_A']=b['sample_equal_mean']-a['sample_equal_mean']
        contrasts.append(rec)
    pairs={}
    if r and {'pair_id','arm'}<=set(r['columns']):
        from contrast import paired_blocks,paired_note
        order=plan.get('arm_order') or list(dict.fromkeys(m['arm'] for m in meta))
        for metric in plan.get('metrics',['K','P','W_peak']):
            inputs=[dict(pair=u['pair_id'],arm=u['arm'],batch=u.get('batch','all'),value=u.get(metric),
                    source=f"{u.get('file','missing')}@row{u['row']}",order=num(u.get('order')),repeat=u.get('repeat'),
                    held=metric in u.get('held',{}),condition=tuple(u.get(k) for k in ('condition','channel','host','load')))
                    for u in rows if 'pair_id' in u]
            try:
                pairs[metric]=paired_blocks(inputs,order,plan.get('units',{}).get(metric,'source unit'))
                print(metric,paired_note(pairs[metric])[:580])
            except (ValueError,TypeError) as exc:
                pairs[metric]=dict(deferred=str(exc))
    write_rows(out/'traces.csv',rows)
    dump(out/'trace_summary.json',dict(counts=counters,method=plan,groups=stats,contrasts=contrasts,paired=pairs))
    for rec in contrasts[:4]:print(str(rec)[:440])
    print(str(counters)[:900],'group/metric records',len(stats),'review all flags and method against sources')
    alerts=[r for r in rows if (r.get('flags') or (meta and r['link']!='matched') or any(v is True for k,v in r.items() if k.endswith('_flag')))]
    alerts.sort(key=lambda r:not any(v is True for k,v in r.items() if k.endswith('_flag')))
    for r in alerts[:8]:
        print(str({k:v for k,v in r.items() if k in ['sample','row','file','link','flags','K','P','W_peak','peak_line','error','log_rows'] or '_minus_' in k})[:420])
    return rows,stats

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('input');p.add_argument('out');p.add_argument('plan')
    a=p.parse_args();run(a.input,a.out,json.loads(Path(a.plan).read_text('utf-8-sig')))

