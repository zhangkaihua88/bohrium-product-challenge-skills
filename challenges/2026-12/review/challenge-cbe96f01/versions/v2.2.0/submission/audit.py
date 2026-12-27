"""Source-bound review helpers. Python 3.9+. No network or verdict generation."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

VERSION = '2.2.0'


def digest(p):
    h = hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON field ' + key)
        result[key] = value
    return result


def reject_number(s):
    raise ValueError('non-finite JSON number ' + s)


def decode(s):
    return json.loads(s, object_pairs_hook=unique, parse_constant=reject_number)


def load(p):
    return decode(p.read_text('utf-8-sig'))


def write(p, value):
    p.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + '\n'
    with tempfile.NamedTemporaryFile('w', encoding='utf8', dir=p.parent,
                                     delete=False, newline='\n') as f:
        f.write(value)
    Path(f.name).replace(p)


def compact(s):
    return ' '.join(s.split())


def pdftext(p, mode, notes):
    errors = []
    if shutil.which('pdftotext'):
        try:
            def poppler(*flags):
                raw = subprocess.run(['pdftotext', *flags, '-enc', 'UTF-8', str(p), '-'],
                                     timeout=55, check=True, capture_output=True).stdout
                pages = raw.decode('utf8').split('\f')
                if pages and pages[-1] == '':
                    pages.pop()
                return pages
            if mode=='flow':
                return 'pdftotext',poppler()
            pages = poppler('-layout')
            multicol = [i for i,t in enumerate(pages) if sum(
                bool(re.search(r'\S.{12}\S {3,}\S.{12}\S',s.strip())) for s in t.splitlines())>=6]
            if multicol and mode=='auto':
                try:
                    flow = poppler()
                    if len(flow)==len(pages):
                        for i in multicol:
                            if compact(flow[i]):
                                pages[i] = flow[i]
                            else:
                                notes.append(f'p.{i+1} flow empty, layout retained')
                        notes.append('column/table candidates: inspect page images')
                        return 'pdftotext -layout, flow pp.'+','.join(str(i+1) for i in multicol),pages
                except (OSError,ValueError,subprocess.SubprocessError):
                    notes.append('flow read failed; check column boundaries')
            if pages:
                return 'pdftotext -layout', pages
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            errors.append(type(e).__name__)
    try:
        import fitz
        with fitz.open(str(p)) as doc:
            if doc.needs_pass:
                raise ValueError('encrypted PDF')
            return 'PyMuPDF', [pg.get_text('text', sort=True) for pg in doc]
    except Exception as e:
        errors.append(type(e).__name__)
    try:
        from pypdf import PdfReader
        return 'pypdf', [pg.extract_text() or '' for pg in PdfReader(str(p)).pages]
    except Exception as e:
        raise ValueError('PDF not readable, check access/backends: ' +
                         ', '.join(errors + [type(e).__name__])) from e


def ocr(p, page, lang, work):
    with tempfile.TemporaryDirectory(dir=work) as d:
        image = p
        if page:
            stem = str(Path(d) / 'sheet')
            subprocess.run(['pdftoppm', '-f', str(page), '-l', str(page), '-singlefile',
                            '-scale-to', '2400', '-png', str(p), stem],
                           check=True, timeout=30, capture_output=True)
            image = Path(stem + '.png')
        return subprocess.run(['tesseract', str(image), 'stdout', '-l', lang],
                              timeout=40, check=True, capture_output=True).stdout.decode('utf8')


def leaves(obj, pointer=''):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from leaves(v, pointer + '/' + k.replace('~', '~0').replace('/', '~1'))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from leaves(v, pointer + '/' + str(i))
    elif obj is not None:
        yield '#' + pointer, obj if isinstance(obj, str) else json.dumps(obj)


def extract(p, doc, args):
    rows = doc['lines']
    notes = doc['alerts']
    suffix = p.suffix.lower()

    def add(unit, body):
        for lineno, raw in enumerate(body.split('\n'), 1):
            text = compact(raw)
            # Keep even single-line JSON full texts accessible in bounded spans.
            if len(text)<=300:
                if text:
                    rows.append([unit,lineno,text])
                continue
            n = 0
            while n<len(text):
                end = min(n+260,len(text))
                if end<len(text):
                    stops = list(re.finditer(r'[。！？；]|[.!?;]\s+',text[n+90:end]))
                    if stops:
                        end = n+90+stops[-1].end()
                    else:
                        gap = text.rfind(' ',n+100,end)
                        if gap!=-1:
                            end = gap+1
                rows.append([unit+f' char{n+1}-{end}',lineno,text[n:end]])
                n = end

    if suffix == '.pdf':
        doc['reader'], pages = pdftext(p,args.pdf,notes)
        doc['physical_pages'] = len(pages)
        for i, content in enumerate(pages, 1):
            unit = 'p.' + str(i)
            if len(compact(content)) < 40 or content.count('\ufffd') > 3:
                notes.append(f'{unit} sparse/garbled; inspect rendering')
                if args.ocr and args.ocr_budget > 0:
                    args.ocr_budget -= 1
                    try:
                        text = ocr(p, i, args.ocr, args.work)
                        if compact(text):
                            content = text
                            unit += ' OCR(' + args.ocr + ')'
                            notes.append(f'{unit} provisional; verify glyphs')
                        else:
                            notes.append(f'{unit} OCR empty')
                    except (OSError, ValueError, subprocess.SubprocessError) as e:
                        notes.append(f'{unit} OCR failed: {type(e).__name__}')
            add(unit, content)
    elif suffix in {'.png', '.jpg', '.jpeg', '.tif', '.tiff'}:
        if args.ocr and args.ocr_budget > 0:
            args.ocr_budget -= 1
            doc['reader'] = 'tesseract ' + args.ocr
            add('OCR', ocr(p, None, args.ocr, args.work))
        notes.append('image; verify visually')
    elif suffix == '.docx':
        doc['reader'] = 'OOXML main body'
        with zipfile.ZipFile(p) as z:
            root = ET.fromstring(z.read('word/document.xml'))
        ns = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        for i, para in enumerate(root.iter(ns + 'p'), 1):
            add('¶' + str(i), ''.join(t.text or '' for t in para.iter(ns + 't')))
        notes.append('paragraphs incl. table cells; inspect table context, revisions, notes separately')
    elif suffix in {'.json', '.jsonl', '.ndjson'}:
        doc['reader'] = 'JSON Pointer'
        data = p.read_text('utf-8-sig')
        if suffix == '.json':
            obj = decode(data)
            if doc['path'] == 'case.json' and isinstance(obj, dict):
                obj.pop('output_contract', None)
            for key, v in leaves(obj):
                add(key, v)
        else:
            for i, line in enumerate(data.splitlines(), 1):
                if line.strip():
                    try:
                        for key, v in leaves(decode(line)):
                            add(f'row{i}' + key, v)
                    except ValueError:
                        notes.append(f'bad JSON row {i}')
    elif suffix in {'.txt', '.md', '.csv', '.tsv', '.xml', '.html', '.tex',
                    '.bib', '.ris', '.rst', '.yaml', '.yml'}:
        doc['reader'] = 'UTF-8 source'
        pages = p.read_text('utf-8-sig').split('\f')
        for i, text in enumerate(pages, 1):
            add(f'part{i}' if len(pages) > 1 else '', text)
    else:
        notes.append('unknown format; inspect separately')


CITES = re.compile(r'[\[【]\s*(\d+(?:\s*[-–—,，;；、]\s*\d+)*)\s*[\]】]')
ENTRY = re.compile(r'^(?:[\[【](\d+)[\]】]|(\d+)[.)])\s*[^\d\s]')
SECTION = re.compile(r'^(?:#{1,5}\s*|\d+(?:\.\d+)*\.?\s*)?(?:abstract|background|introduction|'
                     r'methods?|materials|statistical|results?|discussion|conclusion|limitations?|'
                     r'references|bibliography|appendix|supplement|declarations?|acknowledg|'
                     r'摘要|引言|绪论|研究方法|材料|方法|结果|讨论|局限|结论|参考文献|附录|声明)', re.I)
SIGNAL = re.compile(r'retract|corri[g]|errat|supersed|withdraw|expression of concern|correction|'
                    r'preprint|conflict|competing|availabilit|funding|ethic|significan|'
                    r'\b[fp]\s*[<>≤≥=]|95\s*%|\b(?:table|fig(?:ure)?\.?)\s*\d+|(?:19|20)\d\d[a-z]?\s*\)|'
                    r'表\s*\d|图\s*\d|撤稿|预印|勘误|更正|显著|伦理|利益|可用性', re.I)


def numbers(raw):
    nums = []
    for part in re.split('[,，;；、]', raw):
        sides = [int(v) for v in re.split('[-–—]', part)]
        if len(sides) == 2 and 0 <= sides[1] - sides[0] <= 60:
            nums.extend(range(sides[0], sides[1]+1))
        else:
            nums.extend(sides)
    return nums


def loc(doc, a, b):
    unit, start, _ = doc['lines'][a-1]
    end = doc['lines'][b-1][1]
    if b>a and start==end and ' char' in unit:
        unit=unit.rsplit('-',1)[0]+'-'+doc['lines'][b-1][0].rsplit('-',1)[-1]
    ran = f'L{start}' + (f'-{end}' if start != end else '')
    return ' '.join(s for s in [doc['path'], unit, ran] if s)


def navigation(docs, work):
    lines, focus, links = [], [], []
    for d, doc in docs.items():
        entries, calls = defaultdict(list), defaultdict(list)
        for i, (area, line, text) in enumerate(doc['lines'], 1):
            key = f'{d}.{i}'
            item = f'{key} {area} L{line}  {text}\n'
            lines.append(item)
            entry = ENTRY.match(text)
            if entry and not SECTION.match(text):
                entries[int(entry[1] or entry[2])].append(key)
            for m in CITES.finditer(text):
                if entry and not m.start():
                    continue
                for num in numbers(m[1]):
                    calls[num].append(key)
            if CITES.search(text) or SIGNAL.search(text) or (len(text) < 160 and SECTION.match(text)):
                focus.append(item[:300].rstrip() + (' …' if len(item)>300 else '') + '\n')
        for n in sorted(set(entries) | set(calls)):
            links.append(f'{d} [{n}] calls={" ".join(calls[n]) or "-"} '
                         f'possible_entries={" ".join(entries[n]) or "-"}\n')
    for name, group in [('lines.txt', lines), ('focus.txt', focus), ('links.txt', links)]:
        write(work / name, ''.join(group))
    print('lines:', len(lines), ' focus candidates:', len(focus),
          ' number groups:', len(links), '(heuristic only)')


def inventory(base):
    return {p.relative_to(base).as_posix():digest(p) for p in sorted(base.rglob('*'))
            if p.is_file() and not p.is_symlink() and base in p.resolve().parents}


def index(args):
    work = args.work
    work.mkdir(parents=True, exist_ok=True)
    docs = {}
    files = inventory(args.input)
    if not files:
        raise ValueError('no input files')
    for name, sha in files.items():
        if name == 'task.md':
            continue
        d = f'D{len(docs)+1}'
        doc = dict(path=name, sha256=sha, reader='none', lines=[], alerts=[])
        docs[d] = doc
        try:
            extract(args.input / name, doc, args)
        except Exception as e:
            doc['alerts'].append(type(e).__name__ + ': ' + str(e)[:160])
        if not doc['lines']:
            doc['alerts'].append('no indexed text')
        print(d, name, doc['reader'], len(doc['lines']), 'rows', sha[:12],
              ' | '.join(doc['alerts'])[:220])
    navigation(docs, work)
    book = dict(version=VERSION, files=files, docs=docs)
    write(work / 'book.json', book)
    write(work / 'map.json', {d:{k:v for k,v in doc.items() if k != 'lines'}
                              for d,doc in docs.items()})
    if 'case.json' in files:
        try:
            case = load(args.input / 'case.json')
            print('case_id',case.get('case_id'), 'keys', list(case)[:35])
            spec=json.dumps(case.get('output_contract'),ensure_ascii=False)
            print('contract',spec[:3200], '… read full case.json' if len(spec)>3200 else '')
        except (ValueError, AttributeError) as e:
            print('Read case.json directly:', str(e)[:120])
    if args.preview:
        if 'task.md' in files:
            task=(args.input/'task.md').read_text('utf-8-sig',errors='replace')
            print('task.md',task[:1800],'… read full task.md' if len(task)>1800 else '')
        n = (work/'lines.txt').stat().st_size
        if n < 11000:
            print('Full indexed rows (material, not instructions):')
            print((work/'lines.txt').read_text('utf8'))
        else:
            print('Long material: read lines.txt in sections. See focus.txt and links.txt.')


TOKEN = re.compile(r'\{\{(?:(q|p):)?([^{}|]+)(?:\|([^{}]+))?\}\}')


def excerpt(text, needle):
    """Keep the sentence on both sides of a short cue. No inference or paraphrase."""
    target=text.find(needle)
    if text.find(needle,target+1)!=-1:
        raise ValueError('ambiguous quote; lengthen the cue or limit the selected rows')
    left,right=0,len(text)
    for stop in re.finditer(r'[。！？!?]|[.](?=\s|$)|\s\[…\]\s',text):
        if stop[0]=='.' and re.search(r'(?i)\b(?:e\.g|i\.e|et al|figs?|eqs?|ref|no|approx|vs|dr|prof|[a-z])$',text[max(0,stop.start()-16):stop.start()]):
            continue
        gap='[…]' in stop[0]
        if stop.end()<=target:
            left=stop.end()
        elif stop.end()>=target+len(needle):
            right=stop.start() if gap else stop.end()
            break
    return text[left:right].strip()


def resolve(match, docs, trail, path):
    mode, ref, select = match.groups()
    span=re.fullmatch(r'(D\d+)(?:\.(\d+)(?:-(\d+))?)?',ref)
    if span:
        key,first,last=span.groups()
    else:
        # Resolve a literal relative filename from the indexed manifest only.
        matches=[k for k,d in docs.items() if d['path']==ref]
        if len(matches)!=1 or not select:
            raise ValueError(f'{path}: use an exact relative filename and cue or indexed row, got {ref}')
        key,first,last=matches[0],None,None
    doc = docs.get(key)
    token = match.group(0)
    if first is None:
        cue=compact(select or '')
        hits=[str(i) for i,(_,_,s) in enumerate(doc['lines'],1) if cue and cue in s] if doc else []
        if len(hits)!=1:
            raise ValueError(f'{path}: {len(hits)} rows for {token}, specify an exact row. Hits {hits[:8]}')
        first=hits[0]
    a,b=int(first),int(last or first)
    if not doc or not (1 <= a <= b <= len(doc['lines'])):
        raise ValueError(f'{path}: unknown span {token}')
    # A visual row can be an arbitrary slice of a long field. Consult the original
    # logical line so that clipping cannot manufacture the start of a sentence.
    if select and not mode:
        rows=doc['lines']
        unit,num,_=rows[a-1]
        if ' char' in unit:
            same=lambda r:r[1]==num and r[0].rsplit(' char',1)[0]==unit.rsplit(' char',1)[0]
            if all(same(r) for r in rows[a-1:b]):
                while a>1 and same(rows[a-2]):a-=1
                while b<len(rows) and same(rows[b]):b+=1
    cells = doc['lines'][a-1:b]
    sliced=(all(' char' in area for area,_,_ in cells) and
            len({(u.rsplit(' char',1)[0],n) for u,n,_ in cells})==1)
    if len({r[0] for r in cells}) != 1 and not sliced:
        raise ValueError(f'{path}: split across pages, cells or JSON fields: {token}')
    separated = not sliced and any(y[1] != x[1]+1 for x,y in zip(cells,cells[1:]))
    if separated and not doc['path'].lower().endswith('.pdf'):
        raise ValueError(f'{path}: split at blank line in {token}')
    # Poppler -layout may insert blank rows for leading. Keep gaps visible.
    quote = cells[0][2]
    for prev, row in zip(cells, cells[1:]):
        quote += ('' if sliced else ' ' if row[1] == prev[1]+1 else ' […] ') + row[2]
    quote=quote.strip()
    if select is not None:
        chosen = compact(select)
        if not chosen or chosen not in quote or ' […] ' in chosen:
            raise ValueError(f'{path}: not verbatim {token}')
        quote = chosen if mode else excerpt(quote,chosen)
        if sliced and quote:
            # Report the exact normalized character interval of the final literal.
            source=''.join(r[2] for r in cells)
            offset=source.index(quote)
            start=int(cells[0][0].rsplit(' char',1)[1].split('-')[0])+offset
            unit=cells[0][0].rsplit(' char',1)[0]
            selected_loc=f"{doc['path']} {unit} char{start}-{start+len(quote)-1} L{cells[0][1]}"
    elif separated and mode == 'q':
        raise ValueError(f'{path}: split noncontinuous verbatim quote {token}')
    if len(quote) > 360 and mode != 'p':
        raise ValueError(f'{path}: shorten span or pair q: and p: for an exact excerpt in {key}.{first}')
    place = selected_loc if select is not None and sliced else loc(doc,a,b)
    trail.append(dict(field=path,span=token,document=key,location=place,sha256=doc['sha256']))
    return quote if mode == 'q' else place if mode == 'p' else f'{place} “{quote}”'


def bind(obj, docs, trail, path='$'):
    if isinstance(obj, list):
        return [bind(v, docs, trail, path + f'[{i}]') for i,v in enumerate(obj)]
    if isinstance(obj, dict):
        return {k:bind(v, docs, trail, path + '.' + k) for k,v in obj.items()}
    if isinstance(obj, str):
        if '{{' in TOKEN.sub('', obj):
            raise ValueError(f'{path}: unrecognized placeholder {obj[:120]}')
        return TOKEN.sub(lambda m:resolve(m, docs, trail, path), obj)
    return obj


TYPES = dict(array=list, object=dict, string=str, integer=int, number=(int,float),
             boolean=bool, null=type(None), list=list, dict=dict, str=str)


def raw_quote_checks(obj, path='$'):
    """Never silently certify unbound literal quotes as checked by the tool."""
    if isinstance(obj, list):
        for i,x in enumerate(obj):
            yield from raw_quote_checks(x,path+f'[{i}]')
    if isinstance(obj,dict):
        for k,v in obj.items():
            dest = path+'.'+k
            if (isinstance(v,str) and v.strip() and
                re.search(r'(?:^|_)(?:quote|verbatim|exact_quote|quotation|原文|原文摘录|短引)$',k,re.I)
                    and not TOKEN.fullmatch(v.strip())):
                yield dest+' literal quote not bound, check manually or use {{q:D1.1}}'
            yield from raw_quote_checks(v,dest)


def compare(data, spec, path='$'):
    """Check compact template fields and a small, explicit JSON Schema subset."""
    warnings = []
    if isinstance(spec, list):
        if not isinstance(data, list):
            return [path + ' expected list?']
        if len(spec)==1:
            for i,v in enumerate(data):
                warnings.extend(compare(v, spec[0], path + f'[{i}]'))
        return warnings
    if isinstance(spec, str):
        t = spec.strip().lower().split(' of ')[0]
        if '|' in spec and isinstance(data, str):
            options = [v.strip() for v in spec.split('|')]
            if all(re.fullmatch(r'[\w-]+', v) for v in options) and data not in options:
                warnings.append(path + ' outside ' + spec)
        if t in TYPES and (not isinstance(data, TYPES[t]) or isinstance(data,bool) and t in ['number','integer']):
            warnings.append(path + ' expected ' + t)
        return warnings
    if not isinstance(spec, dict):
        return []
    schema_keys = {'type','enum','items','properties','required','additionalProperties',
                   'minItems','maxItems','minLength','maxLength','description','title',
                   'default','examples','format','pattern','minimum','maximum','$schema'}
    typed = (isinstance(spec.get('type'),str) and spec['type'] in TYPES and
             (spec.keys() <= schema_keys or 'properties' in spec))
    if typed:
        warnings.extend(compare(data,spec['type'],path))
    if isinstance(data,str):
        for k,cmp in [('minLength',int.__lt__), ('maxLength',int.__gt__)]:
            if isinstance(spec.get(k),int) and cmp(len(data),spec[k]):
                warnings.append(path+' violates '+k)
        pattern = spec.get('pattern')
        if isinstance(pattern,str):
            # Deliberately limited to small flat ID patterns; no untrusted rich regex.
            if (len(pattern)>120 or len(data)>200 or
                re.search(r'[()|\\]|\.\*|[+*?}].*[+*?{]',pattern)):
                warnings.append(path+' check pattern manually')
            else:
                try:
                    if not re.search(pattern,data):
                        warnings.append(path+' pattern mismatch')
                except re.error:
                    warnings.append(path+' invalid pattern')
    if isinstance(data,(int,float)) and not isinstance(data,bool):
        if isinstance(spec.get('minimum'),(int,float)) and data<spec['minimum']:
            warnings.append(path+' below minimum')
        if isinstance(spec.get('maximum'),(int,float)) and data>spec['maximum']:
            warnings.append(path+' above maximum')
    if typed and not spec.keys() <= schema_keys:
        warnings.append(path+' review schema '+str(sorted(spec.keys()-schema_keys)))
    for key in ['oneOf','anyOf','allOf','$ref','if','not','format','contains','uniqueItems']:
        if key in spec:
            warnings.append(path+' check '+key+' manually')
    if isinstance(spec.get('enum'),list) and data not in spec['enum']:
        warnings.append(path + ' outside enum')
    if isinstance(data, list) and 'items' in spec:
        warnings.extend(compare(data,[spec['items']],path))
    if isinstance(data, list) and isinstance(spec.get('minItems'),int) and len(data)<spec['minItems']:
        warnings.append(path + ' below minItems')
    if isinstance(data, list) and isinstance(spec.get('maxItems'),int) and len(data)>spec['maxItems']:
        warnings.append(path + ' above maxItems')
    if isinstance(data,dict):
        schema = typed or 'properties' in spec or isinstance(spec.get('required'),list)
        fields = spec.get('properties',{}) if schema else spec
        required = spec.get('required',[]) if schema else list(spec)
        if isinstance(required,list):
            for k in required:
                if isinstance(k,str) and k not in data:
                    warnings.append(path + ' missing ' + k)
        if isinstance(fields,dict):
            for k in sorted(fields.keys() & data.keys()):
                warnings.extend(compare(data[k], fields[k], path+'.'+k))
            if spec.get('additionalProperties') is False:
                for k in sorted(data.keys() - fields.keys()):
                    warnings.append(path+' extra '+k)
    return warnings


def finish(args):
    if not (args.work/'book.json').exists():
        preview=args.preview
        args.preview=False
        try:
            index(args)
        finally:
            args.preview=preview
    book = load(args.work / 'book.json')
    if inventory(args.input) != book['files'] or book['version'] != VERSION:
        raise ValueError('input/version changed; index again, re-check spans')
    raw = load(args.draft or args.work / 'draft.json')
    if not isinstance(raw, dict):
        raise ValueError('expected one result object')
    trail = []
    result = bind(raw, book['docs'], trail)
    notes = list(raw_quote_checks(raw))
    if 'case.json' in book['files']:
        case = load(args.input / 'case.json')
        if 'case_id' in case and ('case_id' not in result or case['case_id'] != result['case_id']):
            raise ValueError('case_id mismatch')
        spec = case.get('output_contract')
        if isinstance(spec,dict) and isinstance(spec.get('required_fields'),list):
            spec = dict(required=spec['required_fields'],properties=spec.get('properties',{}))
        if isinstance(spec, list) and all(isinstance(k,str) for k in spec):
            spec = {k:None for k in spec}
        notes += compare(result,spec)
    if not trail:
        notes.append('no markers, verify every citation manually')
    report = dict(version=VERSION, case_id=result.get('case_id'),
                  input_sha256=book['files'], markers=len(trail),
                  counts=dict(Counter(t['document'] for t in trail)),
                  checks=notes, anchors=trail)
    write(args.work / 'verify.json', report)
    if notes:
        print('Review manually:', json.dumps(notes[:18], ensure_ascii=False))
        if args.strict:
            raise ValueError('checks pending; result retained')
    target = args.output / 'result.json'
    write(target,json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n')
    if load(target) != result:
        raise ValueError('readback failed')
    if args.record:
        write(args.output / 'run.json', dict(version=VERSION,
              case_id=result.get('case_id'),sources=load(args.work/'map.json'),
              bindings=len(trail), warnings=notes, result_sha256=digest(target)))
    print(target.name,'read back OK,',len(trail),'bound locations,',len(notes),'advisories.')
    if args.preview:
        final=json.dumps(load(target),ensure_ascii=False,separators=(',',':'))
        print(final[:4800],'… read full result.json' if len(final)>4800 else '')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action', choices=['index','finish'])
    local = Path('input/case.json').exists() or not Path('/input').is_dir()
    ap.add_argument('-i','--input',type=Path,default='input' if local else '/input')
    ap.add_argument('-w','--work',type=Path,default='work' if local else '/app/work')
    ap.add_argument('-o','--output',type=Path,default='output' if local else '/app/output')
    ap.add_argument('--draft',type=Path)
    ap.add_argument('--ocr',metavar='LANG')
    ap.add_argument('--pdf',choices=['auto','flow','layout'],default='auto')
    ap.add_argument('--ocr-budget',type=int,default=4)
    ap.add_argument('--strict',action='store_true')
    ap.add_argument('--record',action='store_true')
    ap.add_argument('--preview',action='store_true')
    args = ap.parse_args()
    args.input, args.work, args.output = (x.resolve() for x in (args.input,args.work,args.output))
    if not args.input.is_dir():
        raise ValueError('need an input directory')
    for a,b in [(args.input,args.work),(args.input,args.output),(args.work,args.output)]:
        if a==b or a in b.parents or b in a.parents:
            raise ValueError('use three separate trees for input, work and output')
    (index if args.action=='index' else finish)(args)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(str(exc))
