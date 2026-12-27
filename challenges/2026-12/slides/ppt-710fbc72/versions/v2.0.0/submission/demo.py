"""Generate an original two-layout exercise locally. No downloaded fonts or office samples."""
from oox import *
from compose import new_table
from deck import write,read
import subprocess,sys

def template(path,old):
    parts={}
    types=elem('ct:Types')
    sub(types,'ct:Default',Extension='rels',ContentType='application/vnd.openxmlformats-package.relationships+xml')
    sub(types,'ct:Default',Extension='xml',ContentType='application/xml')
    def put(p,root,kind):
        parts[p]=xml(root)
        sub(types,'ct:Override',PartName='/'+p,ContentType=MIME+kind+'+xml' if kind!='theme' else 'application/vnd.openxmlformats-officedocument.theme+xml')
    def relation(src,*items):
        z=elem('rel:Relationships')
        for dest,k in items:link(z,src,dest,k)
        parts[relfile(src)]=xml(z)
    width=720 if old else 960
    th='ppt/theme/theme1.xml'
    mast='ppt/slideMasters/slideMaster1.xml'
    layout=['ppt/slideLayouts/slideLayout%d.xml'%i for i in (1,2)]
    relation('',(PRES,'officeDocument'))
    pre=elem('p:presentation')
    sub(sub(pre,'p:sldMasterIdLst'),'p:sldMasterId',id=2147483648).set(tag('r:id'),'rId1')
    ids=sub(pre,'p:sldIdLst')
    sub(pre,'p:sldSz',cx=width*EMU,cy=540*EMU)
    sub(pre,'p:notesSz',cx=540*EMU,cy=720*EMU)
    theme=elem('a:theme')
    theme.set('name','Tide')
    te=sub(theme,'a:themeElements')
    colors=sub(te,'a:clrScheme',name='Estuary')
    keys='dk1 lt1 dk2 lt2 accent1 accent2 accent3 accent4 accent5 accent6 hlink folHlink'.split()
    for key,v in zip(keys,'143744 FFFFFF 224354 EDF3F5 087164 C45227 2D6891 8C4053 36684F 654A8A 1155CC 783456'.split()):
        sub(sub(colors,'a:'+key),'a:srgbClr',val=v)
    fonts=sub(te,'a:fontScheme',name='Sans')
    for key in ('a:majorFont','a:minorFont'):
        f=sub(fonts,key)
        for ch in ('latin','ea','cs'):sub(f,'a:'+ch,typeface='Arial')
    fmt=sub(te,'a:fmtScheme',name='Clear')
    for k in ('fillStyleLst','lnStyleLst','effectStyleLst','bgFillStyleLst'):
        group=sub(fmt,'a:'+k)
        for i in range(3):
            if k=='effectStyleLst':sub(sub(group,'a:effectStyle'),'a:effectLst')
            else:
                p=sub(group,'a:ln',w=(i+1)*12700) if k=='lnStyleLst' else group
                sub(sub(p,'a:solidFill'),'a:schemeClr',val='phClr')
    put(th,theme,'theme')
    ma=elem('p:sldMaster')
    mt=tree(ma)
    s=frame(mt,2,'Lab')
    setbox(s,[40,491,width-80,26])
    tx=sub(s,'p:txBody')
    sub(tx,'a:bodyPr')
    sub(tx,'a:lstStyle')
    run=sub(sub(tx,'a:p'),'a:r')
    sub(run,'a:rPr',sz=1300)
    sub(run,'a:t').text='FIELD NOTES' if old else 'WEST PIER   /   OPTICS'
    sub(ma,'p:clrMap',bg1='lt1',tx1='dk1',bg2='lt2',tx2='dk2',**{k:k for k in keys[4:]})
    links=sub(ma,'p:sldLayoutIdLst')
    for i in (1,2):sub(links,'p:sldLayoutId',id=2147483648+i).set(tag('r:id'),'rId%d'%i)
    put(mast,ma,'slideMaster')
    relation(mast,(layout[0],'slideLayout'),(layout[1],'slideLayout'),(th,'theme'))
    for i in (0,1):
        lay=elem('p:sldLayout')
        lay.set('type','title' if not i else 'tx')
        g=tree(lay)
        first(lay,'p:cSld').set('name',('Old ' if old else 'Pier ')+('Results' if i else 'Opening'))
        for j,typ in enumerate(['title','body' if i else 'subTitle']):
            idx=0 if not j else 5 if i else 2
            s=frame(g,2+j,typ,slot={'type':typ,'idx':idx})
            setbox(s,[45,(138 if j else 32) if i else (256 if j else 156),width-90,(300 if i else 62) if j else 82])
            tx=sub(s,'p:txBody')
            sub(tx,'a:bodyPr',anchor='ctr')
            props=sub(sub(tx,'a:lstStyle'),'a:lvl1pPr')
            sub(props,'a:buNone')
            r=sub(props,'a:defRPr',sz=2000 if j else 3200,b=int(not j))
            sub(sub(r,'a:solidFill'),'a:srgbClr',val='087164' if j else '143744')
            sub(r,'a:latin',typeface='Arial')
            sub(tx,'a:p')
        put(layout[i],lay,'slideLayout')
        relation(layout[i],(mast,'slideMaster'))
    if old:
        pages=[]
        for i,words in enumerate([['Optical alignment','Pier team'],['Bench reading','Compare two positions.']]):
            root=elem('p:sld')
            g=tree(root)
            for j,line in enumerate(words):
                s=frame(g,2+j,'Title' if not j else 'Body',slot={'type':'title' if not j else 'body' if i else 'subTitle','idx':0 if not j else 5 if i else 2})
                tx=sub(s,'p:txBody')
                sub(tx,'a:bodyPr')
                sub(tx,'a:lstStyle')
                sub(sub(sub(tx,'a:p'),'a:r'),'a:t').text=line
                if i and j:setbox(s,[45,146,630,50])
            if i:
                table=new_table([['Position','Offset (mm)'],['North','1.4'],['South','1.7']],[45,218,560,175])
                first(table,'.//p:cNvPr').set('id','4')
                g.append(table)
            part='ppt/slides/slide%d.xml'%(i+1)
            put(part,root,'slide')
            relation(part,(layout[i],'slideLayout'))
            pages.append((part,'slide'))
            sub(ids,'p:sldId',id=256+i).set(tag('r:id'),'rId%d'%(i+2))
        relation(PRES,(mast,'slideMaster'),*pages)
    else:relation(PRES,(mast,'slideMaster'))
    put(PRES,pre,'presentation.main')
    parts[CT]=xml(types)
    path.write_bytes(pack(parts))

def exercise(home):
    root=home/'input'
    work=home/'work'
    out=home/'output'
    if root.exists():raise FileExistsError('select a new example folder')
    root.mkdir(parents=True)
    template(root/'target.pptx',False)
    template(root/'draft.pptx',True)
    (root/'study.md').write_text('West Pier optics team\nQ. Is the optical offset identical at both positions?\nTable 1. One reading at each position. North 1.4 mm, South 1.7 mm.\nLimit. No repeat readings.','utf-8')
    (root/'task.md').write_text('Adapt both editable pages to the Pier template, preserve Table 1 and discuss precision.','utf-8')
    write(root/'case.json',dict(case_id='example-optics',template='target.pptx',starter='draft.pptx',slide_count=2,
        duration_seconds=55,audience='Lab colleagues',output_contract=['case_id','slides','sources','render_check','precision']))
    command=[sys.executable,'-B','-X','utf8',str(Path(__file__).with_name('deck.py'))]
    options=['--input',str(root),'--work',str(work),'--out',str(out)]
    subprocess.run(command+['scan']+options,check=True)
    plan=read(work/'plan.json')
    plan['fields']={'precision':'Repeatability is unknown.'}
    plan['uncertainty']=['One reading per position.']
    plan['pages'][0].update(title='Optical offset at West Pier',body=['West Pier optics team'],notes='Do the readings at the two positions agree?',seconds=15,
        refs=[dict(file='study.md',at='lines 1–2',quote='optical offset')])
    plan['pages'][1].update(title='The two readings differ by 0.3 mm',body=['North measured 1.4 mm and South measured 1.7 mm.','A single reading at each position cannot establish repeatability.'],
        notes='Table 1 compares the same quantity in millimetres. Repeat measurements would help separate variability from a position effect.',seconds=40,
        refs=[dict(file='study.md',at='Table 1 and Limit',quote='North 1.4 mm, South 1.7 mm.')],calculation='1.7 mm − 1.4 mm = 0.3 mm',
        change='Added units and restricted the conclusion to the observed readings.')
    plan['pages'][1]['assets'][0]['caption']='Table 1. Offset by position'
    write(work/'plan.json',plan)
    subprocess.run(command+['build','--recipe']+options,check=True)
    r=read(out/'result.json')
    actual=Book(out/'talk.pptx')
    assert len(actual.slides)==2 and r['duration_seconds']==55
    assert all(v['template']['identical_parts'] and v['notes_verified'] for v in r['slides'])
    assert next(b for b in r['slides'][1]['boxes'] if b['role']=='table')['cells'][-1]==['South','1.7']
    assert r['slides'][1]['refs'][0]['match']=='found'
    assert not r['problems'] or r['render_check']['state']!='rendered',r['problems']
    print('Example structural checks passed. Inspect render_check and warnings before use.')
if __name__=='__main__':
    exercise(Path(sys.argv[1] if len(sys.argv)>1 else 'demo-run').resolve())
