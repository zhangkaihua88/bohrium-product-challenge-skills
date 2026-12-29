"""A selective Open XML editor. Plain UTF-8 plan in, original archive parts out."""
from copy import deepcopy
from pathlib import Path
from hashlib import sha256
import io, posixpath as pos, re, zipfile
from urllib.parse import unquote
from motif import NS, A, P, R, K, MAP, obj, tree, rel
try:
    from lxml import etree as E
    def parse(b):
        return E.fromstring(b,E.XMLParser(resolve_entities=False,no_network=True))
except ImportError:
    from xml.etree import ElementTree as E
    parse=E.fromstring
C='http://schemas.openxmlformats.org/drawingml/2006/chart'
T=K+'/content-types'
N={'p':P,'a':A,'r':R,'c':C,'t':T,'k':K+'/relationships'}
for prefix,url in N.items():
    E.register_namespace(prefix,url)
def q(name):
    prefix,local=name.split(':')
    return '{'+N[prefix]+'}'+local
def el(parent,tag,**attrs):
    return E.SubElement(parent,q(tag),{k:str(v) for k,v in attrs.items()})
def one(parent,path):
    return parent.find(path,N) if parent is not None else None
def children(parent,path):
    return parent.findall(path,N) if parent is not None else []
def write(x):
    return E.tostring(x,encoding='UTF-8',xml_declaration=True)
def digest(b):
    return sha256(b).hexdigest()
def need(ok,msg):
    if not ok: raise ValueError(msg)
def relfile(part):
    d,b=pos.split(part)
    return pos.join(d,'_rels',b+'.rels')
def resolve(part,path):
    return pos.normpath(pos.join(pos.dirname(part),unquote(path.split('#')[0]))).lstrip('/')
def text(x):
    return '\n'.join(''.join(t.text or '' for t in children(p,'.//a:t')) for p in children(x,'.//a:p')).strip()
def shapes(page):
    return [x for x in children(page,'.//p:spTree/*') if x.tag in {q('p:'+s) for s in ('sp','pic','graphicFrame','grpSp','cxnSp')}]
def sid(x):
    return one(x,'*/p:cNvPr').get('id')
def ph(x):
    return one(x,'*/p:nvPr/p:ph')
def role(x):
    a=ph(x)
    return a.get('type','obj') if a is not None else ''
def ix(x):
    a=ph(x)
    return a.get('idx','0') if a is not None else None
def bbox(x):
    xf=one(x,'p:spPr/a:xfrm')
    if xf is None: xf=one(x,'p:xfrm')
    if xf is None: xf=one(x,'p:grpSpPr/a:xfrm')
    if xf is None: return
    a=one(xf,'a:off'); b=one(xf,'a:ext')
    if a is not None and b is not None:
        return tuple(round(float(y)/12700,2) for y in (a.get('x'),a.get('y'),b.get('cx'),b.get('cy')))
def rect(node,box):
    x,y,w,h=[round(n*12700) for n in box]
    el(node,'a:off',x=x,y=y); el(node,'a:ext',cx=w,cy=h)
def cellvals(x):
    return [[text(c) for c in children(row,'a:tc')] for row in children(x,'.//a:tbl/a:tr')]
def shared_link(tx):
    """Whole text replacement can carry a link only if every nonempty run agrees."""
    links=children(tx,'.//a:hlinkClick')+children(tx,'.//a:hlinkMouseOver')
    if not links:return None
    runs=[r for r in children(tx,'.//a:r') if one(r,'a:t') is not None and (one(r,'a:t').text or '').strip()]
    need(runs and not children(tx,'.//a:fld'),'linked field: use replace to preserve label boundaries')
    def key(r):
        return [(h.tag,sorted(h.attrib.items())) for h in children(r,'a:rPr/*') if h.tag in {q('a:hlinkClick'),q('a:hlinkMouseOver')}]
    common=key(runs[0])
    need(common and all(key(r)==common for r in runs),
         'mixed or partial hyperlinks: use replace with the exact original linked phrase')
    return [deepcopy(h) for h in children(runs[0],'a:rPr/*') if h.tag in {q('a:hlinkClick'),q('a:hlinkMouseOver')}]

def settext(x,value):
    """Replace whole paragraphs, retaining the first run style and paragraph properties."""
    tx=one(x,'p:txBody')
    if tx is None: tx=one(x,'a:txBody')
    need(tx is not None,'not a text slot')
    lines=value if isinstance(value,list) else str(value).split('\n')
    shared=shared_link(tx)
    if shared:need(any(str(v).strip() for v in lines),'cannot empty a linked object')
    prev=children(tx,'a:p')
    for p in prev: tx.remove(p)
    for i,line in enumerate(lines or ['']):
        p=el(tx,'a:p')
        if prev:
            sample=prev[min(i,len(prev)-1)]
            pp=one(sample,'a:pPr')
            if pp is not None: p.append(deepcopy(pp))
        run=el(p,'a:r')
        if prev:
            rp=one(sample,'a:r/a:rPr')
            if rp is None: rp=one(sample,'a:endParaRPr')
            if rp is not None:
                rp=deepcopy(rp);rp.tag=q('a:rPr')
                for h in list(rp):
                    if h.tag in (q('a:hlinkClick'),q('a:hlinkMouseOver')): rp.remove(h)
                run.append(rp)
        if shared:
            style=one(run,'a:rPr')
            if style is None:style=el(run,'a:rPr')
            for h in shared:
                at=next((i for i,v in enumerate(style) if v.tag in (q('a:rtl'),q('a:extLst'))),len(style))
                style.insert(at,deepcopy(h))
        el(run,'a:t').text=str(line)
def swaptext(x,changes):
    """Exact replacement across run boundaries without removing runs or links."""
    for src,dst in changes.items():
        hits=0
        need(src,'empty replacement key')
        for p in children(x,'.//a:p'):
            ts=children(p,'a:r/a:t')
            full=''.join(t.text or '' for t in ts)
            matches=list(re.finditer(re.escape(src),full))
            if matches:
                for hit in matches:
                    start=0;binding=set()
                    for t,r in zip(ts,[r for r in children(p,'a:r') if one(r,'a:t') is not None]):
                        end=start+len(t.text or '')
                        if start<hit.end() and end>hit.start():
                            binding.add(tuple((h.tag,h.get(q('r:id')),h.get('action')) for h in children(r,'a:rPr/*') if h.tag in (q('a:hlinkClick'),q('a:hlinkMouseOver'))))
                        start=end
                    need(len(binding)==1,'replacement crosses link boundaries; split by linked phrase')
            for hit in matches[::-1]:
                pos0=0; first=True
                for t in ts:
                    val=t.text or ''
                    pos1=pos0+len(val)
                    if pos0<hit.end() and pos1>hit.start():
                        t.text=val[:max(0,hit.start()-pos0)]+(str(dst) if first else '')+val[max(0,hit.end()-pos0):]
                        first=False
                    pos0=pos1
                hits+=1
        need(hits,'old string absent: '+src)

PRES='ppt/presentation.xml'
CT='[Content_Types].xml'
MASTER='ppt/slideMasters/'
LAYOUT='ppt/slideLayouts/'
def frozen(f):
    return f.startswith((MASTER,LAYOUT,'ppt/theme/','ppt/fonts/','ppt/notesMasters/'))
def identity(parts):
    return digest(b''.join(f.encode()+b'\0'+digest(parts[f]).encode() for f in sorted(parts) if frozen(f)))
class Deck:
    def __init__(self,path):
        self.path=Path(path)
        with zipfile.ZipFile(path) as z:
            need(sum(t.file_size for t in z.infolist()) < 700_000_000,'archive too large')
            self.data={f:z.read(f) for f in z.namelist() if not f.endswith('/')}
        self.original=self.data.copy()
        self.pres=self.get(PRES);self.types=self.get(CT)
        self.size=[round(int(one(self.pres,'p:sldSz').get(k))/12700,3) for k in ('cx','cy')]
        self.lst=one(self.pres,'p:sldIdLst')
        if self.lst is None:
            self.lst=E.Element(q('p:sldIdLst')); self.pres.insert(list(self.pres).index(one(self.pres,'p:sldSz')),self.lst)
        self.ids=list(self.lst)
        targets=self.rels(PRES)
        self.pages=[targets[n.get(q('r:id'))][1] for n in self.ids]
        self.layouts=[]
        for master in children(self.pres,'p:sldMasterIdLst/p:sldMasterId'):
            m=targets[master.get(q('r:id'))][1]
            lr=self.rels(m)
            for v in children(self.get(m),'p:sldLayoutIdLst/p:sldLayoutId'):
                self.layouts.append(lr[v.get(q('r:id'))][1])
        need(self.layouts,'no linked slide layouts')
        self.sequence=[];self.nextid=max([int(x.get('id')) for x in self.ids]+[255])+1
        self.changed=set()
    def get(self,f):
        return parse(self.data[f])
    def links(self,f):
        return self.get(relfile(f)) if relfile(f) in self.data else parse(rel().encode())
    def rels(self,f):
        return {e.get('Id'):(e.get('Type').split('/')[-1],resolve(f,e.get('Target'))) for e in self.links(f) if e.get('TargetMode')!='External'}
    def target(self,f,kind):
        return next((p for k,p in self.rels(f).values() if k==kind),None)
    def link(self,f,kind,dest):
        root=self.links(f)
        ids={x.get('Id') for x in root}; n=1
        while 'rId'+str(n) in ids:n+=1
        rid='rId'+str(n)
        el(root,'k:Relationship',Id=rid,Type=R+'/'+kind,Target=pos.relpath(dest,pos.dirname(f)))
        self.data[relfile(f)]=write(root)
        return rid
    def unique(self,path,suffix='.xml'):
        i=1
        while path+str(i)+suffix in self.data:i+=1
        return path+str(i)+suffix
    def typed(self,f,kind,b):
        ct=('application/vnd.openxmlformats-officedocument.presentationml.'+kind+'+xml' if '/' not in kind else kind)
        el(self.types,'t:Override',PartName='/'+f,ContentType=ct)
        self.data[CT]=write(self.types);self.data[f]=b
    def geometry(self,shape,layout):
        box=bbox(shape)
        if box or ix(shape) is None:return box
        a=next((x for x in shapes(self.get(layout)) if ix(x)==ix(shape)),None)
        box=bbox(a)
        if box:return box
        m=self.target(layout,'slideMaster')
        typ=role(a) or role(shape)
        if typ in ('obj','subTitle','pic','chart','tbl','media'):typ='body'
        if typ=='ctrTitle':typ='title'
        return next((bbox(x) for x in shapes(self.get(m)) if role(x)==typ),None)
    def objects(self,f,layout=None):
        l=layout or self.target(f,'slideLayout') or f
        records=[]
        for x in shapes(self.get(f)):
            rec={'id':sid(x),'name':one(x,'*/p:cNvPr').get('name',''),'ph':role(x),'idx':ix(x),'box':self.geometry(x,l),'type':x.tag.split('}')[-1],'text':text(x)}
            if one(x,'.//a:tbl') is not None:rec.update(type='table',rows=cellvals(x))
            chart=one(x,'.//c:chart')
            if chart is not None:
                target=self.rels(f)[chart.get(q('r:id'))][1]
                ch=self.get(target)
                from chartedit import preview
                rec.update(type='chart',chart=target,series=[[v.text for v in children(s,'.//c:v')] for s in children(ch,'.//c:ser')],workbook=self.target(target,'package'),measurements=preview(ch))
                if any(v.get('val') in ('1','true') for v in children(ch,'.//c:barChart/c:dLbls/c:showVal')):
                    rec['negative_labels']=[v.text for v in children(ch,'.//c:barChart/c:ser/c:val/c:numRef/c:numCache/c:pt/c:v') if v.text and v.text.startswith('-')]
            if rec['type']=='pic':
                blip=one(x,'.//a:blip')
                if blip is not None:rec['media']=self.rels(f).get(blip.get(q('r:embed')),('',None))[1]
            links=[]
            for a in children(x,'.//a:hlinkClick'):
                kind,target=self.rels(f).get(a.get(q('r:id')),('',None))
                if kind=='slide' and target in self.pages:
                    links.append(self.pages.index(target)+1)
                elif a.get('action')=='ppaction://hlinksldjump':
                    rec['unresolved_jump']=True
            if links:rec['jumps']=sorted(set(links))
            action=one(x,'*/p:cNvPr/a:hlinkClick')
            if len(links)==1 and action is not None and action.get('action')=='ppaction://hlinksldjump' and len(children(x,'.//a:hlinkClick'))==1:
                rec['whole_jump']=links[0]
            records.append(rec)
        return records
    def notes(self,f):
        n=self.target(f,'notesSlide')
        if not n:return ''
        return '\n'.join(text(x) for x in shapes(self.get(n)) if role(x)=='body')
    def info(self):
        return dict(size_pt=self.size,template_hash=identity(self.data),
            layouts=[{'layout':i,'file':f,'name':one(self.get(f),'p:cSld').get('name',''),'master':self.target(f,'slideMaster'),'slots':self.objects(f,f)} for i,f in enumerate(self.layouts,1)],
            slides=[{'slide':i,'part':f,'layout':self.layouts.index(self.target(f,'slideLayout'))+1,'shapes':self.objects(f),'notes':self.notes(f)} for i,f in enumerate(self.pages,1)])
    def add(self,number):
        need(type(number) is int and 1<=number<=len(self.layouts),'bad layout '+str(number))
        layout=self.layouts[number-1];f=self.unique('ppt/slides/slide')
        page=parse(f'<p:sld {NS}><p:cSld>{tree("")}</p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>'.encode())
        st=one(page,'p:cSld/p:spTree')
        for x in shapes(self.get(layout)):
            if ph(x) is None or role(x) in ('dt','sldNum','ftr','hdr'):continue
            slot=parse(f'<p:sp {NS}><p:nvSpPr><p:cNvPr id="{sid(x)}" name="Slot {sid(x)}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/><a:p/></p:txBody></p:sp>'.encode())
            one(slot,'p:nvSpPr/p:nvPr').append(deepcopy(ph(x)))
            one(slot,'p:nvSpPr/p:cNvPr').set('name',one(x,'*/p:cNvPr').get('name','Slot'))
            st.append(slot)
        self.typed(f,'slide',write(page));self.link(f,'slideLayout',layout)
        node=E.Element(q('p:sldId'),{'id':str(self.nextid),q('r:id'):self.link(PRES,'slide',f)})
        self.sequence.append((f,node));self.nextid+=1
        return f
    def use(self,index):
        need(type(index) is int and 1<=index<=len(self.pages),'bad from')
        f=self.pages[index-1]
        self.sequence.append((f,self.ids[index-1]))
        return f
    def putnotes(self,f,val):
        n=self.target(f,'notesSlide')
        if not n:
            m=self.target(PRES,'notesMaster')
            if not m:
                m=self.unique('ppt/notesMasters/notesMaster')
                nm=tree(obj(2,'sldImg',0,box=(30,28,475,267))+obj(3,'body',1,box=(30,305,475,365),pt=14))
                self.typed(m,'notesMaster',f'<p:notesMaster {NS}><p:cSld>{nm}</p:cSld>{MAP}<p:notesStyle/></p:notesMaster>'.encode())
                theme=self.target(self.target(self.layouts[0],'slideMaster'),'theme')
                if theme:self.link(m,'theme',theme)
                ml=E.Element(q('p:notesMasterIdLst'));el(ml,'p:notesMasterId').set(q('r:id'),self.link(PRES,'notesMaster',m))
                self.pres.insert(1,ml)
            n=self.unique('ppt/notesSlides/notesSlide')
            nm=tree(obj(2,'sldImg',0)+obj(3,'body',1))
            self.typed(n,'notesSlide',f'<p:notes {NS}><p:cSld>{nm}</p:cSld></p:notes>'.encode())
            self.link(n,'slide',f);self.link(n,'notesMaster',m);self.link(f,'notesSlide',n)
        note=self.get(n)
        body=next((x for x in shapes(note) if role(x)=='body'),None)
        if body is None:
            new_id=max([int(sid(x)) for x in shapes(note)]+[1])+1
            body=parse(f'<p:spTree {NS}>{obj(new_id,"body",1)}</p:spTree>'.encode())[0]
            one(note,'p:cSld/p:spTree').append(body)
        settext(body,val);self.data[n]=write(note)
    def reachable(self,start):
        seen=set();todo=[start]
        while todo:
            f=todo.pop()
            if f in seen:continue
            seen.add(f)
            if relfile(f) in self.data:seen.add(relfile(f))
            for kind,t in self.rels(f).values():
                if kind=='slide' and f!=PRES and t!=start:continue
                if t in self.data and t not in seen:todo.append(t)
        return seen
    def finish(self,path):
        chosen=[f for f,_ in self.sequence]
        need(len(set(chosen))==len(chosen),'duplicate original page in edit')
        if chosen!=self.pages:
            old=set(self.pages)-set(chosen)
            removed={self.ids[self.pages.index(f)].get(q('r:id')) for f in old}
            oldids={self.ids[self.pages.index(f)].get('id') for f in old}
            for x in list(self.lst): self.lst.remove(x)
            for _,item in self.sequence:self.lst.append(item)
            if removed:
                r=self.links(PRES)
                for x in list(r):
                    if x.get('Id') in removed:r.remove(x)
                self.data[relfile(PRES)]=write(r)
                for parent in self.pres.iter():
                    for x in list(parent):
                        if x.tag==q('p:sld') and x.get(q('r:id')) in removed:parent.remove(x)
                        elif x.tag.endswith('}sldId') and x.get('id') in oldids:parent.remove(x)
                keep=set()
                for f in chosen:
                    keep.update(self.reachable(f))
                    need(not any(k=='slide' and t in old for k,t in self.rels(f).values()),'a retained hyperlink targets a removed page')
                discard=set()
                for f in old:discard.update(self.reachable(f))
                discard={f for f in discard-keep if not frozen(f)}
                for f in discard:self.data.pop(f,None)
                for x in list(self.types):
                    if x.get('PartName','').lstrip('/') in discard:self.types.remove(x)
                self.data[CT]=write(self.types)
        if chosen!=self.pages or self.target(PRES,'notesMaster') and not children(parse(self.original[PRES]),'p:notesMasterIdLst'):
            self.data[PRES]=write(self.pres)
        for f,b in self.original.items():
            if frozen(f):need(self.data.get(f)==b,'protected master changed: '+f)
        with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_DEFLATED) as z:
            for f,b in self.data.items():z.writestr(f,b)
        out=Deck(path)
        need(out.pages==chosen,'wrong presentation order')
        return out
