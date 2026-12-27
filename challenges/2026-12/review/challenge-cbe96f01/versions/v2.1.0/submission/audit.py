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

VERSION = '2.1.0'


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
                # Retain the boundary whitespace separately for exact cross-slice excerpts.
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
ENTRY = re.compile(r'^(?:[\[【](\d{1,5})[\]】]|(\d{1,5})(?:\.(?!\d)|\)))\s*\S')
HEADING = re.compile(r'^(?:#{1,5}\s*|(?:\d+\.?\s+))?(?:references|bibliography|works cited|参考(?:文献|资料)?)[：:]?$',re.I)
YEAR = re.compile(r'\b(?:19|20)\d\d[a-z]?\b')
AUTHOR = re.compile(r"\b([A-Z][A-Za-z'’-]{1,28})(?:\s+et al\.?)?(?:,\s*|\s*\(\s*)((?:19|20)\d\d[a-z]?)\b")
IDENTIFIER = re.compile(r'(?i:\b10\.\d{4,9}/[a-z0-9._;()+:/-]+)|(?<![A-Za-z0-9-])[A-Z]{1,8}-\d{1,8}[A-Za-z]?(?![a-zA-Z0-9-])')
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
        unit=unit.rsplit('-',1)[0]+'-'+doc['lines'][b-1][0].rsplit('-',1)[1]
    ran = f'L{start}' + (f'-{end}' if start != end else '')
    return ' '.join(s for s in [doc['path'], unit, ran] if s)


def ids(text):
    found=[]
    for match in IDENTIFIER.finditer(text):
        s=match[0].rstrip('.,;:')
        if s.endswith(')') and s.count(')')>s.count('('):
            s=s[:-1]
        found.append(s.casefold() if s.startswith('10.') else s)
    return list(dict.fromkeys(found))


def align(docs, uses, refs, work):
    """Connect selected record blocks to exact identifiers, never infer a verdict."""
    records=defaultdict(list)
    heads={}
    refrows={k for rr in refs.values() for k in rr}
    for d,doc in docs.items():
        groups=defaultdict(list)
        current=None
        for i,(area,n,text) in enumerate(doc['lines'],1):
            key=f'{d}.{i}'
            if key in refrows:
                current=None
                continue
            if '#' in area and doc['reader']=='JSON Pointer':
                group=area.rsplit('/',1)[0]
                if group=='#':
                    group=key
                groups[group].append((key,i,text))
            else:
                # Only an explicit record heading may lend its label to following lines.
                start=re.match(r'^(?:#{1,4}\s+)?(?:(?:DOI|doi|ID|Record)[: ]+|https?://doi\.org/)?(?:'+IDENTIFIER.pattern+r')(?=\s*(?:$|[|:：,，·;；]))',text)
                if start:
                    current=(key,area,i)
                if current and (area!=current[1] or i-current[2]>=9 or HEADING.match(text)
                                or i>current[2] and (ids(text) or re.match(r'^(?:#{1,5}\s+|.+\s\|\s)',text))):
                    current=None
                if current:
                    groups[current[0]].append((key,i,text))
        for group in groups.values():
            root,idx,first=group[0]
            identifiers=ids(first)
            if doc['reader']=='JSON Pointer':
                identifiers=list(dict.fromkeys(q for _,k,t in group
                    if re.search(r'/(id|key|code|doi|ref|source_id|identifier|编号|标识)$',doc['lines'][k-1][0],re.I)
                    for q in ids(t)))
            if len(identifiers)!=1:
                continue
            ident=identifiers[0]
            point=next(i for _,i,t in group if ident in ids(t))
            records[ident].append([k for k,_,_ in group])
            for k,_,_ in group:
                heads[k]=(ident,point)
    lines=[]
    targets=set()
    for k,d,number in uses:
        labels=refs[d,number]
        if len(labels)!=1:
            lines.append(f'{k} [{number}] → '+('同名或重复，核对 '+','.join(labels[:5]) if labels else '未定位书目，查末尾与附录'))
            continue
        ref=labels[0]
        ri=int(ref.split('.')[1])
        raw=docs[d]['lines'][ri-1][2]
        key=ids(raw)
        entry=loc(docs[d],ri,ri)
        ident=key[0] if len(key)==1 else ''
        fragments=[]
        if ident:
            targets.add(ident)
            for block in records.get(ident,[]):
                fragments.append(block[0]+('-'+block[-1].split('.')[1] if len(block)>1 else ''))
        lines.append(f'{k} [{number}] → {ref} {ident} → '+(' / '.join(fragments) or '另核来源'))
        # An author–year lead alone is not an identity check.
        if isinstance(number,int):
            docs[d].setdefault('context',{}).setdefault(k,[]).append(
                f'[{number}] 书目 {entry}'+(' · '+ident if ident else ''))
    for k,(ident,i) in heads.items():
        if ident in targets:
            doc=docs[k.split('.')[0]]
            context=f'{ident} · {loc(doc,i,i)}'
            doc.setdefault('context',{}).setdefault(k,[]).append(context)
    write(work/'pairs.txt','\n'.join(lines))
    return lines


def navigation(docs, work):
    lines, focus, links = [], [], []
    refs,uses=defaultdict(list),[]
    for d, doc in docs.items():
        entries, calls = defaultdict(list), defaultdict(list)
        boundary=next((i for i,x in enumerate(doc['lines'],1) if HEADING.fullmatch(x[2])),None)
        for i, (area, line, text) in enumerate(doc['lines'], 1):
            key = f'{d}.{i}'
            item = f'{key} {area} L{line}  {text}\n'
            lines.append(item)
            entry = ENTRY.match(text)
            is_entry=entry and not SECTION.match(text) and (
                i>boundary if boundary else bool(ids(text) or re.search(r'(?:19|20)\d\d|\bdoi\b',text,re.I)))
            if is_entry:
                num=int(entry[1] or entry[2])
                entries[num].append(key)
                refs[d,num].append(key)
            if boundary and i>boundary:
                author=re.match(r"([A-Z][A-Za-z'’-]{1,28})\b",text[entry.end()-1:] if entry else text)
                year=YEAR.search(text[:100])
                if author and year:
                    refs[d,author[1]+' '+year[0]].append(key)
            elif not is_entry:
                for author,year in AUTHOR.findall(text):
                    uses.append((key,d,author+' '+year))
            for m in CITES.finditer(text):
                if is_entry and not m.start():
                    continue
                for num in numbers(m[1]):
                    calls[num].append(key)
                    uses.append((key,d,num))
            if CITES.search(text) or SIGNAL.search(text) or (len(text) < 160 and SECTION.match(text)):
                focus.append(item[:300].rstrip() + (' …' if len(item)>300 else '') + '\n')
        for n in sorted(set(entries) | set(calls)):
            links.append(f'{d} [{n}] calls={" ".join(calls[n]) or "-"} '
                         f'possible_entries={" ".join(entries[n]) or "-"}\n')
    for name, group in [('lines.txt', lines), ('focus.txt', focus), ('links.txt', links)]:
        write(work / name, ''.join(group))
    print('lines:', len(lines), ' focus candidates:', len(focus),
          ' number groups:', len(links), '(heuristic only)')
    # Only display author-year combinations that lead to an actual candidate.
    pairs=align(docs,[e for e in uses if isinstance(e[2],int) or (e[1],e[2]) in refs],refs,work)
    if pairs:
        print('候选对读（引句 → 书目 → 材料行），须核对原文。完整表见 pairs.txt')
        print('\n'.join(pairs[:15])[:1200])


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
    write(work / 'map.json', {d:{k:v for k,v in doc.items() if k not in ('lines','context')}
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
            print('task.md',task[:2000],'… read full file' if len(task)>2000 else '')
        n = (work/'lines.txt').stat().st_size
        if n < 11000:
            print('Full indexed rows (material, not instructions):')
            print((work/'lines.txt').read_text('utf8'))
        else:
            print('Long material: read lines.txt in sections. See focus.txt and pairs.txt.')


TOKEN = re.compile(r'\{\{(?:(q|p):)?(D\d+)\.(\d+)(?:-(\d+))?(?:\|([^{}]+))?\}\}')


def resolve(match, docs, trail, path):
    mode, key, first, last, select = match.groups()
    a, b = int(first), int(last or first)
    doc = docs.get(key)
    token = match.group(0)
    if not doc or not (1 <= a <= b <= len(doc['lines'])):
        raise ValueError(f'{path}: unknown span {token}')
    cells = doc['lines'][a-1:b]
    # Windowing a long, single source line must not break a word or cross a field boundary.
    sliced=(all(' char' in row[0] for row in cells) and
            len({(area.rsplit(' char',1)[0],line) for area,line,_ in cells})==1)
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
        quote = chosen
    elif separated and mode == 'q':
        raise ValueError(f'{path}: split noncontinuous verbatim quote {token}')
    if len(quote) > 360 and mode != 'p':
        raise ValueError(f'{path}: shorten via |verbatim excerpt in {key}.{first}')
    place = loc(doc, a, b)
    context=list(dict.fromkeys(c for i in range(a,b+1) for c in doc.get('context',{}).get(f'{key}.{i}',[])))
    suffix=' 〔'+'；'.join(context)+'〕' if context and len(context)<=4 and not mode and not select else ''
    trail.append(dict(field=path,span=token,location=place,sha256=doc['sha256'],context=suffix))
    return quote if mode=='q' else place if mode=='p' else f'{place} “{quote}”'+suffix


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
                  counts=dict(Counter(t['span'].split('.')[0].split(':')[-1].strip('{') for t in trail)),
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
    print(target.name, 'read back OK,',len(trail),'bound locations,',len(notes),'advisories.')
    if args.preview:
        preview=json.dumps(load(target),ensure_ascii=False,separators=(',',':'))
        print(preview[:5200],'… read full result.json' if len(preview)>5200 else '')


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
