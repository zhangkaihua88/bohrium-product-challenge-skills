"""Presentation part graph. Distances are in points until serialized to EMUs."""
import hashlib, io, os, posixpath as pp, re, zipfile
from copy import deepcopy as clone
from pathlib import Path
from functools import lru_cache
from urllib.parse import unquote
from lxml import etree as X

B='http://schemas.openxmlformats.org/'
N={'p':B+'presentationml/2006/main','a':B+'drawingml/2006/main',
   'c':B+'drawingml/2006/chart','r':B+'officeDocument/2006/relationships',
   'rel':B+'package/2006/relationships','ct':B+'package/2006/content-types'}
MIME='application/vnd.openxmlformats-officedocument.presentationml.'
PRES='ppt/presentation.xml'
CT='[Content_Types].xml'
EMU=12700
FURN={'hdr','ftr','dt','sldNum'}
TITLES={'title','ctrTitle'}
BODY={'obj','body','subTitle','tx','content'}
def sha(b):return hashlib.sha256(b).hexdigest()
def tag(name):
    pre,word=name.split(':')
    return '{'+N[pre]+'}'+word
def loc(el):return X.QName(el).localname
def elem(name):
    ns={k:N[k] for k in ['p','a','r','c']} if name.startswith('p:') else {None:N[name.split(':')[0]]}
    return X.Element(tag(name),nsmap=ns)
def sub(el,element,**props):
    return X.SubElement(el,tag(element),{k:str(v) for k,v in props.items()})
def parse(b):return X.fromstring(b,X.XMLParser(resolve_entities=False,no_network=True))
def xml(el):return X.tostring(el,encoding='UTF-8',xml_declaration=True,standalone=True)
def first(el,expr):return el.find(expr,N) if el is not None else None
def allof(el,expr):return el.findall(expr,N) if el is not None else []
def txt(el):
    return '\n'.join(''.join('\n' if loc(e)=='br' else ''.join(z.text or '' for z in e.iter() if loc(z)=='t') for e in p).strip() for p in allof(el,'.//a:p')).strip()
def notes_text(root):
    return '\n'.join(txt(s) for s in shapes(root) if ph(s)[0] not in FURN|{'sldImg'} and txt(s))
def relfile(part):return pp.join(pp.dirname(part),'_rels',pp.basename(part)+'.rels')
def target(part,link):
    path=unquote(link.split('#')[0]).replace('\\','/')
    dest=pp.normpath(pp.join(pp.dirname(part),path)).lstrip('/')
    if dest=='..' or dest.startswith('../') or ':' in dest:raise ValueError('unsafe relationship')
    return dest
def link(rels,part,dest,kind):
    nums={r.get('Id') for r in rels}
    idx=1
    while 'rId'+str(idx) in nums:idx+=1
    rid='rId'+str(idx)
    sub(rels,'rel:Relationship',Id=rid,Type=N['r']+'/'+kind,Target=pp.relpath(dest,pp.dirname(part) or '.'))
    return rid
def reltargets(parts,part):
    b=parts.get(relfile(part))
    if b:
        for r in parse(b):
            if r.get('TargetMode')=='External':continue
            yield r.get('Id'),r.get('Type').split('/')[-1],target(part,r.get('Target'))
def ph(sp):
    x=first(sp,'.//p:ph')
    return (x.get('type','obj'),int(x.get('idx',0))) if x is not None else ('',-1)
def bounds(sp):
    for path in ['p:spPr/a:xfrm','p:xfrm','p:grpSpPr/a:xfrm']:
        e=first(sp,path)
        a,b=first(e,'a:off'),first(e,'a:ext')
        if a is not None and b is not None:
            return [round(int(z.get(k))/EMU,3) for z,k in [(a,'x'),(a,'y'),(b,'cx'),(b,'cy')]]
def setbox(sp,box):
    frame=loc(sp)=='graphicFrame'
    parent=sp if frame else first(sp,'p:grpSpPr' if loc(sp)=='grpSp' else 'p:spPr')
    name='p:xfrm' if frame else 'a:xfrm'
    t=first(parent,name)
    if t is None:
        t=X.Element(tag(name))
        parent.insert(1 if frame else 0,t)
    for ch in list(t):
        if loc(ch) in ('off','ext'):t.remove(ch)
    x,y,w,h=[round(v*EMU) for v in box]
    if min(w,h)<1:raise ValueError('empty box')
    t.insert(0,X.Element(tag('a:off'),x=str(x),y=str(y)))
    t.insert(1,X.Element(tag('a:ext'),cx=str(w),cy=str(h)))
def shapes(root):
    tree=first(root,'p:cSld/p:spTree')
    return [] if tree is None else [q for q in tree if loc(q) in ('sp','pic','graphicFrame','grpSp','cxnSp')]
def kind(q):
    if first(q,'.//a:tbl') is not None:return 'table'
    if first(q,'.//c:chart') is not None:return 'chart'
    return loc(q)
def sid(q):return int(first(q,'.//p:cNvPr').get('id'))
def pack(data):
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w') as z:
        for k,v in sorted(data.items()):
            z.writestr(zipfile.ZipInfo(k,(2000,1,1,0,0,0)),v,compress_type=zipfile.ZIP_DEFLATED)
    return b.getvalue()
def loadparts(path):
    with zipfile.ZipFile(path) as z:
        if len(z.infolist())>25000 or sum(i.file_size for i in z.infolist())>600_000_000:
            raise ValueError('too many parts or large uncompressed input')
        return {k:z.read(k) for k in z.namelist() if not k.endswith('/')}
def visiblefont(nodes,title,theme):
    size=face=color=ea=bold=None
    for el in nodes:
        if el is None:continue
        for path in ['p:txBody/a:lstStyle/a:lvl1pPr/a:defRPr','p:txBody/a:lstStyle/a:defPPr/a:defRPr',
                     'p:txBody/a:p/a:pPr/a:defRPr','p:txBody/a:p/a:r/a:rPr','a:lvl1pPr/a:defRPr']:
            r=first(el,path)
            if r is None:continue
            size=size or r.get('sz')
            if bold is None:bold=r.get('b')
            for k in ['latin','ea']:
                f=first(r,'a:'+k)
                if f is not None:
                    if k=='latin':face=face or f.get('typeface')
                    else:ea=ea or f.get('typeface')
            f=first(r,'a:solidFill')
            if f is not None and len(f):color=color or f[0].get('val')
    def resolve(f,script):
        base='majorFont' if ((f or '').startswith('+mj') or (not f and title)) else 'minorFont'
        if f and not f.startswith('+'):return f
        spec=first(theme,'.//a:'+base)
        font=first(spec,'a:'+script)
        if font is not None and font.get('typeface'):return font.get('typeface')
        h=first(spec,'a:font[@script="Hans"]')
        return h.get('typeface') if h is not None and script=='ea' else None
    return {'pt':int(size)/100 if size else None,'latin':resolve(face,'latin'),'ea':resolve(ea,'ea'),
            'color':color,'bold':bold in ('1','true') if bold is not None else None}

class Book:
    def __init__(self,path):
        self.path=Path(path)
        self.files=loadparts(path)
        self.meta=parse(self.files[PRES])
        size=first(self.meta,'p:sldSz')
        self.size=[int(size.get(k))/EMU for k in ['cx','cy']]
        self.slides=self.ordered(PRES,'p:sldIdLst/p:sldId')
        self.masters=self.ordered(PRES,'p:sldMasterIdLst/p:sldMasterId')
        self.layouts=[p for m in self.masters for p in self.ordered(m,'p:sldLayoutIdLst/p:sldLayoutId')]
        self.used=[self.one(p,'slideLayout') for p in self.slides]
        self.notemaster=self.one(PRES,'notesMaster')
        self.types={x.get('PartName','').lstrip('/') or x.get('Extension'):x.get('ContentType') for x in parse(self.files[CT])}
    def rels(self,part):return list(reltargets(self.files,part))
    def one(self,p,typ):return next((d for _,k,d in self.rels(p) if k==typ),None)
    def ordered(self,p,expr):
        rel={i:d for i,k,d in self.rels(p)}
        return [rel[e.get(tag('r:id'))] for e in allof(parse(self.files[p]),expr)]
    @lru_cache(maxsize=120)
    def slots(self,path):
        lay=parse(self.files[path])
        mast=self.one(path,'slideMaster')
        root=parse(self.files[mast])
        theme=parse(self.files[self.one(mast,'theme')])
        out=[]
        for s in shapes(lay):
            ty,idx=ph(s)
            if not ty:continue
            group='titleStyle' if ty in TITLES else 'bodyStyle' if ty in BODY|{'chart','tbl','pic'} else 'otherStyle'
            base=next((q for q in shapes(root) if ph(q)[0]==ty or (ty in TITLES and ph(q)[0]=='title')
                       or (ty in BODY and ph(q)[0]=='body')),None)
            box=bounds(s) or bounds(base)
            fmt=visiblefont([s,base,first(root,'p:txStyles/p:'+group)],ty in TITLES,theme)
            out.append(dict(type=ty,idx=idx,box=box,**fmt))
        return out
    @lru_cache(maxsize=8)
    def layout_info(self):
        ans=[]
        for i,l in enumerate(self.layouts,1):
            root=parse(self.files[l])
            m=self.one(l,'slideMaster')
            fixed=[dict(text=txt(s)[:100],box=bounds(s),kind=kind(s)) for node in [root,parse(self.files[m])] for s in shapes(node) if not ph(s)[0]]
            ans.append(dict(no=i,name=first(root,'p:cSld').get('name',root.get('type','')),part=l,
                master=m,theme=self.one(m,'theme'),sample_pages=[j for j,v in enumerate(self.used,1) if v==l],
                slots=self.slots(l),fixed=fixed))
        return ans
    @lru_cache(maxsize=8)
    def summary(self):
        pages=[]
        for i,p in enumerate(self.slides,1):
            note=self.one(p,'notesSlide')
            objects=[]
            for s in shapes(parse(self.files[p])):
                obj=dict(id=sid(s),kind=kind(s),name=first(s,'.//p:cNvPr').get('name',''),ph=ph(s),text=txt(s),box=bounds(s))
                if obj['kind']=='table':obj['cells']=[[txt(cell) for cell in allof(tr,'a:tc')] for tr in allof(s,'.//a:tr')]
                if obj['kind']=='chart':
                    ref=first(s,'.//c:chart').get(tag('r:id'))
                    path=next((d for r,k,d in self.rels(p) if r==ref),None)
                    if path in self.files:
                        chart=parse(self.files[path])
                        obj['values']=[v.text for v in allof(chart,'.//c:v')]
                        obj['chart']=path
                        obj['workbook']=self.one(path,'package')
                objects.append(obj)
            pages.append(dict(page=i,layout=self.layouts.index(self.used[i-1])+1 if self.used[i-1] in self.layouts else None,
                        objects=objects,notes=notes_text(parse(self.files[note])) if note in self.files else ''))
        return dict(size=self.size,layouts=self.layout_info(),pages=pages)
    def choose(self,role,index=None):
        infos=self.layout_info()
        if index:
            if not str(index).isdigit():
                match=[v for v in infos if v['name']==index or v['part']==index]
                if len(match)==1:return match[0]
                raise ValueError('ambiguous layout '+str(index))
            if not 1<=int(index)<=len(infos):raise ValueError('bad layout index')
            return infos[int(index)-1]
        cover=role=='cover'
        def score(v):
            ty=[s['type'] for s in v['slots'] if s['box']]
            return (12*any(k in TITLES for k in ty)+8*bool(set(ty)&BODY)+
                (7 if cover else -9)*('subTitle' in ty or 'ctrTitle' in ty)+
                (9 if cover and 1 in v['sample_pages'] else 6 if not cover and any(n!=1 for n in v['sample_pages']) else 0)
                +4*(role=='figure' and len(set(ty)&{'pic','chart','tbl'})>0)
                -3*(not cover and len([x for x in ty if x in BODY])>1 and role!='figure'))
        return max(infos,key=score)
def tree(root):
    common=sub(root,'p:cSld')
    t=sub(common,'p:spTree')
    nv=sub(t,'p:nvGrpSpPr')
    sub(nv,'p:cNvPr',id=1,name='')
    sub(nv,'p:cNvGrpSpPr')
    sub(nv,'p:nvPr')
    sub(t,'p:grpSpPr')
    return t
def frame(t,i,name,typ='sp',slot=None):
    s=sub(t,'p:'+typ)
    part={'sp':'Sp','graphicFrame':'GraphicFrame','pic':'Pic'}[typ]
    nv=sub(s,'p:nv'+part+'Pr')
    sub(nv,'p:cNvPr',id=i,name=name)
    a=sub(nv,'p:cNv'+part+'Pr')
    if typ=='sp' and not slot:a.set('txBox','1')
    if typ=='pic':sub(a,'a:picLocks',noChangeAspect=1)
    n=sub(nv,'p:nvPr')
    if slot:
        props={'idx':slot['idx']}
        if slot['type']!='obj':props['type']=slot['type']
        sub(n,'p:ph',**props)
    if typ=='sp':sub(s,'p:spPr')
    return s
def addnotes(content):
    root=elem('p:notes')
    t=tree(root)
    frame(t,2,'Slide',slot={'type':'sldImg','idx':0})
    body=frame(t,3,'Notes',slot={'type':'body','idx':1})
    tx=sub(body,'p:txBody')
    sub(tx,'a:bodyPr')
    sub(tx,'a:lstStyle')
    for line in content.split('\n'):
        p=sub(tx,'a:p')
        if line:
            r=sub(p,'a:r')
            sub(r,'a:rPr',lang='zh-CN',sz='1400')
            sub(r,'a:t').text=line
    sub(sub(root,'p:clrMapOvr'),'a:masterClrMapping')
    return root

class Transfer:
    """Keep template closure. Rebuild page list and resolve individual dependencies."""
    def __init__(self,template):
        self.t=template
        self.data=dict(template.files)
        self.presentation=clone(template.meta)
        self.types=parse(self.data[CT])
        self.prels=parse(self.data[relfile(PRES)])
        for el in list(self.prels):
            if el.get('Type').split('/')[-1] in ['slide','commentAuthors','comments']:self.prels.remove(el)
        for el in allof(self.presentation,'.//p:custShowLst')+allof(self.presentation,'.//{*}sectionLst'):
            el.getparent().remove(el)
        self.ids=first(self.presentation,'p:sldIdLst')
        if self.ids is None:
            self.ids=X.Element(tag('p:sldIdLst'))
            self.presentation.insert(self.presentation.index(first(self.presentation,'p:sldSz')),self.ids)
        self.ids.clear()
        self.warnings=[]
        self.parts={}
        self.reject_external=[]
        self.counter=0
        self.notemaster=template.notemaster
        if not self.notemaster:
            self.notemaster='ppt/notesMasters/notesMaster1.xml'
            rid=link(self.prels,PRES,self.notemaster,'notesMaster')
            group=first(self.presentation,'p:notesMasterIdLst')
            if group is None:
                group=X.Element(tag('p:notesMasterIdLst'))
                self.presentation.insert(1,group)
            sub(group,'p:notesMasterId').set(tag('r:id'),rid)
            nm=elem('p:notesMaster')
            g=tree(nm)
            for i,(k,b) in enumerate([('sldImg',[40,35,450,260]),('body',[40,325,450,350])],2):
                setbox(frame(g,i,k,slot={'type':k,'idx':i-2}),b)
            master=parse(template.files[template.masters[0]])
            cm=first(master,'p:clrMap')
            if cm is not None:nm.append(clone(cm))
            sub(nm,'p:notesStyle')
            rr=elem('rel:Relationships')
            link(rr,self.notemaster,template.one(template.masters[0],'theme'),'theme')
            self.put(self.notemaster,xml(nm),MIME+'notesMaster+xml')
            self.data[relfile(self.notemaster)]=xml(rr)
    def put(self,path,blob,mime):
        if not mime:raise ValueError('missing content type '+path)
        self.data[path]=blob
        for v in list(self.types):
            if v.get('PartName')=='/'+path:self.types.remove(v)
        sub(self.types,'ct:Override',PartName='/'+path,ContentType=mime)
    def copy_part(self,source,p,depth=0):
        if source is self.t:return p
        if (source.path,p) in self.parts:return self.parts[(source.path,p)]
        if depth>14 or re.search(r'(?i)(vbaProject|activeX|oleObject|\.xlsm|\.exe|\.bin$)',p):
            raise ValueError('unsupported dependency '+p)
        blob=source.files[p]
        out=pp.join(pp.dirname(p),'adapt-'+sha(blob)[:10]+'-'+pp.basename(p))
        self.parts[(source.path,p)]=out
        self.put(out,blob,source.types.get(p) or source.types.get(p.rsplit('.',1)[-1]))
        if relfile(p) in source.files:
            rel=parse(source.files[relfile(p)])
            for r in rel:
                if r.get('TargetMode')=='External' or r.get('Type').split('/')[-1] in ('slide','oleObject','slideLayout'):
                    raise ValueError('linked source needs embedding '+p)
                v=self.copy_part(source,target(p,r.get('Target')),depth+1)
                r.set('Target',pp.relpath(v,pp.dirname(out)))
            self.data[relfile(out)]=xml(rel)
        return out
    def graft(self,source,p,shape):
        item=clone(shape)
        rels={r:(k,d) for r,k,d in source.rels(p)}
        retained=[]
        for e in list(item.iter()):
            for a,v in list(e.attrib.items()):
                if not a.startswith('{'+N['r']+'}'):continue
                if loc(e) in ('hlinkClick','hlinkHover') and v not in rels:
                    e.getparent().remove(e)
                    self.warnings.append('external link removed')
                    continue
                if v not in rels:raise ValueError('missing or external relation '+v)
                k,d=rels[v]
                if k in ['slide','oleObject','control','hyperlink']:raise ValueError('linked object '+k)
                dest=self.copy_part(source,d)
                e.set(a,link(self.rels,self.part,dest,k))
                retained.append(dest)
        return item,retained
    def start(self,n,layout):
        self.part='ppt/slides/slide%d.xml'%n
        self.rels=elem('rel:Relationships')
        link(self.rels,self.part,layout['part'],'slideLayout')
        self.root=elem('p:sld')
        self.tree=tree(self.root)
        self.topid=1
    def newid(self):
        self.topid+=1
        return self.topid
    def place(self,item):
        ids={}
        for e in allof(item,'.//p:cNvPr'):
            new=str(self.newid())
            ids[e.get('id')]=new
            e.set('id',new)
        for e in allof(item,'.//a:stCxn')+allof(item,'.//a:endCxn'):
            if e.get('id') in ids:e.set('id',ids[e.get('id')])
            else:e.getparent().remove(e)
        self.tree.append(item)
    def end(self,n,notes):
        sub(sub(self.root,'p:clrMapOvr'),'a:masterClrMapping')
        note='ppt/notesSlides/notesSlide%d.xml'%n
        rr=elem('rel:Relationships')
        link(rr,note,self.notemaster,'notesMaster')
        link(rr,note,self.part,'slide')
        link(self.rels,self.part,note,'notesSlide')
        self.put(self.part,xml(self.root),MIME+'slide+xml')
        self.put(note,xml(addnotes(notes)),MIME+'notesSlide+xml')
        self.data[relfile(self.part)]=xml(self.rels)
        self.data[relfile(note)]=xml(rr)
        sub(self.ids,'p:sldId',id=255+n).set(tag('r:id'),link(self.prels,PRES,self.part,'slide'))
    def finish(self):
        self.put(PRES,xml(self.presentation),MIME+'presentation.main+xml')
        self.data[relfile(PRES)]=xml(self.prels)
        base=parse(self.data['_rels/.rels'])
        for r in list(base):
            if r.get('Type').split('/')[-1] in ('thumbnail','extended-properties','core-properties','custom-properties'):
                base.remove(r)
        self.data['_rels/.rels']=xml(base)
        live={CT}
        def walk(p):
            if p in live:return
            if p:
                if p not in self.data:raise ValueError('broken relationship '+p)
                live.add(p)
            if relfile(p) not in self.data:return
            live.add(relfile(p))
            for _,_,d in reltargets(self.data,p):walk(d)
        walk('')
        for e in list(self.types):
            if e.get('PartName') and e.get('PartName').lstrip('/') not in live:self.types.remove(e)
        self.data[CT]=xml(self.types)
        return pack({k:self.data[k] for k in live})
