"""Deterministic local search, independently rebuildable from the archived files."""
from collections import defaultdict
from difflib import unified_diff
import re
import shutil
import subprocess
from vault import hashfile, inside, norm, require

LIMIT = 8 * 1024 * 1024


def extract(p):
    """Return physical lines. No interpolation of unobserved content."""
    if not p.stat().st_size:
        return [], 'empty'
    with p.open('rb') as f:
        head = f.read(8192)
    if head.startswith(b'%PDF-'):
        tool = shutil.which('pdftotext')
        if not tool:
            return [], 'pdftotext unavailable'
        try:
            proc = subprocess.run([tool, '-layout', '-enc', 'UTF-8', str(p.resolve()), '-'],
                                  capture_output=True, timeout=35, check=True)
            if len(proc.stdout)>LIMIT:
                return [], 'extracted text over 8 MiB'
            pages = proc.stdout.decode('utf8').split('\f')
            method = 'pdftotext -layout'
        except (subprocess.SubprocessError, OSError, UnicodeError) as e:
            return [], 'PDF extraction failed: '+str(type(e).__name__)
    else:
        if p.stat().st_size>LIMIT:
            return [], 'over 8 MiB, hash only'
        if b'\0' in head and not head.startswith((b'\xff\xfe', b'\xfe\xff')):
            return [], 'binary, hash only'
        try:
            enc = 'utf-16' if head.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
            pages = [p.read_bytes().decode(enc)]
            method = enc
        except UnicodeError:
            return [], 'undecoded, hash only'
    lines = [dict(page=i, line=j, text=s) for i,page in enumerate(pages,1)
             for j,s in enumerate(page.splitlines(),1) if s.strip()]
    return lines, method if lines else 'no readable text'


def build_index(root, catalog):
    objects = {}
    for h, dest in catalog['objects'].items():
        p = inside(root,dest)
        require(hashfile(p)==h, 'payload drift: '+dest)
        lines, method = extract(p)
        objects[h] = dict(target=dest, method=method, lines=lines)
    return dict(schema=1, records=catalog['records'], objects=objects)


def terms(value):
    return re.findall(r'[a-z0-9]+|[\u4e00-\u9fff]', norm(value))


def locate(text, term):
    """Keep reference text verbatim, even under compatibility folding."""
    folded = norm(text)
    i = folded.find(term)
    if i < 0:
        return None
    if len(text)<=240:
        return text
    if len(folded)!=len(text):
        for start in range(0,len(text),180):
            piece = text[max(0,start-45):start+205+len(term)]
            if term in norm(piece):
                return piece
        return text
    return text[max(0,i-95):i+len(term)+125]


def query(index, q, before=False):
    """Search every record. Match terms literally across fields. Group hits by document."""
    mode = q.get('mode','any')
    scope = q.get('scope','all')
    require(mode in ['any','all'] and scope in ['all','text','metadata','alias','path'], q)
    raw = q.get('terms') or [q.get('query','')]
    require(isinstance(raw,list) and all(isinstance(t,str) and t.strip() for t in raw), q)
    ts = list(dict.fromkeys(norm(t.strip()) for t in raw))
    matches = []
    for r in index['records']:
        if not r['sha256'] or r['role']=='control':
            continue
        if r['role']=='administrative' and 'administrative' not in (q.get('roles') or []):
            continue
        if before and r.get('recovered_from'):
            continue
        if q.get('roles') and r['role'] not in q['roles']:
            continue
        if q.get('documents') and r['doc_id'] not in q['documents']:
            continue
        if any(r['fields'].get(k)!=v for k,v in q.get('where',{}).items()):
            continue
        obj = index['objects'][r['sha256']]
        pieces = [('path',r['path'],{}), ('alias', r['id'], {}), ('alias',r['doc_id'],{})]
        pieces.extend(('alias',a,{}) for a in r['aliases'])
        pieces.extend(('metadata',str(v),{'field':k,'source':r['field_sources'][k]})
                      for k,v in r['fields'].items() if v is not None)
        pieces.extend(('text',line['text'],{'page':line['page'],'line':line['line']})
                      for line in obj['lines'])
        evidence = {}
        for kind,text,where in pieces:
            if before and kind!='path':
                continue
            if not before and scope!='all' and scope!=kind:
                continue
            for term in ts:
                snippet = locate(text,term)
                if snippet is None:
                    continue
                if term not in evidence or (kind=='text' and evidence[term]['kind']!='text'):
                    evidence[term] = dict(term=term,kind=kind,quote=snippet,**where)
        if evidence and (mode=='any' or len(evidence)==len(ts)):
            matches.append(dict(id=r['id'],doc_id=r['doc_id'],role=r['role'],source=r.get('recovered_from',r['path']),registered=r['path'],
                                target=r['target'],sha256=r['sha256'],coverage=len(evidence),
                                evidence=list(evidence.values())))
    matches.sort(key=lambda x:(-x['coverage'], x['id']))
    return dict(records=len(matches),documents=sorted({r['doc_id'] for r in matches}),
                contents=len({r['sha256'] for r in matches}),hits=matches)


def run_queries(index, qs):
    rows = []
    for i,q in enumerate(qs,1):
        if isinstance(q,str):
            q = dict(query=q)
        a,b = query(index,q,True),query(index,q)
        rows.append(dict(id=q.get('id',str(i)),request=q,
                         path_baseline=a['documents'],**b,
                         status='candidates' if b['records'] else 'no_match'))
    require(len({str(row['id']) for row in rows})==len(rows),'duplicate search id')
    return rows


def citation(index, c):
    """Bind one contiguous quote to a real page and line. Never search a guessed location."""
    rows = [r for r in index['records'] if
            (r['id']==c.get('id') if 'id' in c else r['path']==c.get('path'))]
    require(len(rows)==1 and rows[0]['sha256'], 'unknown or unbound source '+str(c))
    r = rows[0]
    h = r['sha256']
    page,line,quote = c.get('page',1),c.get('line'),c.get('quote')
    require(isinstance(quote,str) and quote.strip(), 'empty quote')
    require(any(x['page']==page and x['line']==line and quote in x['text']
                for x in index['objects'][h]['lines']), 'quote mismatch '+str(c))
    if 'sha256' in c:
        require(c['sha256']==h,'wrong quoted object')
    return dict(id=r['id'], doc_id=r['doc_id'], role=r['role'], path=r.get('recovered_from',r['path']),target=r['target'],
                sha256=h, page=page,line=line,quote=quote)


def lineage(edges, index):
    byid = {r['id']:r for r in index['records']}
    graph = defaultdict(list)
    rows = []
    for edge in edges:
        parent,child = edge['from'], edge['to']
        a,b = byid.get(parent),byid.get(child)
        scope = edge.get('scope')
        why = edge.get('source')
        row = dict(edge, status='review', basis='explicit assertion', delta=None)
        rows.append(row)
        if isinstance(why,dict):
            try:
                row['verified_quote'] = citation(index,why)
            except ValueError as exc:
                row['reason'] = str(exc)
                continue
        elif isinstance(why,str) and re.fullmatch(r'.+#L[0-9]+',why):
            path,lineno = why.rsplit('#L',1)
            try:
                row['verified_quote'] = citation(index,dict(path=path,line=int(lineno),quote=edge.get('quote')))
            except ValueError as exc:
                row['reason'] = str(exc)
                continue
        else:
            row['reason'] = 'need a verifiable source line and exact quote'
            continue
        if not why or scope not in ['administrative','content','publication','attachment']:
            row['reason'] = 'missing source or unspecified relation scope'
        elif not a or not b or not a['sha256'] or not b['sha256']:
            row['reason'] = 'unverified endpoint'
        elif parent == child:
            row['reason'] = 'self edge'
        elif a['sha256']==b['sha256'] and scope in ('content','publication'):
            row['reason'] = 'identical local bytes cannot demonstrate a changed edition'
        elif scope in ('content','publication') and a['doc_id']!=b['doc_id']:
            row['reason'] = 'document identity conflict'
        else:
            row.update(status='documented',same_bytes=a['sha256']==b['sha256'],
                       before=a['sha256'],after=b['sha256'])
            if scope!='attachment':
                graph[parent].append(child)
            old,new = [index['objects'][r['sha256']]['lines'] for r in (a,b)]
            if row['same_bytes']:
                row['delta'] = {'bytes':'unchanged'}
            elif old and new and len(old)+len(new)<10000:
                # Compare extracted text only. The source order is established by the note.
                diff = unified_diff([t['text'] for t in old],[t['text'] for t in new],
                                    parent,child,lineterm='',n=1)
                lines = [line[:300] for _,line in zip(range(25),diff)]
                row['delta'] = dict(type='nonblank extracted lines', sample=lines[:24],
                                    truncated=len(lines)>24 or any(len(s)>=300 for s in lines))
            else:
                row['delta'] = {'bytes':'changed','text':'unavailable or too many lines'}
    for row in rows:
        if row['status']!='documented' or row['scope']=='attachment':
            continue
        seen, todo = set(), [row['to']]
        while todo:
            u = todo.pop()
            if u not in seen:
                seen.add(u)
                todo.extend(graph[u])
        if row['from'] in seen:
            row.update(status='review',reason='version cycle')
        elif len(set(graph[row['from']]))>1:
            row['branch'] = 'multiple successors; no unique latest assumed'
    return rows


def suggestions(index):
    """No directed inference. Candidate pairs only and an explicit search budget."""
    subjects = [(h, obj) for h,obj in index['objects'].items() if obj['lines']]
    if len(subjects)>80:
        return dict(status='skipped >80 text objects',pairs=[])
    def shingles(lines):
        text = ' '.join(line['text'] for line in lines)[:40000]
        t = terms(text)
        return set(zip(t,t[1:],t[2:]))
    sets = [(h,shingles(obj['lines'])) for h,obj in subjects]
    pairs = []
    for i,(a,x) in enumerate(sets):
        for b,y in sets[:i]:
            if min(len(x),len(y))<5:
                continue
            similarity = len(x&y)/len(x|y)
            if similarity>=.45:
                pairs.append(dict(left=b,right=a,trigram_jaccard=round(similarity,4)))
    return dict(status='candidates only; compare source evidence',pairs=pairs)
