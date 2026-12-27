"""Fit text, charts and data to real layout slots. Keep research marks editable."""
import math, mimetypes, unicodedata, uuid
from oox import *
from chart import compare
def charwidth(c):
    if unicodedata.east_asian_width(c) in ('W','F'):return 1.0
    if c in 'MW@#%':return .92
    return .33 if c in " .,:;il!'()" else .62
def fits(lines,w,h,sz,bold):
    per=max(1,(w-9)/(sz*(1.04 if bold else 1)))
    n=0
    for v in lines:
        row=1
        length=0
        for word in re.findall(r'[a-zA-Z0-9_.,%+-]+|\s|.',v):
            a=sum(charwidth(c) for c in word)
            if a+length>per and length:row+=1;length=0
            if a>per:row+=math.floor(a/per)
            length+=a%per
        n+=row
    return n*sz*1.32+max(0,len(lines)-1)*5<=h-2
def balance(words,available,points):
    # Prefer the smallest shift from a roomy figure frame that avoids orphan glyphs.
    # The strings, numbers and original spaces remain byte-for-byte unchanged.
    widths=[sum(charwidth(c) for c in s)*points*1.08 for s in lines(words)]
    def loss(share):
        room=available*share-15
        score=25*abs(share-.38)
        for w in widths:
            count=max(1,math.ceil(w/room))
            tail=(w-(count-1)*room)/points
            score+=max(0,4-tail)*2 if count>1 else 0
            score+=.6*(count-1)
        return score
    return min([.38,.40,.42,.44,.46,.36,.34],key=loss)
def inside(box,frame):
    x,y,w,h=frame
    ratio=box[2]/box[3]
    a=min(w,h*ratio)
    b=a/ratio
    return [x+(w-a)/2,y+(h-b)/2,a,b]
def slot(slot_type,i,box):
    return {'type':slot_type,'idx':i,'box':box}
def lines(v):return [s for a in (v if isinstance(v,list) else [v]) for s in str(a).splitlines() if s.strip()]
def formatting(source,page):
    """Carry scientific superscripts, subscripts, emphasis and explicit breaks into new placeholders."""
    store={}
    if not source or not page.get('from'):return store
    owner=source.slides[int(page['from'])-1]
    for q in shapes(parse(source.files[owner])):
        if kind(q)!='sp':continue
        for par in allof(q,'p:txBody/a:p'):
            values=[]
            for run in par:
                if loc(run)=='br':values.append(('\n',{}));continue
                if loc(run)!='r':continue
                t=first(run,'a:t')
                if t is None:continue
                props=first(run,'a:rPr')
                style={k:v for k,v in props.attrib.items() if k in ('baseline','i','b','u','strike')} if props is not None else {}
                values.append((t.text or '',style))
            source_text=''.join(v for v,_ in values)
            oldlines=source_text.split('\n')
            store.setdefault(None,set()).update(zip(oldlines,oldlines[1:]))
            if not any(st for _,st in values):continue
            styles=[st for v,st in values for _ in v]
            cursor=0
            for line in source_text.split('\n'):
                if line.strip():store[line]=styles[cursor:cursor+len(line)]
                cursor+=len(line)+1
    return store

def rich(p,v,rows,formats,base):
    styles=formats.get(v)
    offset=0
    for k,row in enumerate(rows):
        if k:sub(p,'a:br')
        begin=0
        while begin<len(row):
            st=styles[offset+begin] if styles else {}
            end=begin+1
            if styles:
                while end<len(row) and styles[offset+end]==st:end+=1
            else:end=len(row)
            r=sub(p,'a:r')
            props=clone(base)
            props.attrib.update(st)
            r.append(props)
            sub(r,'a:t').text=row[begin:end]
            begin=end
        offset+=len(row)
def natural_lines(v,width,sz):
    """Break once near a phrase boundary if a short remainder or isolated unit is likely."""
    limit=(width-4)/sz
    textlen=lambda s:sum(charwidth(c) for c in s)
    total=textlen(v)
    if total<=limit*.91 or total>limit*1.8:return [v]
    choices=[]
    for i in range(2,len(v)-2):
        left,right=v[:i],v[i:]
        if right[0] in '，,.、。；;：:）】]%！?!?℃°' or left[-1] in '（[【±−-/':continue
        if re.search(r'[a-zA-Z0-9.]$',left) and re.match(r'[A-Za-z0-9/]',right):continue
        if re.search(r'\d\s*$',left) and re.match(r'\s*(?:[a-zA-ZμΩ°℃%]+|毫米|千克|米|秒|帕)',right):continue
        if left.endswith(' ') and right.startswith(' '):continue
        w1,w2=textlen(left),textlen(right)
        if max(w1,w2)>limit*.93 or min(w1,w2)<2:continue
        score=abs(w1-w2)+2*(w1<w2)-3*bool(re.search(r'[,，。；;：:]\s*$',left))-.8*left[-1].isspace()
        choices.append((score,i))
    if not choices:return [v]
    i=min(choices)[1]
    return [v[:i],v[i:]]
def boxtext(w,page,role,content,anchor,box,base,minimum,opts):
    words=lines(content)
    if not words:return
    title=role=='title'
    anchor=anchor or {}
    explicit=page.get(role+'_pt',opts.get(role+'_pt'))
    natural=anchor.get('pt')
    sz=float(explicit or natural or base)
    minimum=float(opts.get('min_'+role+'_pt',minimum))
    if not explicit and not title and sz>30 and not natural:sz=base
    ceiling=max(minimum,sz)
    sz=max(sz,minimum)
    while sz>minimum and not fits(words,box[2],box[3],sz,title):sz=max(minimum,sz-1)
    if not fits(words,box[2],box[3],sz,title):page['issues'].append(role+' overflow risk: shorten or split')
    if sz!=ceiling:page['changes'].append('%s %.1f→%.1f pt to fit'%(role,ceiling,sz))
    if not anchor:page['changes'].append(role+' uses editable fallback box')
    s=frame(w.tree,w.newid(),role.title(),slot=anchor)
    same=anchor.get('box')==box
    if not same:setbox(s,box)
    tx=sub(s,'p:txBody')
    b=sub(tx,'a:bodyPr',wrap='square',lIns=0,tIns=0,rIns=0,bIns=0)
    if not same or role in ('body','caption'):b.set('anchor','t' if role=='body' else 'ctr')
    sub(b,'a:noAutofit')
    sub(tx,'a:lstStyle')
    override=page.get('fonts',opts.get('fonts',{}))
    chosen={k:override.get(k) or anchor.get(k) for k in ['latin','ea']}
    if anchor.get('ea') and re.search('[\u3400-\u9fff]',str(words)) and not override.get('ea'):
        override={**override,'ea':anchor['ea']}
    color=page.get(role+'_color',opts.get(role+'_color'))
    for v in words:
        p=sub(tx,'a:p')
        pa=sub(p,'a:pPr',marL=0,indent=0)
        if role=='body' or not same:
            sub(sub(pa,'a:lnSpc'),'a:spcPct',val=108000)
            sub(sub(pa,'a:spcBef'),'a:spcPts',val=0)
            sub(sub(pa,'a:spcAft'),'a:spcPts',val=500 if role=='body' else 0)
        sub(pa,'a:buNone')
        r=sub(p,'a:r')
        rr=sub(r,'a:rPr',lang='zh-CN' if re.search('[\u3400-\u9fff]',v) else 'en-US')
        if explicit or not natural or sz!=natural:rr.set('sz',str(round(100*sz)))
        if not anchor and title:rr.set('b','1')
        if color or not anchor:
            c=sub(rr,'a:solidFill')
            if color:sub(c,'a:srgbClr',val=color.lstrip('#'))
            else:sub(c,'a:schemeClr',val='tx1')
        for k,f in override.items():
            if k in ['latin','ea','cs'] and f:sub(rr,'a:'+k,typeface=f)
        rows=natural_lines(v,box[2],sz) if role=='body' and page.get('reflow',True) else [v]
        if len(rows)>1 and not fits(words,box[2],box[3]-sz*1.35,sz,title):rows=[v]
        p.remove(r)
        rich(p,v,rows,w.formats,rr)
    # Preserve soft breaks inside existing scientific text where adjacent segments still match.
    paras=allof(tx,'a:p')
    for j in range(len(words)-1,0,-1):
        if (words[j-1],words[j]) in w.formats.get(None,set()):
            sub(paras[j-1],'a:br')
            for node in list(paras[j]):
                if loc(node)!='pPr':paras[j-1].append(node)
            tx.remove(paras[j])
    page['boxes'].append(dict(role=role,shape=sid(s),box=box,pt=sz,fonts=chosen,color=color or anchor.get('color') or 'inherited',
                              idx=anchor.get('idx'),geometry='inherited' if same else 'local',text='\n'.join(words)))
def new_table(matrix,box,point=16):
    nr=len(matrix)
    nc=len(matrix[0])
    if not nr or not nc or any(len(row)!=nc for row in matrix):raise ValueError('ragged table')
    q=frame(elem('p:spTree'),2,'Data','graphicFrame')
    setbox(q,box)
    tb=sub(sub(sub(q,'a:graphic'),'a:graphicData',uri=B+'drawingml/2006/table'),'a:tbl')
    sub(tb,'a:tblPr',firstRow='1')
    grid=sub(tb,'a:tblGrid')
    for i in range(nc):sub(grid,'a:gridCol',w=round(box[2]/nc*EMU))
    h=min(box[3]/nr,point*2.6)
    for i,row in enumerate(matrix):
        tr=sub(tb,'a:tr',h=round(EMU*h))
        for j,text in enumerate(row):
            tc=sub(tr,'a:tc')
            tx=sub(tc,'a:txBody')
            sub(tx,'a:bodyPr')
            sub(tx,'a:lstStyle')
            p=sub(tx,'a:p')
            sub(p,'a:pPr',algn='r' if j else 'l')
            r=sub(p,'a:r')
            rp=sub(r,'a:rPr',sz=round(point*100),b=int(i==0))
            sub(sub(rp,'a:solidFill'),'a:srgbClr',val='173C48' if i else 'FFFFFF')
            sub(r,'a:t').text=str(text)
            prop=sub(tc,'a:tcPr',anchor='ctr')
            sub(sub(prop,'a:solidFill'),'a:srgbClr',val=('F0F5F6' if i%2 else 'FAFBFB') if i else '173C48')
    setbox(q,[*box[:3],nr*h])
    return q
def source_image(w,file,framebox,spec):
    path=Path(file)
    ext=path.suffix.lower()
    if ext=='.pdf':
        import fitz
        with fitz.open(path) as d:
            if int(spec['page'])<1:raise ValueError('page numbers start at 1')
            p=d[int(spec['page'])-1]
            clip=fitz.Rect(spec['clip']) & p.rect
            if not clip.is_valid or clip.is_empty:raise ValueError('empty crop')
            data=p.get_pixmap(clip=clip,matrix=fitz.Matrix(2.8,2.8),alpha=False).tobytes('png')
            ext='.png'
    else:data=path.read_bytes()
    from PIL import Image
    with Image.open(io.BytesIO(data)) as img:
        size=img.size
        if img.format not in ('PNG','JPEG','GIF','BMP','TIFF'):raise ValueError('use native PNG/JPEG')
        mime=Image.MIME[img.format]
    name='ppt/media/figure-'+sha(data)[:20]+ext
    w.put(name,data,mime)
    q=frame(elem('p:spTree'),2,'Figure','pic')
    fill=sub(q,'p:blipFill')
    sub(fill,'a:blip').set(tag('r:embed'),link(w.rels,w.part,name,'image'))
    sub(sub(fill,'a:stretch'),'a:fillRect')
    sp=sub(q,'p:spPr')
    sub(sub(sp,'a:prstGeom',prst='rect'),'a:avLst')
    box=inside([0,0,*size],framebox)
    setbox(q,box)
    return q,[name],round(size[0]*72/box[2])

def put_asset(w,page,spec,area,source,root,anchor=None):
    src=spec.get('from',page.get('from'))
    area=spec.get('box',area)
    deps=[]
    dpi=None
    if 'id' in spec:
        if not source or not src or not 1<=int(src)<=len(source.slides):raise ValueError('bad starter page')
        origin=source.slides[int(src)-1]
        shape=next((s for s in shapes(parse(source.files[origin])) if sid(s)==int(spec['id'])),None)
        if shape is None:raise ValueError('starter shape missing')
        q,deps=w.graft(source,origin,shape)
        if spec.get('chart_cells'):
            if kind(q)!='chart' or not page.get('change') or not page.get('refs'):raise ValueError('explain and cite chart changes')
            graph=next(p for p in deps if p.endswith('.xml') and loc(parse(w.data[p]))=='chartSpace')
            wb=next(p for _,k,p in reltargets(w.data,graph) if k=='package')
            report=compare(w.data,graph,wb,spec['chart_cells'])
            page['chart_edits']=page.get('chart_edits',[])+report['edits']
        original=bounds(q)
        if not original:
            original=next((s['box'] for s in source.slots(source.used[int(src)-1]) if s['idx']==ph(q)[1]),None)
        if not original:raise ValueError('cannot resolve source geometry')
        dest=inside(original,area)
        if kind(q)=='table':
            if area[2]>original[2] and abs(area[2]-dest[2])>10 and 'box' not in spec and area[2]>area[3]*2:
                dest=[area[0],dest[1],area[2],dest[3]]
            table=first(q,'.//a:tbl')
            for seq,k,available in [(allof(table,'a:tr'),'h',dest[3]),(allof(table,'a:tblGrid/a:gridCol'),'w',dest[2])]:
                total=sum(int(e.get(k,0)) for e in seq)
                for e in seq:
                    if total:e.set(k,str(round(int(e.get(k,0))*available*EMU/total)))
        setbox(q,dest)
    elif 'file' in spec:
        path=(root/spec['file']).resolve()
        if not path.is_relative_to(root):raise ValueError('figure must be within input')
        q,deps,dpi=source_image(w,path,area,spec)
        if dpi<100:page['changes'].append('check low image resolution %d ppi'%dpi)
    elif 'table' in spec:q=new_table(spec['table'],area,float(spec.get('pt',16)))
    else:raise ValueError('asset needs id, file or table')
    nv=first(q,'./*/p:nvPr')
    if nv is not None:
        for node in allof(nv,'p:ph'):nv.remove(node)
        if anchor and anchor['type'] in {'pic','obj','chart','tbl'}:
            x=X.Element(tag('p:ph'),idx=str(anchor['idx']))
            if anchor['type']!='obj':x.set('type',anchor['type'])
            nv.insert(0,x)
    if spec.get('alt'):first(q,'.//p:cNvPr').set('descr',str(spec['alt']))
    w.place(q)
    box=bounds(q)
    if kind(q)=='table':
        grid=allof(q,'.//a:tblGrid/a:gridCol')
        for tr in allof(q,'.//a:tr'):
            for cell,col in zip(allof(tr,'a:tc'),grid):
                sizes=[int(r.get('sz','1600'))/100 for r in allof(cell,'.//a:rPr')]
                if not fits(lines(txt(cell)),int(col.get('w'))/EMU,int(tr.get('h'))/EMU,max(sizes or [16]),False):
                    page['issues'].append('table text fit needs review: '+txt(cell)[:32])
    page['boxes'].append(dict(role=kind(q),shape=sid(q),box=box,source_page=src,source_id=spec.get('id'),
                              parts=deps,ppi=dpi,idx=ph(q)[1],source_file=spec.get('file'),caption=spec.get('caption')))
def foot(w,layout,num,cover,opts):
    if cover and not opts.get('number_cover'):return
    nodes=[parse(w.t.files[x]) for x in [layout['part'],layout['master']]]
    if any(first(s,'.//a:fld[@type="slidenum"]') is not None for node in nodes for s in shapes(node) if not ph(s)[0]):return
    slotnum=next((v for v in layout['slots'] if v['type']=='sldNum'),None)
    if not slotnum and not opts.get('number_box'):return
    sh=frame(w.tree,w.newid(),'Page',slot=slotnum)
    if not slotnum:setbox(sh,opts['number_box'])
    b=sub(sh,'p:txBody')
    sub(b,'a:bodyPr',lIns=0,rIns=0,tIns=0,bIns=0)
    sub(b,'a:lstStyle')
    p=sub(b,'a:p')
    f=sub(p,'a:fld',id='{'+str(uuid.uuid5(uuid.NAMESPACE_URL,'page-'+str(num)))+'}',type='slidenum')
    if not slotnum:sub(f,'a:rPr',sz=1200)
    sub(f,'a:t').text=str(num)
def build(template,source,plan,root):
    w=Transfer(template)
    width,height=template.size
    for n,page in enumerate(plan['pages'],1):
        page.update(page=n,boxes=[],changes=[],issues=[])
        role=page.get('role','cover' if n==1 else 'body')
        cover=role=='cover'
        given=page.get('layout')
        layout=template.choose(role,given)
        page['layout']=layout['no']
        page['template']={k:layout[k] for k in ['name','part','master','theme','sample_pages']}
        w.start(n,layout)
        w.formats=formatting(source,page)
        slots=[v for v in layout['slots'] if v['box'] and min(v['box'][2:])>0]
        if page.get('keep'):
            sample=template.slides[int(page.get('sample',layout['sample_pages'][0] if layout['sample_pages'] else 1))-1]
            for shape in shapes(parse(template.files[sample])):
                if sid(shape) in page['keep']:
                    w.place(w.graft(template,sample,shape)[0])
        title=next((v for v in slots if v['type'] in TITLES),None)
        bodies=[v for v in slots if v['type'] in BODY]
        if cover:bodies.sort(key=lambda v:v['type']!='subTitle')
        else:bodies.sort(key=lambda v:(v['type']=='subTitle',v['box'][0]))
        if 'body_idx' in page:bodies.sort(key=lambda s:s['idx']!=page['body_idx'])
        body=bodies[0] if bodies else None
        allowed=set(page.get('allow_fallback',[]))
        if not title and 'title' not in allowed:page['issues'].append('missing title slot: change layout or document fallback')
        if page.get('body') and not body and 'body' not in allowed:page['issues'].append('missing body slot: change layout or document fallback')
        if allowed and not page.get('change'):page['issues'].append('record reason for fallback')
        if page.get('require_master') and page['require_master']!=layout['master']:page['issues'].append('required master mismatch')
        titlebox=page.get('title_box') or (title and title['box']) or [width*.065,height*(.3 if cover else .055),width*.87,height*.16]
        if 'title' not in page or not page['title']:raise ValueError('page %d needs a title'%n)
        boxtext(w,page,'title',page['title'],title,titlebox,38 if cover else 30,24,plan)
        top=titlebox[1]+titlebox[3]+14
        region=page.get('body_box') or (body and body['box']) or [width*.065,top,width*.87,height*.865-top]
        assets=page.get('assets',[])
        if page.get('source_line'):
            x,y,d,h=region
            rail=22*max(1,math.ceil(sum(charwidth(c) for c in page['source_line'])*14/d))
            region=[x,y,d,h-rail-8]
            boxtext(w,page,'source',page['source_line'],None,[x,y+h-rail,d,rail],13,11,plan)
        free=[s for s in slots if s['type'] in {'pic','chart','tbl'}]+[s for s in bodies[1:] if s['type']!='subTitle']
        text=page.get('body',[])
        x,y,d,h=region
        area=region
        if assets and text and not free:
            table_only=False
            if len(assets)==1 and page.get('from') and source and 'text_share' not in page:
                record=source.summary()['pages'][int(page['from'])-1]
                table_only=any(q['id']==assets[0].get('id') and q['kind']=='table' for q in record['objects'])
            bodypt=page.get('body_pt') or (body and body.get('pt')) or 21
            compact_table=table_only and len(lines(text))<=2 and fits(lines(text),d,h*.30-6,bodypt,False)
            if page.get('stack',compact_table) or d<470:
                split=float(page.get('text_share',.22 if compact_table and len(lines(text))==1 else .30))
                if compact_table:page['changes'].append('table below short narrative in shared content area')
                region=[x,y,d,h*split-6]
                area=[x,y+h*split+6,d,h*(1-split)-6]
            else:
                peer_text=[sentence for peer in plan['pages'] if peer.get('layout',layout['no'])==layout['no'] and peer.get('assets') and not peer.get('stack') for sentence in lines(peer.get('body',[]))]
                split=float(page.get('text_share',balance(peer_text or text,d,page.get('body_pt') or (body and body.get('pt')) or 21)))
                page['changes'].append('text column %.0f%%, preserve wording'%(split*100))
                region=[x,y,d*split-9,h]
                area=[x+d*split+9,y,d*(1-split)-9,h]
            page['changes'].append('split content slot to isolate evidence')
        boxtext(w,page,'body',text,body,region,21,17,plan)
        if not text and body:free.insert(0,body)
        x,y,d,h=area
        for j,a in enumerate(assets):
            anchor=free[j] if len(free)>=len(assets) else None
            width1=(d+12)/len(assets)
            bounds1=list(anchor['box'] if anchor else [x+j*width1,y,width1-12,h])
            if page.get('source_line') and anchor:bounds1[3]=min(bounds1[3],region[1]+region[3]-bounds1[1])
            if a.get('caption'):bounds1[3]-=31
            try:
                put_asset(w,page,a,bounds1,source,root,anchor)
                if a.get('caption'):
                    actual=page['boxes'][-1]['box']
                    boxtext(w,page,'caption',a['caption'],None,[bounds1[0],actual[1]+actual[3]+3,bounds1[2],28],14,12,plan)
            except Exception as e:page['issues'].append('asset %d %s: %s'%(j+1,type(e).__name__,str(e)[:140]))
        for extra in page.get('extra',[]):
            s=next((v for v in slots if v['idx']==extra.get('idx')),None)
            region=extra.get('box') or s['box']
            boxtext(w,page,extra.get('role','detail'),extra['text'],s,region,float(extra.get('pt',18)),11,plan)
        foot(w,layout,n,cover,plan)
        notes=page.get('notes','')
        refs='\n'.join(r['file']+' '+r['at'] for r in page.get('refs',[]))
        full='%s s\n%s\n\nSources\n%s'%(page.get('seconds','?'),notes,refs)
        w.end(n,full)
    return w.finish(),w.warnings
