"""Read local materials once, then validate page-level citations against the same bytes."""
from pathlib import Path
from evidence import pdf_pages, atlas, source_anchor
import hashlib, json, re, subprocess, unicodedata, zipfile, xml.etree.ElementTree as ET

def digest(path):
    with path.open('rb') as stream:
        sha=hashlib.sha256()
        for b in iter(lambda:stream.read(1048576), b''): sha.update(b)
    return sha.hexdigest()

def save(path, value):
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n','utf-8')
    tmp.replace(path)

def load(path):
    return json.loads(path.read_text('utf-8-sig'))

def local(root,path):
    p=Path(path)
    if str(path).startswith('/input/'): p=Path(str(path)[7:])
    dest=(root/p).resolve()
    if not dest.is_relative_to(root.resolve()) or not dest.is_file():
        raise FileNotFoundError('Check local input '+str(path))
    return dest

def process(cmd, timeout=45):
    r=subprocess.run([str(x) for x in cmd],capture_output=True,timeout=timeout)
    if r.returncode:
        raise RuntimeError(r.stderr.decode('utf-8','replace')[:180] or 'tool failed')
    return r.stdout.decode('utf-8','replace')

def read_pdf(path):
    try:
        import fitz
        with fitz.open(path) as pdf:
            if pdf.needs_pass: raise PermissionError('PDF locked')
            pages,meta,items=pdf_pages(pdf)
            return pages,'PyMuPDF',meta,items
    except ImportError:
        text=process(['pdftotext','-layout','-enc','UTF-8',path,'-'])
        pages=text.split('\f')
        if pages and not pages[-1].strip(): pages.pop()
        return pages,'pdftotext'

def read_source(path):
    ext=path.suffix.lower()
    if ext=='.pdf': return read_pdf(path)
    if ext=='.docx':
        with zipfile.ZipFile(path) as z:
            doc=ET.fromstring(z.read('word/document.xml'))
        lines=[''.join(x.text or '' for x in p.findall('.//{*}t')) for p in doc.findall('.//{*}p')]
        return ['\n'.join(lines)],'docx paragraphs'
    raw=path.read_text('utf-8-sig')
    if ext=='.json':
        raw=json.dumps(json.loads(raw),ensure_ascii=False,indent=1)
    if ext in ('.html','.htm'):
        from html import unescape
        raw=unescape(re.sub('<[^>]*>',' ',re.sub(r'(?is)<(script|style)\b.*?</\1>','',raw)))
    return raw.split('\f'), 'text'

def ext_csv(path): return path.suffix.lower() in ('.csv','.tsv')

def index(root,work):
    sources={}
    docs=[]
    issues=[]
    transcript=[]
    for path in sorted(root.rglob('*')):
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root.resolve()): continue
        name=path.relative_to(root).as_posix()
        if name in ('case.json','task.md'): continue
        if path.suffix.lower() not in ('.md','.pdf','.txt','.csv','.tsv','.json','.jsonl','.docx','.html','.htm','.tex'):
            continue
        try:
            pages,tool,*extra=read_source(path)
        except Exception as exc:
            issues.append(f'{name} unreadable: {str(exc)[:140]}')
            continue
        key='D'+str(len(sources)+1)
        sources[key]=rec=dict(file=name,sha256=digest(path),extractor=tool,pages=len(pages),lines=[])
        transcript.append(f'\n# {key}  {name}   {len(pages)} pages')
        for pn,page in enumerate(pages,1):
            if not page.strip() or (tool in ('PyMuPDF','pdftotext') and len(page.strip())<25):
                issues.append(f'{key} p{pn} little/no text; inspect image, OCR if permitted')
            for ln,line in enumerate(page.splitlines(),1):
                for piece in ([line] if ext_csv(path) else re.findall(r'.{1,350}',line.strip())):
                    txt=piece.strip() if ext_csv(path) else ' '.join(piece.split())
                    if txt:
                        rec['lines'].append([pn,ln,txt])
                        transcript.append(f"{key}:{len(rec['lines'])} p{pn} L{ln} {txt}")
        rec['exhibits']=atlas(key,rec,*(extra or [[],[]]))
        docs.append((key,name,len(rec['lines'])))
    text='\n'.join(transcript)
    (work/'full.txt').write_text(text,'utf-8')
    save(work/'sources.json',dict(docs=sources,issues=issues))
    return docs,issues,text

def canonical(text):
    return re.sub(r'\s+','',unicodedata.normalize('NFKC',text).lower()).replace('−','-')

def quantities(text):
    text=unicodedata.normalize('NFKC',text).replace('−','-')
    return set(re.findall(r'(?<![\d.])[-+]?\d+(?:\.\d+)?(?:[Ee][+\-]?\d+)?',text))

def labels(text):
    names={'fig':'图','figure':'图','table':'表','eq':'式','equation':'式'}
    return {names.get(kind,kind)+n for kind,n in re.findall(
        r'(图|表|式|\bfig(?:ure)?|\btable|\beq(?:uation)?)\.?\s*\(?([sS]?\d+[a-z]?)',text.lower())}

def check_page(s,docs,issues):
    refs=s['refs']
    if isinstance(refs,str): refs=[refs]
    if not refs: raise ValueError('Every slide needs refs')
    evidence=[]
    fragments=[]
    for ref in refs:
        m=re.fullmatch(r'(D\d+):(\d+)(?:-(\d+))?',ref.strip())
        if not m or m[1] not in docs: raise ValueError('Unknown ref '+ref)
        d=docs[m[1]]
        a,b=int(m[2]),int(m[3] or m[2])
        if not (1<=a<=b<=len(d['lines'])): raise ValueError('Ref out of range '+ref)
        if b-a>14 and ref!=s.get('exhibit',{}).get('ref'): issues.append('Broad ref; narrow or split '+ref)
        rows=d['lines'][a-1:b]
        part=' '.join(r[2] for r in rows)
        fragments.append(part)
        loc=f"p{rows[0][0]} L{rows[0][1]}–p{rows[-1][0]} L{rows[-1][1]}"
        evidence.append(dict(ref=ref,file=d['file'],location=loc,**source_anchor(d,a,b),
                             excerpt=part[:120]+('…' if len(part)>120 else ''),
                             span_sha256=hashlib.sha256(part.encode()).hexdigest()))
    support='\n'.join(fragments)
    body=s.get('body',[])
    s['body']=[body] if isinstance(body,str) else body
    visible=[s['title'],*s['body'],'' if s.get('auto_cite') else s.get('cite',''),s.get('claim','')]
    table=s.get('table',[])
    visible.extend(str(c) for row in table for c in row)
    said=s['notes']
    if len(canonical(said))<10 or canonical(said) in canonical(' '.join(visible)):
        issues.append('Notes too short or repeating screen')
    # Presenter metadata is not a scientific observation. Strip only locator
    # tokens and a matching opening time cue, never arbitrary measurements.
    spoken=re.sub(r'\bD\d+:\d+(?:-\d+)?','',said)
    spoken=re.sub(r'^\s*[【\[(（]?\s*(?:约\s*)?'+str(s['seconds'])+r'\s*(?:秒|s\b)','',spoken)
    all_text='\n'.join(visible+[spoken,s.get('qa','')])
    # A leading plus on a positive numeral changes neither sign nor precision.
    positive=lambda text:{v.lstrip('+') for v in quantities(text)}
    extras=positive(all_text)-positive(support)
    if extras:
        issues.append('Recheck numbers, sign and precision against refs: '+', '.join(sorted(extras)))
    units=r'(?<![a-zA-Z])(?:[μµumnkMGT]?g|[μµumnkMGT]?m|[μµumnkMGT]?s|[μµumnkMGT]?V|dB|Pa|MPa|GHz|kHz|Hz|°C|K|%|‰|ppm|mol|mL|L|eV)(?![a-zA-Z])'
    # English possessives and spoken filename letters are not SI units.
    # Single-letter units require a numeric or parenthesized context.
    def unitset(text):
        return {m[0] for m in re.finditer(units,text) if (len(m[0])>1 and m[0]!='us') or m[0] in '%‰'
                or re.search(r'[\d(（\[]\s*$',text[:m.start()])}
    missing=unitset(all_text)-unitset(support)
    if missing: issues.append('Check unit(s): '+', '.join(sorted(missing)))
    bad=labels(all_text)-labels(support)
    if bad: issues.append('Check figure/table/equation label: '+', '.join(sorted(bad)))
    if 'table' in s:
        for name in s['refs']:
            d=docs[name.split(':')[0]]
            _,interval=name.split(':')
            left,right=int(interval.split('-')[0]),int(interval.split('-')[-1])
            for exhibit_id,e in d.get('exhibits',{}).items():
                # A second citation can explain the comparison without supplying
                # the displayed cells. Compare against the actual source table.
                if s.get('exhibit') and s['exhibit']['id']!=exhibit_id: continue
                raw=e.get('table')
                if not raw or not (left<=e['start'] and right>=e['end']): continue
                if len(raw[0])!=len(table[0]): continue
                original=[canonical(str(v)) for v in raw[0]]
                displayed=[canonical(str(v)) for v in table[0]]
                if sorted(original)==sorted(displayed) and original!=displayed:
                    issues.append('Header order differs from cited source')
                for r in table[1:]:
                    matching=[v for v in raw[1:] if v and r and canonical(v[0])==canonical(str(r[0]))]
                    if matching and not any([quantities(c) for c in v[1:]]==[quantities(str(c)) for c in r[1:]] for v in matching):
                        issues.append('Source row mismatch: '+str(r[0])[:42])
        for row in table[1:]:
            values=[str(v) for v in row if quantities(str(v))]
            # The set of numbers alone misses swapped columns. Check source order
            # where line-by-line extraction makes it possible to do so.
            nums=lambda v:re.findall(r'(?<![\d.])[-+]?\d+(?:\.\d+)?',unicodedata.normalize('NFKC',v).replace('−','-'))
            want=[v for value in values for v in nums(value)]
            candidates=[nums(part) for part in fragments]
            def sequence_ok(xs):
                return any(xs[j:j+len(want)]==want for j in range(len(xs)-len(want)+1))
            if len(want)>1 and not any(sequence_ok(xs) for xs in candidates):
                issues.append('Check table column order '+str(row)[:80])
    if not s.get('cite'): issues.append('Supply short visible cite (section or exhibit)')
    return evidence
