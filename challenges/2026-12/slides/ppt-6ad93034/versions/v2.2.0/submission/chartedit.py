"""Edit native category-chart measurements without replacing the frame or workbook."""
from decimal import Decimal
from oox import *

def keyvalues(ser,path):
    values={}
    for pt in children(ser,path):
        idx=int(pt.get('idx'))
        need(idx not in values,'duplicate chart point index')
        values[idx]=one(pt,'c:v')
    return values

def curves(ch):
    series=[]
    for s in children(ch,'.//c:ser'):
        vals=keyvalues(s,'c:val/c:numRef/c:numCache/c:pt')
        cats=keyvalues(s,'c:cat/*/*/c:pt')
        name=one(s,'c:tx//c:v')
        formula=one(s,'c:val/c:numRef/c:f')
        if not cats or not vals or vals.keys()!=cats.keys() or formula is None:
            return []
        series.append((name.text if name is not None else '',s,formula.text,[(i,cats[i].text,vals[i]) for i in sorted(vals)]))
    return series

def preview(ch):
    return [{'series':name,'values':[(label,node.text) for i,label,node in pts],'range':formula} for name,s,formula,pts in curves(ch)]

def position(formula,index):
    # Addresses may be horizontal, vertical or a single cell. Do not evaluate formulas.
    from openpyxl.utils import range_boundaries,get_column_letter
    sheet,sep,addr=formula.rpartition('!')
    need(sep and '[' not in sheet and ',' not in addr and ':' not in sheet,'requires a local rectangular range')
    if sheet.startswith("'") and sheet.endswith("'"):sheet=sheet[1:-1].replace("''","'")
    left,top,right,bottom=range_boundaries(addr)
    need(None not in (left,top,right,bottom) and (left==right or top==bottom),'expected a single row or column')
    col=left+index if top==bottom else left
    row=top+index if top!=bottom else top
    need(left<=col<=right and top<=row<=bottom,'chart index outside worksheet range')
    return sheet,get_column_letter(col)+str(row)

def workbook_parts(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        need(sum(x.file_size for x in z.infolist())<160_000_000,'large workbook: inspect separately')
        contents={x.filename:z.read(x) for x in z.infolist()}
    book='xl/workbook.xml'
    links={x.get('Id'):resolve(book,x.get('Target')) for x in parse(contents[relfile(book)]) if x.get('TargetMode')!='External'}
    sheets={x.get('name'):links[x.get(q('r:id'))] for x in parse(contents[book]).findall('.//{*}sheet')}
    return contents,sheets

def num(x):
    s=str(x)
    need(re.fullmatch(r'[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?',s),'requires an exact numeric value without unit')
    return Decimal(s)

def chart_part(deck,f,x):
    graphic=one(x,'.//c:chart')
    need(graphic is not None,'select the existing native chart ID')
    dst=deck.rels(f)[graphic.get(q('r:id'))][1]
    ch=deck.get(dst)
    ext=one(ch,'c:externalData')
    need(ext is not None,'no embedded worksheet, do not infer chart values')
    wb=deck.rels(dst).get(ext.get(q('r:id')),('',None))[1]
    need(wb and wb.lower().endswith('.xlsx'),'only embedded XLSX can be edited')
    return dst,ch,wb

def signed_bars(ch):
    """Avoid absolute-value bars in Impress. Only invoke for authored/edited parts."""
    changes=[]
    for ser in children(ch,'.//c:barChart/c:ser'):
        vals=children(ser,'c:val/c:numRef/c:numCache/c:pt/c:v')
        if not any(v.text and num(v.text)<0 for v in vals):continue
        inv=one(ser,'c:invertIfNegative')
        if inv is None:
            idx=next((i for i,e in enumerate(ser) if e.tag not in {q('c:idx'),q('c:order'),q('c:tx'),q('c:spPr')}),len(ser))
            inv=E.Element(q('c:invertIfNegative'));ser.insert(idx,inv)
        if inv.get('val') not in ('false','0'):
            inv.set('val','0');changes.append('invertIfNegative=0')
        for axis in children(ch,'.//c:catAx/c:tickLblPos'):
            if axis.get('val')=='nextTo':
                axis.set('val','low');changes.append('category labels below negative columns')
    return changes

def update(deck,f,page):
    """Return adjusted slide operations and the point-level journal."""
    if not ('points' in page or 'chart' in page) or page.get('rebuild_chart'):return page,[]
    shapes_all=shapes(deck.get(f))
    candidates=[x for x in shapes_all if one(x,'.//c:chart') is not None]
    shape_id=page.get('slot')
    if shape_id is not None:candidates=[x for x in candidates if sid(x)==str(shape_id)]
    if not candidates and 'points' not in page:return page,[]
    need(len(candidates)==1,'select one existing chart using slot')
    need(not ('points' in page and 'chart' in page),'use points or chart.rows, not both')
    need(not any(k in page for k in ('remove','box','image','table')),'cannot move or replace a corrected chart in this step')
    x=candidates[0]
    chart,ch,wb=chart_part(deck,f,x)
    own=[p for p in deck.pages for sh in shapes(deck.get(p))
         if one(sh,'.//c:chart') is not None and deck.rels(p).get(one(sh,'.//c:chart').get(q('r:id')),('',None))[1]==chart]
    need(own==[f],'shared chart would affect another slide')
    users=[p for p in deck.data if p.startswith('ppt/charts/') and p.endswith('.xml') and deck.target(p,'package')==wb]
    need(users==[chart],'workbook shared by multiple charts')
    series=curves(ch)
    need(series,'not an ordinary linked category chart; retain intact')
    request=page.get('points',{})
    if 'chart' in page:
        rows=page['chart']['rows']
        need(len(rows)>1 and all(len(row)==len(series)+1 for row in rows),'row or series mismatch')
        need([name for name,_,_,_ in series]==[str(v) for v in rows[0][1:]],'series or units differ from original')
        for j,(name,ser,expr,points) in enumerate(series,1):
            need([cat for _,cat,_ in points]==[str(r[0]) for r in rows[1:]],'category order differs from original')
            request[name]={str(r[0]):r[j] for r in rows[1:]}
    elif len(series)==1 and request and not any(isinstance(v,dict) for v in request.values()):
        request={series[0][0]:request}
    need(request and all(isinstance(v,dict) and v for v in request.values()),'points requires {category:value} or {series:{category:value}}')
    names=[item[0] for item in series]
    need(len(set(names))==len(names) and set(request)<=set(names),'ambiguous or unknown series')
    contents,sheets=workbook_parts(deck.data[wb])
    from openpyxl import load_workbook
    book=load_workbook(io.BytesIO(deck.data[wb]),read_only=True,data_only=False,keep_links=False)
    edited={};changes=[];targets=set()
    try:
        for name,ser,formula,points in series:
            values=request.get(name)
            if not values:continue
            labels=[label for _,label,_ in points]
            need(all(labels.count(k)==1 for k in values),'category missing or ambiguous')
            for idx,label,node in points:
                if label not in values:continue
                new=str(values[label]).replace('−','-')
                sheet,address=position(formula,idx)
                need((sheet,address) not in targets,'two points share a cell')
                targets.add((sheet,address))
                cref=one(ser,'c:cat/*/c:f')
                if cref is not None:
                    cs,coord=position(cref.text,idx)
                    need(str(book[cs][coord].value)==label,'category differs between chart and workbook')
                prior=node.text
                if num(new)==num(prior):continue
                fn=sheets[sheet]
                if fn not in edited:edited[fn]=parse(contents[fn])
                row=edited[fn].find(".//{*}c[@r='"+address+"']")
                need(row is not None and row.find('{*}f') is None and row.get('t','n')=='n','refusing a formula, text or missing cell: '+address)
                old=row.find('{*}v')
                need(old is not None and num(old.text)==num(prior),'chart cache disagrees with workbook at '+address)
                old.text=node.text=new
                changes.append(dict(shape_id=sid(x),series=name,category=label,before=prior,after=new,sheet=sheet,cell=address,chart=chart,workbook=wb))
    finally:book.close()
    if changes:
        for k,xml in edited.items():contents[k]=write(xml)
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
            for k,b in contents.items():z.writestr(k,b)
        deck.data[wb]=buf.getvalue()
        adjustments=signed_bars(ch)
        if adjustments:changes[0]['render_adjustments']=adjustments
        deck.data[chart]=write(ch)
    remaining={k:v for k,v in page.items() if k not in ('points','chart','slot')}
    need(not remaining.get('caption'),'edit the existing caption explicitly via set and its shape ID')
    return remaining,changes

def readback(deck,f,changes):
    if not changes:return
    x=next(s for s in shapes(deck.get(f)) if sid(s)==changes[0]['shape_id'])
    chart,ch,wb=chart_part(deck,f,x)
    contents,sheets=workbook_parts(deck.data[wb])
    cache={(n,label):node.text for n,_,_,pts in curves(ch) for _,label,node in pts}
    for c in changes:
        cell=parse(contents[sheets[c['sheet']]]).find(".//{*}c[@r='"+c['cell']+"']/{*}v")
        need(chart==c['chart'] and wb==c['workbook'] and cell is not None and cell.text==cache[c['series'],c['category']]==c['after'],'saved chart and workbook differ')
