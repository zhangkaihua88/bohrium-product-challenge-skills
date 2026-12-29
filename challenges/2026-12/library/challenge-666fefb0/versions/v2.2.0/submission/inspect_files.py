"""Offline inventory. Keep source-relative coordinates in every text view."""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

MAX_TEXT = 4_000_000
META = ('title','author','year','journal','doi','version')
KEYS = dict(zip('title 标题 题名 author authors 作者 year 年份 年 journal 期刊 doi version 版本'.split(),
                'title title title author author author year year year journal journal doi version version'.split()))

def digest(p):
    h = hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()

def pdf(p):
    """Return physical pages and the extractor/status. No guessing OCR."""
    errors = []
    empty = None
    try:
        import fitz
        with fitz.open(str(p),filetype='pdf') as doc:
            if doc.needs_pass:
                return [], 'encrypted'
            pages = []
            n = 0
            for page in doc:
                pages.append(page.get_text())
                n += len(pages[-1])
                if n > MAX_TEXT:
                    break
            if ''.join(pages).strip():
                return pages,'PyMuPDF'
            empty = pages
    except Exception as e:
        if not isinstance(e,ImportError):
            errors.append(str(e))
    if shutil.which('pdftotext'):
        try:
            run = subprocess.run(['pdftotext','-enc','UTF-8','-layout',str(p.resolve()),'-'],
                                 capture_output=True,timeout=50)
            if run.returncode:
                errors.append(run.stderr.decode('utf8','replace')[:200])
            else:
                pages = run.stdout.decode('utf8','replace').split('\f')
                if ''.join(pages).strip():
                    return pages, 'pdftotext'
                empty = pages
        except Exception as e:
            errors.append(str(e))
    try:
        try:
            import pypdf as reader
        except ImportError:
            import PyPDF2 as reader
        doc = reader.PdfReader(str(p))
        if doc.is_encrypted:
            return [], 'encrypted'
        pages = [page.extract_text() or '' for page in doc.pages]
        if ''.join(pages).strip():
            return pages,'pypdf/PyPDF2'
        empty = pages
    except Exception as e:
        if not isinstance(e,ImportError):
            errors.append(str(e))
    if empty is not None:
        return [],'no_text_layer'
    if any(re.search(r'password|encrypt',e,re.I) for e in errors):
        return [],'encrypted'
    return [],'pdf_unreadable' if errors else 'no_pdf_reader'

class HTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.blocks = []
        self.hidden = 0
    def handle_starttag(self,t,attrs):
        if t in ('style','script'):
            self.hidden += 1
    def handle_endtag(self,t):
        if t in ('style','script'):
            self.hidden = max(0,self.hidden-1)
    def handle_data(self,s):
        if not self.hidden and s.strip():
            self.blocks.append(s.strip())

def extract(p):
    with p.open('rb') as f:
        start = f.read(1024)
    ext = p.suffix.lower()
    reader, issues = 'text', []
    if not start:
        return [],'empty',['empty']
    if ext=='.pdf' or b'%PDF-' in start[:16]:
        if b'%PDF-' not in start:
            return [],'pdf',['invalid_pdf_header']
        pages,reader = pdf(p)
        if not pages:
            return [],'pdf',[reader]
        blocks = [(f'p{i}',page) for i,page in enumerate(pages,1)]
        if ext!='.pdf':
            issues.append('unexpected_extension')
    elif ext in ('.docx','.pptx'):
        blocks = []
        reader = 'office-xml'
        with zipfile.ZipFile(p) as z:
            for m in sorted(z.infolist(),key=lambda x:x.filename):
                if re.fullmatch(r'word/document.xml|ppt/slides/slide[0-9]+\.xml',m.filename):
                    if m.file_size > MAX_TEXT*5:
                        issues.append('xml_over_limit')
                        continue
                    tree = ET.fromstring(z.read(m))
                    text = '\n'.join(''.join(n.text or '' for n in par.iter() if n.tag.endswith('}t'))
                                     for par in tree.iter() if par.tag.endswith('}p'))
                    blocks.append((m.filename.rsplit('/',1)[-1],text))
    else:
        with p.open('rb') as f:
            data = f.read(MAX_TEXT+4)
        if len(data)>MAX_TEXT:
            issues.append('truncated')
        if data[:2] in (b'\xff\xfe',b'\xfe\xff'):
            data = data.decode('utf16')
            reader = 'utf16'
        elif b'\0' in data or ext in ('.zip','.jpg','.jpeg','.png','.gif','.xlsx','.doc','.ppt'):
            return [],'binary',['unsupported_or_binary']
        else:
            try:
                data = data.decode('utf-8-sig')
                reader = 'utf8'
            except UnicodeError:
                data = data.decode('gb18030')
                issues.append('check_encoding')
                reader = 'gb18030'
        if ext in ('.htm','.html'):
            parser = HTML()
            parser.feed(data)
            data = '\n'.join(parser.blocks)
            reader += '/html'
        blocks = [('',data)]
    lines = []
    n = 0
    for prefix,text in blocks:
        for i,raw in enumerate(text.splitlines(),1):
            label = (prefix+':' if prefix else '')+'L'+str(i)
            if not raw.strip():
                continue
            if n+len(raw) > MAX_TEXT:
                issues.append('truncated')
                raw = raw[:MAX_TEXT-n]
            if raw:
                lines.append([label,raw.strip()])
                n += len(raw)
            if n>=MAX_TEXT:
                issues.append('truncated')
                break
        if n>=MAX_TEXT:
            break
    if not lines:
        issues.append('no_text')
    if any('\ufffd' in x for _,x in lines):
        issues.append('check_encoding')
    return lines, reader, sorted(set(issues))

def hints(lines):
    result = {}
    hits = {}
    for loc, s in lines[:28]:
        if re.match(r'^(?:#+\s*)?(references\b|参考文献|abstract\b|摘要|bibliography\b)',s,re.I):
            break
        if loc.startswith('p') and re.match('p[2-9]',loc):
            break
        m = re.match(r'^(?:\*\*)?([a-zA-Z]+|[\u4e00-\u9fff]+)(?:\*\*)?\s*[:：]\s*(.+?)\s*$',s)
        if m and m[1].lower() in KEYS:
            field,value = KEYS[m[1].lower()],m[2].strip('* ')
        elif s.startswith('# ') and not result.get('title'):
            field,value = 'title',s[2:].strip()
        elif i_doi(s) and len(s.split())==1:
            field,value = 'doi',s
        else:
            continue
        if field=='doi':
            value = i_doi(value)
        if field=='year' and not re.fullmatch(r'(?:1[5-9]|20)\d\d',value):
            continue
        if value and len(value)<512 and not re.fullmatch(r'(unknown|n/?a|none|null|未知|待核|无|[-?]+)',value,re.I):
            hits.setdefault(field,[]).append({'value':value,'loc':loc,'quote':s})
            if len(hits[field])==1:
                result[field] = value
            elif result.get(field)!=value:
                result.pop(field,None)
    return result,hits

def i_doi(s):
    m = re.fullmatch(r'(?:https?://(?:dx\.)?doi.org/|doi:\s*)?(10\.\d{4,9}/[^\s"<>]+)',str(s),re.I)
    return m[1].rstrip('.,，。;').lower() if m else None

def inventory(root,work,denied=None,quiet=False):
    denied = {str(k).casefold():v for k,v in (denied or {}).items()}
    folders, sources = [], []
    views = work/'views'
    views.mkdir(parents=True,exist_ok=True)
    def walk(p):
        row = {'path':p.relative_to(root).as_posix(),'bytes':None,'mode':None,'issues':[],'sha256':None,
               'metadata':{},'metadata_evidence':{},'reader':None}
        lines = []
        try:
            st = p.lstat()
            row['mode'] = stat.filemode(st.st_mode)
            restriction=denied.get(row['path'].casefold()) or denied.get(p.name.casefold())
            if restriction:
                row['issues'].append('access_blocked: '+str(restriction))
            elif stat.S_ISLNK(st.st_mode) or getattr(p,'is_junction',lambda:False)():
                row['issues'].append('link_skipped')
            elif stat.S_ISDIR(st.st_mode):
                folders.append({'path':row['path'],'mode':row['mode'],'issues':[]})
                if not (st.st_mode & 0o444):
                    folders[-1]['issues'].append('no_read_bits')
                    return
                try:
                    children = sorted(p.iterdir(),key=lambda f:f.name)
                except OSError as e:
                    folders[-1]['issues'].append(type(e).__name__)
                    return
                for child in children:
                    walk(child)
                return
            elif not stat.S_ISREG(st.st_mode):
                row['issues'].append('non_regular')
            elif not st.st_mode & 0o444:
                row['issues'].append('no_read_bits')
            else:
                row['bytes'] = st.st_size
                row['sha256'] = digest(p)
                lines,row['reader'],row['issues'] = extract(p)
                row['metadata'],row['metadata_evidence'] = hints(lines)
        except Exception as e:
            row['issues'].append(('extract_' if row['sha256'] else 'read_')+type(e).__name__)
        row['ref'] = ref = 'S%03d'%(len(sources)+1)
        sources.append(row)
        (views/(ref+'.txt')).write_text(''.join(f'{loc}\t{line}\n' for loc,line in lines),encoding='utf8')
        if not quiet: print(f"{ref} {row['path']} | {row['mode']} {(row['sha256'] or '-')[:10]} {','.join(row['issues'])} | " +
              ' '.join(x[:120] for _,x in lines[:6])[:300])
    walk(root)
    return {'folders':folders,'sources':sources}

def view(work,row):
    return [s.split('\t',1) for s in (work/'views'/(row['ref']+'.txt')).read_text('utf8').splitlines() if '\t' in s]
