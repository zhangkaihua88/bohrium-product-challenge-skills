"""Populate existing shapes and create editable exhibits in measured layout slots."""
from oox import *
import math, unicodedata

def style(p,pt=18,kind='tx1',bold=False):
    rp=el(p,'a:rPr',sz=round(100*pt),b=int(bold))
    el(el(rp,'a:solidFill'),'a:schemeClr',val=kind)
def boxid(x):return int(sid(x))
def textbox(st,number,box,value,pt=16,name='Caption'):
    x=el(st,'p:sp')
    nv=el(x,'p:nvSpPr');el(nv,'p:cNvPr',id=number,name=name);el(nv,'p:cNvSpPr',txBox=1);el(nv,'p:nvPr')
    sp=el(x,'p:spPr');rect(el(sp,'a:xfrm'),box);el(el(sp,'a:prstGeom',prst='rect'),'a:avLst')
    tx=el(x,'p:txBody');el(tx,'a:bodyPr',anchor='ctr');el(tx,'a:lstStyle')
    for s in value if isinstance(value,list) else [value]:
        p=el(tx,'a:p');pp=el(p,'a:pPr')
        el(el(pp,'a:lnSpc'),'a:spcPct',val=115000)
        el(pp,'a:buNone');r=el(p,'a:r')
        style(r,pt);el(r,'a:t').text=str(s)
    return x
def measured_width(value,pt=18):
    width=0.
    for c in str(value):
        if unicodedata.east_asian_width(c) in ('W','F'):em=1.04
        elif c in " .,:;il'()!":em=.32
        elif c in 'MW@%':em=.92
        elif c.isupper():em=.72
        else:em=.60
        width+=em
    return pt*width

def text_height(value,w,pt):
    lines=0
    for p in str(value).splitlines() or ['']:
        lines+=max(1,math.ceil(measured_width(p,pt)/max(1,w-16)))
    return math.ceil(lines*pt*1.42)+10

def keep_units(value):
    # Nonbreaking space, preserving every value, sign and unit in editable runs.
    value=re.sub(r'(?<=\d) +(?=(?:[a-zA-ZμµΩ°℃℉%‰·/²³^−-]{1,10})(?:$|[^a-zA-Z]))',lambda m:'\u00a0'*len(m[0]),value)
    value=re.sub(r'(?<=单位) +(?=[a-zA-ZμµΩ°℃])','\u00a0',value)
    return re.sub(r'\b[nN] *(?:均为|为|=|＝) *\d+',lambda m:m[0].replace(' ','\u00a0'),value)

def phrase_lines(value,w,pt):
    """Keep short qualifications and parenthesized conditions together."""
    value=keep_units(value)
    width=w-16
    if measured_width(value,pt)<=width or '\n' in value:return value
    cuts=[m.end() for m in re.finditer(r'[，。；、！？]',value) if m.end()<len(value)]
    cuts.extend(m.start() for m in re.finditer(r'[（(]',value) if m.start()>3)
    choices=[]
    for cut in cuts:
        left,right=value[:cut],value[cut:]
        a,b=measured_width(left,pt),measured_width(right,pt)
        if max(a,b)<=width and min(a,b)>=3*pt:choices.append((abs(a-b),[left,right]))
    if choices:return min(choices)[1]
    # If two lines at the normal size nearly fit, leave exact sizing to
    # commentary, which can choose a smaller size for that whole paragraph.
    return value

def commentary(st,nextid,box,content):
    x,y,w,h=box
    lines=[str(t) for t in (content if isinstance(content,list) else [content]) if str(t).strip()]
    need(lines,'body must contain a takeaway')
    primary=lines[0];details=lines[1:]
    if measured_width(primary,25)>(w-16)*1.5:
        # Let a main finding carry the emphasis. Move a long parenthetical to a
        # separate normal-weight paragraph without deleting words or figures.
        split=next((m.start() for m in re.finditer('[（(]',primary) if m.start()>5 and measured_width(primary[:m.start()],20)<=w-12),None)
        if split:
            primary,tail=primary[:split],primary[split:]
            details=[tail]+details
            lines=[primary]+details
    for size in (21,20,19,18,17):
        head=min(28,size+5)
        length=measured_width(primary,1)
        if length*head>w-16 and length*size<=w-16:head=max(size,int((w-16)/length))
        heights=[text_height(primary,w,head)]+[text_height(t,w,size) for t in details]
        if sum(heights)+12*len(details)<=h:break
    total=sum(heights)+12*len(details)
    if total>h:
        # Retain the requested text at a readable size, and report the constraint.
        raise ValueError('explanation too long for the measured slot; move detail to notes or choose another layout')
    yy=y+max(0,(h-total)/2)
    for j,(v,ht) in enumerate(zip(lines,heights)):
        font=head if j==0 else size
        phrases=phrase_lines(v,w,font)
        if j and isinstance(phrases,str) and measured_width(v,font)>w-16:
            for candidate in range(font-1,max(16,font-4),-1):
                parts=phrase_lines(v,w,candidate)
                if isinstance(parts,list):
                    font=candidate;phrases=parts;break
        sh=textbox(st,nextid(),(x,yy,w,ht),phrases,font,'Finding' if j==0 else 'Interpretation')
        if j==0:
            rp=one(sh,'.//a:rPr');rp.set('b','1')
            one(rp,'a:solidFill/a:schemeClr').set('val','accent1')
        yy+=ht+12

def table_widths(rows,pt):
    if not rows:return []
    return [max(42,max(measured_width(v,pt) for v in column)+28) for column in zip(*rows)]

def partition(st,nextid,box,content,s):
    """Divide the actual content area between a native exhibit and presenter copy."""
    x,y,w,h=box;rows=s.get('table')
    gap=max(18,min(36,w*.04))
    target=max(.55*w,min(sum(table_widths(rows,s.get('table_pt',18)))+12,.64*w))
    if not rows:target=.60*w
    ratio=s.get('exhibit_share')
    if ratio is not None:
        need(.35<=ratio<=.8,'exhibit_share must be between 0.35 and 0.8')
        target=w*ratio
    if w-target-gap>=170:
        commentary(st,nextid,(x+target+gap,y,w-target-gap,h),content)
        return (x,y,target,h)
    # Narrow templates: use a lower explanation in the same authorized slot.
    avail=min(h*.4,135)
    commentary(st,nextid,(x,y+h-avail,w,avail),content)
    return (x,y,w,h-avail-6)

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
    weights=weights or table_widths(rows,pt)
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
            for edge in ['L','R','T','B']:
                ln=el(pr,'a:ln'+edge,w=9800)
                if edge=='B' and i:
                    tone=el(el(ln,'a:solidFill'),'a:schemeClr',val='tx1')
                    el(tone,'a:alpha',val=26000)
                else:el(ln,'a:noFill')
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

def edit(deck,f,s,root,work,fresh=False):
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
    exhibits=[k for k in ('image','table','chart') if k in s]
    need(len(exhibits)<=1,'one primary exhibit per slide')
    prose=None
    if 'body' in s and exhibits and 'box' not in s:
        slots=[sid(x) for x in base.values() if role(x) in ('obj','body','pic','chart','tbl')]
        single=len(slots)==1 and str(s.get('slot',slots[0]))==slots[0] and str(s.get('body_id',slots[0]))==slots[0]
        same=s.get('body_id') is not None and str(s['body_id'])==str(s.get('slot'))
        if single or same or s.get('split'):
            prose=s['body']
    for key,slots in [('title',('title','ctrTitle')),('body',('body','subTitle','obj','tx'))]:
        if key=='body' and prose is not None:continue
        if key in s:
            hint=s.get(key+'_id')
            if key=='body' and exhibits and 'slot' in s and hint is None:
                hint=next((sid(x) for x in base.values() if role(x) in slots and sid(x)!=str(s['slot'])),None)
            x=take(hint,slots)
            settext(x,s[key])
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
    if exhibits:
        slot=None
        if 'box' not in s or 'slot' in s:slot=take(s.get('slot'),('pic','chart','obj','body','tbl'))
        box=s.get('box') or deck.geometry(slot,layout)
        need(box and len(box)==4,'no inherited exhibit geometry')
        number=sid(slot) if slot is not None else new_id()
        source=ph(slot)
        if prose is not None:box=partition(st,new_id,box,prose,s)
        if 'table' in s and 'box' not in s and not s.get('stretch_table'):
            x,y,w,h=box
            cap=(s.get('caption_height') or text_height(s['caption'],w,s.get('caption_pt',15)))+5 if s.get('caption') else 0
            proposed=len(s['table'])*max(56,3.1*s.get('table_pt',18))+cap
            finished=min(h,max(proposed,.65*h))
            box=(x,y+(h-finished)*.5,w,finished)
        if s.get('caption'):
            x,y,w,h=box;cap=s.get('caption_height',text_height(s['caption'],w,s.get('caption_pt',15)))
            face=s.get('caption_pt',15)
            box=[x,y,w,h-cap-5];textbox(st,new_id(),(x,y+h-cap,w,cap),phrase_lines(s['caption'],w,face),face)
        need(min(box[2:])>12,'exhibit does not fit')
        if 'table' in s:result=table(number,source,box,s['table'],s.get('table_pt',18),s.get('widths'))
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
