"""Two observational arms under changing condition mix; keep nominal, corrected and matched scopes distinct."""
from collections import defaultdict
from statistics import mean
from records import num,table

# Exact header aliases only. No positional or fuzzy guessing.
FIELDS={
 'id':'id sample specimen unit_id run_id sample_id device_id 样品 编号 试件 样本编号',
 'arm':'arm group variant model treatment config 组别 分组 方案 版本',
 'where':'station condition stratum block site mode speed load_case 工况 站点 层别 条件',
 'value':'value reading signal response measured measurement 示值 读数 测量值 数值',
 'offset':'zero zero_offset baseline_offset zero_reading offset 零点 零位 偏置',
 'unit':'unit units 单位',
 'clip':'clip clipped saturation_flag saturated overflow censored 超量程 饱和 截顶'
}
SCALES=[{'m':1.,'cm':1e-2,'mm':1e-3,'um':1e-6,'nm':1e-9},
        {'N':1.,'mN':1e-3,'kN':1e3},{'Pa':1.,'kPa':1e3,'MPa':1e6},
        {'V':1.,'mV':1e-3,'uV':1e-6},{'s':1.,'ms':1e-3,'us':1e-6}]
def names(header):
    out={}
    for key,aliases in FIELDS.items():
        matches=[s for s in header if s.strip().lower() in aliases.split()]
        if len(matches)>1: return {}
        if matches: out[key]=matches[0]
    return out

def summarize(points,arms,levels):
    # A level that vanishes after a hold cannot silently lose its target weight.
    cells=defaultdict(list)
    for r in points: cells[r['level'],r['arm']].append(r)
    def block(parts):
        av=[mean(r['corrected'] for r in q) if q else None for q in parts]
        return dict(n=list(map(len,parts)),means=av,delta=av[1]-av[0] if None not in av else None)
    by={s:block([cells[s,a] for a in arms]) for s in levels}
    both=[s for s,r in by.items() if r['delta'] is not None]
    pooled=block([[r for r in points if r['arm']==a] for a in arms])
    common=mean(by[s]['delta'] for s in both) if both else None
    target=common if len(both)==len(levels) else None
    return dict(by=by,pooled=pooled,equal_levels=target,shared_only=common,
                missing_levels=[s for s in levels if s not in both],
                reversal=bool(target is not None and pooled['delta'] is not None and target*pooled['delta']<0))

def contrast(rows,arms=None):
    """Input keys id, arm, level, corrected, offset, clipped and source. One independent row per id."""
    rows=list(rows)
    if not rows: raise ValueError('no readings')
    ids=[r['id'] for r in rows]
    if len(set(ids))!=len(ids): raise ValueError('repeated ids: establish independent units before aggregation')
    levels=sorted({r['level'] for r in rows})
    obs={r['arm'] for r in rows}
    arms=sorted(obs) if arms is None else list(arms)
    if len(arms)!=2 or set(arms)!=obs: raise ValueError('select two distinct arms')
    use=[r for r in rows if not r['clipped']]
    hold=[r for r in rows if r['clipped']]
    out=summarize(use,arms,levels)
    out.update(order=arms,delta='second minus first',held=hold,all_recorded=rows)
    # With identical observed cells, only the weights changed. This decomposition is not causal.
    if out['equal_levels'] is not None:
        out['pooled_minus_equal']=out['pooled']['delta']-out['equal_levels']
    # These are display values, not identifiable means of censored measurements.
    displays=summarize(rows,arms,levels)
    out['corrected_displays_with_clips']=displays['pooled']
    if hold and displays['equal_levels'] is not None:
        affected={r['arm'] for r in hold}
        out['if_upper_lock_equal_interval']=[None if a in affected else displays['equal_levels'] for a in arms]
        # A capped first group has unknown upper mean, hence unknown lower B-A; analogously for B.
    out['before_zero_correction']=summarize([dict(r,corrected=r['corrected']+r['offset']) for r in use],arms,levels)['pooled']
    out['sensitivity']=[]
    for r in sorted((p for p in use if p['offset']),key=lambda p:abs(p['offset']),reverse=True)[:5]:
        other=summarize([p for p in use if p is not r],arms,levels)
        out['sensitivity'].append(dict(id=r['id'],source=r['source'],offset=r['offset'],corrected=r['corrected'],
            without_equal_levels=other['equal_levels'],missing_levels=other['missing_levels']))
    return out

def sensor(path,columns=None,target=None,arms=None):
    rows,_,_=table(path)
    if not rows: return
    header=rows[0][1]
    m=columns or names(header)
    if not {'id','arm','where','value','unit'}<=set(m): return
    if len(set(header))<len(header): raise ValueError('ambiguous column names')
    def canon(s): return s.strip().replace('μ','u').replace('µ','u')
    data=[]
    for i,vals in rows[1:]:
        if not vals: continue
        if len(vals)!=len(header): raise ValueError(f'L{i} invalid width')
        rec=dict(zip(header,vals));d={k:rec[v].strip() for k,v in m.items()}
        unit=canon(d['unit'])
        if not unit or not d['id'] or not d['arm'] or not d['where']: raise ValueError(f'L{i} missing key/unit')
        if target is None: target=unit
        target=canon(target)
        scale=1 if unit==target else next((s[unit]/s[target] for s in SCALES if unit in s and target in s),None)
        if scale is None: raise ValueError(f'L{i} unit pair unresolved')
        v=num(d['value']); offset=num(d.get('offset',0));flag=d.get('clip','0').lower()
        if v is None or offset is None or flag not in ('0','1','false','true','yes','no'):
            raise ValueError(f'L{i} missing reading, zero or unknown censor marker')
        data.append(dict(id=d['id'],arm=d['arm'],level=d['where'],source=f'{path.name}:L{i}',raw=v,
                         unit=unit,offset=offset*scale,corrected=(v-offset)*scale,clipped=flag in ('1','yes','true')))
    result=dict(contrast(data,arms),target_unit=target,columns=m)
    result["report_scope"]=scope_text(result)
    return result

def scope_text(d):
    """One source for decision and evidence. Display values are not recovered peaks."""
    a,b=d['order']; unit=d['target_unit'].replace('um','μm').replace('uV','μV')
    resolved=d['pooled']; allrows=d['corrected_displays_with_clips']
    na,nb=resolved['n']; ta,tb=allrows['n']; valid=na+nb; total=ta+tb
    def delta(x): return '不可估' if x is None else f'{x:+.7g} {unit}'
    parts=[f'{b}−{a}，有效 {valid}/{total} 件（{a} {na}/{ta}，{b} {nb}/{tb}）。有效件按工况等权差 {delta(d["equal_levels"])}。',
           f'有效 {valid} 件直接合并差 {delta(resolved["delta"])}。']
    if d['held']:
        parts.append(f'全部 {total} 条校正显示值（含锁定 {total-valid} 条）直接合并差 {delta(allrows["delta"])}。')
        if 'if_upper_lock_equal_interval' in d:
            lo,hi=d['if_upper_lock_equal_interval']
            # Preserve the stored bound rather than rounding it toward the interior.
            bound=f'≥ {lo:+} {unit}' if lo is not None else (f'≤ {hi:+} {unit}' if hi is not None else '两侧均未知')
            parts.append(f'若为上限锁定，全部 {total} 件工况等权真差的界为 {bound}。')
    if d['missing_levels']: parts.append('有工况缺有效对照，不能将共同子集外推到全体。')
    return ''.join(parts)

def concise(d):
    """Small preview; full-precision values and identities stay in the working folder."""
    def fmt(x):
        if isinstance(x,float): return round(x,10) if abs(x)>1e-7 else x
        if isinstance(x,list): return [fmt(y) for y in x]
        if isinstance(x,dict): return {k:fmt(v) for k,v in x.items()}
        return x
    return fmt({k:(dict(list(v.items())[:6]) if k=='by' else v[:3] if k in ('held','sensitivity') else v)
                for k,v in d.items() if k not in ('all_recorded','report_scope')})

