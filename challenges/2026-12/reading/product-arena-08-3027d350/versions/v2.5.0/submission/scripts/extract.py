"""Offline PDF backends and OCR with source coordinates. Never write the input PDF."""
import csv
import hashlib
import io
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from xml.etree import ElementTree as ET

from layout import union

def optional_backend():
    from importlib import import_module
    errors=[]
    for name in ('pymupdf','fitz'):
        try:
            module=import_module(name)
            if callable(getattr(module,'open',None)) and hasattr(module,'TEXTFLAGS_DICT'):
                return module,''
            errors.append(name+' incompatible')
        except Exception as exc:
            # Native libraries can raise loader errors even when installed.
            errors.append(name+' '+type(exc).__name__)
    return None,', '.join(errors)


fitz,backend_issue=optional_backend()


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def clean_box(box):
    return [round(float(n), 2) for n in box]


def make_line(box, text, size, method, **extra):
    return dict(bbox=clean_box(box), text=text, font_size=round(float(size), 2), method=method, **extra)


def new_page(number, width, height, method):
    return dict(page=number, width=round(width, 2), height=round(height, 2), source=method,
                lines=[], words=[], table_grids=[], image_boxes=[], warnings=[])


def run(args, timeout=60):
    proc = subprocess.run(args, capture_output=True, timeout=timeout)
    if proc.returncode:
        message = proc.stderr.decode('utf-8', errors='replace').strip()
        if re.search('password|encrypted', message, re.I):
            raise ValueError('encrypted PDF requires an authorized password')
        raise RuntimeError(f'{Path(str(args[0])).name} exit {proc.returncode}: {message[:180]}')
    return proc.stdout


def mupdf_page(page, include_tables):
    result = new_page(page.number + 1, page.cropbox.width, page.cropbox.height, 'pymupdf')
    result['rotation'] = page.rotation
    if page.rotation:
        result['warnings'].append('Coordinates use unrotated CropBox; verify page orientation.')
    flags = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
    for block in page.get_text('dict', flags=flags)['blocks']:
        for line in block.get('lines', []):
            spans = [s for s in line['spans'] if s['text']]
            if not spans:
                continue
            text = ''.join(s['text'] for s in spans)
            if not text.strip():
                continue
            main = max(spans, key=lambda s: len(s['text'].strip()) * s['size'])
            scripts = []
            display=[]
            for span in spans:
                y = span['origin'][1] - main['origin'][1]
                if span['flags'] & 1 or (span['size'] < main['size'] * .91 and abs(y) > .12 * main['size']):
                    kind='sup' if span['flags'] & 1 or y < 0 else 'sub'
                    scripts.append({'kind':kind,
                                    'text':span['text'], 'bbox':clean_box(span['bbox'])})
                    display.append(('^' if kind=='sup' else '_')+'{'+span['text']+'}')
                else:
                    display.append(span['text'])
            entry = make_line(line['bbox'], text, main['size'], 'pymupdf',
                              bold=bool(main['flags'] & 16), source_block=block.get('number'))
            if page.number==0 and len(spans)>1 and (
                    (line['bbox'][1]<.55*result['height'] and scripts) or
                    re.match(r'^\s*[\d\u00b9\u00b2\u00b3\u2070-\u2079]',text)):
                entry['segments']=[{'text':s['text'],'bbox':clean_box(s['bbox']),
                                    'size':round(s['size'],2),'baseline':round(s['origin'][1],2)}
                                   for s in spans if s['text'].strip()]
            if spans[0]['flags'] & 16 and len(spans)>1:
                lead=''
                for span in spans:
                    if span['text'].strip() and not span['flags'] & 16:break
                    lead+=span['text']
                if len(lead.strip())>=4 and len(text[len(lead):].strip())>=3 and lead.strip().endswith(('.',':','：','。')):
                    entry['lead_in']=lead.strip()
            if scripts:
                entry['scripts'] = scripts
                entry['display'] = ''.join(display)
            if abs(line.get('dir', [1, 0])[1]) > .1:
                entry['direction'] = clean_box(line['dir'])
            result['lines'].append(entry)
    result['words'] = [{'bbox': clean_box(w[:4]), 'text':w[4]} for w in page.get_text('words')]
    result['image_boxes'] = [clean_box(item['bbox']) for item in page.get_image_info()[:300]]
    if hasattr(page, 'get_drawings'):
        try:
            rules = set()
            vectors=[]
            for shape in page.get_drawings():
                rect=shape['rect']
                if len(vectors)<2500 and 2<max(rect.width,rect.height)<page.rect.width*.94:
                    vectors.append(clean_box(rect))
                for item in shape['items']:
                    if item[0] == 'l':
                        (x,y),(u,v) = item[1:3]
                    elif item[0] == 're':
                        x,y,u,v = item[1]
                    else:
                        continue
                    if abs(y-v)<1.6 and abs(x-u)>40:
                        rules.add((round(min(x,u),1),round(max(x,u),1),round((y+v)/2,1)))
            result['rules'] = sorted(rules)
            result['vectors'] = vectors
        except Exception:
            result['rules'] = []
    if include_tables and hasattr(page,'find_tables'):
        try:
            for grid in page.find_tables().tables:
                if grid.row_count > 1 and grid.col_count > 1:
                    cells = [clean_box(cell) for row in grid.rows for cell in row.cells if cell is not None]
                    result['table_grids'].append({'bbox':clean_box(grid.bbox), 'cells':cells})
        except Exception as exc:
            result['warnings'].append('Ruled grid inspection failed: ' + type(exc).__name__)
    return result


def poppler_pages(source, selected):
    if not shutil.which('pdftotext'):
        raise RuntimeError('No usable PDF backend. '+backend_issue+'. Install PyMuPDF or provide pdftotext locally.')
    data = run(['pdftotext', '-bbox-layout', '-enc', 'UTF-8', str(source), '-'], 100)
    pages = ET.fromstring(data).findall('.//{*}page')
    for num, xml in enumerate(pages, 1):
        if selected and num not in selected:
            continue
        page = new_page(num, float(xml.attrib['width']), float(xml.attrib['height']), 'pdftotext')
        for line in xml.findall('.//{*}line'):
            words = []
            for word in line.findall('{*}word'):
                box = clean_box([word.attrib[k] for k in ['xMin','yMin','xMax','yMax']])
                words.append(dict(text=word.text or '', bbox=box))
            if words:
                page['words'].extend(words)
                box = union(w['bbox'] for w in words)
                text = ' '.join(w['text'] for w in words)
                page['lines'].append(make_line(box, text, box[3] - box[1], 'pdftotext'))
        page['notes'] = ['Poppler joins words with spaces; inspect original spacing, script positions, images and table rules visually.']
        yield page


def render_one(path, number, directory, dpi, source_page=None):
    stem = directory / f'page-{number:04d}'
    target = stem.with_suffix('.png')
    if source_page is not None:
        source_page.get_pixmap(dpi=dpi, alpha=False).save(str(target))
    else:
        run(['pdftoppm', '-f', str(number), '-l', str(number), '-singlefile', '-png', '-r', str(dpi), str(path), str(stem)])
    return target


def ocr(page, image, language, dpi):
    rows = run(['tesseract', str(image), 'stdout', '-l', language, '--psm', '3', 'tsv'], 65)
    lines = {}
    words = []
    for row in csv.DictReader(io.StringIO(rows.decode('utf-8',errors='replace')), delimiter='\t', quoting=csv.QUOTE_NONE):
        text = (row.get('text') or '').strip()
        if row['level'] != '5' or not text:
            continue
        left, top, width, height = [int(row[k]) for k in ('left','top','width','height')]
        box = clean_box([n * 72 / dpi for n in (left, top, left+width, top+height)])
        word = {'text':text,'bbox':box,'confidence':round(float(row['conf']),1)}
        lines.setdefault((row['block_num'],row['par_num'],row['line_num']),[]).append(word)
        words.append(word)
    if not words:
        page['warnings'].append('OCR produced no words. Check image integrity, script and orientation.')
        return
    if page['lines']:
        page['native_before_ocr'] = page['lines']
    page['source'] = 'tesseract'
    page['lines'] = []
    page['words'] = words
    for row in lines.values():
        box = union(word['bbox'] for word in row)
        text = ' '.join(word['text'] for word in row)
        confidence = min(word['confidence'] for word in row)
        page['lines'].append(make_line(box, text, box[3]-box[1], 'tesseract', min_confidence=confidence,
                                       uncertain_words=[w for w in row if w['confidence'] < 75]))
    page['warnings'].append('OCR transcription requires image verification. Check low-confidence tokens, signs and units.')


def audit_page(page):
    glyphs = ''.join(line['text'] for line in page['lines'])
    broken = sum(1 for ch in glyphs if ch == '\ufffd' or '\ue000' <= ch <= '\uf8ff')
    if broken:
        page['warnings'].append(f'{broken} replacement or private-use glyphs. Compare affected text to render.')
    strange = [line for line in page['lines'] if re.search(r'\d[þðÞÐ]\d',line['text'])]
    if strange:
        page['warnings'].append(f'{len(strange)} suspect sign encodings inside numbers. Compare to page image before reading values.')
        for line in strange:
            line['glyph_review'] = True
    if not glyphs.strip():
        page['warnings'].append('No usable text recovered. Inspect raster content manually.')
    elif len(glyphs.strip()) < 32:
        page['warnings'].append('Very sparse text. Verify page for scans, clipped or missing text.')
    locations = {}
    for line in page['lines']:
        x, y = (round(v) for v in line['bbox'][:2])
        other = locations.get((x,y))
        if other and other != line['text']:
            page['warnings'].append(f'Overlapping text at x={x}, y={y}. Do not select a single reading without visual evidence.')
        locations[x,y] = line['text']


def extract(path, selected, backend, table_scan, language, preview_dir, force_ocr, timeout_at):
    import time
    document = None
    pages = []
    errors = []
    try:
        if backend != 'poppler' and fitz is not None:
            document = fitz.open(str(path))
            if document.needs_pass:
                raise ValueError('Encrypted PDF. Request authorized unlocked copy.')
            count = document.page_count
            numbers = [i for i in range(1,count + 1) if not selected or i in selected]
            def iter_pages():
                for num in numbers:
                    try:
                        yield mupdf_page(document[num-1], table_scan)
                    except Exception as error:
                        errors.append(f'p{num}: native parse failed ({type(error).__name__}); retry with --backend poppler.')
            stream = iter_pages()
        else:
            stream = poppler_pages(path, selected)
            count = None
        for page in stream:
            if time.monotonic() > timeout_at:
                errors.append('Extraction time budget exhausted; remaining pages unprocessed.')
                break
            num = page['page']
            native = document[num-1] if document is not None else None
            content = ''.join(line['text'] for line in page['lines']).strip()
            image_area = max(((r[2]-r[0])*(r[3]-r[1]) for r in page['image_boxes']), default=0)
            scan = not content or len(content) < 55 and (image_area > .4*page['width']*page['height'] or native is None)
            if scan or num in force_ocr:
                if shutil.which('tesseract') and language != 'off':
                    try:
                        with tempfile.TemporaryDirectory() as temp:
                            image = render_one(path, num, Path(temp), 240, native)
                            ocr(page, image, language, 240)
                    except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as exc:
                        page['warnings'].append('OCR unavailable or failed: ' + str(exc)[:180])
                else:
                    page['warnings'].append('OCR unavailable or disabled. Review a page render.')
            audit_page(page)
            if preview_dir is not None and (page['warnings'] or num in force_ocr or not pages):
                try:
                    preview_dir.mkdir(parents=True,exist_ok=True)
                    image = render_one(path, num, preview_dir, 125, native)
                    page['preview'] = image.name
                except Exception as exc:
                    page['warnings'].append('Preview rendering failed: ' + type(exc).__name__)
            pages.append(page)
        if selected:
            skipped = sorted(selected.difference(p['page'] for p in pages))
            if skipped:
                errors.append('Requested pages unavailable: '+str(skipped))
    finally:
        if document is not None:
            document.close()
    if count is None and not selected and not errors and pages:
        count=len(pages)
    return pages, count, errors
