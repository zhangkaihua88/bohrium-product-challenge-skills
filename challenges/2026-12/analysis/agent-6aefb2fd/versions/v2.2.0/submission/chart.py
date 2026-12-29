"""Editable SVG from the same unrounded records. No graphics libraries required."""
from html import escape
import math


def make_svg(rows, result, plan, overlay=None):
    fields = plan['measures']
    groups = list(dict.fromkeys(r['_group'] for r in rows))
    left = max(178,min(435,max(len(g) for g in groups)*13+85))
    right = left + 630
    width = right + 62
    content = []
    def line(x1,y1,x2,y2,col,w=1):
        content.append(f'<line x1="{x1:.3f}" x2="{x2:.3f}" y1="{y1}" y2="{y2}" '
                       f'stroke="{col}" stroke-width="{w}" stroke-linecap="round"/>')
    def label(x,y,text,size=14,clr='#304762',anchor='start',weight=400):
        content.append(f'<text x="{x:.3f}" y="{y}" font-size="{size}" font-weight="{weight}" '
                       f'fill="{clr}" text-anchor="{anchor}">{escape(str(text))}</text>')
    def rect(x,y,w,h,c,rad=0):
        content.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rad}" fill="{c}"/>')
    def scale(lo,hi):
        span = hi-lo if hi>lo else max(abs(lo),1)
        rough = span/6
        unit = 10**math.floor(math.log10(rough))
        step = next(t for t in [1,2,2.5,5,10] if t*unit >= rough)*unit
        a,b = math.floor(lo/step),math.ceil(hi/step)
        if a==b:
            a -= 1
            b += 1
        return [i*step for i in range(a,b+1)]
    label(28,36,'Sample distributions',24,'#14384a',weight=700)
    label(28,61,'Dot = record    /    Orange = IQR flag (retained)    /    Band = Q1 to Q3    /    Dark tick = median    /    Diamond = mean',13)
    pos = 84
    copies=overlay.get('_counterparts',{}) if overlay else {}
    if copies:
        label(28,84,'Linked triangle = second export in primary units. Sample summaries use primary records only.',13)
        pos = 102
    data = {(v['group'],v['field']):v for v in result['by_group']}
    for k,spec in fields.items():
        points = [r[k] for r in rows if r[k] is not None]
        if not points:
            continue
        peers=copies if overlay and k==overlay['measure'] else {}
        points.extend(peers.values())
        ticks = scale(min(points), max(points))
        def xp(v):
            return left + (right-left)*(v-ticks[0])/(ticks[-1]-ticks[0])
        title = spec.get('label') or k
        if spec.get('unit'):
            title += '  ['+spec['unit']+']'
        rect(18,pos,width-36,40,'#e6f3f1',8)
        label(32,pos+26,title,17,'#0b605c',weight=700)
        top = pos+56
        bottom = top+len(groups)*78
        for t in ticks:
            x = xp(t)
            line(x,top,x,bottom,'#d4e1e8')
            label(x,bottom+21,format(t,'.6g'),13,anchor='middle')
        for i,g in enumerate(groups):
            y = top+39+i*78
            summary = data[g,k]
            label(32,y-3,g,15,weight=600)
            label(32,y+15,'n = '+str(summary['n']),12)
            if not summary['n']:
                continue
            line(left,y,right,y,'#dfe7ea')
            q1,q3,mid,avg = [xp(summary[v]) for v in ('q1','q3','median','mean')]
            rect(q1,y-17,max(1,q3-q1),34,'#bfe4df',3)
            line(mid,y-19,mid,y+19,'#194b58',2)
            selected = [r for r in rows if r['_group']==g and r[k] is not None]
            rad = 4.3 if len(selected)<30 else 2.8
            for j,r in enumerate(selected):
                x = xp(r[k])
                yj = y + (((j*3)%7)-3)*5.4 if len(selected)<8 else y+((j*.618034)%1-.5)*34
                desc = f"record {r['_record']} | {r['_sample']} | {k} = {r[k]}"
                if r['_record'] in peers:
                    second=peers[r['_record']]
                    x2=xp(second)
                    y2=yj+6
                    line(x,yj,x2,y2,'#8472b9',1.5)
                    content.append(f'<path data-copy="{second}" data-row="{r["_record"]}" d="M{x2:.4f} {y2:.4f} l-4 7 8 0 Z" '
                                   f'fill="#63439e"><title>{escape(str(r["_sample"]))}: {second}</title></path>')
                color = '#bc4900' if k in r['_flags'] else '#076f78'
                attrs = f'data-record="{r["_record"]}" data-field="{escape(k)}" data-value="{r[k]}"'
                content.append(f'<circle {attrs} cx="{x:.3f}" cy="{yj:.3f}" r="{rad}" fill="{color}" '
                               f'fill-opacity="0.78" stroke="white" stroke-width=".5"><title>{escape(desc)}</title></circle>')
                if k in r['_flags'] and len(selected)<18 and sum(k in obs['_flags'] for obs in selected)==1:
                    anchor = 'end' if x>left+460 else 'start'
                    offset = -10 if anchor=='end' else 10
                    label(x+offset,y+6,str(r['_sample'])+'  |  '+format(r[k],'.5g'),13,'#a64516',anchor)
            content.append(f'<path d="M{avg:.3f} {y-30} l6 6 -6 6 -6 -6 Z" fill="#272957"/>')
            line(28,y+38,width-28,y+38,'#eef3f5')
        pos = bottom+42
    if overlay:
        series=[v for v in [overlay]+overlay['by_group'] if v['lower'] is not None]
        if series:
            bounds=[r[k] for r in series for k in ('lower','upper')]
            cap=overlay.get('limit')
            if cap is not None:
                bounds.append(float(cap))
            ticks=scale(min(bounds),max(bounds))
            axis=lambda v:left+(right-left)*(v-ticks[0])/(ticks[-1]-ticks[0])
            rect(18,pos,width-36,40,'#e6f3f1',8)
            label(32,pos+26,'Possible means  /  '+str(overlay['measure'])+'  ['+str(overlay['unit'])+']',17,'#0b605c',weight=700)
            label(32,pos+64,'Band = independently selectable values    /    Navy = primary    /    Teal = replica    /    Orange = limit',13)
            top=pos+78
            base=top+52*len(series)
            for t in ticks:
                line(axis(t),top,axis(t),base,'#dce6e9')
                label(axis(t),base+20,format(t,'.6g'),13,anchor='middle')
            if cap is not None:
                line(axis(float(cap)),top,axis(float(cap)),base,'#bf5b20',2)
            for i,r in enumerate(series):
                y=top+i*52+25
                x1,x2=axis(r['lower']),axis(r['upper'])
                label(32,y-3,r.get('group') or 'All',14,weight=600)
                label(32,y+14,'[%.6g, %.6g]'%(r['lower'],r['upper']),12)
                content.append(f'<line data-low="{r["lower"]}" data-high="{r["upper"]}" x1="{x1:.6f}" x2="{x2:.6f}" '
                               f'y1="{y}" y2="{y}" stroke="#658daa" stroke-width="10" stroke-linecap="round" opacity=".65"/>')
                line(axis(r['primary_mean']),y-13,axis(r['primary_mean']),y-1,'#182b57',4)
                line(axis(r['replica_mean']),y+1,axis(r['replica_mean']),y+13,'#007669',4)
            pos=base+42
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{pos}" '
            f'viewBox="0 0 {width} {pos}" font-family="Arial, sans-serif">\n'
            '<title>Observed values by group</title><rect width="100%" height="100%" fill="white"/>\n'
            + '\n'.join(content)+'\n</svg>\n')
