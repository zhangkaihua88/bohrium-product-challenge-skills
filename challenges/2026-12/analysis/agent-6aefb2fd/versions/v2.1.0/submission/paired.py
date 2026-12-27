"""Compare the same entities in two conditions. See SKILL.md for the single-command interface."""
from pathlib import Path
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from html import escape
import argparse, csv, hashlib, json, math, os, platform, shutil, sqlite3, statistics, sys, tempfile
from xml.etree import ElementTree as ET
from trail import save, load, digest, js, check, source, read_table, rows_to_csv, keys_used, contract_gaps, cell

VERSION = "2.1.0"
CODE = ('paired.py','trail.py','chart.py')


def fingerprint(x):
    return hashlib.sha256(js(x).encode()).hexdigest()


def text(v):
    return str(v) if v is not None else ''


def f(v):
    return '—' if v is None else f'{v:.7g}'


def num(v):
    try:
        d=Decimal(text(v).strip())
        return d if d.is_finite() and math.isfinite(float(d)) else None
    except (InvalidOperation, ValueError, OverflowError):
        return None


def prepare(root, plan, out):
    names, rows, info=read_table(source(root,plan['source']),plan)
    a,b=plan['levels']
    check(a!=b, 'Two different conditions required')
    key, arm, metric=plan['id'],plan['condition'],plan['value']
    group=plan['group']
    where=dict(x.split('=',1) for x in plan.get('keep',[]))
    need={key,arm,metric,*where}
    lookup=plan.get('registry')
    if group and not lookup:
        need.add(group)
    scales=plan.get('scale')
    if scales:
        need.add(scales[0])
        factors={k:num(v) for k,v in (term.split('=',1) for term in scales[1:])}
        check(factors and all(v and v>0 for v in factors.values()), 'Provide unit factors >0')
        check(len(factors)==len(scales)-1,'Repeated unit code')
    check(need<=set(names),f'Unknown columns {sorted(need-set(names))}. Found {names}')
    index=defaultdict(list)
    strata=defaultdict(set)
    invalid=[]
    if lookup:
        foreign=plan.get('registry_id') or key
        regcols, regrows, metadata=read_table(source(root,lookup),{'table':plan.get('registry_table')})
        check(foreign in regcols and group in regcols, f'Check registry_id and group against {regcols}')
        for i,r in enumerate(regrows,1):
            ident=text(r[foreign])
            if not ident.strip():
                invalid.append(i)
                continue
            index[ident].append(i)
            strata[ident].add(text(r[group]))
        info['registry']=dict(metadata,path=lookup,key=foreign,group=group,rows=len(regrows),
                              blank_keys=invalid,conflicting=sorted(x for x in strata if len(strata[x])>1),
                              redundant_assignments=sum(len(index[k])-len(strata[k]) for k in index))
        rows_to_csv(out/'registry.csv',['record','raw'],(dict(record=i,raw=r) for i,r in enumerate(regrows,1)))
    elif group:
        for r in rows:
            if text(r[arm]) in (a,b):
                strata[text(r[key])].add(text(r[group]))
    else:
        for r in rows:
            strata[text(r[key])].add('All')
    audit=[]
    seen={}
    candidates=defaultdict(list)
    for i,r in enumerate(rows,1):
        ident, level=text(r[key]),text(r[arm])
        tag=js(r)
        entry=dict(record=i,id=ident,condition=level,registry=index.get(ident,[]),
                   group='',value=None,decision='',raw=r)
        audit.append(entry)
        if plan.get('dedup') and tag in seen:
            entry['decision']='duplicate_of_'+str(seen[tag])
            continue
        seen[tag]=i
        if level not in (a,b) or any(text(r[k])!=v for k,v in where.items()):
            entry['decision']='outside_request'
        elif not ident.strip():
            entry['decision']='blank_key'
        elif not strata.get(ident):
            entry['decision']='unregistered'
        elif len(strata[ident])!=1:
            entry['decision']='group_conflict'
        else:
            g=next(iter(strata[ident]))
            entry['group']=g
            val=num(r[metric])
            if not g.strip():
                entry['decision']='missing_group'
            elif val is None:
                entry['decision']='missing_or_invalid'
            elif scales and text(r[scales[0]]) not in factors:
                entry['decision']='unknown_unit'
            else:
                if scales:
                    val*=factors[text(r[scales[0]])]
                if (plan.get('positive') and val<=0) or not math.isfinite(float(val)):
                    entry['decision']='out_of_range'
                else:
                    entry['value']=float(val)
                    candidates[ident,level].append(entry)
    # A collision cannot be averaged without an explicit repeated-measures design.
    valid={}
    for pair,entries in candidates.items():
        if len(entries)>1:
            for item in entries:
                item['decision']='multiple_values'
        else:
            valid[pair]=entries[0]
    for (ident,level),e in valid.items():
        other=b if level==a else a
        e['decision']='paired' if (ident,other) in valid else 'one_side'
    rows_to_csv(out/'audit.csv',list(audit[0]),audit)
    counts=Counter('duplicate' if e['decision'].startswith('duplicate_of_') else e['decision'] for e in audit)
    check(not counts[''] and sum(counts.values())==len(rows),'Audit assignment failed')
    observed={e['id'] for e in audit}
    if lookup:
        info['registry']['unused_keys']=sorted(set(index)-observed)
    info.update(columns=names,records=len(rows),counts=dict(counts),record_number='1-based parsed source record')
    save(out/'source.json',info)
    return valid,info


def summary(pairs):
    ds=[r['delta'] for r in pairs]
    n=len(ds)
    if not n:
        return dict(n_pairs=0,mean_delta=None,median_delta=None,sd_delta=None)
    result=dict(n_pairs=n,mean_delta=statistics.fmean(ds),median_delta=statistics.median(ds),
                sd_delta=statistics.stdev(ds) if n>1 else None,
                negative=sum(x<0 for x in ds),zero=ds.count(0),positive=sum(x>0 for x in ds))
    if n>1:
        low,high=(fn(range(n),key=ds.__getitem__) for fn in (max,min))
        result['delete_one']=[dict(excluded=pairs[i]['id'],mean=statistics.fmean(ds[:i]+ds[i+1:]))
                              for i in (low,high)]
    return result


def collect(valid, plan, out, previous, hashes, revision):
    left,right=plan['levels']
    allkeys=sorted({k for k,c in valid})
    groups=defaultdict(list)
    for ident in allkeys:
        r,s=valid.get((ident,left)),valid.get((ident,right))
        g=(r or s)['group']
        if r and s:
            groups[g].append(dict(id=ident,group=g,left=r['value'],right=s['value'],
                                  delta=float(Decimal(str(r['value']))-Decimal(str(s['value']))),
                                  left_record=r['record'],right_record=s['record']))
        else:
            groups[g]
    matched=[]
    by=[]
    rebuilt=[]
    reused=[]
    for g,pairs in sorted(groups.items()):
        filename='part-'+fingerprint(g)[:20]+'.json'
        token=fingerprint([revision,g,pairs])
        prior=previous/filename
        if filename in hashes and prior.is_file() and digest(prior)==hashes[filename] and load(prior)['fingerprint']==token:
            part=load(prior)
            reused.append(g)
        else:
            part={'fingerprint':token,'stats':dict(group=g,**summary(pairs)),'pairs':pairs}
            rebuilt.append(g)
        save(out/filename,part)
        by.append(part['stats'])
        matched.extend(part['pairs'])
    rows_to_csv(out/'pairs.csv',['id','group','left','right','delta','left_record','right_record'],matched)
    result=summary(matched)
    result['by_group']=by
    sides=[]
    for label in (left,right):
        xs=[v['value'] for (ident,c),v in valid.items() if c==label]
        sides.append(dict(condition=label,n=len(xs),mean=statistics.fmean(xs) if xs else None,
                          only=sorted(ident for (ident,c),v in valid.items() if c==label and v['decision']=='one_side')))
    if matched:
        for side, col in zip(sides,('left','right')):
            mean=statistics.fmean(line[col] for line in matched)
            only=[valid[ident,side['condition']]['value'] for ident in side['only']]
            side['paired_mean']=mean
            side['only_mean']=statistics.fmean(only) if only else None
            side['delta_contribution']=(1 if col=='left' else -1)*(side['mean']-mean)
        check(math.isclose(result['mean_delta']+sum(side['delta_contribution'] for side in sides),
                           sides[0]['mean']-sides[1]['mean'],abs_tol=1e-9), 'Composition mismatch')
        if plan.get('better'):
            sign=1 if plan['better']=='lower' else -1
            adverse=[r for r in matched if sign*r['delta']>0]
            result['adverse_count']=len(adverse)
            result['worst']=max(adverse,key=lambda r:sign*r['delta']) if adverse else None
    result['all_valid']=sides
    result['unmatched_delta']=sides[0]['mean']-sides[1]['mean'] if all(r['n'] for r in sides) else None
    return matched,result,dict(recomputed_groups=rebuilt,reused_groups=reused)


def figure(pairs, plan):
    caption=' − '.join(plan['levels'])+' · '+plan['value']+' ['+plan['unit']+']'
    scale=max((abs(r['delta']) for r in pairs),default=1) or 1
    height=max(160,120+26*len(pairs))
    body=[f'<svg xmlns="http://www.w3.org/2000/svg" width="920" height="{height}" viewBox="0 0 920 {height}" font-family="Arial,sans-serif">',
          '<rect width="100%" height="100%" fill="#fafcfd"/>',
          f'<text x="24" y="32" font-weight="bold" fill="#153c52" font-size="19">{escape(caption)}</text>',
          '<text x="24" y="66" font-size="13" fill="#485f6e">Group  /  ID</text>']
    for t in (-1,-.5,0,.5,1):
        x=520+268*t
        color='#657984' if t==0 else '#dce5eb'
        body += [f'<path d="M{x} 74 V{height-30}" stroke="{color}"/>',
                 f'<text x="{x}" y="66" text-anchor="middle" fill="#485f6e" font-size="13">{f(scale*t)}</text>']
    for i,r in enumerate(pairs):
        y=92+26*i
        v=r['delta']
        x=520+268*v/scale
        c='#047470' if v<0 else '#bc5327' if v>0 else '#637084'
        key=escape(r['id'])
        label=escape(r['group']+' / '+r['id'])
        body.extend([f'<text x="24" y="{y+5}" fill="#233f4e" font-size="14">{label}</text>',
                     f'<path d="M520 {y} H{x:.6f}" stroke="{c}" stroke-width="3"/>',
                     f'<circle cx="{x:.6f}" cy="{y}" r="5" fill="{c}" data-id="{key}" data-delta="{v}">'
                     f'<title>{label}: {r["left"]} − {r["right"]} = {v}</title></circle>',
                     f'<text x="894" y="{y+5}" text-anchor="end" fill="{c}" font-size="14">{f(v)}</text>'])
    if not pairs:
        body.append('<text x="24" y="110" fill="#485f6e">No eligible pairs</text>')
    return '\n'.join(body+['</svg>'])+'\n'


def audit_output(folder, data):
    def read(path):
        with (folder/path).open(encoding='utf8',newline='') as handle:
            return list(csv.DictReader(handle))
    audit=read('audit.csv')
    pairs=read('pairs.csv')
    dots=list(ET.parse(folder/'figure.svg').iter('{http://www.w3.org/2000/svg}circle'))
    check(len(dots)==len(pairs)==data['n_pairs'],'Count mismatch')
    lookup={r['record']:r for r in audit if r['decision']=='paired'}
    ids=set()
    ds=[]
    scale=max((abs(float(p['delta'])) for p in pairs),default=1) or 1
    for point,r in zip(dots,pairs):
        ident=r['id']
        check(ident not in ids and ident==point.get('data-id'),'Entity mismatch')
        ids.add(ident)
        a,b=[lookup.pop(r[k+'_record']) for k in ('left','right')]
        check(a['id']==b['id']==ident and a['group']==b['group']==r['group'],'Pair linkage mismatch')
        check([a['condition'],b['condition']]==data['levels'],'Condition order mismatch')
        check([a['value'],b['value']]==[r['left'],r['right']],'Measurement mismatch')
        delta=float(r['delta'])
        check(math.isclose(float(a['value'])-float(b['value']),delta,abs_tol=1e-10,rel_tol=1.e-8)
              and float(point.get('data-delta'))==delta
              and abs(float(point.get('cx'))-(520+268*delta/scale))<=1e-6,'Delta or plotted position mismatch')
        ds.append(delta)
    check(not lookup,'Missing paired records')
    if ds:
        check(math.isclose(statistics.mean(ds),data['mean_delta'],abs_tol=1.e-10) and
              statistics.median(ds)==data['median_delta'],'Mean/median mismatch')
    check(sum(x['n_pairs'] for x in data['by_group'])==len(ds),'Group denominator mismatch')



def narrate(data,plan,info):
    a,b=map(cell,plan['levels'])
    unit=cell(plan['unit'])
    n=data['n_pairs']
    x,y=data['all_valid']
    raw=data['unmatched_delta']
    findings=[]
    if n:
        m=data['mean_delta']
        findings.append(f"{n} 个相同对象中，{a} − {b} 的平均差为 {f(m)} {unit}，中位差 {f(data['median_delta'])} {unit}。"
                        f"负差 {data['negative']} 个，正差 {data['positive']} 个，零差 {data['zero']} 个。")
    else:
        findings.append('没有同时满足条件的配对，无法估计对象内变化。')
    findings.append(f"全部有效对象中，{a} 侧 {x['n']} 个，均值 {f(x['mean'])} {unit}；"
                    f"{b} 侧 {y['n']} 个，均值 {f(y['mean'])} {unit}。"
                    f"两侧分别取均值再相减为 {f(raw)} {unit}。")
    if n and raw is not None:
        shift=raw-m
        findings.append(('两种口径方向相反。' if raw*m<0 else '两种口径未呈正负反转。')+
                        f"纳入各自未配对对象后，差值变化 {f(shift)} {unit}。两侧对象构成变化可能影响总体均值。")
    if n>1:
        low,high=data['delete_one']
        conclusions='可能改变方向或归零。' if low['mean']<=0<=high['mean'] else '未改变差值方向。'
        findings.append(f"一次去掉一对，平均差从 {f(low['mean'])}（去掉 {cell(low['excluded'])}）到 "
                        f"{f(high['mean'])}（去掉 {cell(high['excluded'])}）{unit}，"+conclusions)
    for side in (x,y):
        if side['only']:
            findings.append('仅 '+cell(side['condition'])+' 侧有效的对象有 '+str(len(side['only']))+' 个，例如 '+
                            '、'.join(map(cell,side['only'][:5]))+'。')
    if n and raw is not None:
        for side in (x,y):
            if side['only']:
                findings.append(f"仅 {cell(side['condition'])} 一侧的均值 {f(side['only_mean'])} {unit}，"
                                f"与该侧已配对对象的 {f(side['paired_mean'])} {unit} 相比，"
                                f"将这些对象纳入对总差值的贡献为 {f(side['delta_contribution'])} {unit}。")
        if plan.get('better'):
            better=(m<0 if plan['better']=='lower' else m>0)
            impact='改善' if better else ('无变化' if m==0 else '变差')
            findings.append(f"按指定的指标方向，{a} 在配对对象上的均值{impact}，有 {data['adverse_count']} 对变差。")
            worst=data.get('worst')
            if worst:
                findings.append(f"退化最大的是 {cell(worst['id'])}（{cell(worst['group'])}），"
                                f"从 {f(worst['right'])} 变到 {f(worst['left'])} {unit}，差 {f(worst['delta'])} {unit}。")
        unstable=[s['group'] for s in data['by_group'] if s['n_pairs']<2 or
                  s['delete_one'][0]['mean']<=0<=s['delete_one'][1]['mean']]
        if unstable:
            findings.append('以下分层样本不足两对或去掉一对后可能变号或归零，不能据此断定分层收益：'+
                            '、'.join(map(cell,unstable[:8]))+'。')
        findings.append('建议先在相同对象和相同条件下复测，覆盖单侧缺失及退化对象，'
                        '再按目标场景各类型占比和事先约定的退化容限决定是否扩大使用。')
    if info.get('registry'):
        reg=info['registry']
        findings.append(f"登记 {reg['rows']} 条，合并 {reg['redundant_assignments']} 次相同赋值，"
                        f"隔离 {len(reg['conflicting'])} 个冲突键、{len(reg['blank_keys'])} 条空键。")
    return findings


def build(root,p,out,previous,hashes):
    case=load(source(root,'case.json'))
    check(case.get('case_id') not in ('',None),'Missing case_id')
    paths=[p['source'],'case.json']+([p['registry']] if p.get('registry') else [])
    if (root/'task.md').exists():
        paths.append('task.md')
    refs={name:digest(source(root,name)) for name in paths}
    for name in CODE:
        shutil.copyfile(Path(__file__).with_name(name),out/name)
    save(out/'plan.json',p)
    valid,info=prepare(root,p,out)
    revision=fingerprint([p,[digest(out/name) for name in CODE]])
    pairs,result,counts=collect(valid,p,out,previous,hashes,revision)
    issues=[]
    if not pairs:
        issues.append('没有有效配对，不能用两侧各自总均值替代。')
    if info['counts'].get('multiple_values'):
        issues.append('同一对象同一条件存在不同有效记录，已隔离该条件，需澄清重复设计。')
    if info['counts'].get('group_conflict') and not p.get('exclude_conflicts'):
        issues.append('对象分层冲突，已隔离。请确认登记版本或明确排除规则。')
    findings=narrate(result,p,info)
    caveat=['配对结论仅限共同有效对象。单侧缺失可能有选择性，不能据此推断所有对象均改善。',
            '分层估计和逐一删除只用于描述稳定性，应用前需验证代表性、独立性和可接受的退化幅度。']
    result.update(status='ok',case_id=case['case_id'],levels=p['levels'],unit=p['unit'],field=p['value'],
                  findings=findings,changes=info['counts'],sources=refs,uncertainty=caveat,
                  evidence=dict(rows='audit.csv',matched='pairs.csv',chart='figure.svg',rules='plan.json',report='report.md'))
    spec=case.get('output_contract',{})
    gaps=sorted(set([k for k in keys_used(spec) if k and k not in result]+contract_gaps(result,spec)))
    if gaps:
        issues.append('需核对契约字段 '+', '.join(gaps))
    if issues:
        result.update(status='partial',limitations=issues)
    lines=['# '+cell(case['case_id'])+' · 同一对象的条件差异','',
           *['- '+s for s in findings],'','![逐对象差值](figure.svg)','',
           '## 分层复核','', '|分组|配对数|平均差|中位差|差值样本 SD|','|---|---:|---:|---:|---:|']
    for g in result['by_group']:
        lines.append('|'+cell(g['group'])+'|'+str(g['n_pairs'])+'|'+'|'.join(f(g[k]) for k in ('mean_delta','median_delta','sd_delta'))+'|')
    lines+=['','## 解释边界','',*['- '+s for s in caveat+issues],'','## 数据依据','',
            '图、表和主估计均为相同键的左侧减右侧。正值表示左侧更大，零线为无变化。每个对象仅占一对。',
            '来源 '+cell(p['source'])+'，测量字段 '+cell(p['value'])+'，单位 '+cell(p['unit'])+
            '。事件筛选 '+cell(js(p['keep']))+'；'+('仅取正有限数。' if p['positive'] else '仅取有限数。')+
            ('折叠整行重复。' if p['dedup'] else '不自动合并重复。'),
            '原始记录及处理去向见 audit.csv，序号从 1 开始按读入数据记录计。配对依据见 pairs.csv 的两侧记录号。'
            '差值 SD 的分母为配对数减一，少于两对不估计。无插补。规则和输入指纹见 plan.json 与 source.json。',
            '核对命令为 python -B paired.py verify INPUT .，在本目录运行，INPUT 替换为原始输入目录。']
    (out/'report.md').write_text('\n'.join(lines)+'\n','utf8')
    # Reuse the SVG only if the exact rendering inputs and renderer version still match.
    image_key=fingerprint([revision,pairs])
    if (hashes.get('source.json') and (previous/'source.json').is_file() and
            digest(previous/'source.json')==hashes['source.json'] and
            load(previous/'source.json').get('image_key')==image_key and
            (previous/'figure.svg').is_file() and digest(previous/'figure.svg')==hashes.get('figure.svg')):
        shutil.copyfile(previous/'figure.svg',out/'figure.svg')
        counts['reused_figure']=True
    else:
        (out/'figure.svg').write_text(figure(pairs,p),'utf8')
        counts['reused_figure']=False
    save(out/'source.json',dict(info,hashes=refs,python=platform.python_version(),sqlite=sqlite3.sqlite_version,
                                version=VERSION,image_key=image_key))
    save(out/'result.json',result)
    audit_output(out,load(out/'result.json'))
    check(all(digest(source(root,k))==v for k,v in refs.items()),'Input changed during run')
    save(out/'manifest.json',{r.name:digest(r) for r in sorted(out.iterdir())})
    return dict(status=result['status'],findings=findings,by_group=result['by_group'][:6],issues=issues,
                checks=['record membership','numeric differences','SVG values and position','summary'],**counts)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['run','refresh','verify'])
    parser.add_argument('input',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('source',nargs='?')
    for name in ('id','condition','value','group','table','registry','registry-id','registry-table','key'):
        parser.add_argument('--'+name)
    parser.add_argument('--better',choices=('lower','higher'))
    parser.add_argument('--unit',default='')
    parser.add_argument('--levels',nargs=2,metavar=('LEFT','RIGHT'))
    parser.add_argument('--keep',action='append',default=[])
    parser.add_argument('--scale',nargs='+')
    for name in ('positive','dedup','exclude-conflicts'):
        parser.add_argument('--'+name,action='store_true')
    args=vars(parser.parse_args())
    root,out,mode=[args.pop(k) for k in ('input','output','mode')]
    check(out.resolve()!=root.resolve() and root.resolve() not in out.resolve().parents,'Keep output outside input')
    out.mkdir(exist_ok=True,parents=True)
    try:
        if mode=='verify':
            check(not (out/'failure.json').exists(),'Last update failed; rerun or refresh before verification')
        use=load(out/'plan.json') if mode!='run' else args
        check(all(use.get(k) for k in ('source','id','condition','levels','value')),'Specify source, --id, --condition, --levels and --value')
        existing=load(out/'manifest.json') if (out/'manifest.json').is_file() else {}
        if existing:
            check('paired.py' in existing,'Use a separate output directory for each analysis type')
        if mode!='run':
            check(existing.get('plan.json')==digest(out/'plan.json'),'Plan changed. Run with explicit arguments.')
        if mode=='refresh':
            def intact(name):
                return (out/name).is_file() and digest(source(out,name))==existing[name]
            if (all(intact(k) for k in existing) and all(digest(out/k)==digest(Path(__file__).with_name(k)) for k in CODE)
                    and not (out/'failure.json').exists()):
                meta=load(out/'source.json')
                unchanged=all(digest(source(root,k))==h for k,h in meta['hashes'].items())
                if (unchanged and (root/'task.md').exists()==('task.md' in meta['hashes']) and
                        meta.get('python')==platform.python_version() and meta.get('sqlite')==sqlite3.sqlite_version
                        and not any((root/str(k+s)).exists() for k in meta['hashes'] for s in ('-wal','-journal'))):
                    report=load(out/'result.json')
                    print(js(dict(status=report['status'],rewritten=[],recomputed_groups=[],reused_figure=True,
                                  reused_groups=[x['group'] for x in report['by_group']])))
                    return 0 if report['status']=='ok' else 1
        with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
            stage=Path(tmp)
            res=build(root,use,stage,out,{} if mode=='verify' else existing)
            expected=load(stage/'manifest.json')
            if mode=='verify':
                altered=[k for k,v in expected.items() if not (out/k).is_file() or digest(out/k)!=v]
                check(not altered and existing==expected,'Mismatch: '+str(altered or ['manifest or obsolete files']))
                print(js(dict(replay='identical',files=len(expected),status=res['status'])))
            else:
                wrote=[]
                for file in sorted(stage.iterdir(),key=lambda f:f.name=='manifest.json'):
                    dst=out/file.name
                    if not dst.is_file() or digest(dst)!=digest(file):
                        os.replace(file,dst)
                        wrote.append(dst.name)
                for name in set(existing)-set(expected):
                    old=out/name
                    if (name.startswith('part-') and name.endswith('.json') or name=='registry.csv') and Path(name).name==name:
                        if old.is_file() and digest(old)==existing[name]:
                            old.unlink()
                (out/'failure.json').unlink(missing_ok=True)
                print(js(dict(res,rewritten=wrote)))
        return 0 if res['status']=='ok' else 1
    except Exception as exc:
        err=dict(status='failed',stage=mode,error=type(exc).__name__,detail=str(exc))
        if mode!='verify':
            save(out/'failure.json',err)
            if not (out/'manifest.json').exists():
                try:
                    err['case_id']=load(source(root,'case.json')).get('case_id')
                except (ValueError,OSError,AttributeError):
                    err['case_id']=None
                save(out/'result.json',err)
        print(js(err),file=sys.stderr)
        return 2


if __name__=='__main__':
    sys.exit(main())
