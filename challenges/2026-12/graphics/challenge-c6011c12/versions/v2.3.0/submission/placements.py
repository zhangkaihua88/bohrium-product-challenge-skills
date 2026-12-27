"""Place source SVG in a marked slot, respecting the enclosing coordinate system."""
import math
import re

from extract import require,tag

NUMBER=r'[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?'
TRANSFORM=re.compile(r'([A-Za-z]+)\s*\(([^)]*)\)')
IDENTITY=(1.,0.,0.,1.)


def multiply(p,q):
    a,b,c,d=p
    e,f,g,h=q
    return a*e+c*f,b*e+d*f,a*g+c*h,b*g+d*h


def affine(chain):
    """SVG transforms in authored order, with translation in the last two entries."""
    result=IDENTITY
    tx=ty=0.
    for el in chain:
        t=el.get('transform','')
        require(not re.search(r'(^|;)\s*transform\s*:',el.get('style',''),re.I),
                'flatten CSS transforms on icon containers before use')
        require(not TRANSFORM.sub('',t).strip(' ,\n\t'),'unsupported slot transformation')
        for name,s in TRANSFORM.findall(t):
            values=[float(v) for v in re.findall(NUMBER,s)]
            require(not re.sub(NUMBER,'',s).strip(' ,\n\t') and all(map(math.isfinite,values)),
                    'invalid transform: '+s)
            dx=dy=0.
            if name=='translate' and len(values) in (1,2):
                m=IDENTITY
                dx=values[0]
                dy=values[1] if len(values)>1 else 0.
            elif name=='scale' and len(values) in (1,2):
                m=(values[0],0.,0.,values[-1])
            elif name=='matrix' and len(values)==6:
                m=values[:4]
                dx,dy=values[4:]
            elif name=='rotate' and len(values) in (1,3):
                r=math.radians(values[0])
                m=math.cos(r),math.sin(r),-math.sin(r),math.cos(r)
                if len(values)==3:
                    x,y=values[1:]
                    dx,dy=x-m[0]*x-m[2]*y,y-m[1]*x-m[3]*y
            else:
                raise ValueError('unsupported transform for approved artwork: '+name)
            a,b,c,d=result
            tx+=a*dx+c*dy
            ty+=b*dx+d*dy
            result=multiply(result,m)
    return (*result,tx,ty)


def basis(chain):
    """Linear part of a list of SVG affine transforms, outermost first."""
    a,b,c,d=affine(chain)[:4]
    x,y=math.hypot(a,b),math.hypot(c,d)
    require(min(x,y)>1e-8 and abs(a*c+b*d)<=1e-6*x*y,
            'skewed or singular slot: review instead of distorting the artwork')
    return x,y


def protect_paints(g):
    """Freeze SVG presentation values on inserted vector shapes, never the host artwork."""
    inherited={'fill':'black','stroke':'none','stroke-width':'1','fill-opacity':'1',
        'stroke-opacity':'1','stroke-linejoin':'miter','stroke-linecap':'butt',
        'stroke-dasharray':'none','fill-rule':'nonzero'}
    def apply(el,defaults):
        attrs={**defaults}
        inline={s.partition(':')[0].strip():s.partition(':')[2].strip() for s in el.get('style','').split(';')
                if ':' in s}
        for key in inherited:
            v=inline.get(key,el.get(key))
            if v is not None and v!='inherit':
                attrs[key]=v.replace('!important','').strip()
        if tag(el) in ('path','polygon','circle','ellipse','polyline','line','rect','text'):
            inline.update({k:v+' !important' for k,v in attrs.items()})
            el.set('style',';'.join(k+':'+v for k,v in inline.items()))
        for child in el:
            apply(child,attrs)
    apply(g,inherited)


def placed(row):
    if row.get('placements'):
        return row['placements']
    if row.get('asset') and row.get('asset_id'):
        return [{k:row[k] for k in ('asset','asset_id','asset_box','sha256') if k in row}]
    return []


def placement_counts(uses):
    counts={}
    for row in uses:
        n=len(placed(row))
        if n:
            k=row['stage']
            counts[k]=counts.get(k,0)+n
    return counts


def check_counts(expected,counts):
    for k,v in expected.items():
        require(isinstance(v,int) and v>=0 and counts.get(k,0)==v,
                f'expected {v} icon placements of {k}, got {counts.get(k,0)}')


def source_labels(root):
    """Inserted artwork may carry its own editable labels. Exclude only that artwork."""
    for el in root:
        if el.get('data-asset') and el.get('data-sha256'):
            continue
        if tag(el)=='text':
            yield ''.join(el.itertext()).strip()
        else:
            yield from source_labels(el)
