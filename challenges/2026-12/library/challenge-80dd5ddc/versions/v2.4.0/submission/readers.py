"""Offline text extraction. Coordinates refer to the physical file, never a merged corpus."""
import io
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from html.parser import HTMLParser
from xml.etree import ElementTree as ET

MAX = 64 * 1024 * 1024


def decode(data):
    if data.startswith((b'\xff\xfe', b'\xfe\xff')):
        return data.decode('utf-16'), 'UTF-16'
    if b'\x00' in data:
        raise ValueError('binary file without a supported decoder')
    try:
        return data.decode('utf-8-sig'), 'UTF-8'
    except UnicodeDecodeError:
        return data.decode('gb18030'), 'GB18030 (inferred; check encoding)'


class Blocks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.units, self.skip, self.buf, self.line = [], 0, [], 0

    def flush(self):
        if self.buf:
            self.units.append(('HTML L%d block%d' % (self.line, len(self.units)+1), ''.join(self.buf)))
            self.buf = []

    def handle_starttag(self, tag, attrs):
        if tag in ('script','style','noscript','svg'):
            self.skip += 1
        if not self.skip and tag == 'meta':
            a = dict(attrs)
            k = a.get('name') or a.get('property') or ''
            if a.get('content') and k.casefold() in {'citation_title','citation_author','citation_publication_date',
                                                     'citation_doi','dc.title','dc.creator','dc.date','dc.identifier'}:
                self.units.append(('HTML L%d meta %s' % (self.getpos()[0], k), a['content']))
        if tag in ('p', 'br', 'div', 'li', 'title', 'article-title', 'abstract', 'section', 'tr', 'h1', 'h2', 'h3', 'h4', 'td', 'th'):
            self.flush()

    def handle_endtag(self, tag):
        if tag in ('script','style','noscript','svg'):
            self.skip = max(0, self.skip-1)
        if tag in ('p', 'div', 'li', 'title', 'article-title', 'abstract', 'tr', 'td', 'th', 'h1', 'h2', 'h3', 'h4'):
            self.flush()

    def handle_data(self, data):
        if not self.skip:
            if not self.buf:
                self.line = self.getpos()[0]
            self.buf.append(data)


def pdf_units(data, warnings):
    cmd = shutil.which('pdftotext')
    errors = []
    pages = []
    if cmd:
        try:
            p = subprocess.run([cmd, '-layout', '-enc', 'UTF-8', '-', '-'], input=data,
                               timeout=35, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if p.returncode == 0:
                pages = p.stdout.decode('utf-8').split('\f')
                if pages and not pages[-1].strip():
                    pages.pop()
                if p.stderr.strip():
                    warnings.append('PDF parser warning; check original pages')
            else:
                errors.append('pdftotext exit %s' % p.returncode)
        except Exception as e:
            errors.append(type(e).__name__)
    if pages:
        parser = 'pdftotext/layout'
    else:
        try:
            import fitz
            with fitz.open(stream=data, filetype='pdf') as pdf:
                if pdf.needs_pass:
                    raise ValueError('encrypted')
                pages = [page.get_text(sort=True) for page in pdf]
            parser = 'PyMuPDF'
        except Exception as e:
            errors.append('fitz/' + type(e).__name__)
            try:
                from pypdf import PdfReader
                pdf = PdfReader(io.BytesIO(data))
                if pdf.is_encrypted:
                    raise ValueError('encrypted')
                pages = [page.extract_text() or '' for page in pdf.pages]
                parser = 'pypdf'
            except Exception as e:
                errors.append('pypdf/' + type(e).__name__)
                raise ValueError('PDF extraction unavailable/failed: ' + ', '.join(errors))
    rows = []
    for n, page in enumerate(pages, 1):
        if not page.strip():
            warnings.append('p.%d no text: inspect scan/OCR' % n)
        for i, line in enumerate(page.splitlines(), 1):
            rows.append(('p.%d L%d' % (n, i), line))
    return rows, parser


def office_units(data, ext):
    def tag(x):
        return x.tag.rsplit('}', 1)[-1]

    def runs(x):
        return ''.join(u.text or '' for u in x.iter() if tag(u) == 't')

    rows = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if sum(i.file_size for i in z.infolist()) > MAX * 2:
            raise ValueError('expanded Office archive exceeds limit')

        def xml(key):
            b = z.read(key)
            if b'<!ENTITY' in b or b'<!DOCTYPE' in b:
                raise ValueError('unsupported XML declarations')
            return ET.fromstring(b)

        if ext == '.xlsx':
            shared = [runs(x) for x in xml('xl/sharedStrings.xml') if tag(x) == 'si'] if 'xl/sharedStrings.xml' in z.namelist() else []
            sheets = {}
            if 'xl/workbook.xml' in z.namelist() and 'xl/_rels/workbook.xml.rels' in z.namelist():
                targets = {r.get('Id'): r.get('Target', '').split('/')[-1] for r in xml('xl/_rels/workbook.xml.rels')}
                for sh in xml('xl/workbook.xml').iter():
                    if tag(sh) == 'sheet':
                        rid = next((v for k, v in sh.attrib.items() if k.endswith('}id')), '')
                        sheets[targets.get(rid)] = sh.get('name')
            for key in sorted(z.namelist()):
                if not re.fullmatch(r'xl/worksheets/sheet\d+\.xml', key):
                    continue
                name = sheets.get(key.split('/')[-1]) or key
                for c in xml(key).iter():
                    if tag(c) == 'c':
                        value = next((x.text or '' for x in c if tag(x) == 'v'), '')
                        if c.get('t') == 's' and value:
                            value = shared[int(value)]
                        if c.get('t') == 'inlineStr':
                            value = runs(c)
                        if value:
                            rows.append((name + '!' + c.get('r', '?'), value))
        else:
            keys = ['word/document.xml'] if ext == '.docx' else sorted(
                key for key in z.namelist() if re.fullmatch(r'ppt/slides/slide\d+\.xml', key))
            for key in keys:
                paras = (u for u in xml(key).iter() if tag(u) == 'p')
                for i, x in enumerate(paras, 1):
                    rows.append(('%s ¶%d' % (key, i), runs(x)))
    return rows


def extract(data, path):
    ext = Path(path).suffix.lower()
    warnings = []
    if ext == '.pdf' or data.startswith(b'%PDF-'):
        rows, parser = pdf_units(data, warnings)
    elif ext in ('.xlsx', '.docx', '.pptx'):
        rows = office_units(data, ext)
        parser = 'OOXML text/cached values'
        warnings.append('verify layout, drawings, formulas, tracked changes and notes separately')
    elif ext in ('.png', '.jpg', '.jpeg', '.tif', '.tiff', '.gif', '.bmp'):
        raise ValueError('image: inspect authorized original/OCR; no text indexed')
    else:
        text, parser = decode(data)
        if ext in ('.htm', '.html', '.xhtml', '.xml', '.nxml'):
            page = Blocks()
            page.feed(text)
            page.close()
            page.flush()
            rows = page.units
            parser += ' markup text and labelled metadata'
        else:
            rows = [('L%d' % i, line) for i, line in enumerate(text.splitlines(), 1)]
    heading = ''
    segments = []
    for loc, line in rows:
        if not line.strip():
            continue
        if line.lstrip().startswith('#') or (ext in ('.csv', '.tsv') and not heading) or (
                len(line)<92 and re.match(r'(?i)^\s*(?:\d+(?:\.\d+)*[. ]+)?(?:results|methods|discussion|limitations|conclusions|abstract|references|结果|方法|讨论|结论|局限)[ .:：]*$',line)):
            heading = line.strip()[:150]
        # No normalization of the actual quote. Long records split on natural stops where possible.
        start = 0
        while start < len(line):
            stop = min(len(line), start + 580)
            if stop < len(line):
                p = max(line.rfind(c, start+250, stop) for c in ('。', '. ', '; ', '；', '，', ' ', ','))
                if p >= 0:
                    stop = p + 1
            piece = line[start:stop]
            if piece.strip():
                segments.append({'loc': loc, 'offset': start, 'text': piece, 'section': heading})
            start = stop
    return segments, parser, warnings
