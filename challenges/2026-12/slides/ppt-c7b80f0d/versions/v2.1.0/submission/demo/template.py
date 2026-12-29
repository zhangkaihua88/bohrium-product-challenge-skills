from pathlib import Path
import zipfile, sys
from xml.sax.saxutils import escape

P = 'http://schemas.openxmlformats.org/presentationml/2006/main'
A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
D = f'xmlns:p="{P}" xmlns:a="{A}" xmlns:r="{R}"'

C = '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
items = {}
def put(file, data, mime=None):
    global C
    if mime:
        C += f'<Override PartName="/{file}" ContentType="application/vnd.openxmlformats-officedocument.{mime}+xml"/>'
    items[file]=data
def rel(file,*pairs):
    t=''.join(f'<Relationship Id="rId{i}" Type="{R}/{k}" Target="{v}"/>' for i,(k,v) in enumerate(pairs,1))
    put(file, f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{t}</Relationships>')
def box(i,kind,x,y,w,h,sz,c,s='',align='l'):
    ph=f'<p:ph type="{kind}" idx="{i}"/>' if kind else ''
    name=kind or 'Optics seminar'
    return f'<p:sp><p:nvSpPr><p:cNvPr id="{i+2}" name="{name}"/><p:cNvSpPr/><p:nvPr>{ph}</p:nvPr></p:nvSpPr><p:spPr><a:xfrm><a:off x="{x*12700}" y="{y*12700}"/><a:ext cx="{w*12700}" cy="{h*12700}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr><p:txBody><a:bodyPr anchor="ctr" lIns="0" rIns="0" tIns="0" bIns="0"/><a:lstStyle><a:lvl1pPr algn="{align}"><a:buNone/><a:defRPr sz="{sz*100}" b="{int(sz>28)}"><a:solidFill><a:srgbClr val="{c}"/></a:solidFill><a:latin typeface="Arial"/><a:ea typeface="Arial"/></a:defRPr></a:lvl1pPr></a:lstStyle><a:p><a:r><a:rPr lang="en-US"/><a:t>{escape(s)}</a:t></a:r></a:p></p:txBody></p:sp>'
def tree(s):
    return '<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'+s+'</p:spTree>'
put('ppt/presentation.xml',f'<p:presentation {D}><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst><p:sldIdLst/><p:sldSz cx="9144000" cy="6858000"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>','presentationml.presentation.main')
rel('_rels/.rels',('officeDocument','ppt/presentation.xml'))
rel('ppt/_rels/presentation.xml.rels',('slideMaster','slideMasters/slideMaster1.xml'))
links=''
for idx,name,kind,content in [
    (1,'Title','title',box(0,'ctrTitle',42,156,636,108,40,'172A47')+box(2,'subTitle',42,270,636,96,23,'1D5482')),
    (2,'Content','obj',box(0,'title',42,36,636,65,30,'172A47')+box(4,'obj',42,120,636,333,22,'163D49'))]:
    put(f'ppt/slideLayouts/slideLayout{idx}.xml',f'<p:sldLayout {D} type="{kind}" preserve="1"><p:cSld name="{name}">{tree(content)}</p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>','presentationml.slideLayout')
    rel(f'ppt/slideLayouts/_rels/slideLayout{idx}.xml.rels',('slideMaster','../slideMasters/slideMaster1.xml'))
    links+=f'<p:sldLayoutId id="{2147483648+idx}" r:id="rId{idx}"/>'
footer=box(5,'',42,488,636,28,13,'1D5482','Optics group seminar')
put('ppt/slideMasters/slideMaster1.xml',f'<p:sldMaster {D}><p:cSld name="Laboratory"><p:bg><p:bgPr><a:solidFill><a:srgbClr val="FAFBFD"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>{tree(footer)}</p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/><p:sldLayoutIdLst>{links}</p:sldLayoutIdLst><p:txStyles><p:titleStyle/><p:bodyStyle/><p:otherStyle/></p:txStyles></p:sldMaster>','presentationml.slideMaster')
rel('ppt/slideMasters/_rels/slideMaster1.xml.rels',('slideLayout','../slideLayouts/slideLayout1.xml'),('slideLayout','../slideLayouts/slideLayout2.xml'),('theme','../theme/theme1.xml'))
clr=''.join(f'<a:{k}><a:srgbClr val="{v}"/></a:{k}>' for k,v in zip('dk1 lt1 dk2 lt2 accent1 accent2 accent3 accent4 accent5 accent6 hlink folHlink'.split(),'172A47 FFFFFF 163D49 FAFBFD 1D5482 E59144 3389A0 D20D41 AC9511 C26B11 087FCC 216D9D'.split()))
fonts=''.join(f'<a:{k}Font><a:latin typeface="Arial"/><a:ea typeface="Arial"/><a:cs typeface="Arial"/></a:{k}Font>' for k in ['major','minor'])
fill='<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
line=f'<a:ln w="12700">{fill}<a:prstDash val="solid"/></a:ln>'
eff='<a:effectStyle><a:effectLst/></a:effectStyle>'
put('ppt/theme/theme1.xml',f'<a:theme xmlns:a="{A}" name="Coast"><a:themeElements><a:clrScheme name="Tide">{clr}</a:clrScheme><a:fontScheme name="Meeting">{fonts}</a:fontScheme><a:fmtScheme name="Report"><a:fillStyleLst>{fill*3}</a:fillStyleLst><a:lnStyleLst>{line*3}</a:lnStyleLst><a:effectStyleLst>{eff*3}</a:effectStyleLst><a:bgFillStyleLst>{fill*3}</a:bgFillStyleLst></a:fmtScheme></a:themeElements></a:theme>','theme')
put('[Content_Types].xml',C+'</Types>')
with zipfile.ZipFile(Path(sys.argv[1]),'w',zipfile.ZIP_DEFLATED) as z:
    for path,xml in items.items():
        z.writestr(path,xml.encode())

