"""Use an offline SVG viewport to assess and, when requested, translate an intact legend."""
from base64 import b64encode
from copy import deepcopy
from itertools import product
import math
import xml.etree.ElementTree as ET

from extract import parse_svg, require
from draw import fmt,elem

# Measure actual glyph runs inside the source outline, including non-rectangular nodes.
# The trial tree exists only in an offline viewport. Serialize the winning line breaks below.
_LABELS=r"""([jobs,check]) => jobs.map(({id,frame,avoid})=>{
  const get=k=>document.getElementById(k), n=get(id), shape=get(frame);
  const inv=shape.getScreenCTM().inverse(), s=getComputedStyle(n);
  const blocked=avoid.map(i=>get(i).getBoundingClientRect());
  const ok=b=>{
    for(const x of [b.left-3,b.right+3]) for(const y of [b.top-3,b.bottom+3]){
      if(!shape.isPointInFill(new DOMPoint(x,y).matrixTransform(inv)))return false;
    }
    return !blocked.some(r=>r.left<b.right+2 && b.left<r.right+2 && r.top<b.bottom+2 && b.top<r.bottom+2)
  };
  const fits=()=>{
    const rows=Array.from(n.children.length?n.children:[n],e=>e.getBoundingClientRect());
    return rows.every((b,i)=>ok(b) && (!i||rows[i-1].bottom<=b.top+.1))
  };
  if(fits())return {id};
  if(check||n.children.length||s.textAnchor!=='middle'||n.hasAttribute('dx')||n.hasAttribute('dy')||
     n.closest('[clip-path],[mask],[data-protect="true"],[data-protect="1"]')||
     !n.hasAttribute('x')||!n.hasAttribute('y'))return {id,failed:true};
  const x=n.getAttribute('x'), y=parseFloat(n.getAttribute('y')), h=parseFloat(s.fontSize)*1.22;
  const txt=n.textContent;
  const cuts=[];
  for(let i=1;i<txt.length;i++)if(txt[i-1]===' '||/^\p{Script=Han}{2}$/u.test(txt.slice(i-1,i+1)))cuts.push(i);
  if(!cuts.length||cuts.length>25)return {id,failed:true};
  const css='font:inherit !important;fill:inherit !important;baseline-shift:baseline !important';
  let best=null;
  const trial=(at,offset)=>{
    const parts=[...at,txt.length].map((p,i)=>txt.slice(i?at[i-1]:0,p));
    const rows=parts.map((text,i)=>({text,x,y:y+(i-(parts.length-1)/2+offset)*h}));
    n.replaceChildren(...rows.map(row=>{
      const e=document.createElementNS(n.namespaceURI,'tspan'); e.textContent=row.text;
      for(const key of ['x','y'])e.setAttribute(key,row[key]);
      e.setAttribute('style',css); return e
    }));
    // Keep the actual word space in editable XML while centering the printed letters.
    Array.from(n.children).forEach((e,i)=>{
      if(!rows[i].text.endsWith(' '))return;
      const end=e.getNumberOfChars()-1;
      if(end>=0 && e.textContent.length===end+1){
        rows[i].x=parseFloat(x)+e.getSubStringLength(end,1)/2;
        e.setAttribute('x',rows[i].x);
      }
    });
    if(!fits())return;
    const width=Math.max(...Array.from(n.children,e=>e.getComputedTextLength()));
    if(!best||width<best.width)best={id,rows,width,css};
  };
  for(const lines of [2,3]){
    for(const off of [0,-.25,.25,-.5,.5]){
      for(const i of cuts){
        if(lines===2)trial([i],off);
        else for(const j of cuts)if(j>i)trial([i,j],off)
      }
      if(best)break
    }
    if(best)break
  }
  n.textContent=txt;
  return best||{id,failed:true}
})"""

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


def assess(svg,uses,w,h,fit,protect,snapshot=None):
    ids=[u['node_id'] for u in uses if u.get('kind')=='legend']
    jobs=[dict(id=k,frame=u['frame_id'],avoid=[v for v in u['text_ids'] if v!=k]+
               [p['asset_id'] for p in u.get('placements',[])])
          for u in uses for k in u.get('caption_ids',[]) if k not in protect]
    if not ids and not jobs:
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
            if jobs:
                by_id={e.get('id'):e for e in svg.iter()}
                for line in page.evaluate(_LABELS,[jobs,False]):
                    key=line['id']
                    require(not line.get('failed'),'insufficient room for caption '+key+' at the requested size')
                    if line.get('rows'):
                        node=by_id[key]
                        node.text=None
                        for r in line['rows']:
                            span=elem(node,'tspan',x=r['x'],y=r['y'],style=line['css'])
                            span.text=r['text']
                        wrapped.append(key)
                if wrapped:
                    first=last=measure(page)
                    for line in page.evaluate(_LABELS,[jobs,True]):
                        require(not line.get('failed'),'label overlaps frame or reading: '+line['id'])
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
            if jobs:
                report.update(wrapped=wrapped,caption_checks=len(jobs))
            preview=None
            if snapshot is not None:
                data=ET.tostring(svg,encoding='utf-8',xml_declaration=True)
                preview=snapshot(browser,data,w,h)
            return report,preview
        finally:
            browser.close()
