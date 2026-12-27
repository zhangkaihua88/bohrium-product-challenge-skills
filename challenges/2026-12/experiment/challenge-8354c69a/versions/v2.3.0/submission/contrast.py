"""Two observational arms under changing condition mix; keep nominal, corrected and matched scopes distinct."""
from collections import defaultdict
from statistics import mean
from fractions import Fraction as Q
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
    if columns is None and any(s.lower().strip() in ('pair_id','pair','matched_id','配对编号') for s in header):
        raise ValueError('paired observations: use paired_table before treating rows as independent')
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



# Matched tasks may have many raw records per arm. The unit of comparison is
# (batch, pair_id), never the row number. All results are descriptive.
def _avg(xs):
    z=list(xs)
    return sum(z,Q())/len(z) if z else None

def _factor(origin,target):
    if origin==target:return Q(1)
    for group in SCALES:
        if origin in group and target in group:return Q(str(group[origin]))/Q(str(group[target]))
    raise ValueError(f'incompatible units {origin!r}/{target!r}')

def paired_blocks(rows,arms=None,unit=''):
    """Each row has pair, arm, value and source. Optional batch, condition, order, repeat, error."""
    rows=list(rows)
    if not rows:raise ValueError('no measurement rows')
    arms=sorted({r['arm'] for r in rows}) if arms is None else list(arms)
    if len(arms)!=2 or set(arms)!={r['arm'] for r in rows}:raise ValueError('choose exactly two arms')
    a,b=arms;cells=defaultdict(list)
    for r in rows:
        if any(x in ('',None) for x in (r.get('pair'),r.get('batch','all'),r.get('arm'))):raise ValueError('incomplete identity')
        cells[r.get('batch','all'),r['pair']].append(r)
    accepted=[];incomplete=[];inconsistent=[];included=[]
    usable=lambda x:x.get('value') is not None and not x.get('held')
    for (key,pair),group in sorted(cells.items(),key=lambda kv:str(kv[0])):
        obj=dict(batch=key,pair=pair,refs=[r['source'] for r in group])
        missing=[];stats=[];orders=[];bad=[]
        for arm in arms:
            readings=[r for r in group if r['arm']==arm and usable(r)]
            if not readings:missing.append(arm);continue
            labels=[r.get('repeat') for r in readings]
            if len(labels)>1 and (any(t in ('',None) for t in labels) or len(set(labels))!=len(labels)):
                bad.append('repeat key unresolved for '+arm)
            v=[Q(str(r['value'])) for r in readings]
            t=[r.get('order') for r in readings]
            orders.append(t if None not in t else [])
            bounds=[r.get('error') for r in readings]
            err=None
            if None not in bounds:
                eps=[Q(str(x)) for x in bounds]
                if min(eps)<0:raise ValueError('negative absolute bound')
                err=_avg(eps)
                gap=max(x-u for x,u in zip(v,eps))-min(x+u for x,u in zip(v,eps))
                if gap>0:
                    inconsistent.append(dict(batch=key,pair=pair,arm=arm,range=[min(v),max(v)],gap=gap,refs=[r['source'] for r in readings]))
            stats.append(dict(arm=arm,n=len(v),mean=_avg(v),bound=err))
        if len({r.get('condition') for r in group if usable(r)})>1:bad.append('condition mismatch')
        obj['arms']=stats
        if missing or bad:
            incomplete.append(dict(obj,missing=missing,hold=bad));continue
        x,y=stats;u,v=orders
        error=None if None in (x['bound'],y['bound']) else x['bound']+y['bound']
        sequence='unknown'
        if u and v:sequence=f'{a}→{b}' if max(u)<min(v) else f'{b}→{a}' if max(v)<min(u) else 'mixed/tie'
        accepted.append(dict(obj,delta=y['mean']-x['mean'],error=error,sequence=sequence))
        included.extend(r for r in group if usable(r))
    def pooling(data):
        pieces=[[Q(str(r['value'])) for r in data if r['arm']==arm and usable(r)] for arm in arms]
        av=[_avg(z) for z in pieces]
        return dict(n=[len(z) for z in pieces],means=av,delta=av[1]-av[0] if None not in av else None)
    def combine(data):
        v=_avg(r['delta'] for r in data)
        radius=_avg(r['error'] for r in data) if data and all(r['error'] is not None for r in data) else None
        return dict(n=len(data),delta=v,error=radius,bounds=[v-radius,v+radius] if radius is not None else None)
    groups=defaultdict(list)
    for r in accepted:groups[r['batch']].append(r)
    batches={k:combine(v) for k,v in groups.items()}
    for k,v in batches.items():v['sequences']=sorted({r['sequence'] for r in groups[k]})
    missing_batches=sorted({k for k,p in cells}-groups.keys(),key=str)
    total=combine(list(batches.values())) if not missing_batches else combine([])
    sequences={x['sequence'] for x in accepted}
    opposite=len(sequences)==2 and all(f'{s}→{t}' in sequences for s,t in [(a,b),(b,a)])
    confound=opposite and all(len(r['sequences'])==1 for r in batches.values())
    # Holding potential conflicts out is sensitivity analysis, never automatic cleaning.
    flagged={(r['batch'],r['pair']) for r in inconsistent}
    sensitivity=None
    if flagged and not missing_batches:
        rest=[_avg(r['delta'] for r in group if (r['batch'],r['pair']) not in flagged) for group in groups.values()]
        if None not in rest:sensitivity=_avg(rest)
    summed=sum(y['delta'] for y in batches.values())
    omitted={k:(summed-x['delta'])/(len(batches)-1)
             for k,x in batches.items()} if len(batches)>1 and not missing_batches else {}
    retained=[dict(exclude=k,retain=[s for s in batches if s!=k] if len(batches)<=8 else None,
                   delta=remaining) for k,remaining in omitted.items()]
    result=dict(order=arms,unit=unit,n_rows=len(rows),n_keys=len(cells),n_complete=len(accepted),by_batch=batches,
        row_pool=pooling(rows),complete_rows=pooling(included),pair_equal=combine(accepted),batch_equal=total,
        absent_batches=missing_batches,complete=accepted,incomplete=incomplete,repeat_conflicts=inconsistent,
        sequence_confounded_with_batch=confound,constant_order=bool(len(sequences)==1 and sequences<={f'{a}→{b}',f'{b}→{a}'}),
        without_flagged_pairs=sensitivity,leave_batch_out=omitted,leave_batch_out_detail=retained,
        held=[r['source'] for r in rows if not usable(r)])
    def numbers(x):
        if isinstance(x,Q):return float(x)
        if isinstance(x,list):return [numbers(v) for v in x]
        if isinstance(x,dict):return {k:numbers(v) for k,v in x.items()}
        return x
    return numbers(result)

def paired_table(raw,label,arms=None,target=None):
    """Explicit pair identity only. raw is [(one-based row, cells), ...]. Missing outcomes stay visible."""
    if not raw:return
    h=[str(t).strip().lower() for t in raw[0][1]]
    def col(*opts):
        z=[t for t in h if t in opts]
        if len(z)>1:raise ValueError(f'ambiguous columns {z}')
        return z[0] if z else None
    if not set(h)&{'pair_id','pair','matched_id','配对编号'}:return
    pair=col('pair_id','pair','matched_id','配对编号')
    batch=col('batch','block','lot','批次');arm=col(*FIELDS['arm'].split())
    measure=col(*FIELDS['value'].split());unit=col(*FIELDS['unit'].split())
    rep=col('repeat','replicate','read_id','重读');seq=col('order','sequence','seq','顺序')
    clip=col(*FIELDS['clip'].split());offset=col(*FIELDS['offset'].split())
    err=col('abs_error','error_bound',*[s for s in set(h) if s.startswith('error_') and s!='error_bound'])
    where=[t for t in h if t in FIELDS['where'].split() or t in ('channel','host','machine','load','device')]
    if not arm or not measure or not unit:raise ValueError('paired rows require an arm, measured value and unit')
    def canon(s):return s.replace('μ','u').replace('µ','u')
    def fraction(s):return Q(s.replace('−','-'))
    parsed=[]
    for i,vals in raw[1:]:
        vs=['' if v is None else str(v).strip() for v in vals]
        if not any(vs):continue
        if len(vs)>len(h) or len(set(h))<len(h):raise ValueError('ambiguous paired table layout')
        d=dict(zip(h,vs+['']*len(h)));u=canon(d[unit]);v=d[measure];source=f'{label}{i}'
        if not u or any(not d[k] for k in where):raise ValueError(f'{source} missing unit/condition')
        target=target or u
        scale=_factor(u,target)
        z=d.get(offset,'0');flag=d.get(clip,'0').lower()
        if flag not in ('0','false','no','1','true','yes'):raise ValueError(f'{source} clip state')
        value=None if num(v) is None or num(z) is None else (fraction(v)-fraction(z))*scale
        epsilon=None
        if err and num(d[err]) is not None:
            fixed=canon(str(raw[0][1][h.index(err)]).strip().split('_',1)[1]) if err.startswith('error_') and err!='error_bound' else None
            epsilon=fraction(d[err])*(_factor(fixed,target) if fixed else scale)
        when=d.get(seq)
        parsed.append(dict(batch=d.get(batch,'all'),pair=d[pair],arm=d[arm],condition=tuple(d[k] for k in where),
            source=source,repeat=d.get(rep),order=num(when),value=value,error=epsilon,held=flag in ('1','true','yes')))
    return paired_blocks(parsed,arms,target)

def paired_note(d):
    a,b=d['order'];unit=d['unit']
    fmt=lambda x:'不可估' if x is None else f'{x:+.7g}'
    def describe(r):
        return fmt(r['delta'])+(' 范围'+str(r['bounds']) if r['bounds'] is not None else ' 误差界未知')
    txt=[f"{b}−{a} ({unit})，{d['n_rows']} 行，批内完整 {d['n_complete']}/{d['n_keys']} 个任务。重读取均值，不增加任务数。",
        f"逐行差 {fmt(d['row_pool']['delta'])} {d['row_pool']['n']} → 只取配齐任务的逐行差 {fmt(d['complete_rows']['delta'])} {d['complete_rows']['n']} → 任务等权 {fmt(d['pair_equal']['delta'])} → 批等权 {describe(d['batch_equal'])}。"]
    for k,m in list(d['by_batch'].items())[:6]:
        txt.append(f"{k} 批 {m['n']} 对，差 {describe(m)}，顺序 {m['sequences']}。")
    for row in d['leave_batch_out_detail'][:4]:
        keep='、'.join(map(str,row['retain'])) if row['retain'] is not None else '其余批次'
        txt.append(f"敏感性：删去 {row['exclude']}，保留 {keep}，余下批等权差 {fmt(row['delta'])} {unit}。")
    if d['constant_order']:txt.append('只有一种先后次序，时间位置与组别不能分开。')
    for r in d['incomplete'][:4]:
        why=('缺 '+','.join(map(str,r['missing'])) if r['missing'] else '')+' '.join(r['hold'])
        txt.append(f"暂缓 {r['batch']}/{r['pair']} {why} {r['refs'][:4]}")
    for r in d['repeat_conflicts'][:4]:txt.append(f"复核 {r['batch']}/{r['pair']} {r['arm']} 重读 {r['range']} 误差区间无交集，间隔 {r['gap']:.7g} {r['refs'][:5]}")
    if d['repeat_conflicts']:txt.append('暂缓上述任务后批等权差 '+fmt(d['without_flagged_pairs']))
    if d['absent_batches']:txt.append('无可比配对的批次 '+str(d['absent_batches'][:6])+'，不能外推。')
    if d['sequence_confounded_with_batch']:txt.append('版本先后与批次混杂，无法据此确认顺序漂移。')
    txt.append('核对门槛含等号与否。给定绝对误差上界时，同侧上界取均值，两侧相加，再按任务和批平均。允许相关，非置信区间。重读冲突只反驳同一固定值假设。')
    for r in d['complete'][:4]:
        txt.append(f"{r['batch']}/{r['pair']} 均值 {[v['mean'] for v in r['arms']]}，差 {fmt(r['delta'])}，{r['refs'][:5]}")
    return '\n'.join(txt)

