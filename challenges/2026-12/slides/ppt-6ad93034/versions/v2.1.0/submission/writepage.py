"""Populate existing shapes and create editable exhibits in measured layout slots."""
from oox import *
import math

def style(p,pt=18,kind='tx1',bold=False):
    rp=el(p,'a:rPr',sz=round(100*pt),b=int(bold))
    el(el(rp,'a:solidFill'),'a:schemeClr',val=kind)
def unit_spacing(value):
    """Bind a measurement to its unit when the author replaces a headline or a paragraph."""
    if isinstance(value,list):return [unit_spacing(v) for v in value]
    return re.sub(r'(?<=\d) (?=(?:[fpnuµμmcdhkMG]?s|[mkcµμn]?m|kg|mg|g|Hz|kHz|MHz|rpm|K|°C|°F|Pa|kPa|MPa|W|kW|J|V|mV|A|mA|%)(?![A-Za-z]))','\u00a0',str(value))
def textbox(st,number,box,value,pt=16,name='Caption'):
    x=el(st,'p:sp')
    nv=el(x,'p:nvSpPr');el(nv,'p:cNvPr',id=number,name=name);el(nv,'p:cNvSpPr',txBox=1);el(nv,'p:nvPr')
    sp=el(x,'p:spPr');rect(el(sp,'a:xfrm'),box);el(el(sp,'a:prstGeom',prst='rect'),'a:avLst')
    tx=el(x,'p:txBody');el(tx,'a:bodyPr',anchor='ctr');el(tx,'a:lstStyle')
    for s in value if isinstance(value,list) else [value]:
        p=el(tx,'a:p');el(el(p,'a:pPr'),'a:buNone');r=el(p,'a:r')
        style(r,pt);el(r,'a:t').text=str(s)
    return x
def frame(number,name,box,uri,placeholder):
    x=E.Element(q('p:graphicFrame'))
    nv=el(x,'p:nvGraphicFramePr');el(nv,'p:cNvPr',id=number,name=name);el(nv,'p:cNvGraphicFramePr')
    prop=el(nv,'p:nvPr')
    if placeholder is not None:prop.append(deepcopy(placeholder))
    rect(el(x,'p:xfrm'),box)
    return x,el(el(x,'a:graphic'),'a:graphicData',uri=uri)
def table(number,source,box,rows,pt=18,weights=None):
    need(len(rows)>1 and rows[0] and all(len(r)==len(rows[0]) for r in rows),'ragged or empty table')
    x,data=frame(number,'Editable table',box,A.rsplit('/',1)[0]+'/table',source)
    t=el(data,'a:tbl');el(t,'a:tblPr',firstRow=1,bandRow=0)
    grid=el(t,'a:tblGrid')
    weights=weights or [1]*len(rows[0])
    need(len(weights)==len(rows[0]) and min(weights)>0,'table widths')
    for w in weights:el(grid,'a:gridCol',w=round(12700*box[2]*w/sum(weights)))
    for i,row in enumerate(rows):
        tr=el(t,'a:tr',h=round(12700*box[3]/len(rows)))
        for j,val in enumerate(row):
            tc=el(tr,'a:tc')
            tx=el(tc,'a:txBody');el(tx,'a:bodyPr');el(tx,'a:lstStyle')
            p=el(tx,'a:p');el(el(p,'a:pPr',algn='l' if not j else 'r'),'a:buNone')
            r=el(p,'a:r');style(r,pt,'bg1' if not i else 'tx1',not i)
            el(r,'a:t').text=str(val)
            pr=el(tc,'a:tcPr',marL=140000,marR=140000,anchor='ctr')
            if i:el(el(el(pr,'a:lnB',w=11000),'a:solidFill'),'a:schemeClr',val='accent1')
            el(el(pr,'a:solidFill'),'a:schemeClr',val='tx1' if not i else 'bg1')
    return x

def chart(deck,f,number,placeholder,box,spec):
    """Simple categorical series. The cache and workbook come from the same rectangular rows."""
    import openpyxl as xl
    from openpyxl.utils import get_column_letter
    rows=spec['rows'];fmt=spec.get('format','General')
    typ=spec.get('type','bar')
    need(typ in ('bar','line') and len(rows)>=2 and len(rows[0])>1 and all(len(r)==len(rows[0]) for r in rows),'invalid chart')
    need(all(re.fullmatch(r'[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?',str(v)) and math.isfinite(float(v)) for row in rows[1:] for v in row[1:]),'chart needs real finite data')
    wb=xl.Workbook();ws=wb.active;ws.title='Series'
    for i,row in enumerate(rows,1):
        for j,v in enumerate(row,1):
            cell=ws.cell(i,j)
            if i==1 or j==1:cell.value=str(v);cell.data_type='s'
            else:cell.value=float(v);cell.number_format=fmt
    ws.cell(len(rows)+2,1,'Source').data_type='s'
    ws.cell(len(rows)+2,2,str(spec['source'])).data_type='s'
    buf=io.BytesIO();wb.save(buf)
    file=deck.unique('ppt/embeddings/Series','.xlsx')
    deck.typed(file,'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',buf.getvalue())
    ch=deck.unique('ppt/charts/chart')
    root=E.Element(q('c:chartSpace')); chart=el(root,'c:chart');el(chart,'c:autoTitleDeleted',val=1)
    area=el(chart,'c:plotArea');el(area,'c:layout')
    g=el(area,'c:'+typ+'Chart')
    if typ=='bar':el(g,'c:barDir',val='col')
    el(g,'c:grouping',val='clustered' if typ=='bar' else 'standard')
    for j in range(1,len(rows[0])):
        col=get_column_letter(j+1); ser=el(g,'c:ser')
        for key in ('idx','order'):el(ser,'c:'+key,val=j-1)
        tx=el(ser,'c:tx');rr=el(tx,'c:strRef');el(rr,'c:f').text='Series!$'+col+'$1'
        cache=el(rr,'c:strCache');el(cache,'c:ptCount',val=1);el(el(cache,'c:pt',idx=0),'c:v').text=str(rows[0][j])
        for k,ref,source,idx in [('cat','str','A',0),('val','num',col,j)]:
            rr=el(el(ser,'c:'+k),'c:'+ref+'Ref')
            el(rr,'c:f').text=f'Series!\u0024{source}$2:\u0024{source}\u0024{len(rows)}'
            cache=el(rr,'c:'+ref+'Cache')
            if idx:el(cache,'c:formatCode').text=fmt
            el(cache,'c:ptCount',val=len(rows)-1)
            for i,row in enumerate(rows[1:]):el(el(cache,'c:pt',idx=i),'c:v').text=str(row[idx])
    if typ=='bar' and (len(rows)-1)*(len(rows[0])-1)<=10:
        labels=el(g,'c:dLbls');el(labels,'c:numFmt',formatCode=fmt,sourceLinked=0)
        el(labels,'c:dLblPos',val='outEnd');el(labels,'c:showLegendKey',val=0);el(labels,'c:showVal',val=1)
        for attr in ('showCatName','showSerName','showPercent','showBubbleSize'):el(labels,'c:'+attr,val=0)
    for i in [10,20]:el(g,'c:axId',val=i)
    for i,tag in [(10,'catAx'),(20,'valAx')]:
        ax=el(area,'c:'+tag);el(ax,'c:axId',val=i)
        scale=el(ax,'c:scaling');el(scale,'c:orientation',val='minMax')
        if i==20 and typ=='bar':
            values=[float(v) for row in rows[1:] for v in row[1:]]
            if min(values)>=0:el(scale,'c:min',val=0)
            elif max(values)<=0:el(scale,'c:max',val=0)
        el(ax,'c:delete',val=0);el(ax,'c:axPos',val='b' if i==10 else 'l')
        if i==20:
            if typ=='line':el(ax,'c:majorGridlines')
            el(ax,'c:numFmt',formatCode=fmt,sourceLinked=0)
        el(ax,'c:tickLblPos',val='nextTo');el(ax,'c:crossAx',val=30-i);el(ax,'c:crosses',val='autoZero')
    el(el(chart,'c:legend'),'c:legendPos',val='b');el(chart,'c:plotVisOnly',val=1)
    tx=el(root,'c:txPr');el(tx,'a:bodyPr');el(tx,'a:lstStyle')
    el(el(el(tx,'a:p'),'a:pPr'),'a:defRPr',sz=1500)
    ext=el(root,'c:externalData');ext.set(q('r:id'),deck.link(ch,'package',file));el(ext,'c:autoUpdate',val=0)
    from chartedit import signed_bars
    signed_bars(root)
    deck.typed(ch,'application/vnd.openxmlformats-officedocument.drawingml.chart+xml',write(root))
    x,data=frame(number,'Native chart',box,C,placeholder)
    el(data,'c:chart').set(q('r:id'),deck.link(f,'chart',ch))
    return x

def picture(deck,f,number,box,path,placeholder,alt):
    from PIL import Image
    with Image.open(path) as im:
        iw,ih=im.size;fmt=im.format.lower();im.verify()
    need(fmt in ('jpeg','png'),'use intact PNG/JPEG')
    dest=deck.unique('ppt/media/evidence','.'+fmt)
    deck.typed(dest,'image/'+fmt,path.read_bytes())
    left,top,w,h=box;scale=min(w/iw,h/ih)
    box=[left+(w-scale*iw)/2,top+(h-scale*ih)/2,iw*scale,ih*scale]
    x=E.Element(q('p:pic'));nv=el(x,'p:nvPicPr')
    el(nv,'p:cNvPr',id=number,name=path.name,descr=alt)
    el(el(nv,'p:cNvPicPr'),'a:picLocks',noChangeAspect=1)
    prop=el(nv,'p:nvPr')
    if placeholder is not None:prop.append(deepcopy(placeholder))
    fill=el(x,'p:blipFill')
    el(fill,'a:blip').set(q('r:embed'),deck.link(f,'image',dest))
    el(el(fill,'a:stretch'),'a:fillRect')
    sp=el(x,'p:spPr');rect(el(sp,'a:xfrm'),box)
    el(el(sp,'a:prstGeom',prst='rect'),'a:avLst')
    return x

def migrate(source,origin,shape_id,deck,f,number,placeholder,box):
    """Put an original native exhibit in a target layout. Keep secondary parts intact."""
    need(source is not None and origin,'reuse requires an original slide')
    page=source.pages[origin-1]
    src=next((x for x in shapes(source.get(page)) if sid(x)==str(shape_id)),None)
    need(src is not None and (src.tag==q('p:pic') or one(src,'.//a:tbl') is not None or one(src,'.//c:chart') is not None),'select a native picture/table/chart ID to reuse')
    x=deepcopy(src)
    info=one(x,'*/p:cNvPr');info.set('id',str(number))
    nv=one(x,'*/p:nvPr')
    if ph(x) is not None:nv.remove(ph(x))
    if placeholder is not None:nv.insert(0,deepcopy(placeholder))
    xf=one(x,'p:xfrm')
    if xf is None:xf=one(x,'p:spPr/a:xfrm')
    need(xf is not None and not xf.get('rot'),'rotated/missing exhibit geometry')
    gx,gy,w,h=box
    if x.tag==q('p:pic'):
        _,_,oldw,oldh=bbox(src);scale=min(w/oldw,h/oldh)
        box=gx+(w-oldw*scale)/2,gy+(h-oldh*scale)/2,oldw*scale,oldh*scale
    for a in list(xf):xf.remove(a)
    rect(xf,box)
    for path,key,total in [('.//a:tblGrid/a:gridCol','w',w),('.//a:tbl/a:tr','h',h)]:
        fields=children(x,path)
        if fields:
            sizes=[int(a.get(key)) for a in fields]
            for a,v in zip(fields,sizes):a.set(key,str(round(total*12700*v/sum(sizes))))
    brought={}
    def copy_part(old):
        if old in brought:return brought[old]
        need(old in source.data and old.startswith(('ppt/media/','ppt/embeddings/','ppt/charts/','ppt/theme/')),'non-local or unsupported exhibit part')
        ext=pos.splitext(old)[1]
        need(ext.lower() in ('.xlsx','.xml','.png','.jpg','.jpeg','.gif','.emf','.wmf','.svg','.tif','.tiff'),'unsupported embedded type '+ext)
        new=deck.unique(pos.dirname(old)+'/imported',ext)
        brought[old]=new
        ct=next((a.get('ContentType') for a in source.types if a.get('PartName')=='/'+old),None)
        if not ct:ct=next((a.get('ContentType') for a in source.types if a.get('Extension')==ext[1:]),None)
        need(ct,'no content type '+old)
        deck.typed(new,ct,source.data[old])
        if relfile(old) in source.data:
            refs=source.links(old)
            for rel in refs:
                need(rel.get('TargetMode')!='External','externally linked exhibit cannot be transplanted')
                related=copy_part(resolve(old,rel.get('Target')))
                rel.set('Target',pos.relpath(related,pos.dirname(new)))
            deck.data[relfile(new)]=write(refs)
        return new
    bindings={}
    for part in x.iter():
        for attr,val in list(part.attrib.items()):
            if not attr.startswith('{'+R+'}'):continue
            if val not in bindings:
                kind,target=source.rels(page).get(val,('',None))
                need(kind in ('image','chart'),'remove external links before migration')
                bindings[val]=deck.link(f,kind,copy_part(target))
            part.set(attr,bindings[val])
    return x

def edit(deck,f,s,root,work,fresh=False,original=None):
    page=deck.get(f);st=one(page,'p:cSld/p:spTree');layout=deck.target(f,'slideLayout')
    base={sid(x):x for x in shapes(page)}
    need(len(base)==len(shapes(page)),'duplicate shape IDs')
    used=set()
    nums=[int(x.get('id')) for x in children(page,'.//p:cNvPr')]
    def take(hint,roles=()):
        if hint is None:
            candidates=[x for x in base.values() if role(x) in roles and sid(x) not in used]
            need(candidates,'no free '+str(roles)+' slot, specify shape ID or a measured box')
            x=candidates[0]
        else:
            need(str(hint) in base,'missing shape '+str(hint))
            x=base[str(hint)]
        need(sid(x) not in used,'double edit of shape '+sid(x))
        used.add(sid(x));return x
    def new_id():
        nums.append(max(nums+[1])+1);return nums[-1]
    for key,slots in [('title',('title','ctrTitle')),('body',('body','subTitle','obj','tx'))]:
        if key in s:settext(take(s.get(key+'_id'),slots),unit_spacing(s[key]))
    for key,val in s.get('set',{}).items():settext(take(key),val)
    for key,patch in s.get('replace',{}).items():swaptext(take(key),patch)
    for key,d in s.get('cells',{}).items():
        sh=take(key);rows=children(sh,'.//a:tbl/a:tr')
        for ij,val in d.items():
            i,j=map(int,ij.split(','))
            need(i>=1 and j>=1,'cell numbers start at 1')
            tc=children(rows[i-1],'a:tc')[j-1]
            need(not tc.get('vMerge') and not tc.get('hMerge'),'target merged cell at anchor')
            settext(tc,val)
    for key in s.get('remove',[]):st.remove(take(key))
    for extra in s.get('boxes',[]):
        textbox(st,new_id(),extra['box'],extra['text'],extra.get('pt',18),'Additional text')
    exhibits=[k for k in ('image','table','chart','reuse') if k in s]
    need(len(exhibits)<=1,'one primary exhibit per slide')
    if exhibits:
        slot=None
        if 'box' not in s or 'slot' in s:slot=take(s.get('slot'),('pic','chart','obj','body','tbl'))
        box=s.get('box') or deck.geometry(slot,layout)
        need(box and len(box)==4,'no inherited exhibit geometry')
        number=sid(slot) if slot is not None else new_id()
        source=ph(slot)
        if s.get('caption'):
            x,y,w,h=box;cap=s.get('caption_height',42)
            box=[x,y,w,h-cap-5];textbox(st,new_id(),(x,y+h-cap,w,cap),s['caption'],s.get('caption_pt',15))
        need(min(box[2:])>12,'exhibit does not fit')
        if 'reuse' in s:
            need(fresh,'reuse is for transferred slides')
            result=migrate(original,s.get('from'),s['reuse'],deck,f,number,source,box)
        elif 'table' in s:result=table(number,source,box,s['table'],s.get('table_pt',18),s.get('widths'))
        elif 'chart' in s:result=chart(deck,f,number,source,box,s['chart'])
        else:
            path=Path(s['image'])
            if path.parts[0]=='work':path=work.joinpath(*path.parts[1:]).resolve()
            else:path=(root/path).resolve()
            need(path.is_relative_to(root) or path.is_relative_to(work),'image must be inside input or work')
            result=picture(deck,f,number,box,path,source,s.get('caption',path.name))
        if slot is not None:
            index=list(st).index(slot);st.remove(slot);st.insert(index,result)
        else:st.append(result)
    if fresh:
        for k,x in base.items():
            if k not in used and x in list(st) and ph(x) is not None:st.remove(x)
    if used or fresh or exhibits or s.get('boxes'):deck.data[f]=write(page)
    if 'notes' in s:deck.putnotes(f,s['notes'])
    return sorted(used)
