"""Audit the serialized PPTX before launching an isolated PDF export."""
from oox import *
from chart import compare
from geometry import TYPE,bar_series,drawn_bars
import json, shutil, subprocess, tempfile, unicodedata
def squish(s):
    return re.sub(r'[\s\u00ad\u200b]+','',unicodedata.normalize('NFKC',str(s))).casefold().replace('−','-')
def overlap(a,b):
    x,y,w,h=a
    u,v,d,e=b
    return max(0,min(x+w,u+d)-max(x,u))*max(0,min(y+h,v+e)-max(y,v))
def inspect(path,template,plan):
    b=Book(path)
    out=[]
    if len(b.slides)!=len(plan['pages']) or b.size!=template.size:out.append('PPTX count or size mismatch')
    for k in b.files:
        if k.endswith('.rels'):
            for e in parse(b.files[k]):
                if e.get('TargetMode')=='External':
                    out.append('external dependency in '+k)
                    continue
                owner=pp.join(pp.dirname(pp.dirname(k)),pp.basename(k)[:-5])
                if target(owner,e.get('Target')) not in b.files:out.append('dangling relationship in '+k)
    for i,(p,expected) in enumerate(zip(b.slides,plan['pages'])):
        issues=expected['issues']
        l=b.used[i]
        m=b.one(l,'slideMaster')
        t=b.one(m,'theme')
        same=all(b.files[x]==template.files.get(x) for x in (l,m,t))
        expected['template']['identical_parts']=same
        if not same or l!=expected['template']['part']:issues.append('layout/master/theme changed')
        slots={(x['type'],x['idx']):x['box'] for x in b.slots(l)}
        seen_slots=set()
        base=parse(b.files[m])
        expected['template']['master_text']=[txt(s)[:120] for s in shapes(base) if not ph(s)[0] and txt(s) and first(s,'.//a:fld') is None]
        root=parse(b.files[p])
        elems={sid(q):q for q in shapes(root)}
        ids=[e.get('id') for e in allof(root,'.//p:cNvPr')]
        if len(ids)!=len(set(ids)):issues.append('repeated shape identifier')
        relids={r for r,_,_ in b.rels(p)}
        for el in root.iter():
            for key,value in el.attrib.items():
                if key.startswith('{'+N['r']+'}') and value and value not in relids:issues.append('unbound drawing id '+value)
        note=b.one(p,'notesSlide')
        notes=txt(parse(b.files[note]))
        if b.one(note,'slide')!=p or not expected.get('notes') or squish(expected['notes']) not in squish(notes):
            issues.append('notes missing or misplaced')
        else:expected['notes_verified']=True
        for j,box in enumerate(expected['boxes']):
            shape=elems[box['shape']]
            ty,idx=ph(shape)
            if ty and (ty,idx) not in slots:issues.append('placeholder not in layout '+str(idx))
            if ty and (ty,idx) in seen_slots:issues.append('duplicate placeholder '+str(idx))
            if ty:seen_slots.add((ty,idx))
            if ty and box['role'] in TYPE:
                if ty not in (TYPE[box['role']],'obj','body'):issues.append('incompatible placeholder '+str(idx))
                frame=slots.get((ty,idx))
                if frame and overlap(frame,box['box'])+.05<box['box'][2]*box['box'][3]*.995:
                    issues.append('drawing crosses placeholder '+str(idx))
                box['slot_type']=ty
            if 'text' in box and squish(box['text'])!=squish(txt(shape)):issues.append('editable text changed '+box['role'])
            scripts=[first(s,'a:t').text for s in allof(shape,'.//a:r') if first(s,'a:t') is not None and first(s,'a:rPr') is not None and first(s,'a:rPr').get('baseline') not in (None,'0')]
            if scripts:box['script_runs']=scripts
            x,y,w,h=box['box']
            if min(x,y)<-.5 or x+w>b.size[0]+.5 or y+h>b.size[1]+.5:issues.append('outside slide '+box['role'])
            for prev in expected['boxes'][:j]:
                a=overlap(prev['box'],box['box'])
                if a>min(0.03*w*h,120):issues.append('overlap '+prev['role']+'/'+box['role'])
            if box['role']=='chart':
                rid=first(shape,'.//c:chart').get(tag('r:id'))
                chart=next(d for r,k,d in b.rels(p) if r==rid)
                part=parse(b.files[chart])
                values=[v.text or '' for v in allof(part,'.//c:v')]
                book=b.one(chart,'package')
                box.update(cache=values[:120],cache_count=len(values),workbook=book,chart_sha256=sha(b.files[chart]))
                bars=bar_series(part)
                if bars:box['series']=bars
                if book:
                    payload=b.files[book]
                    box['workbook_sha256']=sha(payload)
                    if not zipfile.is_zipfile(io.BytesIO(payload)):issues.append('invalid chart workbook')
                    else:
                        try:
                            audit=compare(b.files,chart,book)
                            box['data_check']=audit
                            issues.extend('chart '+reason for reason in audit['mismatches'])
                        except Exception as e:issues.append('cannot check workbook '+str(e)[:100])
                else:expected['changes'].append('native chart has no embedded XLSX')
            if box['role']=='table':
                box['cells']=[[txt(cell) for cell in allof(tr,'a:tc')] for tr in allof(shape,'.//a:tr')]
    return out

def office():
    for x in [shutil.which('soffice.com'),shutil.which('libreoffice'),shutil.which('soffice'),
              'C:/Program Files/LibreOffice/program/soffice.com','/Applications/LibreOffice.app/Contents/MacOS/soffice']:
        if x and Path(x).is_file():return str(x)
def convert(path,work,outfile):
    exe=office()
    if not exe:raise RuntimeError('LibreOffice not found')
    with tempfile.TemporaryDirectory(dir=work,prefix='export-') as d:
        prefix=[exe,'-env:UserInstallation='+(Path(d)/'profile').as_uri(),'--headless','--nologo','--norestore','--nodefault']
        cmd=prefix+['--convert-to','pdf:impress_pdf_Export','--outdir',d,str(path)]
        proc=subprocess.run(cmd,capture_output=True,timeout=160)
        f=Path(d)/(path.stem+'.pdf')
        if proc.returncode or not f.exists() or not f.read_bytes().startswith(b'%PDF-'):
            raise RuntimeError('Impress export failed, code '+str(proc.returncode)+' '+proc.stderr.decode('utf-8','replace')[-150:])
        shutil.copyfile(f,outfile)
        try:ver=subprocess.run(prefix+['--version'],capture_output=True,timeout=14).stdout.decode('utf-8','replace').strip()[:100]
        except Exception:ver='version unavailable'
    return ver
def face(s):
    aliases={'微软雅黑':'microsoftyahei','宋体':'simsun','黑体':'simhei','等线':'dengxian'}
    n=re.sub(r'[\s_\-]','',s.split('+')[-1].lower())
    n=re.sub(r'(bold|italic|regular|psmt|mt|light)$','',n)
    return aliases.get(n,n)
def contrast_check(page,spans):
    # Sample the dominant background in each glyph run, not the page background.
    from collections import Counter
    pix=page.get_pixmap(alpha=False)
    raw=memoryview(pix.samples)
    type3={f[3].split('+')[-1] for f in page.get_fonts() if f[2]=='Type3'}
    def lum(rgb):
        values=[i/255 for i in rgb]
        return sum(a*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4) for a,v in zip([.2126,.7152,.0722],values))
    problems=[]
    for s in spans:
        if not s['text'].strip() or len(s['text'])>1000:continue
        x,y,u,v=s['bbox']
        a,b=max(int(x),0),max(int(y),0)
        pts=Counter()
        for yy in range(b,min(int(v),pix.height),max(1,int((v-y)/14))):
            for xx in range(a,min(int(u),pix.width),max(1,int((u-x)/30))):
                p=yy*pix.stride+xx*3
                pts[tuple(raw[p:p+3])]+=1
        if not pts:continue
        bg=lum(pts.most_common(1)[0][0])
        fg=lum(int(s['color']).to_bytes(3,'big'))
        contrast=(max(fg,bg)+.05)/(min(fg,bg)+.05)
        if contrast<2.8 and s['font'] in type3:
            # A Type3 glyph program may paint its own fill. Compare its actual ink to the dominant background.
            light=sum(n for rgb,n in pts.items() if (max(lum(rgb),bg)+.05)/(min(lum(rgb),bg)+.05)>=2.8)
            if light>=max(3,.03*sum(pts.values())):continue
        if contrast<2.8:problems.append('low estimated contrast %.1f '%contrast+s['text'][:18])
    return problems[:8]
def pdfcheck(pdf,work,plan):
    import fitz
    with fitz.open(pdf) as d:
        audit={'pages':len(d),'engine':'PyMuPDF '+fitz.VersionBind,'issues':[],'checks':[]}
        if len(d)!=len(plan['pages']):audit['issues'].append('PDF page count mismatch')
        for i,(page,expected) in enumerate(zip(d,plan['pages']),1):
            issues=[]
            review=[]
            text=page.get_text()
            spans=[s for block in page.get_text('dict',flags=0)['blocks'] for line in block.get('lines',[]) for s in line['spans'] if s['text'].strip()]
            actual=sorted({s['font'] for s in spans})
            review.extend(contrast_check(page,spans))
            images=page.get_image_info()
            paths=page.get_drawings()
            def ink(box):
                return sum(1 for obj in paths if box.intersects(obj['rect']) and box.contains(obj['rect']) and obj['rect'].get_area()>2)
            def line_rects(box):
                return [fitz.Rect(s['bbox']) for s in spans if fitz.Point(s['origin']) in box]
            expected_fonts=set()
            if '\ufffd' in text or '\u25a1' in text:issues.append('possible replacement glyph')
            if not text.strip():issues.append('no selectable PDF text')
            for b in expected['boxes']:
                x,y,w,h=b['box']
                box=fitz.Rect(x-4,y-5,x+w+4,y+h+5)
                if 'text' in b:
                    local=page.get_text(clip=box)
                    if squish(b['text']) not in squish(local):
                        if squish(b['text']) not in squish(text):issues.append('PDF text mismatch '+b['role'])
                        else:issues.append('text outside planned box '+b['role'])
                    related=[s for s in spans if fitz.Point(s['origin']) in box]
                    if related:
                        got=sorted(set(round(s['size'],1) for s in related))
                        b['rendered_pt']=got
                        normal=[v['size'] for v in related if v['text'].strip() not in b.get('script_runs',[])]
                        if normal and min(normal)<b['pt']*.90:review.append(b['role']+' rendered smaller than planned')
                        if b['role']=='title' and len({int(s['origin'][1]/3) for s in related})>1:review.append('wrapped title')
                    for k,pattern in [('latin','[a-zA-Z0-9]'),('ea','[\u3400-\u9fff]')]:
                        f=b['fonts'].get(k)
                        if f and re.search(pattern,b['text']):expected_fonts.add(f)
                    if b['role']=='body':
                        for a,bottom in zip(local.splitlines(),local.splitlines()[1:]):
                            if re.search(r'\d\s*$',a) and re.match(r'\s*(?:[mkcμµn]?m|[mkμµn]?s|kg|mg|mL|°C|[kM]?Hz|[kMG]?Pa|[mk]?N|[mk]?V|[mk]?W|%|℃)(?![A-Za-z])',bottom):
                                review.append('number detached from unit '+a[-12:]+' / '+bottom[:12])
                        for row in local.splitlines():
                            if len(squish(row))<=2:review.append('inspect short wrap '+row[:12])
                elif b['role']=='pic':
                    if not any(box.intersects(fitz.Rect(a['bbox'])) for a in images):
                        if not ink(box):issues.append('missing picture inside frame')
                        else:review.append('no raster object inside picture frame; check vector rendering')
                elif b['role']=='table':
                    local=squish(page.get_text(clip=box))
                    missing=[v for row in b['cells'] for v in row if squish(v) and squish(v) not in local]
                    if missing:issues.append('table not visible '+str(missing[:3]))
                    rects=line_rects(box)
                    if any(not box.contains(s) for s in rects):review.append('inspect cell text near frame edge')
                    for j,r in enumerate(rects):
                        if any((s&r).get_area()>min(r.get_area(),s.get_area())*.26 for s in rects[:j]):
                            review.append('possible overlapping table text'); break
                elif b['role']=='chart':
                    b['rendered_paths']=ink(box)
                    labels=page.get_text(clip=box)
                    if b.get('series'):
                        plotted=drawn_bars(page,box,b['series'],paths)
                        b['signed_render']=plotted
                        wanted=b['series']['categories']+(b['series']['series_names'] if b['series']['legend'] else [])
                        missing_keys=[key for key in wanted if squish(key) not in squish(labels)]
                        if missing_keys:review.append('check chart category or legend '+str(missing_keys[:4]))
                        label_pts=[s['size'] for s in spans if fitz.Point(s['origin']) in box]
                        if label_pts:
                            b['smallest_label_pt']=round(min(label_pts),1)
                            if min(label_pts)<9.9:review.append('small chart labels %.1f pt'%min(label_pts))
                        if plotted['state']=='review':issues.append('check signed bars: '+plotted['reason'])
                    if not labels.strip() and not b['rendered_paths']:issues.append('empty chart area')
                    elif not labels.strip() or not b['rendered_paths']:review.append('inspect chart axes and marks')
                    if any(not box.contains(s) for s in line_rects(box)):review.append('inspect chart edge labels')
            missing=sorted(f for f in expected_fonts if not any(face(f)==face(v) for v in actual))
            if missing:review.append('possible font substitution: '+', '.join(missing))
            master=expected.get('template',{}).get('master_text',[])
            absent=[s for s in master if squish(s) not in squish(text)]
            if absent:review.append('check inherited master labels: '+str(absent[:2]))
            preview=work/('page-%03d.png'%i)
            page.get_pixmap(matrix=fitz.Matrix(1.25,1.25),alpha=False).save(preview)
            (work/('page-%03d.txt'%i)).write_text(text,'utf-8')
            audit['checks'].append(dict(page=i,fonts=actual,expected_fonts=sorted(expected_fonts),images=len(images),issues=issues,review=review,
                                        png_sha256=sha(preview.read_bytes())))
            expected['issues']+=issues
        return audit

def exhibit_pairs(pages):
    """Only compare explicitly named single series and tables with a complete matching key."""
    from decimal import Decimal, InvalidOperation
    graphs=[]
    tables=[]
    comparisons=[]
    def exact(s):return re.sub(r'\s+','',unicodedata.normalize('NFKC',s))
    for p in pages:
        for b in p['boxes']:
            data=b.get('series',{})
            if data.get('series_count')==1 and data.get('series_names') and data.get('categories'):graphs.append((p,b))
            if b.get('cells'):tables.append((p,b))
    for pg,g in graphs:
        series=g['series']
        head=exact(series['series_names'][0])
        keys=list(map(exact,series['categories']))
        if not head or not keys or len(keys)!=len(set(keys)) or len(keys)!=len(series['values']):continue
        for pt,t in tables:
            hdr,*rows=t['cells']
            matches=[i for i,h in enumerate(hdr) if i and exact(h)==head]
            if len(matches)!=1 or len(keys)!=len(rows):continue
            j=matches[0]
            lookup={exact(row[0]):row[j] for row in rows if len(row)>j}
            if set(lookup)!=set(keys):continue
            bad=[]
            try:
                for key,value in zip(keys,series['values']):
                    cell=lookup[key].strip().replace('−','-')
                    if Decimal(cell)!=Decimal(str(value)):bad.append(dict(label=key,chart=value,table=lookup[key]))
            except (InvalidOperation,ValueError):continue
            comparisons.append(dict(chart_page=pg['page'],table_page=pt['page'],heading=series['series_names'][0],matched_rows=len(rows),differences=bad))
    return comparisons

def overview(pdf,work):
    """Review thumbnails from the exact submitted PDF, not a second presentation export."""
    import fitz
    with fitz.open(pdf) as book, fitz.open() as grid:
        names=[]
        for start in range(0,len(book),8):
            count=min(8,len(book)-start)
            columns=1 if count==1 else 2
            width=535;height=round(width*book[start].rect.height/book[start].rect.width)
            sheet=grid.new_page(width=(width+16)*columns+16,height=(height+32)*((count+columns-1)//columns)+16)
            for n in range(count):
                x=16+(n%columns)*(width+16);y=16+(n//columns)*(height+32)
                sheet.show_pdf_page(fitz.Rect(x,y,x+width,y+height),book,start+n)
                sheet.insert_text((x,y+height+15),str(start+n+1),fontsize=10,color=(.2,.29,.34))
            name='overview-%02d.png'%(len(names)+1)
            sheet.get_pixmap().save(work/name)
            names.append(name)
        return names
