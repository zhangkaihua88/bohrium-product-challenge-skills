"""Compare explicitly selected workbook series and cited values. Never infers units or biological mechanisms."""
from __future__ import annotations
import json, re
from pathlib import Path
from collections import Counter
from decimal import Decimal
from records import book, column, num, dump, summary, write_rows, grid

def profile(sh):
    columns={}; formulas=[]; bad=[]; uncached=[]
    for i,j,v,f,fmt in sh['cells']:
        c=column(j); ref=c+str(i)
        if f:
            formulas.append(ref)
            if v is None: uncached.append(ref)
        if isinstance(v,str) and (v.startswith(('#REF!','#DIV/0!','#VALUE!','#N/A','#NUM!')) or re.match(r'^(?:[<>≤≥]|ND\b|BLQ\b)', v.strip(),re.I)): bad.append(ref)
        columns.setdefault(c,[]).append((ref,v,fmt))
    extras={}
    for col,items in columns.items():
        pts=[(ref,num(v)) for ref,v,_ in items if num(v) is not None]
        if not pts: continue
        extras[col]=dict(n_numeric=len(pts),first_numeric=pts[0][0],last_numeric=pts[-1][0],formats=dict(Counter(f for _,_,f in items)))
    return dict(sheet=sh['name'],visibility=sh['state'],cells=len(sh['cells']),formula_count=len(formulas),
        no_cache=uncached,markers=bad,hidden_rows=sh['hidden_rows'],merged=sh['merged'],numeric_columns=extras)

def endpoint(value):
    """Lower and upper limits, then strictness; None marks an unknown bound."""
    v=num(value)
    if v is not None: return v,v,False,False
    m=re.fullmatch(r'\s*(>=|<=|>|<|≥|≤)\s*(.+?)\s*',str(value))
    if not m or num(m[2]) is None: return None,None,False,False
    v=num(m[2])
    return (v,None,m[1]=='>',False) if m[1] in ('>','>=','≥') else (None,v,False,m[1]=='<')

def series(sh,x,y,first,last,x_unit,y_unit,step_cut=None,limits=None,baseline=None):
    """Closed interval, in stored units. Consecutive rows only. No interpolation."""
    if first>last or last-first>500000: raise ValueError('invalid range')
    rows=grid(sh); pts=[]; withheld=[]; steps=[]; outside=[]; ties=[]
    for i in range(first,last+1):
        rec=rows.get(i,{})
        a=num(rec.get(x)); b=num(rec.get(y)); ref=f"{sh['name']}!{x}{i},{y}{i}"
        if a is None or b is None:
            withheld.append(dict(ref=ref,x=rec.get(x),y=rec.get(y))); continue
        if limits and (b<limits[0] or b>limits[1]): outside.append(ref)
        if pts and pts[-1]['line']==i-1:
            prev=pts[-1]; dx=a-prev['x'];dy=b-prev['y']
            steps.append(dict(start=prev['ref'],end=ref,dx=dx,dy=dy,slope=dy/dx if dx else None))
            if not dx: ties.append(ref)
        pts.append(dict(line=i,x=a,y=b,ref=ref))
    result=dict(sheet=sh['name'],x_unit=x_unit,y_unit=y_unit,x=x,y=y,rows=[first,last],withheld=withheld,
                n=len(pts),limits=limits,outside=outside,duplicate_adjacent_x=ties,step_cut=step_cut)
    a,b=rows.get(first,{}),rows.get(last,{})
    al,au,als,aus=endpoint(a.get(y));bl,bu,bls,bus=endpoint(b.get(y))
    valid_x=num(a.get(x)) is not None and num(b.get(x)) is not None
    left=bl-au if valid_x and bl is not None and au is not None else None
    right=bu-al if valid_x and bu is not None and al is not None else None
    result.update(change=left if left==right else None,
                  change_bounds=dict(low=left,high=right,low_open=bool(left is not None and (bls or aus)),
                                     high_open=bool(right is not None and (bus or als))),
                  endpoints=[a.get(y),b.get(y)],endpoint_scope='requested row numbers')
    if not pts: return result
    lo=min(p['y'] for p in pts);hi=max(p['y'] for p in pts)
    delta=pts[-1]['y']-pts[0]['y'] if len(pts)>1 else None
    result.update(first=pts[0],last=pts[-1],observed_change=delta,minimum=[p for p in pts if p['y']==lo],
                  maximum=[p for p in pts if p['y']==hi],reversals=sum(z['dx']<0 for z in steps),all_steps=steps,
                  exceeds_step=[z for z in steps if step_cut is not None and abs(z['dy'])>step_cut])
    if baseline is not None:
        if not isinstance(baseline,(int,float)): raise ValueError('explicit numeric comparator required')
        result['difference_vs_reference']=[dict(ref=p['ref'],delta=p['y']-baseline,percent=100*(p['y']-baseline)/baseline if baseline!=0 else None) for p in pts]
    return result

def compare(sh,cell,paper_value,location,stored_unit,paper_unit,tolerance,factor=None):
    """One declared spreadsheet → paper mapping, equality at threshold is within tolerance."""
    if tolerance<0: raise ValueError('tolerance must be nonnegative')
    i,j=re.fullmatch(r'([A-Z]+)(\d+)',cell).groups()
    actual=grid(sh).get(int(j),{}).get(i)
    a=num(actual); b=num(paper_value)
    comp=dict(sheet=sh['name'],cell=cell,stored=actual,stored_unit=stored_unit,paper=paper_value,paper_unit=paper_unit,source=location,tolerance=tolerance)
    if a is None or b is None: return dict(comp,status='non_numeric_or_missing')
    if factor is None:
        if not paper_unit or stored_unit!=paper_unit: return dict(comp,status='units_unresolved')
        factor=1
    err=Decimal(str(a))*Decimal(str(factor))-Decimal(str(b))
    return dict(comp,factor=factor,delta=float(err),status='check' if abs(err)>Decimal(str(tolerance)) else 'within')

def coverage(path, out):
    profiles=[profile(sh) for sh in book(path)]
    dump(Path(out)/'profile.json',profiles)
    print([(s['sheet'],s['cells'],len(s['markers']),len(s['no_cache'])) for s in profiles])
    return profiles

