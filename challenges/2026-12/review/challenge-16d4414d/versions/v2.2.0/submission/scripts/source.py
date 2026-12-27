"""Index source *locations*, not opinions. Python 3.9+; no network calls."""
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda: f.read(1 << 18), b''):
            h.update(b)
    return h.hexdigest()


def dump(path, obj):
    text = json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf8', dir=path.parent, delete=False) as f:
        f.write(text)
    Path(f.name).replace(path)


def load(path):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError(f'duplicate keys in {path.name}')
        return obj
    return json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique)


def strings(obj, ptr='', case=False):
    if isinstance(obj, dict):
        for key, val in obj.items():
            if case and not ptr and key in ('case_id', 'task', 'instructions', 'output_contract',
                                          'task_description', 'prompt', 'requirements', 'rubric'):
                continue
            yield from strings(val, ptr+'/'+key.replace('~', '~0').replace('/', '~1'), case)
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            yield from strings(item, f'{ptr}/{i}', case)
    elif isinstance(obj, (str, int, float)):
        yield '#'+ptr, str(obj)


def pdf(path, meta):
    # Check page count separately. Never collapse empty physical pages.
    expected = None
    if shutil.which('pdfinfo'):
        proc = subprocess.run(['pdfinfo', str(path)], capture_output=True, timeout=25)
        match = re.search(rb'(?m)^Pages:\s+(\d+)', proc.stdout)
        if match:
            expected = int(match[1])
    if shutil.which('pdftotext'):
        proc = subprocess.run(['pdftotext','-layout','-enc','UTF-8',str(path),'-'],
                              capture_output=True, timeout=90)
        if proc.returncode == 0:
            data = proc.stdout.decode('utf8').split('\f')
            if data and not data[-1].strip():
                data.pop()
            if data and (expected is None or len(data)==expected):
                meta['extractor'] = 'pdftotext -layout'
                return data
    try:
        import fitz
        with fitz.open(str(path)) as doc:
            meta['extractor'] = 'PyMuPDF'
            return [p.get_text('text', sort=True) for p in doc]
    except ImportError:
        try:
            from pypdf import PdfReader
        except ImportError:
            raise RuntimeError('need usable pdftotext, PyMuPDF or pypdf')
        meta['extractor'] = 'pypdf'
        return [p.extract_text() or '' for p in PdfReader(str(path)).pages]


def fragments(path, meta):
    ext = path.suffix.lower()
    if ext == '.pdf':
        pages = pdf(path, meta)
        meta['pages'] = len(pages)
        for n, text in enumerate(pages, 1):
            if len(re.sub(r'\s','',text)) < 36 or '\ufffd' in text or '(cid:' in text:
                meta['limits'].append(f'p{n}: sparse or damaged text, inspect image')
            yield f'p{n}', text
    elif ext == '.docx':
        with zipfile.ZipFile(path) as z:
            if z.getinfo('word/document.xml').file_size > 80_000_000:
                raise ValueError('document.xml too large')
            root = ET.fromstring(z.read('word/document.xml'))
        w = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        meta['extractor'] = 'word/document.xml body paragraphs including table cells; inspect graphics separately'
        for n, p in enumerate(root.iter(w+'p'), 1):
            yield f'para{n}', ''.join(t.text or '' for t in p.iter(w+'t'))
    elif ext == '.json':
        yield from strings(load(path), case=path.name=='case.json')
    elif ext in ('.txt','.md','.tex','.csv','.tsv','.jsonl','.rst','.text','.xml','.html','.log'):
        text = path.read_text(encoding='utf-8-sig')
        if '\0' in text:
            raise ValueError('binary or non-UTF8 source')
        yield '', text
    else:
        raise NotImplementedError('separate visual or format inspection required')


HEADING = re.compile(r'^(?:#{1,6} |(?:\d+(?:\.\d+)*[.、]?\s+)?(?:abstract|background|introduction|purpose|aims?|results?|discussion|methods?|materials|conclusions?|limitations?|references|appendix|fig(?:ure)?\.? ?\d|table ?\d)\b|摘要|方法|结果|讨论|结论|引言|局限|图\d|表\d)', re.I)


MARKER = re.compile(
    r'(?P<name>\bfig(?:ure)?\.?|图|\btable|表|\beq(?:uation)?\.?|式|\bsection|章节)'
    r'\s*[（(]?\s*(?P<num>[sS]?\d+(?:\.\d+)*[a-zA-Z]?)(?![\da-zA-Z])'
    r'|[\[［]\s*(?P<cite>\d{1,4})\s*[\]］]',re.I)


def cross_links(rows):
    """Join explicit labels to their other occurrences. Same label may have multiple owners."""
    hits={}
    for number,row in enumerate(rows,1):
        for m in MARKER.finditer(row[4]):
            if m['cite']:
                key='['+m['cite']+']'
            else:
                name=m['name'].lower()
                kind=('Fig' if name.startswith(('fig','图')) else 'Table' if name.startswith(('tab','表'))
                      else 'Eq' if name.startswith(('eq','式')) else 'Section')
                key=kind+' '+m['num'].upper()
            hits.setdefault(key,{})[number]=None
    for key,ids in hits.items():
        if len(ids)>1:
            yield key+'  '+' '.join('@'+str(n) for n in ids)


def index(root, work):
    docs, rows, hints = [], [], []
    for path in sorted(root.rglob('*')):
        if path.is_dir() or path == root/'task.md':
            continue
        rel = path.relative_to(root).as_posix()
        meta = {'file':rel, 'limits':[], 'first':len(rows)+1}
        docs.append(meta)
        try:
            if path.is_symlink() or root not in path.resolve().parents:
                raise ValueError('linked file skipped')
            meta['sha256'] = sha(path)
            label = ''
            for unit, text in fragments(path,meta):
                for n, line in enumerate(text.splitlines(), 1):
                    if not line.strip():
                        continue
                    if (HEADING.match(line.strip()) or unit.rsplit('/',1)[-1].lower() in
                            ('part','section','section_title','heading','title','section_id')) and len(line.strip()) <= 120:
                        label = line.strip()
                        hints.append(f'@{len(rows)+1} {label}')
                    for k in range(0,len(line),1000):
                        piece = line[k:k+1000]
                        if not piece.strip():
                            continue
                        rows.append([len(docs)-1,unit,n,k+1,piece,label])
            meta['state'] = 'indexed' if len(rows)>=meta['first'] else 'no_text'
            if meta['state']=='no_text' and path==root/'case.json':
                meta['state']='metadata_only'
        except NotImplementedError as e:
            meta.update(state='unsupported',error=str(e))
        except Exception as e:
            meta.update(state='error',error=type(e).__name__+': '+str(e)[:200])
        meta['last'] = len(rows)
        if meta['last']<meta['first']:
            meta['first']=meta['last']=None
    case = load(root/'case.json')
    book = dict(case_id=case.get('case_id'),documents=docs,rows=rows,
                task_hash=sha(root/'task.md') if (root/'task.md').is_file() else None)
    dump(work/'index.json', book)
    dump(work/'sources.json', docs)
    with (work/'lines.txt').open('w',encoding='utf8') as f:
        prev = None
        for i, (d,u,n,c,text,_) in enumerate(rows,1):
            if (d,u)!=prev:
                print('---',docs[d]['file'],u,file=f)
                if u.startswith('p') and u[1:].isdigit():
                    hints.append(f'@{i} {docs[d]["file"]} {u}')
                prev=(d,u)
            print(f'@{i} {text.strip()}',file=f)
    hints.sort(key=lambda line:int(line.split()[0][1:]))
    (work/'outline.txt').write_text('\n'.join(hints)+'\n',encoding='utf8')
    (work/'links.txt').write_text(''.join(h+'\n' for h in cross_links(rows)),encoding='utf8')
    for d in docs:
        print(d['file'],d['state'],d['first'],d['last'],str(d.get('limits',[])[:5]),d.get('error',''))
    print('Total indexed lines:',len(rows),'. Read',work/'lines.txt','and',work/'outline.txt')
    return book


def norm(s):
    return ' '.join(s.split())


def resolve(book, token):
    """@42, @42-44 or @42-44|verbatim part. Reject ambiguous partial spans."""
    m = re.fullmatch(r'@(\d+)(?:-@?(\d+))?(?:\|(.+))?',token,re.S)
    if not m:
        raise ValueError(f'bad reference {token[:50]!r}')
    start, end = int(m[1]),int(m[2] or m[1])
    if not (1<=start<=end<=len(book['rows'])):
        raise ValueError('out of range '+token[:50])
    part = book['rows'][start-1:end]
    d,u,n,c,_,_=part[0]
    if any(row[:2]!=[d,u] for row in part):
        raise ValueError('split across files/pages/JSON fields/paragraphs '+token[:50])
    text = ''
    spans=[]
    for j,row in enumerate(part):
        if j and row[2]!=part[j-1][2]:
            text+='\n'
        spans.append((len(text),len(text)+len(row[4])))
        text+=row[4]
    source = text.strip()
    if m[3]:
        pattern=r'\s+'.join(re.escape(x) for x in m[3].split())
        hits=list(re.finditer(pattern,text))
        if not pattern or len(hits)!=1:
            raise ValueError('missing or ambiguous clip '+token[:95])
        source=hits[0].group()
        part=[r for r,(a,b) in zip(part,spans) if a<hits[0].end() and b>hits[0].start()]
        d,u,n,c,_,_=part[0]
    loc = ' '.join(x for x in [book['documents'][d]['file'],u,f'L{n}'+(f'-{part[-1][2]}' if part[-1][2]!=n else '')] if x)
    if c!=1 or len(part[0][4])==1000:
        loc+=f' col{c}-{part[-1][3]+len(part[-1][4])-1}'
    return {'location':loc, 'quote':source}
