"""Resolve typed native slots and inspect the drawn geometry of ordinary bar charts."""
from oox import *
import math

TYPE={'table':'tbl','chart':'chart','pic':'pic','grpSp':'obj'}
def types(page,src):
    needed=[]
    for spec in page.get('assets',[]):
        if 'id' in spec:
            n=int(spec.get('from',page.get('from',0)))
            old=src.summary()['pages'][n-1]['objects'] if src and 0<n<=len(src.slides) else []
            name=next((q['kind'] for q in old if q['id']==int(spec['id'])),None)
        else:name='table' if 'table' in spec else 'pic'
        needed.append(TYPE.get(name,'obj'))
    return needed

def choose_layout(t,role,needs):
    """Retain the template sample's master when alternatives have comparable coverage."""
    prior=t.choose(role)
    if not needs or role=='cover':return prior
    def score(l):
        available=[s['type'] for s in l['slots'] if s['box']]
        count=0
        if not any(ty in available for ty in TITLES):return -100
        for ty in needs:
            if ty in available and ty!='obj':count+=1;available.remove(ty)
        return 8*count+4*(l['master']==prior['master'])+4*bool(l['sample_pages'])+2*(l==prior)+3*bool(set(available)&BODY)-9*('subTitle' in available)
    return max(t.layout_info(),key=score)

def assign(page,slots,src):
    needs=types(page,src)
    result=[None]*len(needs)
    remaining=list(slots)
    # Manual index, exact role, interchangeable content. Do not steal a dedicated slot.
    for j,a in enumerate(page.get('assets',[])):
        if 'idx' not in a:continue
        preferred=next((v for v in remaining if v['idx']==int(a['idx'])),None)
        if preferred is None or preferred['type'] not in {needs[j],'obj','body'}:
            page['issues'].append('asset slot missing or incompatible '+str(a['idx']))
            continue
        result[j]=preferred
        remaining.remove(preferred)
    for j,ty in enumerate(needs):
        if result[j]:continue
        options=[v for v in remaining if v['type']==ty]
        if options:
            found=max(options,key=lambda v:v['box'][2]*v['box'][3])
            result[j]=found
            remaining.remove(found)
    for j in range(len(needs)):
        if result[j]:continue
        free=next((s for s in remaining if s['type'] in ('obj','body')),None)
        if free is not None:result[j]=free;remaining.remove(free)
    return result

def bar_series(part):
    """Scope: one 2-D bar/column plot with one linear value axis."""
    plot=first(part,'.//c:plotArea')
    series=allof(plot,'.//c:ser')
    axes=allof(plot,'c:valAx')
    bars=first(plot,'c:barChart')
    if not series or len(axes)!=1 or bars is None or len(allof(bars,'c:ser'))!=len(series):return None
    if len(series)>1:
        if first(bars,'c:grouping[@val="clustered"]') is None:return None
        overlap=first(bars,'c:overlap')
        if overlap is not None and overlap.get('val')!='0':return None
    axis=axes[0]
    if first(axis,'.//c:logBase') is not None:return None
    if first(bars,'c:grouping[@val="percentStacked"]') is not None:return None
    cols=[]
    try:
        for ser in sorted(series,key=lambda s:int(first(s,'c:order').get('val')) if first(s,'c:order') is not None else 0):
            pts=sorted(allof(ser,'c:val//c:pt'),key=lambda q:int(q.get('idx')))
            if len(series)>1 and [int(v.get('idx')) for v in pts]!=list(range(len(pts))):return None
            cols.append([float(first(v,'c:v').text) for v in pts])
        if len({len(v) for v in cols})!=1:return None
        values=[v for cluster in zip(*cols) for v in cluster]
    except (TypeError,ValueError,AttributeError):return None
    if not values or not all(map(math.isfinite,values)):return None
    direction=first(bars,'c:barDir')
    orientation=first(axis,'c:scaling/c:orientation')
    category=first(plot,'c:catAx')
    as_row=direction is not None and direction.get('val')=='bar'
    reverse=first(category,'c:scaling/c:orientation[@val="maxMin"]') is not None
    keys=[v.text for v in allof(series[0],'c:cat//c:pt/c:v') if v.text]
    names=[v.text for obj in series for v in allof(obj,'c:tx//c:v') if v.text]
    return dict(values=values,series_count=len(series),legend=first(part,'.//c:legend') is not None,
                categories=keys,series_names=names,horizontal=as_row,reverse_value=orientation is not None and orientation.get('val')=='maxMin',
                reverse_order=reverse!=as_row,labels=first(bars,'.//c:showVal[@val="1"]') is not None)

def fix_axis(parts,chart,locked):
    part=parse(parts[chart])
    info=bar_series(part)
    if not info:return []
    values=info['values']
    scale=first(part,'.//c:valAx/c:scaling')
    changes=[]
    for k,bad in [('min',lambda x:min(values)<x),('max',lambda x:max(values)>x)]:
        bound=first(scale,'c:'+k)
        if bound is not None and bad(float(bound.get('val'))):
            if locked:raise ValueError('fixed axis clips data: '+k+'='+bound.get('val'))
            changes.append(k+' '+bound.get('val')+' → auto')
            scale.remove(bound)
    # Keep category labels out of the signed plotting region.
    if min(values)<0<max(values):
        cat=first(part,'.//c:catAx')
        if cat is not None and not locked:
            label=first(cat,'c:tickLblPos')
            if label is None:
                label=X.Element(tag('c:tickLblPos'),val='low')
                before=next((n for n in cat if loc(n) in ('spPr','txPr','crossAx')),None)
                if before is None:cat.append(label)
                else:before.addprevious(label)
                changes.append('category labels at outer edge')
            elif label.get('val')=='nextTo':
                label.set('val','low')
                changes.append('category labels at outer edge')
    legend=first(part,'.//c:legend')
    if not locked and info['series_count']>1 and legend is not None and first(legend,'c:txPr') is None:
        tx=X.Element(tag('c:txPr'))
        sub(tx,'a:bodyPr');sub(tx,'a:lstStyle')
        sub(sub(sub(tx,'a:p'),'a:pPr'),'a:defRPr',sz=1400)
        ext=first(legend,'c:extLst')
        if ext is not None:ext.addprevious(tx)
        else:legend.append(tx)
        changes.append('unspecified legend text set to 14 pt')
    if changes:parts[chart]=xml(part)
    return changes

def drawn_bars(page,box,info,paths):
    """Store signed endpoints from the exported PDF, independent of label text."""
    values=info['values']
    horizontal=info['horizontal']
    sequence=[v for v in (values[::-1] if info['reverse_order'] else values) if v!=0]
    if not sequence or min(values)>=0 or max(values)<=0:
        return {'state':'not_mixed','count':len(values)}
    marks=[]
    for path in paths:
        color=path.get('fill')
        r=path['rect']
        if not color or not box.contains(r) or r.width<1 or r.height<1:continue
        if min(color)>.94 or r.width>.94*box.width or r.height>.94*box.height:continue
        if len(path['items'])>8:continue
        if horizontal:marks.append((r.y0,r.x0,r.x1))
        else:marks.append((r.x0,r.y0,r.y1))
    marks=sorted(set(marks))
    if info.get('legend') and len(marks)>len(sequence):
        # Legend swatches are small squares. Remove only a full set, never arbitrary marks.
        rects=[p['rect'] for p in paths if p.get('fill') and box.contains(p['rect'])]
        swatches={(r.y0,r.x0,r.x1) if horizontal else (r.x0,r.y0,r.y1) for r in rects
                  if abs(r.width-r.height)<.6 and max(r.width,r.height)<16}
        filtered=[p for p in marks if p not in swatches]
        if len(filtered)==len(sequence) and len(marks)-len(filtered)==info['series_count']:marks=filtered
    report=dict(state='review',axis='x' if horizontal else 'y',expected=len(sequence),drawn=len(marks))
    if len(marks)!=len(sequence):
        report['reason']='visible mark count differs from nonzero values'
        return report
    # Screen space increases downwards. A reverse scale changes which endpoint is zero.
    orientation=(1 if horizontal else -1)*(-1 if info['reverse_value'] else 1)
    signed=[]
    origins=[]
    ratios=[]
    for (position,a,b),v in zip(marks,sequence):
        rises=v*orientation>0
        origins.append(a if rises else b)
        signed.append(dict(value=v,origin_pt=round(origins[-1],2),tip_pt=round(b if rises else a,2)))
        ratios.append((b-a)/abs(v))
    spread=max(origins)-min(origins)
    report.update(bars=signed,baseline_spread_pt=round(spread,2))
    if spread>1.5:
        report['reason']='bars do not extend from a common zero in the expected directions'
    elif max(abs((b-a)-abs(v)*sorted(ratios)[len(ratios)//2]) for (_,a,b),v in zip(marks,sequence))>2:
        report['reason']='bar length and value are inconsistent'
    else:
        report['state']='verified'
        report['zero_pt']=round(sum(origins)/len(origins),2)
    return report
