"""Verify chart caches against the original embedded worksheet, or apply explicit cell corrections."""
from decimal import Decimal,InvalidOperation
from oox import *

def number(s):
    v=0
    for a in s:v=v*26+ord(a)-64
    return v
def letters(n):
    out=''
    while n:
        n,k=divmod(n-1,26)
        out=chr(k+65)+out
    return out
def addresses(expr):
    m=re.fullmatch(r"(.+)!([A-Z]+)([1-9]\d*)(?::([A-Z]+)([1-9]\d*))?",expr.replace('$',''))
    if not m:raise ValueError('non-A1 or dynamic chart range')
    sheet,a,i,b,j=m.groups()
    sheet=sheet.strip("'").replace("''","'")
    lo,hi=number(a),number(b or a)
    first,last=int(i),int(j or i)
    if (lo!=hi and first!=last) or (hi-lo+last-first)>20000:raise ValueError('check 2D or large range')
    return sheet,[letters(x)+str(y) for y in range(first,last+1) for x in range(lo,hi+1)]
def same(a,b,number):
    if not number:return a==b
    try:return Decimal(a)==Decimal(b)
    except (InvalidOperation,TypeError):return False

def compare(data,chart,wb,edits=None):
    edits=edits or {}
    graph=parse(data[chart])
    cells=loadparts(io.BytesIO(data[wb]))
    owner='xl/workbook.xml'
    byid={i:d for i,k,d in reltargets(cells,owner) if k=='worksheet'}
    names={v.get('name'):byid.get(v.get(tag('r:id'))) for v in parse(cells[owner]).findall('.//{*}sheet')}
    strings='xl/sharedStrings.xml'
    shared=[''.join(v.itertext()) for v in parse(cells[strings])] if strings in cells else []
    loaded={}
    corrected=[]
    bad=[]
    seen=set()
    for ref in allof(graph,'.//c:numRef')+allof(graph,'.//c:strRef'):
        expression=first(ref,'c:f')
        if expression is None:continue
        try:
            sheet,addrs=addresses(expression.text or '')
            path=names[sheet]
            if path not in loaded:
                root=parse(cells[path])
                loaded[path]=root,{e.get('r'):e for e in root.findall('.//{*}c')}
            doc,index=loaded[path]
        except (ValueError,KeyError) as e:
            bad.append('range '+str(expression.text)+' '+str(e))
            continue
        points={int(v.get('idx')):first(v,'c:v') for v in allof(ref,'.//c:pt')}
        numeric=loc(ref)=='numRef'
        for j,addr in enumerate(addrs):
            key=sheet+'!'+addr
            cell=index.get(addr)
            point=points.get(j)
            if cell is None and point is None:continue
            if cell is None or point is None:bad.append(key+' missing at one end');continue
            val=cell.find('{*}v')
            string=cell.get('t','n')
            raw=(val.text or '') if val is not None else ''
            if string=='s':raw=shared[int(raw)]
            if string=='inlineStr':raw=''.join(n.text or '' for n in cell.findall('.//{*}t'))
            if key in edits:
                new=str(edits[key])
                if not numeric or val is None or string!='n' or cell.find('{*}f') is not None or not Decimal(new).is_finite():
                    raise ValueError('only finite numeric constants may change: '+key)
                corrected.append(dict(cell=key,old=raw,old_cache=point.text,new=new))
                val.text=point.text=raw=new
            seen.add(key)
            if not same(raw,point.text or '',numeric):bad.append(key+' workbook='+raw+' cache='+str(point.text))
    if not seen:bad.append('no verified one-dimensional references')
    if edits:
        if set(edits)-seen:raise ValueError('not a plotted cell: '+str(sorted(set(edits)-seen)))
        for p,(root,idx) in loaded.items():cells[p]=xml(root)
        data[wb]=pack(cells)
        data[chart]=xml(graph)
    return dict(checked_cells=len(seen),mismatches=bad[:10],edits=corrected)
