"""Use an offline SVG viewport to assess and, when requested, translate an intact legend."""
from base64 import b64encode
from copy import deepcopy
from itertools import product
import math
import xml.etree.ElementTree as ET

from extract import parse_svg, require
from draw import fmt, elem

_CAPTIONS = r"""groups => {
 const items=[];
 const node=id=>document.getElementById(id);
 const bounds=el=>{const r=el.getBoundingClientRect();return [r.left,r.top,r.right,r.bottom]};
 for(const group of groups){
   const frame=bounds(node(group.node_id));
   const all=[...group.text_ids,...group.object_ids.filter(id=>id!==group.node_id)];
   for(const id of group.caption_ids){
      const t=node(id),b=bounds(t),m=t.getScreenCTM(),f=getComputedStyle(t);
      const crossed=b[0]<frame[0]+8||b[2]>frame[2]-8;
      const outside=b[1]<frame[1]+2||b[3]>frame[3]-2;
      const hits=all.filter(k=>k!==id).filter(k=>{
         const v=bounds(node(k));
         return Math.min(b[2],v[2])>Math.max(b[0],v[0]) && Math.min(b[3],v[3])>Math.max(b[1],v[1])
      });
      const choices=[];
      if(crossed && !t.children.length && t.textContent.length<256){
        const raw=t.textContent;
        for (const match of raw.matchAll(/\s+/gu)){
          const i=match.index, j=i+match[0].length;
          if(i>0 && j<raw.length) {
            const a=t.getSubStringLength(0,i),c=t.getSubStringLength(j,raw.length-j);
            const width=Math.max(a,c)*Math.hypot(m.a,m.b);
            if(width<=frame[2]-frame[0]-16) choices.push([Math.abs(a-c),raw.slice(0,j),raw.slice(j)]);
          }
        }
      }
      choices.sort((a,b)=>a[0]-b[0]);
      items.push({id,crossed,outside,hits,parts:choices.length?choices[0].slice(1):null,
         size:parseFloat(f.fontSize),center:f.textAnchor==='middle',straight:Math.abs(m.b)+Math.abs(m.c)<1e-6});
   }
 }
 return items;
}"""

_MEASURE = r"""ids => {
  const find = id => document.getElementById(id);
  const root = document.documentElement, boxes=[], words=[], parts=[];
  const rect = n => {
    const r=n.getBoundingClientRect(), c=getComputedStyle(n), a=n.getScreenCTM();
    const scale=Math.max(Math.hypot(a.a,a.b), Math.hypot(a.c,a.d));
    let d=c.stroke==='none'?0:Number.parseFloat(c.strokeWidth)*scale/2;
    return [r.left-d,r.top-d,r.right+d,r.bottom+d]
  };
  const keys=ids.map(find);
  const printed=n=>!n.closest('defs,clipPath,mask,pattern,marker,symbol') &&
     getComputedStyle(n).visibility==='visible' && n.getClientRects().length;
  const scope=el=>keys.findIndex(k=>k.contains(el));
  const screen=rect(root);
  [...root.querySelectorAll('text,tspan,rect,line,path,polygon,polyline,ellipse,circle,use')].forEach(n=>{
    if(!printed(n))return;
    const b=rect(n), i=scope(n), label=n.id || n.textContent.trim().slice(0,34);
    if(n.localName==='text')words.push([label,b,i]);
    if(n.localName==='tspan'&&n.hasAttribute('baseline-shift')){
      const s=getComputedStyle(n);
      parts.push([label,n.getAttribute('baseline-shift'),s.baselineShift,s.fontSize]);
    }
    if(i<0 && !(n.localName==='rect' && b[0]<=0 && b[1]<=0 &&
      b[2]>=screen[2] && b[3]>=screen[3]))boxes.push(b);
  });
  const rows=keys.map(n=>{
    const m=n.parentElement.getScreenCTM().inverse();
    const guarded=!!n.closest('[clip-path],[mask],[data-protect="true"],[data-protect="1"]');
    return {id:n.id, box:rect(n), inverse:[m.a,m.b,m.c,m.d], guarded};
  });
  return {rows,boxes,words,parts,screen};
}"""


def _union(boxes):
    return [op(values) for values,op in zip(zip(*boxes),(min,min,max,max))]


def _touch(a,b,gap=0):
    return (a[0] < b[2]+gap and b[0] < a[2]+gap and
            a[1] < b[3]+gap and b[1] < a[3]+gap)


def _shift(b,x,y):
    return [b[0]+x,b[1]+y,b[2]+x,b[3]+y]


def _outside(b,w,h):
    return min(b[0],b[1],w-b[2],h-b[3]) < -.05


def _move(block,obstacles,w,h):
    # A fixed-size box can enter or leave free space at the edge of another box.
    margin=6
    l,t,r,b=block
    xmin,xmax=math.ceil(margin-l),math.floor(w-margin-r)
    ymin,ymax=math.ceil(margin-t),math.floor(h-margin-b)
    require(xmin<=xmax and ymin<=ymax,'legend exceeds canvas; manual placement required')
    xs={0,xmin,xmax}
    ys={0,ymin,ymax}
    for a,c,d,e in obstacles:
        xs.update((math.ceil(d+margin-l),math.floor(a-margin-r)))
        ys.update((math.ceil(e+margin-t),math.floor(c-margin-b)))
    xs=[x for x in xs if xmin<=x<=xmax]
    ys=[y for y in ys if ymin<=y<=ymax]
    require(len(xs)*len(ys)<=50000,'dense plot; approve a legend position manually')
    for x,y in sorted(product(xs,ys),key=lambda p:(p[0]**2+p[1]**2,abs(p[1]),p)):
        shifted=_shift(block,x,y)
        if not any(_touch(shifted,q,margin-.05) for q in obstacles):
            return x,y
    raise ValueError('no unobstructed legend slot; review manually without changing the measurements')


def assess(svg,uses,w,h,fit,protect,snapshot=None,fit_labels=False):
    ids=[u['node_id'] for u in uses if u.get('kind')=='legend']
    captions=[u for u in uses if u.get('caption_ids')] if fit_labels else []
    if not ids and not captions:
        return None,None
    from playwright.sync_api import sync_playwright

    def measure(page):
        clone=deepcopy(svg)
        clone.set('width',str(w))
        clone.set('height',str(h))
        payload=ET.tostring(clone,encoding='utf8',xml_declaration=True)
        parse_svg(payload)
        page.goto('data:image/svg+xml;base64,'+b64encode(payload).decode('ascii'),wait_until='load')
        metrics=page.evaluate(_MEASURE,ids)
        require(all(abs(x-y)<.1 for x,y in zip(metrics['screen'],[0,0,w,h])),
                'CSS changes the viewport; inspect the original canvas')
        return metrics

    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,timeout=18000)
        try:
            page=browser.new_page(viewport={'width':w,'height':h},offline=True,java_script_enabled=False)
            page.set_default_timeout(12000)
            first=last=measure(page)
            wrapped=[]
            if captions:
                nodes={e.get('id'):e for e in svg.iter() if e.get('id')}
                for candidate in page.evaluate(_CAPTIONS,captions):
                    if not candidate['crossed']:
                        continue
                    k=candidate['id']
                    t=nodes[k]
                    require(candidate['parts'] and candidate['straight'] and candidate['center'] and
                            not list(t) and t.get('x') and t.get('y') and not t.get('dy') and
                            not t.get('dx') and k not in protect,
                            'cannot wrap caption without changing locked geometry: '+k)
                    x,y=t.get('x'),float(t.get('y').removesuffix('px'))
                    t.text=None
                    for i,part in enumerate(candidate['parts']):
                        span=elem(t,'tspan',x=x,y=y+(i-.5)*candidate['size']*1.16)
                        span.set('style','font:inherit !important;fill:inherit !important;baseline-shift:baseline !important')
                        span.text=part
                    wrapped.append(k)
                if wrapped:
                    first=last=measure(page)
                for candidate in page.evaluate(_CAPTIONS,captions):
                    require(not (candidate['crossed'] or candidate['outside'] or candidate['hits']),
                            'insufficient room for caption '+candidate['id']+'; review layout or retain original wording')
            rows=first['rows']
            clipped=[row['id'] for row in rows if _outside(row['box'],w,h)]
            blocked=[row['id'] for row in rows if any(_touch(row['box'],q) for q in first['boxes'])]
            collisions=[a['id'] for i,a in enumerate(rows) for b in rows[:i] if _touch(a['box'],b['box'])]
            dx,dy=0,0
            if fit:
                require(not collisions,'legend entries overlap each other; re-space the rows manually')
            if fit and (clipped or blocked):
                block=_union([r['box'] for r in rows])
                dx,dy=_move(block,first['boxes'],w,h)
                by_id={e.get('id'):e for e in svg.iter()}
                for row in rows:
                    el=by_id[row['id']]
                    require(el.tag.rsplit('}',1)[-1]=='g' and not row['guarded'] and
                            not any(e.get('id') in protect or e.get('data-protect') in ('true','1') for e in el.iter()),
                            'only unprotected, unclipped legend groups may be translated')
                    a,b,c,d=row['inverse']
                    move=f'translate({fmt(a*dx+c*dy)} {fmt(b*dx+d*dy)})'
                    el.set('transform',(move+' '+el.get('transform','')).rstrip())
                last=measure(page)
                for before,after in zip(rows,last['rows']):
                    b=after['box']
                    require(not _outside(b,w,h) and not any(_touch(b,q) for q in last['boxes']) and
                            all(abs(i-j)<.1 for i,j in zip(_shift(before['box'],dx,dy),b)),
                            'CSS or clipping prevents safe legend placement; inspect locally')
            outside=[label for label,box,_ in last['words'] if _outside(box,w,h)]
            shifts=[label for label,asked,actual,_ in last['parts']
                    if asked in ('sub','super') and actual!=asked]
            overlaps=[] if (dx or dy) else sorted(set(blocked+collisions))
            report=dict(viewport=[w,h],legend_shift_px=[dx,dy],before_outside=clipped,
                        outside_text=outside,overlap_candidates=overlaps,script_conflicts=shifts)
            if captions:
                report['wrapped']=wrapped
            preview=None
            if snapshot is not None:
                data=ET.tostring(svg,encoding='utf-8',xml_declaration=True)
                preview=snapshot(browser,data,w,h)
            return report,preview
        finally:
            browser.close()
