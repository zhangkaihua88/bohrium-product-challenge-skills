"""Index plain SVG, suggest a reviewable series plan. No network or image inference."""
import csv
import hashlib
import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

NS = 'http://www.w3.org/2000/svg'
ET.register_namespace('', NS)
ET.register_namespace('xlink', 'http://www.w3.org/1999/xlink')
LINK = re.compile(r"""url\(\s*['"]?#([^\s)'"]+)['"]?\s*\)""", re.I)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def under(base, name):
    root = Path(base).resolve()
    path = root / name
    require(name and not Path(name).is_absolute() and root in path.resolve().parents and
            '..' not in Path(name).parts and '\\' not in name, f'use a relative path: {name}')
    return path


def load(p):
    return json.loads(p.read_text('utf-8-sig'))


def digest(b):
    return hashlib.sha256(b).hexdigest()


def tag(el):
    return el.tag.rsplit('}', 1)[-1]


def parse_svg(raw):
    txt = raw.decode('utf-8-sig')
    checked=re.sub(r"""\bxmlns(?::[\w.-]+)?\s*=\s*(?:"[^"]*"|'[^']*')""",'',txt)
    require(not re.search(r'<!DOCTYPE|<!ENTITY|<\?xml-stylesheet|@import|javascript:|data:|https?://(?!www.w3.org/)', checked, re.I),
            'only self-contained static UTF-8 SVG is supported; inspect references')
    root = ET.fromstring(txt)
    require(tag(root) == 'svg', 'not SVG')
    known, refs = set(), set()
    for item in root.iter():
        require(tag(item).lower() not in {'script', 'foreignobject', 'image', 'iframe', 'audio', 'video', 'animate', 'set', 'animatecolor', 'animatetransform', 'animatemotion'},
                'remove active or raster content before processing')
        if 'id' in item.attrib:
            key = item.get('id')
            require(key and key not in known, f'duplicate or empty id: {key}')
            known.add(key)
        for k, v in list(item.items()) + ([('css', item.text or '')] if tag(item) == 'style' else []):
            k = k.rsplit('}', 1)[-1].lower()
            require(not k.startswith("on") and k not in ('base', 'src') and
                    not re.search(r'url\s*\(', LINK.sub('', v), re.I), 'external or active content')
            if k == 'href':
                require(v.startswith('#'), 'external href')
                refs.add(v[1:])
            refs.update(LINK.findall(v))
    require(not refs - known, f'unresolved local references: {sorted(refs-known)}')
    return root


def num(s):
    return float(str(s).strip().removesuffix('px'))


def view(root):
    if 'viewBox' in root.attrib:
        v = list(map(float, re.split(r'[\s,]+', root.get('viewBox').strip())))
    else:
        v = [0, 0, num(root.get('width')), num(root.get('height'))]
    require(len(v) == 4 and min(v[2:]) > 0 and all(map(math.isfinite, v)), 'bad viewBox')
    return v


def texts(root):
    return [e for e in root.iter() if tag(e) == 'text']


def label(e):
    return ''.join(e.itertext()).strip()


def inspect_svg(path):
    """Absolute coordinates for translations and axis-aligned positive scaling."""
    root = path if isinstance(path,ET.Element) else parse_svg(path.read_bytes())
    vb = view(root)
    order={e:i for i,e in enumerate(root.iter())}
    info = {'text': [], 'boxes': [], 'connections': [], 'flags': []}

    def walk(e, x=0., y=0., sx=1., sy=1., stage='', owner=''):
        k = tag(e)
        if k in ('metadata', 'defs', 'symbol', 'marker', 'clipPath', 'mask', 'pattern'):
            if any(tag(t) == 'text' for t in e.iter()):
                info['flags'].append('text in definitions')
            return
        if k in ('style', 'use', 'tspan', 'textPath'):
            info['flags'].append(k)
        if e.get('transform'):
            tr = e.get('transform')
            try:
                require(not re.sub(r'(translate|scale|matrix)\([^)]+\)', '', tr).strip(' ,'), 'transform')
                for op, val in re.findall(r'(translate|scale|matrix)\(([^)]+)\)', tr):
                    ns = list(map(float, re.split(r'[ ,]+', val.strip())))
                    if op == 'translate':
                        x, y = x + ns[0]*sx, y + (ns[1] if len(ns)>1 else 0)*sy
                    elif op=='matrix':
                        require(len(ns)==6 and ns[1]==ns[2]==0 and min(ns[0],ns[3])>0,'matrix')
                        x,y,sx,sy=x+ns[4]*sx,y+ns[5]*sy,ns[0]*sx,ns[3]*sy
                    else:
                        sx, sy = sx*ns[0], sy*ns[-1]
                        require(min(sx,sy)>0, 'scale')
            except ValueError:
                info['flags'].append('nontrivial transform')
        stage = e.get('data-stage') or e.get('data-role') or stage
        owner = e.get('id', owner)
        try:
            def coord(attr, default=0):
                return num(e.get(attr, default))
            if k == 'text':
                info['text'].append(dict(value=label(e),element=order[e], at=[x+(coord('x')+coord('dx'))*sx, y+(coord('y')+coord('dy'))*sy],
                                         stage=stage, id=owner, anchor=e.get('text-anchor','start')))
            if k in ('rect', 'ellipse', 'circle', 'polygon'):
                vertices=[]
                if k == 'rect':
                    a,b,w,h = [coord(t) for t in ['x','y','width','height']]
                elif k=='polygon':
                    coords=list(map(float,re.split(r'[\s,]+',e.get('points','').strip())))
                    require(len(coords)>=6 and len(coords)%2==0,'invalid polygon vertices')
                    xs,ys=coords[::2],coords[1::2]
                    a,b=min(xs),min(ys)
                    w,h=max(xs)-a,max(ys)-b
                    vertices=[(x+sx*u,y+sy*v) for u,v in zip(xs,ys)]
                else:
                    w,h = 2*coord('rx',coord('r')),2*coord('ry',coord('r'))
                    a,b = coord('cx')-w/2,coord('cy')-h/2
                box = [x+sx*a, y+sy*b, sx*w, sy*h]
                if w*h*sx*sy < .80*vb[2]*vb[3] and min(box[2:])>0:
                    info['boxes'].append(dict(box=box, kind=k, id=owner, stage=stage, element=order[e],
                                              axes=[sx,sy],offset=[x,y]))
                    if vertices:info['boxes'][-1]['vertices']=vertices
            if k in ('line','polyline','path','polygon'):
                info['connections'].append(dict(kind=k, id=owner,
                    geometry=e.get('d') or e.get('points') or [e.get(t) for t in ('x1','y1','x2','y2')],
                    start=e.get('marker-start'),end=e.get('marker-end')))
        except (TypeError,ValueError):
            info['flags'].append('non-pixel coordinates')
        for child in e:
            walk(child, x, y, sx, sy, stage, owner)
    walk(root)
    info['flags'] = sorted(set(info['flags']))
    info['viewBox'] = vb
    info['semantic']=any(any(x.get(key) for key in ('data-stage','data-series','data-legend-for')) for x in root.iter())
    return info


def suggest(info):
    pending, used = [], set()
    for b in sorted(info['boxes'], key=lambda b: -b['box'][2]*b['box'][3]):
        x,y,w,h = b['box']
        indices = sorted((i for i, t in enumerate(info['text']) if i not in used and
                          x-1<=t['at'][0]<=x+w+1 and y<=t['at'][1]<=y+h+1),
                         key=lambda i: info['text'][i]['at'][1])
        if indices:
            t = info['text'][indices[0]]
            pending.append(dict(stage=b['stage'] or t['stage'] or t['value'], text=indices,
                                box=b['box'], origin=b['id'], element=b['element']))
            used.update(indices)
    boxes = [v['box'] for v in pending]
    if boxes:
        centers = [[x+w/2,y+h/2] for x,y,w,h in boxes]
        dx,dy = [max(v)-min(v) for v in zip(*centers)]
        dim = int(dy>dx)
        pending.sort(key=lambda n:n['box'][dim]+n['box'][dim+2]/2)
    else:
        dim = 0
    extras = [{'text':i,'at':t['at'],'anchor':t['anchor'],'role':'title' if not i else 'note'}
              for i,t in enumerate(info['text']) if i not in used]
    return {'nodes':pending,'extras':extras,'direction':'TB' if dim else 'LR'}


DEFAULT = dict(font='Arial', paper='#ffffff', title='#163347', title_size=24,
               ink='#163347', size=18, note='#455e6d', note_size=15,
               fill='#edf5f6', stroke='#156875', width=2, radius=12,
               arrow='#156875', arrow_width=2, icon_size=54, weight='normal',
               title_weight='bold', gap=8, padding=10)


def aliases(obj):
    flat = {}
    def walk(d, prefix=''):
        if not isinstance(d,dict):
            return
        for k,v in d.items():
            name = prefix+re.sub('[^a-z0-9]', '', k.lower())
            if isinstance(v,dict):
                walk(v,name)
            elif isinstance(v,(int,float,str)):
                flat[name]=v
    walk(obj)
    options = dict(font='fontfamily fontname typographyfontfamily typographyfamily fontfamilyname font',paper='canvas background backgroundcolor colorsbackground',
        title='headingfill titlecolor titlefill',title_size='headingsize titlefontsize titlesize',
        ink='namefill textcolor labelcolor textfill fontcolor colorstext',size='namesize fontsize labelfontsize textsize typographyfontsize typographysize',
        note='annotationfill notecolor subtitlecolor',note_size='annotationsize notesize captionfontsize',
        fill='stagesfill nodefill boxfill nodefillcolor colorsnode fill',stroke='stagesstroke nodestroke nodestrokecolor bordercolor colorsborder stroke',
        width='stagesstrokewidth nodestrokewidth strokewidth linewidth',radius='stagesrx noderx nodecornerradius cornerradius radius rx',
        arrow='arrowstroke arrowcolor connectorcolor colorsarrow',arrow_width='arrowstrokewidth arrowwidth',
        icon_size='iconsize',weight='fontweight')
    out = {}
    for field, words in options.items():
        for name in words.split():
            if name in flat:
                out[field]=flat[name]
                break
    return out


def mapped_art(obj):
    """Accept role → file or role → key plus the explicit file dictionary."""
    def unpack(v):
        if isinstance(v,dict):
            return next((v[k] for k in ('file','svg','path','asset','icon','asset_id')
                         if isinstance(v.get(k),str)),None)
        return v if isinstance(v,str) else None
    table=obj
    lookup={}
    if isinstance(obj,dict):
        table=next((obj[k] for k in ('stage_to_asset','mapping','stages','assets')
                    if isinstance(obj.get(k),(dict,list))),obj)
        registry=obj.get('assets',{})
        if isinstance(registry,list):
            lookup={r.get('id',r.get('asset_id')):unpack(r) for r in registry if isinstance(r,dict)}
        elif isinstance(registry,dict):
            lookup={k:unpack(v) for k,v in registry.items()}
    pairs=table.items() if isinstance(table,dict) else [
        (r.get('stage') or r.get('role'),r) for r in table if isinstance(r,dict)]
    for role,v in pairs:
        value=unpack(v)
        if not role or not value:
            continue
        path=lookup.get(value,value)
        if path and path.lower().endswith('.svg'):
            yield role,path


def draft(root, work=None):
    require(work is None or not work.exists(), f'choose a new plan path: {work}')
    files = [p for p in sorted(root.rglob('*')) if p.is_file() and not p.is_symlink()]
    rel = lambda p:p.relative_to(root).as_posix()
    meta, inventory = {}, {}
    for p in files:
        key=rel(p)
        try:
            if p.suffix.lower()=='.svg':
                inventory[key]=inspect_svg(p)
            elif p.suffix.lower()=='.json':
                meta[key]=load(p)
            elif p.suffix.lower()=='.csv':
                with p.open(encoding='utf-8-sig',newline='') as f:
                    meta[key]=list(csv.DictReader(f))
        except (ValueError,TypeError,ET.ParseError,KeyError) as e:
            if work is None:
                raise ValueError(f'{key}: {e}') from e
            print(key,'inspect manually:',e)
    case = meta.get('case.json',{})
    plan = dict(case_id=case.get('case_id'),theme={},assets={},terms={},figures=[],
                style_file='style_config.json',map_file='asset_map.json')
    for key,obj in meta.items():
        stem=Path(key).stem.lower()
        if stem in ('style','palette','theme','style_config','style_guide') and isinstance(obj,dict):
            plan['theme'].update(aliases(obj))
            plan['style_source']=key
        if stem in ('assets_map','links','assets','asset_map','mapping') and isinstance(obj,(dict,list)):
            for role,v in mapped_art(obj):
                src=(Path(key).parent/v).as_posix()
                if src not in inventory:
                    src=v
                if src in inventory:
                    require(plan['assets'].get(role,src)==src,'ambiguous asset for '+role)
                    plan['assets'][role]=src
                elif work is None:
                    raise ValueError(f'missing asset {v} for {role}')
        if key.endswith('.csv') and isinstance(obj,list):
            for row in obj:
                row={k.strip().lower():v.strip() for k,v in row.items() if k and isinstance(v,str)}
                for a,b in [('source','target'),('old','new'),('alias','canonical'),('original','preferred'),
                            ('variant','standard'),('from','to'),('term','preferred'),('原词','标准词'),
                            ('source','canonical'),('original','standard'),('alias','standard'),('variant','canonical')]:
                    if row.get(a) and row.get(b):
                        require(plan['terms'].get(row[a],row[b])==row[b], 'ambiguous term '+row[a])
                        plan['terms'][row[a]]=row[b]
                        break
    for key,item in inventory.items():
        if key in plan['assets'].values() or not (item['text'] or item['semantic']):
            continue
        name=Path(key).stem
        plan['figures'].append(dict(source=key, name=name, svg=name+'.svg', png=name+'.png',
                                    **suggest(item)))
    if work is None:
        return plan
    work.parent.mkdir(parents=True,exist_ok=True)
    for file,data in [(work,plan),(work.with_suffix('.inventory.json'),inventory)]:
        file.write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf-8')
    print('Review', work, 'and',work.with_suffix('.inventory.json'))
    print('Theme overrides:',plan['theme'],'\nAssets:',plan['assets'],'\nTerms:',plan['terms'])
    for key,item in inventory.items():
        print(key, item['viewBox'], list(enumerate(t['value'] for t in item['text'])), item['flags'])
    # Keep the first call self-contained for small jobs; do not dump large inputs.
    summary=json.dumps(dict(input_metadata=meta,proposed_plan=plan),ensure_ascii=False)
    if len(summary)<=11000:
        print(summary.encode('ascii','backslashreplace').decode('ascii'))
    else:
        print('Large inputs. Consult case.json and your saved plan. JSON/CSV:',list(meta))
