"""Native clustered columns. A single table feeds Excel and the chart cache."""
import io, math, re, zipfile
from decimal import Decimal
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

C='http://schemas.openxmlformats.org/drawingml/2006/chart'
A='http://schemas.openxmlformats.org/drawingml/2006/main'
R='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PKG='http://schemas.openxmlformats.org/package/2006/relationships'
CT='http://schemas.openxmlformats.org/package/2006/content-types'
SS='http://schemas.openxmlformats.org/spreadsheetml/2006/main'

def data_matrix(src,opt):
    rows=[list(map(str,row)) for row in src]
    if not rows or not rows[0] or any(len(row)!=len(rows[0]) for row in rows):
        raise ValueError('Chart needs a rectangular table')
    if opt.get('transpose'): rows=list(map(list,zip(*rows)))
    if not 2<=len(rows[0])<=5 or not 2<=len(rows)<=15:
        raise ValueError('Use 1–4 series and 1–14 categories or provide a native table')
    originals=rows[0][1:]
    names=opt.get('names',originals)
    if not isinstance(names,list) or len(names)!=len(originals) or any(not str(name).strip() for name in names):
        raise ValueError('Provide one series name per numeric column')
    if not all(isinstance(n,str) and n.strip() for n in names): raise ValueError('Missing series label')
    if any(not r[0].strip() for r in rows[1:]): raise ValueError('Missing category label')
    if len(set(names))!=len(names) or len(set(r[0] for r in rows[1:]))!=len(rows)-1:
        raise ValueError('Duplicate category or series; disambiguate in a table')
    formats=[]; numeric=[]
    for j in range(1,len(rows[0])):
        vals=[]; flags=set(); precision=set()
        for row in rows[1:]:
            v=row[j].strip().replace('−','-')
            if not re.fullmatch(r'[+-]?(?:\d+\.?\d*|\.\d+)%?',v):
                raise ValueError('Preserve ranges, ± and missing data in a table')
            value=Decimal(v.rstrip('%'))
            precision.add(max(0,-value.as_tuple().exponent))
            pct=v.endswith('%')
            flags.add(pct)
            if not value.is_finite() or len(value.as_tuple().digits)>14 or abs(value)>Decimal('1e12'):
                raise ValueError('Use a table to preserve original precision')
            vals.append(format(value/100 if pct else value,'f'))
        if len(flags)!=1 or len(precision)!=1:
            raise ValueError('Mixed units or precision within series')
        places=precision.pop()
        if places>7: raise ValueError('Use a table for high precision')
        fmt='0'+('.'+'0'*places if places else '')+('%' if flags.pop() else '')
        formats.append(fmt); numeric.append(vals)
    if len({f.endswith('%') for f in formats})!=1: raise ValueError('Do not mix rates and counts')
    units={u.strip() for h in originals for u in re.findall(r'[(（]([^()（）]+)[)）]',h)}
    if len(units)>1: raise ValueError('Mixed header units. Select comparable series.')
    x=opt.get('x',rows[0][0])
    y=opt.get('y',originals[0] if len(originals)==1 else '')
    if not (isinstance(x,str) and isinstance(y,str) and x.strip() and y.strip()): raise ValueError('Supply chart.x and chart.y with units')
    if units and next(iter(units)) not in y: raise ValueError('Keep the original unit in the axis label')
    if formats[0].endswith('%') and '%' not in y: y+=' (%)'
    values=[float(v) for series in numeric for v in series]
    lo=min([0]+values); hi=max([0]+values)
    span=hi-lo or 1.0
    # Keep zero in view and leave label clearance beyond both extrema.
    scale=10**math.floor(math.log10(span/4))
    step=float(next(m*scale for m in [1,2,2.5,5,10,20] if m*scale>=span/5))
    low=math.floor((lo-.15*span)/step)*step if lo<0 else 0
    high=math.ceil((hi+.15*span)/step)*step if hi>0 or lo==0 or 0 in values else 0
    return dict(categories=[r[0] for r in rows[1:]],names=names,source_names=originals,
                values=numeric,axis_x=x,axis_y=y,formats=formats,extent=[low,high],step=step)

def workbook(m,source):
    buffer=io.BytesIO()
    def string(cell,v):
        return f'<c r="{cell}" t="inlineStr"><is><t>{escape(str(v))}</t></is></c>'
    def row(n,data): return f'<row r="{n}">{data}</row>'
    cells=row(1,''.join(string(chr(65+i)+'1',name) for i,name in enumerate([m['axis_x']]+m['names'])))
    for j,cat in enumerate(m['categories']):
        data=string('A'+str(j+2),cat)
        for i,v in enumerate(m['values']):
            data+=f'<c r="{chr(66+i)}{j+2}" s="{i+1}"><v>{v[j]}</v></c>'
        cells+=row(j+2,data)
    n=len(m['categories'])+3
    cells+=row(n,string('A'+str(n),m['axis_y']))
    cells+=row(n+1,string('A'+str(n+1),'Source: '+source[:240]))
    fmt=''.join(f'<numFmt numFmtId="{164+i}" formatCode="{v}"/>' for i,v in enumerate(m['formats']))
    xfs=''.join(f'<xf xfId="0" numFmtId="{164+i}" fontId="0" fillId="0" borderId="0" applyNumberFormat="1"/>' for i in range(len(m['formats'])))
    styles=f'<styleSheet xmlns="{SS}"><numFmts count="{len(m["formats"])}">{fmt}</numFmts><fonts count="1"><font><sz val="11"/><name val="Arial"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="{1+len(m["formats"])}"><xf xfId="0"/>{xfs}</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'
    with zipfile.ZipFile(buffer,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml',f'<Types xmlns="{CT}"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>')
        z.writestr('_rels/.rels',f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{R}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr('xl/workbook.xml',f'<workbook xmlns="{SS}" xmlns:r="{R}"><sheets><sheet name="Data" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels',f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{R}/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="{R}/styles" Target="styles.xml"/></Relationships>')
        z.writestr('xl/styles.xml',styles)
        z.writestr('xl/worksheets/sheet1.xml',f'<worksheet xmlns="{SS}"><cols><col min="1" max="5" width="29" customWidth="1"/></cols><sheetData>{cells}</sheetData></worksheet>')
    return buffer.getvalue()

def inspect_render(page,box,m):
    """Test the exported vector geometry independently of OOXML label strings."""
    vals=[float(v) for row in zip(*m['values']) for v in row]
    nonzero=[v for v in vals if v]
    rects=sorted((d['rect'] for d in page.get_drawings() if d.get('fill') and box.contains(d['rect'])
                  and 0.008*box.width<d['rect'].width<.72*box.width and d['rect'].height>.025),
                 key=lambda r:r.x0)
    # Exclude small square legend keys above the actual plotting region.
    rects=[r for r in rects if not (r.y0<box.y0+.18*box.height and r.width<13 and abs(r.width-r.height)<1)]
    if not nonzero: return dict(check='all zero; inspect axis labels')
    if len(rects)!=len(nonzero): return dict(check='inspect',reason='bar count',observed=len(rects))
    ticks=[]
    first=rects[0].x0
    percent=m['formats'][0].endswith('%')
    for x,y,u,v,text,*_ in page.get_text('words',clip=box):
        text=text.replace('−','-')
        if u>first or text.endswith('%')!=percent or not re.fullmatch(r'[+-]?\d+(?:\.\d+)?%?',text): continue
        ticks.append((float(text.rstrip('%'))/(100 if percent else 1), (y+v)/2))
    if len(ticks)<2: return dict(check='inspect',reason='axis labels')
    ticks.sort()
    lo,hi=ticks[0],ticks[-1]
    if hi[0]<=lo[0] or hi[1]>=lo[1]: return dict(check='inspect',reason='axis direction')
    scale=(lo[1]-hi[1])/(hi[0]-lo[0])
    zero=hi[1]+hi[0]*scale
    tick_error=max(abs(y-(zero-v*scale)) for v,y in ticks)
    errors=[]
    for rect,value in zip(rects,nonzero):
        start,end=(rect.y1,rect.y0) if value>0 else (rect.y0,rect.y1)
        errors.append(max(abs(start-zero),abs(end-(zero-value*scale))))
    err=max([tick_error]+errors)
    return dict(check='ok' if err<1.6 else 'inspect',bars=len(rects),zero_y_pt=round(zero,2),
                max_error_pt=round(err,3),axis_ticks=len(ticks))

def encode(src,settings,font,source):
    if isinstance(settings,dict):
        if settings.get('type','column')!='column': raise ValueError('Supported chart type: column')
        if set(settings)-{'x','y','transpose','names','type'}: raise ValueError('Use chart keys x, y, names, transpose')
    elif settings!='column': raise ValueError('Supported chart type: column')
    m=data_matrix(src,settings if isinstance(settings,dict) else {})
    def tx(pt,b=0):
        return f'<c:txPr><a:bodyPr/><a:lstStyle/><a:p><a:pPr><a:defRPr sz="{pt*100}" b="{b}"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill></a:defRPr></a:pPr><a:endParaRPr/></a:p></c:txPr>'
    def axis_title(name,vertical=False):
        angle='rot="-5400000"' if vertical else ''
        return f'<c:title><c:tx><c:rich><a:bodyPr {angle}/><a:lstStyle/><a:p><a:pPr><a:defRPr sz="1350" b="1"/></a:pPr><a:r><a:t>{escape(name)}</a:t></a:r></a:p></c:rich></c:tx><c:overlay val="0"/></c:title>'
    def cache(values,ref,fmt=None):
        kind='num' if fmt else 'str'
        pattern=f'<c:formatCode>{fmt}</c:formatCode>' if fmt else ''
        points=''.join(f'<c:pt idx="{i}"><c:v>{escape(str(v))}</c:v></c:pt>' for i,v in enumerate(values))
        return f'<c:{kind}Ref><c:f>Data!{ref}</c:f><c:{kind}Cache>{pattern}<c:ptCount val="{len(values)}"/>{points}</c:{kind}Cache></c:{kind}Ref>'
    size=len(m['categories'])+1
    series=''
    for i,(name,vals,fmt) in enumerate(zip(m['names'],m['values'],m['formats'])):
        col=chr(66+i)
        data=cache(vals,'$%s$2:$%s$%d'%(col,col,size),fmt)
        cats=cache(m['categories'],'$A$2:$A$%d'%size)
        label=cache([name],'$%s$1'%col)
        labels=f'<c:dLbls><c:numFmt formatCode="{fmt}" sourceLinked="0"/>{tx(15,1)}<c:dLblPos val="outEnd"/><c:showLegendKey val="0"/><c:showVal val="1"/><c:showCatName val="0"/><c:showSerName val="0"/><c:showPercent val="0"/><c:showBubbleSize val="0"/></c:dLbls>'
        series+=f'<c:ser><c:idx val="{i}"/><c:order val="{i}"/><c:tx>{label}</c:tx><c:spPr><a:solidFill><a:schemeClr val="accent{i+1}"/></a:solidFill><a:ln><a:noFill/></a:ln></c:spPr><c:invertIfNegative val="0"/>{labels}<c:cat>{cats}</c:cat><c:val>{data}</c:val></c:ser>'
    bounds=m['extent']
    legend=f'<c:legend><c:legendPos val="t"/><c:overlay val="0"/>{tx(15)}</c:legend>' if len(m['names'])>1 else ''
    line='<c:spPr><a:ln w="12700"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill></a:ln></c:spPr>'
    ticks='<c:majorTickMark val="none"/><c:minorTickMark val="none"/><c:tickLblPos val="low"/>'
    pct=m['formats'][0].endswith('%')
    tick=Decimal(format(m['step'],'.12g'))*(100 if pct else 1)
    places=max(0,-tick.normalize().as_tuple().exponent)
    axis_fmt='0'+('.'+'0'*places if places else '')+('%' if pct else '')
    m['axis_format']=axis_fmt
    axis1=f'<c:catAx><c:axId val="401"/><c:scaling><c:orientation val="minMax"/></c:scaling><c:delete val="0"/><c:axPos val="b"/>{axis_title(m["axis_x"])}{ticks}{line}{tx(14)}<c:crossAx val="402"/><c:crosses val="autoZero"/><c:auto val="1"/><c:lblAlgn val="ctr"/><c:lblOffset val="90"/><c:tickLblSkip val="1"/></c:catAx>'
    axis2=f'<c:valAx><c:axId val="402"/><c:scaling><c:orientation val="minMax"/><c:max val="{bounds[1]:.12g}"/><c:min val="{bounds[0]:.12g}"/></c:scaling><c:delete val="0"/><c:axPos val="l"/><c:majorGridlines><c:spPr><a:ln w="6300"><a:solidFill><a:srgbClr val="DDE3E8"/></a:solidFill></a:ln></c:spPr></c:majorGridlines>{axis_title(m["axis_y"],True)}<c:numFmt formatCode="{axis_fmt}" sourceLinked="0"/>{ticks}{tx(13)}<c:crossAx val="401"/><c:crosses val="autoZero"/><c:crossBetween val="between"/><c:majorUnit val="{m["step"]}"/></c:valAx>'
    content=f'<c:chartSpace xmlns:c="{C}" xmlns:a="{A}" xmlns:r="{R}"><c:lang val="en-US"/><c:chart><c:autoTitleDeleted val="1"/><c:plotArea><c:layout/><c:barChart><c:barDir val="col"/><c:grouping val="clustered"/><c:varyColors val="0"/>{series}<c:gapWidth val="85"/><c:overlap val="-12"/><c:axId val="401"/><c:axId val="402"/></c:barChart>{axis1}{axis2}</c:plotArea>{legend}<c:plotVisOnly val="1"/><c:dispBlanksAs val="gap"/></c:chart><c:spPr><a:noFill/><a:ln><a:noFill/></a:ln></c:spPr>{tx(14)}<c:externalData r:id="rId1"><c:autoUpdate val="0"/></c:externalData></c:chartSpace>'.encode('utf8')
    book=workbook(m,source)
    with zipfile.ZipFile(io.BytesIO(book)) as z:
        grid=ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
    rows=[list(row) for row in grid.findall('.//{*}row')][1:len(m['categories'])+1]
    for i,ser in enumerate(ET.fromstring(content).findall('.//{*}ser')):
        vals=[x.text for x in ser.findall('.//{*}val//{*}v')]
        if not vals==m['values'][i]==[r[i+1].find('{*}v').text for r in rows]:
            raise ValueError('Chart data readback failure')
    return m,content,book
