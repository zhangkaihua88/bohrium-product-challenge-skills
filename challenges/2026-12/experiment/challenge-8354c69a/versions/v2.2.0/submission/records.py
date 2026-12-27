"""Read-only material readers. Sheet/row coordinates are one-based. No content is executed."""
from __future__ import annotations
import csv, hashlib, io, json, math, re, shutil, subprocess, zipfile
from pathlib import Path
from statistics import median
from collections import Counter
from xml.etree import ElementTree as ET
import posixpath

def dump(path, obj):
    p = Path(path)
    p.parent.mkdir(exist_ok=True, parents=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False, default=str)+'\n', encoding='utf8')

def sha(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for b in iter(lambda:f.read(1<<18), b''): h.update(b)
    return h.hexdigest()

def read(path, limit=None):
    with open(path,'rb') as f: b=f.read(limit) if limit else f.read()
    encs = ['utf-16'] if b.startswith((b'\xff\xfe',b'\xfe\xff')) else ['utf-8-sig','gb18030','cp1252']
    for enc in encs:
        try:
            if limit:
                import codecs
                return codecs.getincrementaldecoder(enc)().decode(b,final=False),enc
            return b.decode(enc),enc
        except UnicodeError: continue
    raise ValueError('cannot decode text, inspect original encoding')

def write_rows(path, rows):
    rows=list(rows)
    if not rows: raise ValueError('no rows to save')
    names=list(dict.fromkeys(k for r in rows for k in r))
    def flat(v):
        return json.dumps(v,ensure_ascii=False,default=str,allow_nan=False,separators=(',',':')) if isinstance(v,(dict,list,tuple)) else v
    p=Path(path)
    p.parent.mkdir(exist_ok=True,parents=True)
    with p.open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f, fieldnames=names, lineterminator='\n')
        w.writeheader()
        for r in rows: w.writerow({k:flat(v) for k,v in r.items()})

def num(x, decimal='.'):
    if x is None or isinstance(x,bool): return None
    if isinstance(x,str):
        x=x.strip().replace('−','-')
        if decimal==',': x=x.replace(',','.')
        if not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?',x): return None
    try:
        v=float(x)
        return v if math.isfinite(v) else None
    except (ValueError, TypeError, OverflowError): return None

def column(i):
    s=''
    while i: i,k=divmod(i-1,26); s=chr(65+k)+s
    return s

def ci(s):
    k=0
    for ch in s.upper(): k=k*26+ord(ch)-64
    return k

def table(path, sep=None, encoding=None):
    """Return [(end_line, list of untrimmed strings)], separator, encoding."""
    if encoding: txt=Path(path).read_text(encoding)
    else: txt,encoding=read(path)
    if '\0' in txt: raise ValueError('binary or unrecognised encoding')
    if not sep:
        from itertools import islice
        sample=[s for s in islice(io.StringIO(txt),90) if s.strip()]
        def score(d):
            cols=[len(r.split(d)) for r in sample]
            prows=[c for c in cols if c>1]
            return (len(prows),max(Counter(prows).values(),default=0))
        sep=max(['\t',';',',','|'],key=score)
        if not score(sep)[0]: sep='space'
    if sep=='space':
        rows=[(j,s.split()) for j,s in enumerate(txt.splitlines(),1)]
    else:
        reader=csv.reader(io.StringIO(txt),delimiter=sep)
        rows=[(reader.line_num,r) for r in reader]
    return rows,sep,encoding

def xmlbook(path):
    """Sparse OOXML fallback for static cell values, formulas and storage formats."""
    m='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    rel='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
    with zipfile.ZipFile(path) as z:
        if sum(k.file_size for k in z.infolist())>350_000_000: raise ValueError('xlsx expansion limit')
        def tree(p):
            data=z.read(p)
            if b'<!ENTITY' in data or b'<!DOCTYPE' in data: raise ValueError('document declarations unsupported')
            return ET.fromstring(data)
        def chars(e): return ''.join(x.text or '' for x in e.iter(m+'t'))
        strings=[chars(e) for e in tree('xl/sharedStrings.xml')] if 'xl/sharedStrings.xml' in z.namelist() else []
        refs={r.get('Id'):r.get('Target') for r in tree('xl/_rels/workbook.xml.rels')}
        formats={9:'0%',10:'0.00%'}; styles=[]
        if 'xl/styles.xml' in z.namelist():
            st=tree('xl/styles.xml')
            for f in st.findall(m+'numFmts/'+m+'numFmt'): formats[int(f.get('numFmtId'))]=f.get('formatCode')
            for f in st.findall(m+'cellXfs/'+m+'xf'):
                i=int(f.get('numFmtId',0)); styles.append(formats.get(i,'format#'+str(i)))
        for sh in tree('xl/workbook.xml').iter(m+'sheet'):
            target=refs[sh.get(rel+'id')]
            entry=posixpath.normpath(posixpath.join('xl',target)).lstrip('/')
            if entry not in z.namelist(): raise ValueError('cannot locate sheet '+entry)
            root=tree(entry)
            cells=[];hidden=[]
            for elem in root.iter(m+'row'):
                if elem.get('hidden')=='1': hidden.append(elem.get('r'))
                for cell in elem.iter(m+'c'):
                    a=cell.get('r'); v=cell.findtext(m+'v') or None
                    formula=cell.find(m+'f'); typ=cell.get('t','n')
                    if typ=='inlineStr': v=chars(cell)
                    elif typ=='s' and v is not None: v=strings[int(v)]
                    elif typ=='n' and v is not None:
                        v=int(v) if re.fullmatch(r'[+-]?\d+',v) else num(v) if num(v) is not None else v
                    elif typ=='b': v=(v=='1')
                    if v is None and formula is None: continue
                    c,r=re.fullmatch(r'([A-Z]+)(\d+)',a).groups()
                    ix=int(cell.get('s',0))
                    cells.append([int(r),ci(c),v,None if formula is None else '='+str(formula.text or '[shared]'),styles[ix] if ix<len(styles) else ''])
            merged=[e.get('ref') for e in root.iter(m+'mergeCell')]
            yield dict(name=sh.get('name'),state=sh.get('state','visible'),hidden_rows=hidden,merged=merged,cells=cells,reader='OOXML (dates stored as serials)')

def book(path):
    """Each cell [row, col, stored/cached value, formula if any, format]."""
    if Path(path).suffix.lower()=='.xls':
        import xlrd
        b=xlrd.open_workbook(path,formatting_info=True)
        for s in b.sheets():
            cells=[[r+1,c+1,s.cell_value(r,c),None,b.format_map[b.xf_list[s.cell_xf_index(r,c)].format_key].format_str] for r in range(s.nrows) for c in range(s.row_len(r)) if s.cell_type(r,c) not in (0,6)]
            yield dict(name=s.name,state=s.visibility,hidden_rows=[i+1 for i,h in s.rowinfo_map.items() if h.hidden],merged=s.merged_cells,cells=cells,reader='xlrd, cached values only')
        return
    try:
        yield from xmlbook(path)
    except (KeyError, ET.ParseError, AttributeError):
        import openpyxl
        b=openpyxl.load_workbook(path,data_only=False,keep_links=False)
        cache=openpyxl.load_workbook(path,data_only=True,keep_links=False)
        for s in b:
            cells=[]
            if s.max_column*s.max_row>4_000_000: raise ValueError('sparse workbook requires explicit selection')
            for row in s:
                for c in row:
                    if c.value is None: continue
                    formula=str(c.value) if c.data_type=='f' else None
                    cells.append([c.row,c.column,cache[s.title][c.coordinate].value if formula else c.value,formula,c.number_format])
            yield dict(name=s.title,state=s.sheet_state,hidden_rows=[i for i,h in s.row_dimensions.items() if h.hidden],merged=[str(r) for r in s.merged_cells.ranges],cells=cells,reader='openpyxl')

def grid(sh):
    d={}
    for i,j,v,formula,fmt in sh['cells']:
        d.setdefault(i,{})[column(j)]=v
    return d

def sheet(path, name):
    return next(s for s in book(path) if s['name']==name)

def pdf_pages(path):
    notes=[]
    if shutil.which('pdftotext'):
        try:
            r=subprocess.run(['pdftotext','-layout','-enc','UTF-8',str(Path(path).resolve()),'-'],timeout=40,capture_output=True,check=True)
            pages=r.stdout.decode().split('\f')
            if pages and not pages[-1].strip(): pages.pop()
            if any(p.strip() for p in pages): return pages,'pdftotext -layout'
        except Exception as e: notes.append(str(e))
    for backend in ['pypdf','fitz','pdfplumber']:
        try:
            if backend=='pypdf':
                import pypdf
                pages=[p.extract_text() or '' for p in pypdf.PdfReader(path).pages]
            elif backend=='fitz':
                import fitz
                with fitz.open(path) as doc: pages=[p.get_text() for p in doc]
            else:
                import pdfplumber
                with pdfplumber.open(path) as doc: pages=[p.extract_text() or '' for p in doc.pages]
            if any(s.strip() for s in pages): return pages,backend
        except Exception as e: notes.append(str(e))
    raise ValueError('No readable PDF text. Inspect page images. '+str(notes)[:180])

def summary(vals):
    xs=sorted(v for v in vals if v is not None)
    if not xs: return {'n':0}
    def q(p):
        x=(len(xs)-1)*p; j=int(x)
        return xs[j]+(x-j)*(xs[min(j+1,len(xs)-1)]-xs[j])
    m=median(xs)
    return dict(n=len(xs),mean=sum(xs)/len(xs),min=xs[0],q1=q(.25),median=m,q3=q(.75),max=xs[-1],mad=median(abs(x-m) for x in xs))

