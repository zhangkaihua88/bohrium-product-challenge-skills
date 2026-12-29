"""Fit text, charts and data to real layout slots. Keep research marks editable."""
import math, mimetypes, unicodedata, uuid
from oox import *
from chart import compare
from geometry import assign,fix_axis,body_slots,distribute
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
def scientific_runs(source,page):
    """Only transfer baseline shifts on an unchanged, uniquely matched source line."""
    marks={}
    if not source or not page.get('from'):return marks
    origins=[source.slides[int(i)-1] for i in (page.get('source_pages') or [page['from']])]
    for s in (s for origin in origins for s in shapes(parse(source.files[origin]))):
        if kind(s)!='sp':continue
        for par in allof(s,'p:txBody/a:p'):
            parts=[]
            for item in list(par)+[None]:
                if item is None or loc(item)=='br':
                    key=''.join(v for v,shift in parts)
                    marks[key]=parts if key not in marks and any(shift for v,shift in parts) else []
                    parts=[]
                elif loc(item)=='r' and first(item,'a:t') is not None:
                    fmt=first(item,'a:rPr')
                    parts.append((first(item,'a:t').text or '',fmt.get('baseline') if fmt is not None else None))
    return marks
def boxtext(w,page,role,content,anchor,box,base,minimum,opts,heading=False,center=False):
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
    if not same or role in ('body','caption'):b.set('anchor','t' if role=='body' and not center else 'ctr')
    # Narrow the editable text line at a balanced clause break. Leave every a:t intact.
    if role=='body' and (len(words)==1 and center or len(words)==2 and heading) and not explicit and not page.get('lock_geometry',opts.get('lock_geometry')):
        phrase=words[-1]
        measure=lambda v:sum(charwidth(ch)*sz for ch in v)
        separators=[m.end() for m in re.finditer('[，。；：]',phrase)]
        if separators and measure(phrase)>box[2]*.97 and measure(phrase)<box[2]*1.8:
            cut=min(separators,key=lambda j:abs(measure(phrase[:j])-measure(phrase[j:])))
            a,c=measure(phrase[:cut]),measure(phrase[cut:])
            inside=max(a,c)+sz*.4
            if min(a,c)>.32*(a+c) and inside<box[2]-2 and fits(words,inside+8,box[3]-8,sz,False):
                b.set('rIns',str(round((box[2]-inside)*EMU)))
                page['changes'].append('balanced the two clauses by paragraph inset')
    sub(b,'a:noAutofit')
    sub(tx,'a:lstStyle')
    override=page.get('fonts',opts.get('fonts',{}))
    chosen={k:override.get(k) or anchor.get(k) for k in ['latin','ea']}
    if not anchor.get('explicit_ea') and anchor.get('ea') and re.search('[\u3400-\u9fff]',str(words)) and not override.get('ea'):
        # Resolve only when the target has a literal face but no East Asian face at that slot.
        if anchor.get('ea')==anchor.get('latin') and anchor.get('ea') in ('Microsoft YaHei','SimSun','SimHei','Noto Sans CJK SC','Noto Sans SC'):
            override={**override,'ea':anchor['ea']}
    color=page.get(role+'_color',opts.get(role+'_color'))
    for j,v in enumerate(words):
        subtitle=heading and j==0
        p=sub(tx,'a:p')
        pa=sub(p,'a:pPr',marL=0,indent=0)
        if role=='body' or not same:
            sub(sub(pa,'a:lnSpc'),'a:spcPct',val=108000)
            sub(sub(pa,'a:spcBef'),'a:spcPts',val=0)
            sub(sub(pa,'a:spcAft'),'a:spcPts',val=1200 if subtitle else 500 if role=='body' else 0)
        sub(pa,'a:buNone')
        r=sub(p,'a:r')
        rr=sub(r,'a:rPr',lang='zh-CN' if re.search('[\u3400-\u9fff]',v) else 'en-US')
        if explicit or not natural or sz!=natural:rr.set('sz',str(round(100*sz)))
        if subtitle or (not anchor and title):rr.set('b','1')
        if color or not anchor:
            c=sub(rr,'a:solidFill')
            if color:sub(c,'a:srgbClr',val=color.lstrip('#'))
            else:sub(c,'a:schemeClr',val='tx1')
        for k,f in override.items():
            if k in ['latin','ea','cs'] and f:sub(rr,'a:'+k,typeface=f)
        parts=w.marks.get(v)
        if parts:
            p.remove(r)
            for phrase,shift in parts:
                fragment=sub(p,'a:r')
                props=clone(rr)
                if shift:props.set('baseline',shift)
                fragment.append(props)
                sub(fragment,'a:t').text=phrase
        else:sub(r,'a:t').text=v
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
        if kind(q)=='chart':
            graph=next((p for p in deps if p.endswith('.xml') and loc(parse(w.data[p]))=='chartSpace'),None)
            if graph:
                try:changes=fix_axis(w.data,graph,spec.get('lock_axis',False))
                except ValueError as err:page['issues'].append(str(err))
                else:page['changes']+=['chart '+str(spec['id'])+' '+text for text in changes]
        original=bounds(q)
        if not original:
            original=next((s['box'] for s in source.slots(source.used[int(src)-1]) if s['idx']==ph(q)[1]),None)
        if not original:raise ValueError('cannot resolve source geometry')
        dest=list(area) if anchor and kind(q) in ('chart','table') else inside(original,area)
        if kind(q)=='table':
            table=first(q,'.//a:tbl')
            for address,value in spec.get('table_cells',{}).items():
                if not page.get('change') or not page.get('refs'):raise ValueError('explain and cite table changes')
                if not re.fullmatch(r'[1-9]\d*,[1-9]\d*',address):raise ValueError('expected row,column')
                i,j=map(int,address.split(','))
                cell=allof(allof(table,'a:tr')[i-1],'a:tc')[j-1]
                pieces=allof(cell,'.//a:t')
                if len(pieces)!=1 or any(key in cell.attrib for key in ['hMerge','vMerge','rowSpan','gridSpan']):raise ValueError('edit complex table cells manually')
                page['changes'].append('cell %s %s → %s'%(address,pieces[0].text,value))
                pieces[0].text=str(value)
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
        w.marks=scientific_runs(source,page)
        slots=[v for v in layout['slots'] if v['box'] and min(v['box'][2:])>0]
        if page.get('keep'):
            sample=template.slides[int(page.get('sample',layout['sample_pages'][0] if layout['sample_pages'] else 1))-1]
            for shape in shapes(parse(template.files[sample])):
                if sid(shape) in page['keep']:
                    w.place(w.graft(template,sample,shape)[0])
        title=next((v for v in slots if v['type'] in TITLES),None)
        bodies=body_slots(slots,cover)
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
        free=[s for s in slots if s['type'] in {'pic','chart','tbl'}]+[s for s in bodies[1:] if s['type']!='subTitle']
        text=page.get('body',[])
        x,y,d,h=region
        area=region
        if not text and body:free.insert(0,body)
        placement=assign(page,free,source)
        unassigned=placement.count(None)
        if unassigned and text:
            if page.get('stack') or d<470:
                split=float(page.get('text_share',.30))
                region=[x,y,d,h*split-6]
                area=[x,y+h*split+6,d,h*(1-split)-6]
            else:
                peer_text=[sentence for peer in plan['pages'] if peer.get('layout',layout['no'])==layout['no'] and peer.get('assets') and not peer.get('stack') for sentence in lines(peer.get('body',[]))]
                split=float(page.get('text_share',balance(peer_text or text,d,page.get('body_pt') or (body and body.get('pt')) or 21)))
                page['changes'].append('text column %.0f%%, preserve wording'%(split*100))
                region=[x,y,d*split-9,h]
                area=[x+d*split+9,y,d*(1-split)-9,h]
            page['changes'].append('split content slot to isolate evidence')
        # Some branded masters offer a two-graphic layout only. Keep each exhibit in
        # its own placeholder. A local body override can use the unused side.
        spare=[q for q in free if q not in placement and q['type'] in ('chart','tbl','pic')]
        if (body and text and spare and not cover and not unassigned and not page.get('extra')
                and not page.get('body_box') and len(bodies)==1 and not page.get('lock_geometry',plan.get('lock_geometry'))):
            def intersects(a,b):
                return min(a[0]+a[2],b[0]+b[2])>max(a[0],b[0])+1 and min(a[1]+a[3],b[1]+b[3])>max(a[1],b[1])+1
            blocked=[q['box'] for q in placement if q]+[titlebox]+[q['box'] for q in layout.get('fixed',[]) if q['box'] and
                     (q['text'] or q['kind']=='pic') and q['box'][2]*q['box'][3]<.65*width*height]
            if len(assets)==1:
                graph=placement[0]['box']
                peer=max(spare,key=lambda q:q['box'][2]*q['box'][3])['box']
                trial=[peer[0],graph[1],peer[2],graph[3]]
                if graph[2]+peer[2]>width*.62 and not any(intersects(trial,k) for k in blocked):
                    if fits(lines(text),trial[2],trial[3],17,False) and trial[3]>region[3]*1.3:
                        region=trial
                        page['changes'].append('body beside the exhibit, preserving graphic geometry and all placeholder links')
            elif not assets:
                depth=max(q['box'][1]+q['box'][3] for q in spare)-region[1]
                trial=region[:3]+[depth]
                if depth>region[3] and not any(intersects(trial,k) for k in blocked):
                    region=trial
                    page['changes'].append('body expanded into unused graphic area')
        remaining=[s for s in bodies if s not in placement and s['idx'] not in {q.get('idx') for q in page.get('extra',[])}]
        panes=distribute(text,remaining) if not cover and not unassigned and not page.get('body_box') and 'body_idx' not in page else []
        if len(panes)>1:
            page['changes'].append('source blocks placed in native text slots '+', '.join(str(v['idx']) for v,_ in panes))
            for anchor,content in panes:
                rows=lines(content)
                short=len(rows)>1 and len(rows[0])<=30 and not re.search(r'[，、；。！？,;.!?]$',rows[0])
                boxtext(w,page,'body',content,anchor,anchor['box'],21,17,plan,heading=short)
        else:
            center=bool(not cover and assets and body and min(region[2:])>160 and not unassigned)
            boxtext(w,page,'body',text,body,region,21,17,plan,center=center)
        x,y,d,h=area
        free_number=0
        for j,a in enumerate(assets):
            anchor=placement[j]
            width1=(d+12)/max(1,unassigned)
            bounds1=list(anchor['box'] if anchor else [x+free_number*width1,y,width1-12,h])
            if not anchor:free_number+=1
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
        span='%s s'%page.get('seconds','?')
        if 'end_seconds' in page:
            stamp=lambda s:'%02d:%02d'%divmod(s,60)
            span+='   '+stamp(page['start_seconds'])+'–'+stamp(page['end_seconds'])
        if plan.get('audience'):span+='   '+str(plan['audience'])
        full='%s\n%s\n\nSources\n%s'%(span,notes,refs)
        w.end(n,full)
    return w.finish(),w.warnings
