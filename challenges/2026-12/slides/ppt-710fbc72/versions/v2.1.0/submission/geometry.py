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

def single_series(part):
    """Scope: one 2-D bar/column series, one linear primary value axis."""
    plot=first(part,'.//c:plotArea')
    series=allof(plot,'.//c:ser')
    axes=allof(plot,'c:valAx')
    bars=first(plot,'c:barChart')
    if len(series)!=1 or len(axes)!=1 or bars is None:return None
    axis=axes[0]
    if first(axis,'.//c:logBase') is not None:return None
    if first(bars,'c:grouping[@val="percentStacked"]') is not None:return None
    pts=allof(series[0],'c:val//c:pt')
    try:
        values=[float(first(v,'c:v').text) for v in sorted(pts,key=lambda q:int(q.get('idx')))]
    except (TypeError,ValueError,AttributeError):return None
    if not values or not all(map(math.isfinite,values)):return None
    direction=first(bars,'c:barDir')
    orientation=first(axis,'c:scaling/c:orientation')
    category=first(plot,'c:catAx')
    as_row=direction is not None and direction.get('val')=='bar'
    reverse=first(category,'c:scaling/c:orientation[@val="maxMin"]') is not None
    return dict(values=values,horizontal=as_row,reverse_value=orientation is not None and orientation.get('val')=='maxMin',
                reverse_order=reverse!=as_row,labels=first(bars,'.//c:showVal[@val="1"]') is not None)

def fix_axis(parts,chart,locked):
    part=parse(parts[chart])
    info=single_series(part)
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
