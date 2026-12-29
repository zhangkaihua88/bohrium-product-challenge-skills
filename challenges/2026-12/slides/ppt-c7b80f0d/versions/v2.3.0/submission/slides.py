"""Template-aware PresentationML writer. The source masters, layouts and themes stay byte-identical."""
import hashlib, io, math, posixpath as pp, re, unicodedata, zipfile
from pathlib import Path
from copy import deepcopy
try:
    from lxml import etree as X
except ImportError:
    from xml.etree import ElementTree as X
from papers import local, canonical
try:
    from columns import encode as encode_columns
except ImportError:
    encode_columns=None

P='http://schemas.openxmlformats.org/presentationml/2006/main'
A='http://schemas.openxmlformats.org/drawingml/2006/main'
R='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
REL='http://schemas.openxmlformats.org/package/2006/relationships'
CT='http://schemas.openxmlformats.org/package/2006/content-types'
NS={'p':P,'a':A,'r':R,'rel':REL,'ct':CT,'c':'http://schemas.openxmlformats.org/drawingml/2006/chart'}
for name,uri in NS.items(): X.register_namespace(name,uri)
MAIN='ppt/presentation.xml'
TYPES='[Content_Types].xml'
U=12700
TITLES=('title','ctrTitle')
FIXED=('sldNum','dt','ftr','hdr')
def q(t):
    ns,name=t.split(':')
    return '{'+NS[ns]+'}'+name
def add(root,t,**kw):
    return X.SubElement(root,q(t),{k.replace('r_id',q('r:id')):str(v) for k,v in kw.items()})
def xml(el):
    b=X.tostring(el,encoding='UTF-8',xml_declaration=True)
    # Some Office importers need unprefixed OPC container roots.
    for prefix in (b'ct',b'rel'):
        if b'xmlns:'+prefix+b'=' in b:
            b=b.replace(b'xmlns:'+prefix+b'=',b'xmlns=')
            b=b.replace(b'<'+prefix+b':',b'<').replace(b'</'+prefix+b':',b'</')
    return b
def parse(s):
    if b'<!DOCTYPE' in s: raise ValueError('Unexpected DTD')
    return X.fromstring(s)
def find(el,path): return el.find(path,NS) if el is not None else None
def allx(el,path): return el.findall(path,NS) if el is not None else []
def relname(name):
    return pp.join(pp.dirname(name),'_rels',pp.basename(name)+'.rels')
def target(name,t):
    return pp.normpath(pp.join(pp.dirname(name),t)).lstrip('/')
def rels(): return X.Element(q('rel:Relationships'))
def link(rel,owner,kind,part):
    ids={e.get('Id') for e in rel}
    n=1
    while 'rId'+str(n) in ids: n+=1
    rid='rId'+str(n)
    add(rel,'rel:Relationship',Id=rid,Type=R+'/'+kind,Target=pp.relpath(part,pp.dirname(owner)))
    return rid
def relparts(data,name,kind):
    rel=parse(data[relname(name)])
    return {e.get('Id'):target(name,e.get('Target')) for e in rel if e.get('Type').endswith('/'+kind)}

def tree(el, name=''):
    group=add(add(el,'p:cSld',**({'name':name} if name else {})),'p:spTree')
    v=add(group,'p:nvGrpSpPr')
    add(v,'p:cNvPr',id=1,name='')
    add(v,'p:cNvGrpSpPr')
    add(v,'p:nvPr')
    add(group,'p:grpSpPr')
    return group
def frame(el,rect,t='a:xfrm'):
    x,y,w,h=[round(z*U) for z in rect]
    tx=add(el,t)
    add(tx,'a:off',x=x,y=y)
    add(tx,'a:ext',cx=w,cy=h)
def geom(shape):
    tx=find(shape,'p:spPr/a:xfrm')
    if tx is None: tx=find(shape,'p:xfrm')
    off,ext=find(tx,'a:off'),find(tx,'a:ext')
    if off is None or ext is None: return None
    return tuple(round(int(v)/U,2) for v in (off.get('x'),off.get('y'),ext.get('cx'),ext.get('cy')))
def desc(el):
    return ''.join(x.text or '' for x in allx(el,'.//a:t'))
def ph_info(el):
    ph=find(el,'.//p:ph')
    return (ph.get('type','obj'),ph.get('idx','0')) if ph is not None else ('','')
def props(shape,master,kind):
    size=font=None
    style='titleStyle' if kind in TITLES else 'bodyStyle'
    for el in [shape,master[0],master[1]]:
        for path in ['p:txBody/a:lstStyle/a:lvl1pPr/a:defRPr','p:txBody/a:p/a:pPr/a:defRPr','p:txBody/a:p/a:r/a:rPr','p:txStyles/p:'+style+'/a:lvl1pPr/a:defRPr']:
            p=find(el,path)
            if p is not None:
                if p.get('sz') and not size: size=int(p.get('sz'))/100
                for tag in ['a:ea','a:latin']:
                    f=find(p,tag)
                    if f is not None and f.get('typeface') and not font:
                        font=f.get('typeface')
    return size,font
def slots(layout,master):
    result=[]
    masters=allx(master,'p:cSld/p:spTree/p:sp')
    for el in allx(layout,'p:cSld/p:spTree/p:sp'):
        k,i=ph_info(el)
        if not k: continue
        typ='title' if k in TITLES else 'body' if k in ('subTitle','obj','chart','tbl','pic') else k
        base=next((e for e in masters if ph_info(e)[0]==typ),None)
        rect=geom(el) or geom(base)
        size,font=props(el,(base,master),k)
        result.append(dict(kind=k,idx=i,rect=rect,size=size,font=font,prompt=desc(el)[:36]))
    return result

def protected(shape):
    # noGrp is common on editable placeholders. It is not a text or position lock.
    return any(el.get(k) in ('1','true') for el in shape.iter()
               if el.tag.endswith('Locks') for k in ('noMove','noResize','noTextEdit','noSelect'))

def inspect(data):
    root=parse(data[MAIN])
    size=find(root,'p:sldSz')
    w,h=[round(int(size.get(k))/U,2) for k in ('cx','cy')]
    layouts=[]
    for m in relparts(data,MAIN,'slideMaster').values():
        master=parse(data[m])
        for path in relparts(data,m,'slideLayout').values():
            el=parse(data[path])
            layouts.append(dict(id=len(layouts)+1,name=find(el,'p:cSld').get('name',''),
              type=el.get('type',''),part=path,master=m,slots=slots(el,master)))
    if not layouts: raise ValueError('No linked master/layout')
    slides=relparts(data,MAIN,'slide')
    original=[]
    for id_node in allx(root,'p:sldIdLst/p:sldId'):
        slide=slides[id_node.get(q('r:id'))]
        path=next(iter(relparts(data,slide,'slideLayout').values()))
        node=parse(data[slide])
        locked=[]; objects=[]
        for sp in find(node,'p:cSld/p:spTree'):
            nv=find(sp,'.//p:cNvPr')
            if nv is not None:
                objects.append(dict(name=nv.get('name'),text=desc(sp),rect=geom(sp),placeholder=ph_info(sp)))
            if nv is not None and protected(sp):
                locked.append(dict(name=nv.get('name'),id=nv.get('id'),rect=geom(sp),text=desc(sp),fingerprint=hashlib.sha256(xml(sp)).hexdigest()))
        original.append(dict(part=slide,layout=path,text=desc(node)[:130],locked=locked,objects=objects))
    fonts=set()
    for n,b in data.items():
        if n.startswith('ppt/theme/') and n.endswith('.xml'):
            for node in allx(parse(b),'.//a:latin')+allx(parse(b),'.//a:ea')+allx(parse(b),'.//a:font[@script="Hans"]'):
                if node.get('typeface'): fonts.add(node.get('typeface'))
    fixed=[]
    for path in {l['master'] for l in layouts}:
        master=parse(data[path])
        for sp in allx(master,'p:cSld/p:spTree/p:sp'):
            if not ph_info(sp)[0] and desc(sp).strip():
                fixed.append(dict(text=desc(sp)[:90],rect=geom(sp)))
    return dict(points=[w,h],theme_fonts=sorted(fonts),fixed=fixed,layouts=layouts,existing=original)
def read_deck(path):
    with zipfile.ZipFile(path) as z:
        if sum(r.file_size for r in z.infolist())>250_000_000: raise ValueError('Large template; simplify media')
        if any('vbaproject' in n.lower() for n in z.namelist()): raise ValueError('Macro project unsupported')
        data={n:z.read(n) for n in z.namelist() if not n.endswith('/')}
    for name,b in data.items():
        if name.endswith('.rels'):
            for e in parse(b):
                if e.get('TargetMode')=='External' and not e.get('Type','').endswith('/hyperlink'):
                    raise ValueError('External media; embed in template before use')
    return data

def new_shape(g,name,slot=None,rect=None):
    s=add(g,'p:sp')
    nv=add(s,'p:nvSpPr')
    add(nv,'p:cNvPr',id=len(g)+1,name=name)
    add(nv,'p:cNvSpPr')
    n=add(nv,'p:nvPr')
    if slot: add(n,'p:ph',type=slot['kind'],idx=slot['idx'])
    p=add(s,'p:spPr')
    if rect: frame(p,rect)
    return s
def text_style(parent,sz,font=None,color=None,bold=None):
    p=add(parent,'a:rPr',sz=round(sz*100))
    if bold is not None: p.set('b','1' if bold else '0')
    if color:
        fill=add(p,'a:solidFill')
        if re.fullmatch('[0-9a-fA-F]{6}',color): add(fill,'a:srgbClr',val=color)
        else: add(fill,'a:schemeClr',val=color)
    if font:
        add(p,'a:latin',typeface=font)
        add(p,'a:ea',typeface=font)
    return p
def para(parent,line,sz,font=None,color=None,bold=None,align=None,space=0,bullet=False):
    p=add(parent,'a:p')
    attrs=dict(marL=205740 if bullet else 0,indent=-180000 if bullet else 0)
    if align: attrs['algn']=align
    pp_=add(p,'a:pPr',**attrs)
    if space: add(add(pp_,'a:spcAft'),'a:spcPts',val=int(space*100))
    else: add(add(pp_,'a:spcAft'),'a:spcPts',val=0)
    add(add(pp_,'a:spcBef'),'a:spcPts',val=0)
    if bullet: add(pp_,'a:buChar',char='•')
    else: add(pp_,'a:buNone')
    if line:
        r=add(p,'a:r')
        text_style(r,sz,font,color,bold)
        add(r,'a:t').text=str(line)
    else: add(p,'a:endParaRPr',sz=round(sz*100))
def length(s):
    return sum(1.03 if unicodedata.east_asian_width(c) in 'WFA' else .57 for c in s)
def title_advance(s):
    # Use bold Helvetica metrics for Latin titles when CJK width heuristics
    # would strand a final word. Keep the template size if no fit is possible.
    if s.isascii():
        try:
            import fitz
            return fitz.Font('hebo').text_length(s,fontsize=1)*1.025
        except (ImportError,AttributeError,RuntimeError): pass
    return length(s)
def text_height(lines,sz,width):
    """Allow for wrapping and paragraph gaps without relying on automatic shrinking."""
    if not lines: return 0
    rows=sum(max(1,math.ceil(length(t)*sz/max(1,width*.965))) for t in lines)
    return math.ceil((rows*sz*1.33+4)/(1-min(.24,.055*(len(lines)-1))))

def box(g,role,slot,rect,lines,sz,font,log,issues,center=False,color=None,keep=False):
    if not lines: return
    shape=new_shape(g,role,slot,None if keep else rect)
    body=add(shape,'p:txBody')
    bp=add(body,'a:bodyPr',anchor='ctr',wrap='square',lIns=0,rIns=0,tIns=0,bIns=0)
    add(bp,'a:noAutofit')
    add(body,'a:lstStyle')
    rows=0
    raw=lines
    space=min(24,max(6,rect[3]*.055))
    if role=='Interpretation' and len(lines)==1 and rect[3]>=sz*2.5:
        text=lines[0]
        weight=length(text)*sz/rect[2]
        if 1.04<weight<1.75:
            breaks=[i for i,c in enumerate(text) if c.isspace()]+[i+1 for i,c in enumerate(text) if c in '。；，']
            if breaks:
                cut=min(breaks,key=lambda i:abs(length(text[:i])-length(text)/2))
                parts=[text[:cut].strip(),text[cut:].strip()]
                if min(map(len,parts))>=3 and max(map(length,parts))*sz<rect[2]*.94:
                    lines=parts
                    space=0
    lead=len(lines)>=2 and role in ('Body','Interpretation') and len(lines)<=4 and rect[3]>=sz*4.5
    for idx,line in enumerate(lines):
        if not isinstance(line,str) or not line.strip(): raise ValueError('Nonempty strings in '+role)
        advance=title_advance(line) if role=='Title' else length(line)
        rows+=max(1,math.ceil(advance*sz/max(1,rect[2])))
        para(body,line,sz,font,color,True if (role=='Title' and not slot) or (idx==0 and lead) else None,
             'ctr' if center else None,space if idx+1<len(lines) else 0)
    if rows*sz*1.24+(len(lines)-1)*space>rect[3]+4:
        issues.append(role+' possible overflow; shorten or inspect')
    if role=='Title' and rows>1 and not center: issues.append('Check title wrap')
    log.append(dict(role=role,rect_pt=rect,pt=sz,text=raw,idx=slot['idx'] if slot else None))

def table(g,slot,rect,rows,plan,log,issues):
    if len(rows)<2 or not rows[0] or any(len(row)!=len(rows[0]) for row in rows):
        raise ValueError('Rectangular table with header required')
    r=add(g,'p:graphicFrame')
    nv=add(r,'p:nvGraphicFramePr')
    add(nv,'p:cNvPr',id=len(g)+1,name='Evidence table')
    add(nv,'p:cNvGraphicFramePr')
    n=add(nv,'p:nvPr')
    if slot: add(n,'p:ph',type=slot['kind'],idx=slot['idx'])
    frame(r,rect,'p:xfrm')
    t=add(add(add(r,'a:graphic'),'a:graphicData',uri='http://schemas.openxmlformats.org/drawingml/2006/table'),'a:tbl')
    add(t,'a:tblPr',firstRow=1,bandRow=0)
    grid=add(t,'a:tblGrid')
    sizes=[max(3,max(length(str(v)) for v in col)) for col in zip(*rows)]
    cols=[rect[2]*(.65*x/sum(sizes)+.35/len(sizes)) for x in sizes]
    for w in cols: add(grid,'a:gridCol',w=round(w*U))
    height=rect[3]/len(rows)
    sz=plan.get('table_pt',19)
    focus=plan.get('focus',[])
    if isinstance(focus,int): focus=[focus]
    for i,row in enumerate(rows):
        tr=add(t,'a:tr',h=round(height*U))
        for j,c in enumerate(row):
            cell=add(tr,'a:tc')
            body=add(cell,'a:txBody')
            add(body,'a:bodyPr')
            add(body,'a:lstStyle')
            para(body,str(c),sz,plan.get('font'),'lt1' if i==0 else 'dk1',i==0 or i in focus,'l' if j==0 else 'r')
            pr=add(cell,'a:tcPr',anchor='ctr',marL=114300,marR=114300,marT=25400,marB=25400)
            fill=add(pr,'a:solidFill')
            if i==0: add(fill,'a:schemeClr',val=plan.get('table_fill','dk1'))
            elif i in focus: add(add(fill,'a:schemeClr',val='accent1'),'a:tint',val=23000)
            elif i%2: add(fill,'a:schemeClr',val='lt1')
            else: add(add(fill,'a:schemeClr',val='accent1'),'a:tint',val=11000)
            if math.ceil(length(str(c))*sz/max(1,cols[j]-18))*sz*1.26>height:
                issues.append(f'Table cell {i+1},{j+1} may clip')
    log.append(dict(role='Table',rect_pt=rect,pt=sz,text=[str(c) for row in rows for c in row],
                    idx=slot['idx'] if slot else None))

def chart(g,slot,rect,matrix,settings,source,slide,rel,data,n,log):
    if encode_columns is None: raise ImportError('columns.py unavailable')
    m,chart_xml,book=encode_columns(matrix,settings,'Arial',source)
    chart_part=f'ppt/charts/evidence_{n}.xml'; media=f'ppt/embeddings/evidence_{n}.xlsx'
    if chart_part in data or media in data: raise ValueError('Chart part already exists')
    data[chart_part]=chart_xml; data[media]=book
    cr=rels(); link(cr,chart_part,'package',media); data[relname(chart_part)]=xml(cr)
    rid=link(rel,slide,'chart',chart_part)
    gf=add(g,'p:graphicFrame'); nv=add(gf,'p:nvGraphicFramePr')
    add(nv,'p:cNvPr',id=len(g)+1,name='Editable column chart'); add(nv,'p:cNvGraphicFramePr')
    ph=add(nv,'p:nvPr')
    if slot: add(ph,'p:ph',type=slot['kind'],idx=slot['idx'])
    frame(gf,rect,'p:xfrm')
    gd=add(add(gf,'a:graphic'),'a:graphicData',uri='http://schemas.openxmlformats.org/drawingml/2006/chart')
    c=add(gd,'c:chart'); c.set(q('r:id'),rid)
    visible=[m['axis_x'],m['axis_y'],*m['categories']]
    if len(m['names'])>1: visible.extend(m['names'])
    for fmt,series in zip(m['formats'],m['values']):
        precision=fmt.count('0')-1
        for v in series:
            visible.append(format(float(v),f".{precision}"+('%' if fmt.endswith('%') else 'f')))
    log.append(dict(role='Chart',rect_pt=rect,text=visible,chart_data=m,chart_part=chart_part))
    return m,chart_part

def picture(g,slot,rect,s,source,slide,rel,data,n,log):
    path=local(source,s['file'])
    if path.suffix.lower()=='.pdf':
        if int(s.get('page',0))<1: raise ValueError('Supply physical page for figure')
        x0,y0,x1,y1=map(float,s['crop'])
        if min(x0,y0)<0 or not 0<x1-x0<=2400 or not 0<y1-y0<=2400: raise ValueError('Bad PDF crop')
        scale=min(6,max(2.3,2.2*min(rect[2]/(x1-x0),rect[3]/(y1-y0))))
        try:
            import fitz
            with fitz.open(path) as doc:
                page=doc[int(s['page'])-1]
                crop=fitz.Rect(*s['crop'])
                if crop.is_empty or not page.rect.contains(crop): raise ValueError('Bad PDF crop')
                pix=page.get_pixmap(clip=crop,matrix=fitz.Matrix(scale,scale))
                b=pix.tobytes('png')
                ratio=pix.width/pix.height
        except ImportError:
            import struct,subprocess
            pg=str(int(s['page']))
            sc=math.ceil(scale)
            w,h=math.ceil((x1-x0)*sc),math.ceil((y1-y0)*sc)
            cmd=['pdftoppm','-png','-singlefile','-cropbox','-f',pg,'-l',pg,'-r',str(sc*72),
                 '-x',str(int(x0*sc)),'-y',str(int(y0*sc)),'-W',str(w),'-H',str(h),str(path)]
            b=subprocess.run(cmd,capture_output=True,timeout=50).stdout
            if not b.startswith(b'\x89PNG') or struct.unpack('>II',b[16:24])!=(w,h): raise OSError('Check Poppler crop and page')
            ratio=w/h
    else:
        from PIL import Image
        with Image.open(path) as im:
            ratio=im.width/im.height
            buf=io.BytesIO()
            im.save(buf,format='PNG')
            b=buf.getvalue()
    media=f'ppt/media/paper_fig_{n}.png'
    data[media]=b
    rid=link(rel,slide,'image',media)
    x,y,w,h=rect
    width=min(w,h*ratio)
    height=width/ratio
    actual=[x+(w-width)/2,y+(h-height)/2,width,height]
    pic=add(g,'p:pic')
    nv=add(pic,'p:nvPicPr')
    add(nv,'p:cNvPr',id=len(g)+1,name='Source figure',descr=s['alt'])
    add(add(nv,'p:cNvPicPr'),'a:picLocks',noChangeAspect=1)
    ph=add(nv,'p:nvPr')
    if slot: add(ph,'p:ph',type=slot['kind'],idx=slot['idx'])
    fill=add(pic,'p:blipFill')
    add(fill,'a:blip').set(q('r:embed'),rid)
    add(add(fill,'a:stretch'),'a:fillRect')
    sp=add(pic,'p:spPr')
    frame(sp,actual)
    add(add(sp,'a:prstGeom',prst='rect'),'a:avLst')
    log.append(dict(role='Figure',rect_pt=actual,origin=s,sha256=hashlib.sha256(b).hexdigest(),text=[]))

def notes(master=False,page=None):
    if master: root=X.Element(q('p:notesMaster'))
    else: root=X.Element(q('p:notes'))
    g=tree(root)
    new_shape(g,'Slide',dict(kind='sldImg',idx='0'),(54,54,432,243) if master else None)
    shape=new_shape(g,'Speaker notes',dict(kind='body',idx='1'),(54,320,432,350) if master else None)
    body=add(shape,'p:txBody')
    add(body,'a:bodyPr')
    add(body,'a:lstStyle')
    if master:
        add(body,'a:p')
        add(root,'p:clrMap',bg1='lt1',tx1='dk1',bg2='lt2',tx2='dk2',hlink='hlink',
            folHlink='folHlink',**{'accent'+str(i):'accent'+str(i) for i in range(1,7)})
        add(root,'p:notesStyle')
    else:
        def clock(t): return '%d:%02d'%divmod(t,60)
        intro=clock(page['start_s'])+' – '+clock(page['start_s']+page['seconds'])
        para(body,'Notes   '+str(page['seconds'])+' s     '+intro,13,bold=True)
        for line in page['notes'].splitlines(): para(body,line,13,bullet=True)
        if page.get('qa'):
            para(body,'备答' if re.search('[一-鿿]',page['title']) else 'If asked',12,bold=True)
            para(body,page['qa'],12)
        if page.get('detail'):
            para(body,'Additional context',12,bold=True)
            for line in page['detail']: para(body,line,12,bullet=True)
        for _ in range(2): para(body,'',12)
        para(body,'Sources',13,bold=True)
        for source in page['source']:
            para(body,source,11,bullet=True)
        add(add(root,'p:clrMapOvr'),'a:masterClrMapping')
    return xml(root)

def choose_layout(info,s,cover):
    indexed=s.get('layout')
    if indexed is not None:
        for layout in info['layouts']:
            if layout['id']==indexed or layout['name']==indexed: return layout
        raise ValueError('Unknown layout '+str(indexed)+'. Use scan IDs starting at 1.')
    def score(l):
        kinds=[p['kind'] for p in l['slots']]
        cover_style=l['type']=='title' or 'ctrTitle' in kinds
        panes=[k for k in kinds if k not in FIXED+TITLES]
        return (10*(cover_style==cover)+5*any(t in kinds for t in TITLES)+
                5*bool(panes)+3*(len(panes)==1)+2*('obj' in kinds or 'body' in kinds)+
                3*('subTitle' in kinds and cover)-10*any('Vert' in k for k in kinds))
    return max(info['layouts'],key=score)

def create(data,info,root,plan,pages,dest):
    original=data.copy()
    main=parse(data[MAIN])
    types=parse(data[TYPES])
    rel=parse(data[relname(MAIN)])
    for el in list(rel):
        if el.get('Type').endswith('/slide'): rel.remove(el)
    for tag in ['p:custShowLst','p:extLst']:
        for el in allx(main,tag):
            if tag=='p:custShowLst' or any('sectionLst' in x.tag for x in el.iter()): main.remove(el)
    for path in list(data):
        if path.startswith(('ppt/slides/','ppt/notesSlides/')): del data[path]
    for el in list(types):
        if el.get('PartName','').startswith(('/ppt/slides/','/ppt/notesSlides/')): types.remove(el)
        if el.get('PartName')=='/'+MAIN:
            el.set('ContentType','application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml')
    def register(part,kind):
        add(types,'ct:Override',PartName='/'+part,ContentType='application/vnd.openxmlformats-officedocument.presentationml.'+kind+'+xml')
    nxt=1
    nm=relparts(data,MAIN,'notesMaster')
    if nm:
        notes_master=next(iter(nm.values()))
    else:
        notes_master='ppt/notesMasters/notesMaster1.xml'
        data[notes_master]=notes(master=True)
        alt=rels()
        m=info['layouts'][0]['master']
        theme=next(iter(relparts(data,m,'theme').values()))
        link(alt,notes_master,'theme',theme)
        data[relname(notes_master)]=xml(alt)
        register(notes_master,'notesMaster')
        r=link(rel,MAIN,'notesMaster',notes_master)
        nm_list=X.Element(q('p:notesMasterIdLst'))
        add(nm_list,'p:notesMasterId',r_id=r)
        main.insert(nxt,nm_list)
    ids=find(main,'p:sldIdLst')
    if ids is None:
        ids=X.Element(q('p:sldIdLst'))
        main.insert(list(main).index(find(main,'p:sldSz')),ids)
    ids.clear()
    for ext,typ in [('xlsx','application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),('xml','application/xml')]:
        if not any(e.get('Extension')==ext for e in types): add(types,'ct:Default',Extension=ext,ContentType=typ)
    if not any(e.get('Extension')=='png' for e in types):
        add(types,'ct:Default',Extension='png',ContentType='image/png')
    w,h=info['points']
    for i,(s,p) in enumerate(zip(plan['slides'],pages),1):
        opts={**plan,**s}
        cover=s.get('cover',i==1 and len(pages)>1)
        sample_id=opts.get('sample')
        existing=info['existing']
        if sample_id is None and len(existing)==len(pages) and opts.get('adapt',True):
            sample_id=i
        if sample_id is not None and not 1<=sample_id<=len(existing): raise ValueError('Bad sample slide number')
        if sample_id and 'layout' not in s:
            layout=next(l for l in info['layouts'] if l['part']==existing[sample_id-1]['layout'])
        else: layout=choose_layout(info,s,cover)
        issues=p['issues']
        if sample_id is None:
            matching=[j for j,x in enumerate(existing,1) if x['layout']==layout['part'] and x['locked']]
            if i in matching: sample_id=i
            elif len(matching)==1: sample_id=matching[0]
            elif matching and all(existing[j-1]['locked']==existing[matching[0]-1]['locked'] for j in matching):
                sample_id=matching[0]
            elif matching: issues.append('Several locked samples; set sample for this page')
        locked=existing[sample_id-1]['locked'] if sample_id else []
        if sample_id: p['sample']=sample_id
        log=p['objects']=[]
        slots=layout['slots']
        title=next((x for x in slots if x['kind'] in TITLES),None)
        fields=[x for x in slots if x['kind'] not in FIXED+TITLES and x['rect']]
        fields.sort(key=lambda x:(x['rect'][0],x['rect'][1]))
        body=next((x for x in fields if x['kind'] in ('body','obj','subTitle')),None)
        if not title or not title['rect'] or not body:
            issues.append('Incomplete placeholders; review fallback geometry')
        rect_t=(title or {}).get('rect') or [.06*w,.07*h,.88*w,.13*h]
        rect=(body or {}).get('rect') or [.06*w,.25*h,.88*w,.57*h]
        tx,ty,tw,th=rect_t
        bx,by,bw,bh=rect
        if opts.get('body_rect'): bx,by,bw,bh=opts['body_rect']
        elif min(tx+tw,bx+bw)>max(tx,bx) and by<ty+th and by+bh>ty:
            # A converted template may inherit a body spanning its own title.
            bottom=by+bh
            by=ty+th+10
            bh=max(60,bottom-by)
            p['adjustment']='Shifted overlapping body below title'
        for marker in info['fixed']+locked:
            if not marker.get('rect'): continue
            mx,my,mw,mh=marker['rect']
            if my>h*.76 and by<my<by+bh and min(bx+bw,mx+mw)>max(mx,bx):
                bh=my-by-8
                p['adjustment']='Reserved fixed footer'
        p['layout']=dict(id=layout['id'],name=layout['name'],part=layout['part'],master=layout['master'])
        p['template_sha256']=hashlib.sha256(data[layout['part']]).hexdigest()
        page=f'ppt/slides/slide{i}.xml'
        note=f'ppt/notesSlides/notesSlide{i}.xml'
        register(page,'slide')
        register(note,'notesSlide')
        add(ids,'p:sldId',id=255+i,r_id=link(rel,MAIN,'slide',page))
        sr=rels()
        link(sr,page,'slideLayout',layout['part'])
        link(sr,page,'notesSlide',note)
        nr=rels()
        link(nr,note,'notesMaster',notes_master)
        link(nr,note,'slide',page)
        data[relname(note)]=xml(nr)
        node=X.Element(q('p:sld'))
        g=tree(node)
        font=opts.get('font')
        title_pt=opts.get('title_pt') or (title or {}).get('size') or (40 if cover else 32)
        body_pt=opts.get('body_pt') or (body or {}).get('size') or 23
        if body_pt<17: issues.append('Check small body font')
        # Move complete trailing paragraphs, never partial text or table rows.
        # Make the transition explicit in the map, notes and build summary.
        if cover and not opts.get('keep_text') and len(s['body'])>1 and text_height(s['body'],body_pt,bw)>bh:
            p['detail']=s['body'][1:]
            s['body']=s['body'][:1]
        advance=title_advance(s['title'])
        if not opts.get('title_pt') and advance*title_pt>tw*.99:
            measured=math.floor(tw*.98/advance*2)/2
            if max(24,.8*title_pt)<=measured<title_pt:
                p['title_fit']=[title_pt,measured]
                title_pt=measured
        box(g,'Title',title,rect_t,[s['title']],title_pt,font,log,issues,center=cover and not title,keep=bool(title and title.get('rect')))
        if s.get('cite'):
            reserve=not cover or by+bh+34>h*.88
            cite=[bx,by+bh-22 if reserve else by+bh+10,bw,22]
            if reserve: bh-=29
            if opts.get('cite_rect'): cite=opts['cite_rect']
            box(g,'Source',None,cite,[s['cite']],opts.get('cite_pt',11),font,log,issues,center=False,color=opts.get('cite_color','tx1'))
        if s.get('chart') and not s.get('table'): issues.append('Chart needs table data')
        if s.get('table') or s.get('figure'):
            if s.get('table') and s.get('figure'): raise ValueError('One exhibit per page')
            vis=next((f for f in fields if f!=body),None)
            fit_side=min(bw*.56,1.7*bh)
            longest=max((length(t)*body_pt for t in s['body']),default=0)
            if longest<bw*.55-24: fit_side=min(fit_side,bw-longest-28)
            share=bw-fit_side-24
            rows=sum(math.ceil(length(line)*body_pt/max(share,1)) for line in s['body'])
            side=(s.get('figure') and s['body'] and share>=220 and
                  rows*body_pt*1.32+max(0,len(s['body'])-1)*18<bh and
                  opts.get('side',True))
            if vis:
                target_rect=vis['rect']
                body_rect=[bx,by,bw,bh]
            elif side:
                target_rect=[bx,by,fit_side,bh]
                body_rect=[bx+fit_side+24,by,share,bh]
            else:
                minimum=max(98,len(s.get('table',[]))*opts.get('table_pt',19)*1.8) if s.get('table') else bh*.55
                if s.get('chart'): minimum=bh*.68
                allowed=max(0,bh-minimum-12)
                lines=s['body']
                while not opts.get('keep_text') and len(lines)>1 and text_height(lines,body_pt,bw)>allowed:
                    p.setdefault('detail',[]).insert(0,lines.pop())
                required=text_height(lines,body_pt,bw)
                if required>allowed: issues.append('Condense interpretation or split exhibit')
                block=min(max(required,body_pt*1.6),max(bh*.3,allowed)) if lines else 0
                target_rect=[bx,by,bw,bh-block-9]
                body_rect=[bx,by+bh-block,bw,block]
                if not s['body']: vis=body
            if s.get('table'):
                if s.get('chart'):
                    try:
                        p['chart'],part=chart(g,vis,target_rect,s['table'],s['chart'],' '.join(p['source']),page,sr,data,i,log)
                        add(types,'ct:Override',PartName='/'+part,ContentType='application/vnd.openxmlformats-officedocument.drawingml.chart+xml')
                    except (ImportError,ValueError,OSError) as exc:
                        issues.append('Kept native table instead of chart: '+str(exc)[:150])
                if 'chart' not in p: table(g,vis,target_rect,s['table'],opts,log,issues)
            else:
                try:
                    picture(g,vis,target_rect,s['figure'],root,page,sr,data,i,log)
                except (ImportError,FileNotFoundError,OSError) as exc:
                    issues.append('Figure not embedded. Verify file and image tools: '+str(exc)[:100])
                    body_rect=[bx,by,bw,bh]
            box(g,'Interpretation',body,body_rect,s['body'],body_pt,font,log,issues)
        elif len(fields)>1 and len(s['body'])==2 and all(f['kind'] in ('obj','body') for f in fields[:2]):
            for j,f in enumerate(fields[:2]):
                x,y,cw,ch=f['rect']
                box(g,'Panel '+str(j+1),f,[x,y,cw,ch-30],[s['body'][j]],body_pt,font,log,issues)
        else:
            box(g,'Body',body,[bx,by,bw,bh],s['body'],body_pt,font,log,issues,center=cover and not body)
        inherited=[]
        if sample_id:
            idx=sample_id
            part=info['existing'][idx-1]['part']
            sample=parse(original[part])
            if info['existing'][idx-1]['layout']!=layout['part']: issues.append('Sample uses another layout')
            keep=opts.get('keep_shapes',[])
            for element in find(sample,'p:cSld/p:spTree'):
                nv=find(element,'.//p:cNvPr')
                if nv is None or not (nv.get('name') in keep or protected(element)): continue
                clone=deepcopy(element)
                links=[(x,k,v) for x in clone.iter() for k,v in x.attrib.items() if k.startswith('{'+R+'}')]
                if links:
                    images=relparts(original,part,'image')
                    if not all(k==q('r:embed') and rid in images for _,k,rid in links):
                        issues.append('Unsupported sample link: '+nv.get('name'))
                        continue
                    for x,k,rid in links: x.set(k,link(sr,page,'image',images[rid]))
                inherited.append(nv.get('name'))
                g.append(clone)
                if geom(element):
                    log.append(dict(role='Retained '+nv.get('name'),rect_pt=geom(element),
                                    shape_id=nv.get('id'),text=[desc(element)] if desc(element) else []))
            if not set(keep).issubset(inherited): issues.append('Check named sample objects')
            if inherited: p['retained_shapes']=inherited
        for field in slots:
            k=field['kind']
            if k not in FIXED: continue
            value=opts.get('footer') if k=='ftr' else opts.get('date') if k=='dt' else None
            if k=='sldNum' and opts.get('numbers',not cover):
                sh=new_shape(g,'Slide number',field)
                tb=add(sh,'p:txBody')
                add(tb,'a:bodyPr')
                add(tb,'a:lstStyle')
                field_el=add(add(tb,'a:p'),'a:fld',type='slidenum',id='{095D66B1-3888-40E5-8CE3-%012d}'%i)
                add(field_el,'a:t').text=str(i)
            elif value:
                box(g,k,field,field['rect'] or [bx,.92*h,bw,20],[value],opts.get('footer_pt',11),font,log,issues,keep=bool(field['rect']))
        # Reassign generated IDs on collision, never renumber locked originals.
        if inherited:
            orig_ids={sp.get('id') for sp in allx(sample,'.//p:cNvPr')}
            used_ids=set()
            next_id=1+max(int(sp.get('id')) for sp in allx(node,'.//p:cNvPr'))
            for element in g:
                nv=find(element,'.//p:cNvPr')
                if nv is None or (nv.get('name') in inherited and nv.get('id') in orig_ids): continue
                if nv.get('id') in orig_ids or nv.get('id') in used_ids:
                    nv.set('id',str(next_id)); next_id+=1
                used_ids.add(nv.get('id'))
        add(add(node,'p:clrMapOvr'),'a:masterClrMapping')
        data[note]=notes(page=p)
        data[page]=xml(node)
        data[relname(page)]=xml(sr)
        for n,obj in enumerate(log):
            x,y,cw,ch=obj['rect_pt']
            if x<-.1 or y<-.1 or x+cw>w+.1 or y+ch>h+.1 or min(cw,ch)<=0: issues.append('Out of bounds: '+obj['role'])
            for prev in log[:n]:
                a,b,c,d=prev['rect_pt']
                if min(x+cw,a+c)-max(x,a)>2 and min(y+ch,b+d)-max(y,b)>2:
                    issues.append('Object overlap: '+obj['role']+' / '+prev['role'])
    data[MAIN]=xml(main)
    data[relname(MAIN)]=xml(rel)
    # Keep only reachable package parts. Stale sample pictures and notes must not travel with the new talk.
    used={TYPES}
    waiting=['']
    while waiting:
        owner=waiting.pop()
        rname=relname(owner)
        if rname not in data: continue
        used.add(rname)
        for e in parse(data[rname]):
            if e.get('TargetMode')=='External': continue
            part=target(owner,e.get('Target'))
            if part not in data: raise ValueError('Broken template link: '+part)
            if part not in used: used.add(part); waiting.append(part)
    for el in list(types):
        if el.get('PartName') and el.get('PartName').lstrip('/') not in used: types.remove(el)
    data[TYPES]=xml(types)
    with zipfile.ZipFile(dest,'w',zipfile.ZIP_DEFLATED) as z:
        for name in sorted(used): z.writestr(name,data[name])
    rebuilt=read_deck(dest)
    check=inspect(rebuilt)
    if len(check['existing'])!=len(pages): raise ValueError('PPTX page count mismatch')
    check_parts=[n for n in original if n.startswith(('ppt/theme/','ppt/slideLayouts/','ppt/slideMasters/')) and n in used]
    if not all(rebuilt.get(n)==original[n] for n in check_parts): raise ValueError('Master/layout/theme modified')
    for p,sl in zip(pages,check['existing']):
        if p['layout']['part']!=sl['layout']: raise ValueError('Layout not retained')
        slide=parse(rebuilt[sl['part']])
        title=canonical(desc(slide))
        for o in p['objects']:
            if o['role']=='Chart':
                if o['chart_part'] not in relparts(rebuilt,sl['part'],'chart').values():
                    raise ValueError('Missing chart link')
                continue
            if not all(canonical(t) in title for t in o['text']): raise ValueError('PPTX text lost')
        nt=next(iter(relparts(rebuilt,sl['part'],'notesSlide').values()))
        if canonical(p['notes']) not in canonical(desc(parse(rebuilt[nt]))): raise ValueError('Notes lost')
    return dict(slides=len(pages),notes=len(pages),unchanged_template_parts=len(check_parts),
                theme_fonts=info['theme_fonts'],points=info['points'],original_slides_replaced=len(info['existing']))

