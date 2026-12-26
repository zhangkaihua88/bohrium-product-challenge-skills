"""Make a tiny two-layout teaching fixture, never used on real inputs."""
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZIP_DEFLATED
from pathlib import Path
A='http://schemas.openxmlformats.org/drawingml/2006/main'
P='http://schemas.openxmlformats.org/presentationml/2006/main'
R='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
K='http://schemas.openxmlformats.org/package/2006'
NS=f'xmlns:p="{P}" xmlns:a="{A}" xmlns:r="{R}"'
MAP='<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'

def rel(*items):
    data=''.join(f'<Relationship Id="rId{j}" Type="{R}/{ty}" Target="{t}"/>' for j,(ty,t) in enumerate(items,1))
    return f'<Relationships xmlns="{K}/relationships">{data}</Relationships>'

def tree(parts):
    return '<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'+parts+'</p:spTree>'

def obj(i,typ,idx,txt='',box=None,pt=22):
    ph=f'<p:ph type="{typ}" idx="{idx}"/>' if typ else ''
    sp=style=''
    if box:
        x,y,w,h=[round(v*12700) for v in box]
        sp=f'<a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        color="123955" if pt>25 else ("14675F" if pt<18 else "203B4D")
        style=f'<a:lvl1pPr><a:buNone/><a:defRPr sz="{pt*100}" b="{int(pt>25)}"><a:solidFill><a:srgbClr val="{color}"/></a:solidFill><a:latin typeface="Arial"/><a:ea typeface="Microsoft YaHei"/></a:defRPr></a:lvl1pPr>'
    return f'<p:sp><p:nvSpPr><p:cNvPr id="{i}" name="{typ or "Label"} {i}"/><p:cNvSpPr/><p:nvPr>{ph}</p:nvPr></p:nvSpPr><p:spPr>{sp}</p:spPr><p:txBody><a:bodyPr/><a:lstStyle>{style}</a:lstStyle><a:p><a:r><a:t>{escape(txt)}</a:t></a:r></a:p></p:txBody></p:sp>'

def fixture(path,pages=(),mark='FIELD STUDIES'):
    """Pages are title, body text, native speaker note tuples. Blank template is legal."""
    parts={}; types={}
    def add(file,kind,xml,links=()):
        parts[file]=xml
        types[file]=('application/vnd.openxmlformats-officedocument.'+('theme' if kind=='theme' else 'presentationml.'+kind)+'+xml')
        if links:
            a,b=file.rsplit('/',1)
            parts[a+'/_rels/'+b+'.rels']=rel(*links)
    cols=''.join(f'<a:{k}><a:srgbClr val="{v}"/></a:{k}>' for k,v in zip('dk1 lt1 dk2 lt2 accent1 accent2 accent3 accent4 accent5 accent6 hlink folHlink'.split(),'123955 FFFFFF 203B4D F0F5F8 14675F BA5830 446FA0 8271A6 9B8B22 384953 005588 744873'.split()))
    fonts=''.join(f'<a:{k}Font><a:latin typeface="Arial"/><a:ea typeface="Microsoft YaHei"/><a:cs typeface="Arial"/></a:{k}Font>' for k in ['major','minor'])
    fill='<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    fmt='<a:fillStyleLst>'+fill*3+'</a:fillStyleLst><a:lnStyleLst>'+('<a:ln w="12700">'+fill+'</a:ln>')*3+'</a:lnStyleLst><a:effectStyleLst>'+'<a:effectStyle><a:effectLst/></a:effectStyle>'*3+'</a:effectStyleLst><a:bgFillStyleLst>'+fill*3+'</a:bgFillStyleLst>'
    add('ppt/theme/theme1.xml','theme',f'<a:theme name="Estuary" {NS}><a:themeElements><a:clrScheme name="Coast">{cols}</a:clrScheme><a:fontScheme name="Field">{fonts}</a:fontScheme><a:fmtScheme name="Field">{fmt}</a:fmtScheme></a:themeElements></a:theme>')
    master=obj(2,'title',0,box=(54,32,850,78),pt=32)+obj(3,'body',1,box=(54,126,850,325))+obj(9,None,0,mark,(54,490,825,28),13)
    add('ppt/slideMasters/slideMaster1.xml','slideMaster',f'<p:sldMaster {NS}><p:cSld name="Estuary">{tree(master)}</p:cSld>{MAP}<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/><p:sldLayoutId id="2147483650" r:id="rId2"/></p:sldLayoutIdLst><p:txStyles><p:titleStyle/><p:bodyStyle/><p:otherStyle/></p:txStyles></p:sldMaster>',[('slideLayout','../slideLayouts/slideLayout1.xml'),('slideLayout','../slideLayouts/slideLayout2.xml'),('theme','../theme/theme1.xml')])
    for j,name in enumerate(['Opening','Findings'],1):
        a,b=((54,155,850,105),(54,282,850,104)) if j==1 else ((54,32,850,78),(54,126,850,325))
        s=obj(2,'title',0,box=a,pt=40 if j==1 else 32)+obj(3,'body',1,box=b,pt=22)
        add(f'ppt/slideLayouts/slideLayout{j}.xml','slideLayout',f'<p:sldLayout {NS} type="obj" preserve="1"><p:cSld name="{name}">{tree(s)}</p:cSld></p:sldLayout>',[('slideMaster','../slideMasters/slideMaster1.xml')])
    nm=tree(obj(2,'sldImg',0,box=(36,35,466,262))+obj(3,'body',1,box=(36,318,466,340),pt=14))
    add('ppt/notesMasters/notesMaster1.xml','notesMaster',f'<p:notesMaster {NS}><p:cSld>{nm}</p:cSld>{MAP}<p:notesStyle/></p:notesMaster>',[('theme','../theme/theme1.xml')])
    ids=''
    links=[('slideMaster','slideMasters/slideMaster1.xml'),('notesMaster','notesMasters/notesMaster1.xml')]
    for j,(title,body,note) in enumerate(pages,1):
        ids+=f'<p:sldId id="{255+j}" r:id="rId{2+j}"/>'
        links.append(('slide',f'slides/slide{j}.xml'))
        s=tree(obj(2,'title',0,title)+obj(3,'body',1,body))
        add(f'ppt/slides/slide{j}.xml','slide',f'<p:sld {NS}><p:cSld>{s}</p:cSld></p:sld>',[('slideLayout',f'../slideLayouts/slideLayout{1 if j==1 else 2}.xml'),('notesSlide',f'../notesSlides/notesSlide{j}.xml')])
        n=tree(obj(2,'sldImg',0)+obj(3,'body',1,note))
        add(f'ppt/notesSlides/notesSlide{j}.xml','notesSlide',f'<p:notes {NS}><p:cSld>{n}</p:cSld></p:notes>',[('slide',f'../slides/slide{j}.xml'),('notesMaster','../notesMasters/notesMaster1.xml')])
    add('ppt/presentation.xml','presentation.main',f'<p:presentation {NS}><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst><p:notesMasterIdLst><p:notesMasterId r:id="rId2"/></p:notesMasterIdLst><p:sldIdLst>{ids}</p:sldIdLst><p:sldSz cx="12192000" cy="6858000"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>',links)
    parts['_rels/.rels']=rel(('officeDocument','ppt/presentation.xml'))
    parts['[Content_Types].xml']=f'<Types xmlns="{K}/content-types"><Default Extension="xml" ContentType="application/xml"/><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'+''.join(f'<Override PartName="/{p}" ContentType="{t}"/>' for p,t in types.items())+'</Types>'
    Path(path).parent.mkdir(parents=True,exist_ok=True)
    with ZipFile(path,'w',ZIP_DEFLATED) as z:
        for f,val in parts.items():
            z.writestr(f,'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'+val)
