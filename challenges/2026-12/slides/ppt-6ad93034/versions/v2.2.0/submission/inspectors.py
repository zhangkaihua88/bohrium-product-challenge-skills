"""Index source addresses and check the saved PDF, without network calls."""
from oox import *
import json, subprocess, shutil, tempfile, unicodedata
def read(f):
    return json.loads(Path(f).read_text('utf-8-sig'))
def dump(f,v):
    f=Path(f); f.parent.mkdir(exist_ok=True,parents=True)
    tmp=f.with_suffix(f.suffix+'.tmp')
    tmp.write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+'\n','utf-8')
    tmp.replace(f)
def norm(s):
    return ''.join(unicodedata.normalize('NFKC',str(s)).split()).replace('−','-').casefold()
def pdf_text(path):
    try:
        import fitz
    except ImportError:
        return subprocess.check_output(['pdftotext','-layout','-enc','UTF-8',str(path),'-'],timeout=55).decode().rstrip('\f').split('\f')
    with fitz.open(path) as d:return [p.get_text() for p in d]
def flatten(node,prefix,entries):
    if isinstance(node,(list,dict)) and node:
        for k,v in (node.items() if isinstance(node,dict) else enumerate(node)):
            flatten(v,prefix+'/'+str(k).replace('~','~0').replace('/','~1'),entries)
    else:entries[prefix]=str(node)
def index(root):
    entries={};issues=[];hashes={}
    for f in sorted(root.rglob('*')):
        if not f.is_file() or f.is_symlink() or not f.resolve().is_relative_to(root):continue
        name=f.relative_to(root).as_posix()
        hashes[name]=digest(f.read_bytes())
        ext=f.suffix.lower()
        if f.name in ('case.json','task.md','slide-workorder.json'):continue
        try:
            if ext=='.json':
                flatten(read(f),'m#' if name=='material.json' else name+'#',entries)
            elif ext=='.pdf':
                for i,v in enumerate(pdf_text(f),1):
                    entries[name+'#p'+str(i)]=v
                    if not v.strip():issues.append('No extracted text: '+name+' p'+str(i)+'; inspect image/OCR')
            elif ext in ('.txt','.md','.csv','.tsv','.tex','.jsonl'):
                for i,t in enumerate(f.read_text('utf-8-sig').splitlines(),1):
                    if t.strip():entries[name+'#L'+str(i)]=t
            elif ext=='.docx':
                with zipfile.ZipFile(f) as z:
                    paragraphs=parse(z.read('word/document.xml')).iter('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p')
                    for i,x in enumerate(paragraphs,1):entries[name+'#para'+str(i)]=''.join(x.itertext())
            elif ext=='.xlsx':
                import openpyxl
                wb=openpyxl.load_workbook(f,read_only=True,data_only=True)
                for ws in wb:
                    for i,row in enumerate(ws.values,1):entries[f'{name}#{ws.title}!{i}']=' | '.join('' if x is None else str(x) for x in row)
                wb.close()
            elif ext in ('.jpg','.jpeg','.png','.svg','.tif','.tiff'):entries[name]='[image: inspect actual pixels]'
        except Exception as e:issues.append(name+' '+str(e)[:160])
    return entries,issues,hashes
def canonical_address(key):
    # A full material filename and the printed shorthand name the very same JSON pointer.
    if key.startswith('material.json#'):return 'm#'+key[len('material.json#'):]
    return key
def evidence(plan,entries,issues):
    out=[]
    for j,s in enumerate(plan['pages'],1):
        refs=[]
        for ref in s.get('cite',[]):
            ref={'at':ref} if isinstance(ref,str) else ref
            key=canonical_address(ref['at']);value=entries.get(key)
            quote=ref.get('quote')
            valid=bool(value and value.strip()) and (not quote or norm(quote) in norm(value))
            if not valid:issues.append(f'P{j} missing source or quote mismatch: {key}')
            if not quote and len(value or '')>450:issues.append(f'P{j} long locator needs exact quote: {key}')
            refs.append({**ref,'at':key.replace('m#/','material.json#/',1) if key.startswith('m#/') else key,
                         'matched':valid,'excerpt':(quote or value or '')[:280]})
        if not refs:issues.append(f'P{j} no source')
        out.append(refs)
    return out

def quantitative(s,entry_map):
    """Compare literal numbers in reported data with cited data. Do not infer meaning."""
    pattern=r'(?<![A-Za-z0-9.])[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?%?'
    def numbers(v):
        v=unicodedata.normalize('NFKC',str(v)).replace('−','-')
        return set(re.findall(pattern,v))
    cited=[]
    for ref in s.get('cite',[]):
        key=canonical_address(ref if isinstance(ref,str) else ref['at'])
        cited.append(entry_map.get(key,'') if isinstance(ref,str) else ref.get('quote') or entry_map.get(key,''))
    cells=s.get('table') or s.get('chart',{}).get('rows') or []
    direct=[str(v) for row in cells[1:] for v in row]
    direct.extend(str(v) for updates in s.get('cells',{}).values() for v in updates.values())
    for value in s.get('points',{}).values():
        direct.extend(str(x) for x in (value.values() if isinstance(value,dict) else [value]))
    also=[s[k] for k in ('title','body','notes','claim','set','replace','caption') if k in s]
    source=numbers(' '.join(cited))
    missing=sorted(numbers(' '.join(direct))-source)
    return dict(data_without_literal_match=missing,prose_to_review=sorted(numbers(also)-source),
                derivation=s.get('derivation',''))
def scope_review(s,entry_map):
    """Flag a possible change in epistemic strength for human review."""
    sources=[]
    for ref in s.get('cite',[]):
        key=ref if isinstance(ref,str) else ref['at']
        sources.append(entry_map.get(canonical_address(key),''))
    source=' '.join(sources).lower()
    output=' '.join(str(s[k]) for k in ('claim','title','body','set','caption','notes','script') if k in s).lower()
    alerts=[]
    unknown=r'未(?:予|见)?(?:报告|提供|给出|说明|披露)|没有(?:报告|提供|给出|说明)|缺乏|尚不清楚|not (?:reported|provided|specified)|unreported|unknown'
    negative=r'未(?:做|开展|测定|进行|实施)|没有(?:做|开展|测定|进行|实施)|无显著(?:差异|变化)|未达显著|not (?:performed|conducted|significant)|no significant'
    if re.search(unknown,source):
        for match in re.finditer(negative,output):
            if match[0] not in source:alerts.append(output[max(0,match.start()-10):match.end()+16])
    return alerts[:4]
def words(instance):
    return [r['text'] for r in instance if r['text']]
def geometry(objects,size):
    warnings=[];boxes=[]
    for x in objects:
        if not x.get('box') or not (x.get('text') or x['type'] in ('pic','chart','table')):continue
        a,b,w,h=x['box']; right=a+w;bottom=b+h
        if min(a,b)<-1 or right>size[0]+1 or bottom>size[1]+1:warnings.append('outside slide #'+x['id'])
        for y,c,d,r,t in boxes:
            if min(right,r)-max(a,c)>2 and min(bottom,t)-max(b,d)>2:
                warnings.append('inspect overlap #'+y['id']+'/#'+x['id'])
        boxes.append((x,a,b,right,bottom))
    return warnings
def title_annotations(doc,inventory,fitz):
    """Some Impress exports omit actions on the title shape itself. Restore only a uniquely identified, unobstructed title."""
    edits=[]
    if len(doc)!=len(inventory) or not doc.can_save_incrementally():return edits
    for page,slide in zip(doc,inventory):
        for obj in slide['shapes']:
            target=obj.get('whole_jump')
            if not target or obj['ph'] not in ('title','ctrTitle') or not obj['box'] or not obj['text']:continue
            x,y,w,h=obj['box'];box=fitz.Rect(x,y,x+w,y+h)
            if box.is_empty or not page.rect.contains(box) or page.rotation:continue
            if norm(page.get_textbox(box))!=norm(obj['text']):continue
            if any(box.intersects(link['from']) for link in page.get_links()):continue
            page.insert_link({'kind':fitz.LINK_GOTO,'from':box,'page':target-1,'to':fitz.Point(0,0)})
            edits.append({'page':page.number+1,'title':obj['id'],'to':target})
            break
    if edits:doc.saveIncr()
    return edits

def render(pptx,out,work,inventory):
    office=shutil.which('libreoffice') or shutil.which('soffice') or next((p for p in ['C:/Program Files/LibreOffice/program/soffice.com','/Applications/LibreOffice.app/Contents/MacOS/soffice'] if Path(p).is_file()),None)
    if not office:raise RuntimeError('LibreOffice unavailable')
    with tempfile.TemporaryDirectory(prefix='lo-',dir=work.parent if work.name.startswith('draft-') else work,ignore_cleanup_errors=True) as tmp:
        tmp=Path(tmp).resolve()
        proc=subprocess.run([office,'-env:UserInstallation='+(tmp/'lo').as_uri(),'--headless','--nologo','--norestore','--convert-to','pdf:impress_pdf_Export','--outdir',str(tmp),str(pptx.resolve())],capture_output=True,timeout=95)
        source=tmp/(pptx.stem+'.pdf')
        if proc.returncode or not source.exists():raise RuntimeError('PDF export failed '+proc.stderr.decode('utf8','replace')[-180:])
        need(source.read_bytes().startswith(b'%PDF-'),'PDF missing header')
        shutil.copyfile(source,out)
    details=[];risks=[];pages=pdf_text(out);fonts=set()
    if len(pages)!=len(inventory):risks.append(f'PDF count {len(pages)} != {len(inventory)}')
    annotations=[]
    try:
        import fitz
        with fitz.open(out) as doc:annotations=title_annotations(doc,inventory,fitz)
        d=fitz.open(out)
    except ImportError:d=None
    for i,(content,slide) in enumerate(zip(pages,inventory),1):
        rec={'page':i,'visible_characters':len(norm(content))}
        flags=[];gaps=[]
        for item in slide['shapes']:
            if item['type']=='grpSp':continue
            for signed in item.get('negative_labels',[]):
                if not any(norm(signed)==norm(token) for token in content.splitlines()):
                    flags.append('check negative chart label and sign in PDF: '+signed)
            for line in item['text'].splitlines():
                if norm(line) and norm(line) not in norm(content):gaps.append([item['id'],line[:70]])
        if gaps:flags.append('content not matched in PDF '+str(gaps[:4]))
        if not norm(content):flags.append('blank PDF text layer')
        if re.search(r'[\ufffd\u25a1]',content):flags.append('possible missing glyph')
        if d is not None:
            p=d[i-1];spans=[];faces=set()
            required={n for shape in slide['shapes'] for n in shape.get('jumps',[])}
            if required:
                reached=set()
                for lnk in p.get_links():
                    if lnk.get('kind')==fitz.LINK_GOTO and type(lnk.get('page'))==int:
                        reached.add(lnk['page']+1)
                    elif lnk.get('xref',0)>0:
                        # Impress may write a /FitR array. PyMuPDF can expose it
                        # as LINK_NAMED with a one-based string; use the PDF objects.
                        m=re.search(r'/(?:Dest|D)\s*\[\s*(\d+)\s+\d+\s+R',d.xref_object(lnk['xref']))
                        if m:reached.update(j+1 for j in range(len(d)) if d.page_xref(j)==int(m[1]))
                rec['internal_destinations']=sorted(reached)
                if required-reached:flags.append('PDF destination not verified '+str(sorted(required-reached)))
            p.get_pixmap(matrix=fitz.Matrix(1.25,1.25),alpha=False).save(work/f'page-{i:02}.png')
            for b in p.get_text('dict',flags=0)['blocks']:
                for line in b.get('lines',[]):
                    for sp in line['spans']:
                        if not sp['text'].strip():continue
                        a=fitz.Rect(sp['bbox'])
                        if line.get('dir')==(1.0,0.0) and a.height>1.35*sp['size']:
                            base=sp['origin'][1];size=sp['size']
                            a.y0=max(a.y0,base-.98*size);a.y1=min(a.y1,base+.22*size)
                        faces.add(sp['font'])
                        if a.x0 < -1 or a.y0 < -1 or a.x1>p.rect.width+1 or a.y1>p.rect.height+1:flags.append('page edge: '+sp['text'][:18])
                        for other,v in spans:
                            inter=other&a
                            if inter.get_area()>.23*min(other.get_area(),a.get_area()) and inter.width>3:flags.append('glyph overlap '+v[:12]+' / '+sp['text'][:12])
                        spans.append((a,sp['text']))
            fonts.update(faces);rec.update(fonts=sorted(faces),images=len(p.get_images()),smallest_pt=round(min((sp['size'] for b in p.get_text('dict',flags=0)['blocks'] for line in b.get('lines',[]) for sp in line['spans']),default=0),1))
        rec['warnings']=flags[:12];details.append(rec)
        risks.extend(f'P{i} {k}' for k in rec['warnings'])
    bookmarks=d.get_toc() if d is not None else None
    if d is not None:d.close()
    return dict(renderer='LibreOffice Impress',count=len(pages),fonts=sorted(fonts),mode='text + spans + PNG' if d is not None else 'pdftotext only',pages=details,bookmarks=bookmarks,title_annotations=annotations,sha256=digest(out.read_bytes())),risks
