"""Live texts and per-occurrence, namespaced vector graphics."""
import copy
import math
import shutil
import subprocess
import unicodedata
from functools import lru_cache
import xml.etree.ElementTree as ET

from extract import NS, LINK, DEFAULT, digest, label, num, parse_svg, require, tag, texts, under, view


def fmt(n):
    return f'{n:.6f}'.rstrip('0').rstrip('.') if isinstance(n,float) else str(n)


def elem(parent, name, **args):
    return ET.SubElement(parent,'{'+NS+'}'+name,{k.replace('_','-'):fmt(v) for k,v in args.items() if v is not None})


def normalize(src):
    unknown=set(src)-set(DEFAULT)
    require(not unknown, f'unknown theme keys: {unknown}')
    t={**DEFAULT, **src}
    for k,v in DEFAULT.items():
        if isinstance(v,int):
            t[k]=num(t[k])
            require(math.isfinite(t[k]) and (t[k]>=0 if k in ('gap','padding','radius') else t[k]>0), 'invalid '+k)
    for k,base in [('arrow','stroke'),('arrow_width','width'),('title','ink')]:
        if k not in src:
            t[k]=t[base]
    return t


def symbol(parent, folder, src, sid, box, *, axes=(1.,1.), isolate=False):
    """Fit whole viewBox. Rewrite IDs and local references as one unit."""
    data=under(folder,src).read_bytes()
    icon=parse_svg(data)
    require(not any(tag(c)=='style' for c in icon.iter()), 'inline asset CSS before composing '+src)
    ids={c.get('id'):sid+'-'+c.get('id') for c in icon.iter() if c.get('id')}
    for c in icon.iter():
        if c.get('id'):
            c.set('id',ids[c.get('id')])
        for k,v in list(c.items()):
            if k.rsplit('}',1)[-1]=='href' and v.startswith('#'):
                v='#'+ids[v[1:]]
            if k in ('aria-labelledby','aria-describedby'):
                v=' '.join(ids.get(a,a) for a in v.split())
            c.set(k,LINK.sub(lambda m:'url(#'+ids[m[1]]+')', v))
    x,y,w,h=box
    bx,by,bw,bh=view(icon)
    length=min(w*axes[0]/bw,h*axes[1]/bh)
    sx,sy=length/axes[0],length/axes[1]
    tx=x+(w-bw*sx)/2-bx*sx
    ty=y+(h-bh*sy)/2-by*sy
    scale=fmt(sx) if abs(sx-sy)<1e-10 else fmt(sx)+' '+fmt(sy)
    g=elem(parent,'g',id=sid,data_asset=src,data_sha256=digest(data),
           data_viewbox=' '.join(map(fmt,(bx,by,bw,bh))),
           transform=f'translate({fmt(tx)} {fmt(ty)}) scale({scale})')
    inner=elem(g,'g')
    inner.attrib.update({k:v for k,v in icon.items() if k not in
                         {'x','y','width','height','viewBox','preserveAspectRatio','version','overflow'}})
    inner.extend(list(icon))
    if isolate:
        from placements import protect_paints
        protect_paints(g)
    return digest(data)


@lru_cache(maxsize=64)
def face(font,weight):
    try:
        from PIL import ImageFont
        family=font.split(',')[0].strip(' "\'')
        bold=str(weight) in ('bold','600','700','800','900')
        options=[family.replace(' ','').lower()+('bd' if bold else '')+'.ttf']
        try:
            return ImageFont.truetype(options[0],100)
        except OSError:
            pass
        if shutil.which('fc-match'):
            path=subprocess.run(['fc-match','--format=%{file}','--',family+(':bold' if bold else '')],
                                capture_output=True,text=True,timeout=4).stdout
            if path:
                options.append(path)
        for name in options[1:]:
            try:
                return ImageFont.truetype(name,100)
            except OSError:
                pass
    except (ImportError,OSError,subprocess.TimeoutExpired):
        pass


def width(text,family,size,weight):
    font=face(family,weight)
    if font and hasattr(font,'getlength') and not any(unicodedata.east_asian_width(c) in 'WF' for c in text):
        return font.getlength(text)*size/100
    def advance(c):
        if unicodedata.combining(c):
            return 0
        if unicodedata.east_asian_width(c) in 'WF':
            return 1.02
        if c in 'liI.|!, :;\'"':
            return .32
        if c in 'WmM@%':
            return .92
        return .68 if c.isupper() else .56
    return sum(map(advance,text))*size*(1 if str(weight) in ('400','normal') else 1.055)


def hits(a,b,tol=.1):
    x,y,w,h=a
    X,Y,W,H=b
    return max(x,X)<min(x+w,X+W)-tol and max(y,Y)<min(y+h,Y+H)-tol


def contains(main,sub):
    x,y,w,h=main
    X,Y,W,H=sub
    return X>=x-.01 and Y>=y-.01 and X+W<=x+w+.01 and Y+H<=y+h+.01


def box_ok(box):
    return len(box)==4 and all(math.isfinite(q) for q in box) and min(box[-2:])>0


def props(t,kind):
    return {'title':(t['title_size'],t['title'],t['title_weight']),
            'note':(t['note_size'],t['note'],'normal'),
            'label':(t['size'],t['ink'],t['weight'])}[kind]


def content(root,plan,item):
    raw=[label(e) for e in texts(root)]
    override=item.get('replace',{})
    return raw,[override.get(str(i),plan.get('terms',{}).get(s,s)) for i,s in enumerate(raw)]


def linear(folder,plan,item,root,theme):
    originals,words=content(root,plan,item)
    nodes,extras=item['nodes'],item.get('extras',[])
    refs=[i for n in nodes for i in n['text']]+[x['text'] for x in extras]
    require(nodes and sorted(refs)==list(range(len(words))), 'account once for every source text, including titles and notes')
    require(len(nodes)==item.get('count',len(nodes)), 'source count disagrees')
    direction=item['direction']
    require(direction in ('TB','BT','LR','RL'), 'set direction to LR, RL, TB or BT')
    vertical=direction in ('TB','BT')
    canvas=view(root)
    _,_,W,H=canvas
    output=ET.Element('{'+NS+'}svg',{'width':root.get('width',fmt(W)),
        'height':root.get('height',fmt(H)),'viewBox':' '.join(map(fmt,canvas)),
        'font-family':theme['font'],'data-direction':direction,'data-source':item['source']})
    titles=[words[e['text']] for e in extras if e.get('role')=='title']
    elem(output,'title').text=titles[0] if titles else item['name']
    elem(output,'desc').text=' → '.join(' · '.join(words[j] for j in n['text']) for n in nodes)
    elem(output,'rect',id='paper',x=canvas[0],y=canvas[1],width=W,height=H,fill=theme['paper'])
    taken=[]
    uses=[]
    issues=[]
    def reserve(box,name):
        require(box_ok(box) and contains(canvas,box), f'{name} crosses canvas {canvas}: {box}')
        for other,who in taken:
            require(not hits(box,other), f'{who} overlaps {name}')
        taken.append((box,name))

    def write(g,i,t,x,y,role,anchor='middle',box=None):
        s,color,weight=props(t,role)
        word=words[i]
        require(isinstance(word,str) and word.strip() and '\n' not in word,'use distinct source text lines')
        w=width(word,t['font'],s,weight)
        left=x-{'middle':.5,'start':0,'end':1}[anchor]*w
        rect=[left,y-.85*s,w,1.12*s]
        if box:
            a,b,c,d=box
            require(contains([a+2,b+1,c-4,d-2],rect), f'text {i} too large for node: {word}, width≈{w:.1f}. Widen node or choose another permitted layout.')
            if w+2*t['padding']>c:
                issues.append(f'review side bearing, text {i}: {word}')
        else:
            reserve(rect, 'text '+str(i))
        el=elem(g,'text',id='text-'+str(i),data_source_index=i,x=x,y=y,font_family=t['font'],
                font_size=s,font_weight=weight,fill=color,text_anchor=anchor,data_role=role)
        el.text=word
        return rect

    for i,n in enumerate(nodes):
        reserve(n['box'],f'stage {i+1}')
    for i,(first,second) in enumerate(zip(nodes,nodes[1:]),1):
        x,y,w,h=first['box']
        X,Y,A,B=second['box']
        sign=1 if direction in ('TB','LR') else -1
        if vertical:
            start,end=(y+h,Y) if sign==1 else (y,Y+B)
            lo,hi=max(x,X),min(x+w,X+A)
        else:
            start,end=(x+w,X) if sign==1 else (x,X+A)
            lo,hi=max(y,Y),min(y+h,Y+B)
        d=(end-start)*sign
        require(d>=9 and hi-lo>=14, f'need a clear corridor after stage {i}')
        mid=(lo+hi)/2
        size=min(d*.42,max(7,4*theme['arrow_width']),(hi-lo)*.55)
        tip=end-sign*theme['width']*.6
        back=tip-sign*size
        pt=lambda a,b:(b,a) if vertical else (a,b)
        reserve([*pt(min(start,end),mid-size/2),*pt(d,size)],'connector '+str(i))
        g=elem(output,'g',id=f'edge-{i}',data_from=f'node-{i}',data_to=f'node-{i+1}')
        x1,y1=pt(start,mid)
        x2,y2=pt(back+sign*.25*size,mid)
        elem(g,'line',x1=x1,y1=y1,x2=x2,y2=y2,stroke=theme['arrow'],stroke_width=theme['arrow_width'])
        pts=[pt(tip,mid),pt(back,mid-size*.49),pt(back,mid+size*.49)]
        elem(g,'polygon',points=' '.join(f'{fmt(a)},{fmt(b)}' for a,b in pts),fill=theme['arrow'])
    for i,n in enumerate(nodes,1):
        key=n['stage']
        require(isinstance(key,str) and key,'set each stage key')
        ref=n['text']
        require(len(ref)>0,'a node needs a source label')
        box=n['box']
        x,y,w,h=box
        t=normalize({**theme, **plan.get('stages',{}).get(key,{})})
        source=plan.get('assets',{}).get(key)
        if plan.get('require_assets',bool(plan.get('assets'))):
            require(source, f'missing asset for {key}')
        g=elem(output,'g',id=f'node-{i}',data_stage=key,data_source_id=n.get('origin',''),data_index=i)
        elem(g,'rect',x=x,y=y,width=w,height=h,rx=t['radius'],ry=t['radius'],fill=t['fill'],
             stroke=t['stroke'],stroke_width=t['width'])
        record=dict(index=i,node_id=f'node-{i}',source_id=n.get('origin',''),stage=key,
                    original=[originals[j] for j in ref],labels=[words[j] for j in ref],box=box,
                    asset=source,style=key if key in plan.get('stages',{}) else 'default')
        kinds=['label']+['note']*(len(ref)-1)
        heights=[props(t,k)[0]*1.18 for k in kinds]
        text_height=sum(heights)+t['gap']*(len(ref)-1)
        padding,gap=t['padding'],t['gap']
        cx,cy=x+w/2,y+h/2
        start=cy-text_height/2
        icon_box=None
        if source:
            length=t['icon_size']
            side=n.get('layout',item.get('layout','above'))=='left'
            if side:
                icon_box=[x+padding,cy-length/2,length,length]
                cx+=(padding+length+gap)/2
            else:
                start=cy-(text_height+length+gap)/2
                icon_box=[cx-length/2,start,length,length]
                start+=length+gap
            require(contains([x+2,y+2,w-4,h-4],icon_box),f'icon clips stage {i}, adjust icon_size or layout')
            record.update(asset_id=f'asset-{i}',asset_box=icon_box,
                          sha256=symbol(g,folder,source,f'asset-{i}',icon_box))
        for j,k,line in zip(ref,kinds,heights):
            rect=write(g,j,t,cx,start+line*.75,k,box=box)
            if icon_box:
                require(not hits(icon_box,rect),f'icon overlaps text {j}')
            start+=line+gap
        uses.append(record)
    for e in extras:
        write(output,e['text'],theme,*e['at'],e.get('role','note'),anchor=e.get('anchor','start'))
    return output,uses,issues


def preserve(folder,plan,item,root,theme):
    """Change selected attributes/text in situ instead of rebuilding a non-linear drawing."""
    target=copy.deepcopy(root)
    originals,words=content(root,plan,item)
    for e,a,b in zip(texts(target),originals,words):
        if a!=b:
            require(not list(e), 'edit tspan structure explicitly')
            e.text=b
    nodes=list(target.iter())
    names={'#'+e.get('id'):e for e in nodes if e.get('id')}
    names.update({'@'+str(i):e for i,e in enumerate(nodes)})
    names.update({'text:'+str(i):e for i,e in enumerate(texts(target))})
    for sel,attrs in item['patch'].items():
        el=names[sel]
        for k,value in attrs.items():
            require(k in {'fill','stroke','stroke-width','font-family','font-size','font-weight','rx','ry','stroke-linecap','stroke-linejoin'}, 'invalid style key '+k)
            if isinstance(value,str) and value.startswith('$'):
                value=theme[value[1:]]
            if el.get('style'):
                el.set('style',';'.join(z for z in el.get('style').split(';') if z.partition(':')[0].strip()!=k))
            el.set(k,fmt(value))
    used=set()
    uses=[]
    for i,n in enumerate(item['nodes'],1):
        key=n['stage']
        require(n['target'] in names and names[n['target']] not in used, 'stage target absent or reused')
        g=names[n['target']]
        used.add(g)
        require(key and all(0<=j<len(words) for j in n['text']),'invalid node or text index')
        if g.get('data-stage'):
            orig=g.get('data-stage')
            require(key==plan.get('stage_aliases',{}).get(orig,orig),'stage differs from source')
        g.set('data-stage',key)
        src=plan.get('assets',{}).get(key)
        record=dict(index=i,node_id=g.get('id') or n['target'],stage=key,asset=src,
                    original=[originals[j] for j in n['text']],labels=[words[j] for j in n['text']])
        if src:
            old=names[n['slot']]
            require(old in list(g) and tag(old) in ('g','use','path','rect','circle','ellipse') and
                    not texts(old),'slot must be a direct non-text child of target')
            at=list(g).index(old)
            g.remove(old)
            sid=old.get('id') or f'asset-{i}'
            record.update(asset_id=sid,asset_box=n['asset_box'],sha256=symbol(g,folder,src,sid,n['asset_box']))
            new=g[-1]
            g.remove(new)
            g.insert(at,new)
        else:
            require(not plan.get('require_assets',bool(plan.get('assets'))), 'missing asset for '+key)
        uses.append(record)
    require(uses and len(uses)==item.get('count',len(uses)), 'stage count disagrees')
    return target,uses,['preserve mode: inspect CSS cascade, text widths, icon clearance and edges visually']
