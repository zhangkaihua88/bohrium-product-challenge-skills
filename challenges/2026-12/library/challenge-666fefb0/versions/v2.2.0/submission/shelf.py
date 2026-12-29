"""Read a portable shelf, search, rebuild its index, or recover original paths."""
import json
import os
import re
import shutil
import sys
import tempfile
import unicodedata
from collections import defaultdict
from pathlib import Path, PurePosixPath
from inspect_files import digest, extract, i_doi

def check(ok,why):
    if not ok:
        raise ValueError(why)

def encoded(data,pretty=False):
    return (json.dumps(data,ensure_ascii=False,indent=2 if pretty else None,sort_keys=True,allow_nan=False)+'\n').encode()

def replace(p,data):
    if isinstance(data,str):
        data = data.encode()
    if p.is_file() and not p.is_symlink() and p.read_bytes()==data:
        return
    fd,name = tempfile.mkstemp(dir=p.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(data)
        os.replace(name,p)
    finally:
        Path(name).unlink(missing_ok=True)

def load(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))

def child(root,name):
    """Treat catalog entries as untrusted relative POSIX paths."""
    check(isinstance(name,str) and name and '\\' not in name and ':' not in name,
          'unsafe path '+repr(name))
    pp = PurePosixPath(name)
    check(not pp.is_absolute() and '..' not in pp.parts and name==pp.as_posix() and name!='.', 'unsafe path '+name)
    p = root
    for part in pp.parts:
        p = p/part
        check(not p.is_symlink() and not getattr(p,'is_junction',lambda:False)(), 'link '+name)
    check(root.resolve() in p.resolve().parents,'outside root '+name)
    return p

def transfer(src,dst,sha):
    check(src.is_file() and digest(src)==sha,'source hash mismatch '+src.name)
    dst.parent.mkdir(parents=True,exist_ok=True)
    action = 'reused'
    if dst.exists():
        check(dst.is_file() and digest(dst)==sha,'occupied or changed '+dst.name)
    else:
        # Exclusive create. Never overwrite an interrupted, unrelated or edited copy.
        with dst.open('xb') as f, src.open('rb') as g:
            shutil.copyfileobj(g,f)
        action = 'copied'
    check(digest(dst)==sha,'copy hash mismatch '+dst.name)
    return action

def restore(out,rows,dst):
    check(out.resolve()!=dst.resolve() and out.resolve() not in dst.resolve().parents and
          dst.resolve() not in out.resolve().parents,'restore outside shelf')
    dst.mkdir(parents=True,exist_ok=True)
    report = []
    seen = {}
    for r in rows:
        if r['path'] in seen:
            previous=seen[r['path']]
            check(previous['expected']==r['sha256'] and previous['from']==r['target'],'inconsistent aliases')
            previous['registrations'].append(r['id'])
            continue
        step = {'id':r['id'],'registrations':[r['id']],'from':r['target'],'to':r['path'],'expected':r['sha256']}
        if r['target']:
            try:
                target = child(dst,r['path'])
                step['action'] = transfer(child(out,r['target']),target,r['sha256'])
                step['sha256'] = digest(target)
            except (OSError,ValueError) as e:
                step.update(action='blocked',reason=str(e))
        else:
            step.update(action='unavailable',reason=r['issues'])
        report.append(step)
        seen[r['path']]=step
    result=summary(report)
    result['registrations']=len(rows)
    result['original_paths']=len(seen)
    return result

def summary(report):
    return dict(items=report,copied=sum(r['action']=='copied' for r in report),
                reused=sum(r['action']=='reused' for r in report),matched=sum(bool(r.get('sha256')) and r['expected']==r['sha256'] for r in report),
                unavailable=sum(r['action']=='unavailable' for r in report),
                failed=sum(r['action']=='blocked' for r in report))

def verify(out,rows):
    report = []
    for r in rows:
        step = {'id':r['id'],'path':r['target'],'expected':r['sha256']}
        if not r['target']:
            step.update(action='unavailable',reason=r['issues'])
        else:
            try:
                sha = digest(child(out,r['target']))
                check(sha==r['sha256'],'hash mismatch')
                step.update(action='verified',sha256=sha)
            except (OSError,ValueError) as e:
                step.update(action='blocked',reason=str(e))
        report.append(step)
    return summary(report)

def norm(x):
    return ' '.join(unicodedata.normalize('NFKC',str(x)).casefold().split())

def grams(s):
    return {s[i:i+2] for i in range(len(s)-1)}

def make_index(out,rows):
    report = verify(out,rows)
    check(not report['failed'],'edited or missing archived file, check verify')
    body, cards, warnings = {}, [], {}
    posting = defaultdict(list)
    for i,r in enumerate(rows):
        fields = {k:r[k] for k in ('id','path','target','title','author','journal','year','doi','version',
                                    'tags','primary','kind','aliases','sha256','state','canonical_id')}
        fields = {k:v if isinstance(v,list) else [v] for k,v in fields.items() if v is not None}
        if r.get('parent_id'):fields['parent_id']=[r['parent_id']]
        if r.get('source_id') and r['source_id']!=r['id']:
            fields['id'].append(r['source_id'])
        target = r['target']
        if target and target not in body:
            try:
                lines,_,issues = extract(child(out,target))
                body[target] = lines
                if issues:
                    warnings[target] = issues
            except Exception as e:
                body[target] = []
                warnings[target] = [type(e).__name__]
        cards.append(fields)
        parts = [norm(t) for values in fields.values() for t in values]
        parts.extend(norm(t) for loc,t in body.get(target,[]))
        for token in grams('\n'.join(parts)):
            if '\n' not in token:
                posting[token].append(i)
    return {'cards':cards,'body':body,'warnings':warnings,'postings':dict(posting)}

def lookup(index,terms):
    """AND terms, quoted by the shell. Verify literal hits after bigram filtering."""
    ids = set(range(len(index['cards'])))
    parsed = []
    for term in terms:
        key,_,value = str(term).partition(':')
        key = {'parent':'parent_id','tag':'tags','alias':'aliases','type':'kind'}.get(key,key)
        if not _ or key not in ('tags','id','aliases','title','author','year','doi','version','path',
                                 'primary','target','journal','kind','sha256','state','canonical_id','parent_id','text'):
            key,value = '',str(term)
        value = norm(i_doi(value) or value) if key=='doi' else norm(value)
        check(value,'empty query term')
        parsed.append((key,value))
        for t in grams(value):
            ids.intersection_update(index['postings'].get(t,[]))
    matches = []
    for i in sorted(ids):
        fields = index['cards'][i]
        target = fields.get('target',[None])[0]
        evidence = []
        for key,value in parsed:
            pairs = ((k,str(v)) for k,vs in fields.items() if not key or key==k for v in vs)
            match = next(((k,s) for k,s in pairs if
                          (value==norm(s) if key in ('tags','id','aliases','doi','year','canonical_id','parent_id') else value in norm(s))),None)
            if not match and key in ('','text'):
                match = next(((loc,s) for loc,s in index['body'].get(target,[]) if value in norm(s)),None)
            if not match:
                break
            k,s = match
            pos = max(0,norm(s).find(value)-50)
            evidence.append({'term':value,'loc':k,'quote':s[pos:pos+max(150,len(value)+90)]})
        else:
            matches.append({'id':fields['id'][0],'path':fields['path'][0],'canonical_id':fields['canonical_id'][0],
                            'target':target,'state':fields['state'][0],'evidence':evidence})
    return matches

def migrate(out,rows,dst):
    """Recreate the organized shelf with its own controls in a separate directory."""
    check(out.resolve()!=dst.resolve() and out.resolve() not in dst.resolve().parents and
          dst.resolve() not in out.resolve().parents,'use a separate migration root')
    meta = load(child(out,'run.json'))
    check(meta.get('phase')=='ready','unfinished run')
    approved = {'catalog.json','inventory.json','relations.json','changes.jsonl','index.json','catalog.tsv',
                'verify.json','recovery.json','lookups.json','shelf.py','inspect_files.py','plan.json'}
    if 'index.html' in meta['files']:approved.add('index.html')
    check(set(meta['files'])==approved,'unknown control set')
    copies = dict(meta['files'])
    for r in rows:
        if r['target']:
            check(r['target'].startswith('library/'),'untrusted archive path')
            copies[r['target']] = r['sha256']
    for name in ('run.json','result.json'):
        copies[name] = digest(child(out,name))
    for name,sha in copies.items():
        check(digest(child(out,name))==sha,'source changed '+name)
        target = child(dst,name)
        check(not target.exists() or target.is_file() and digest(target)==sha,'destination changed '+name)
    changes = []
    for name,sha in copies.items():
        action = transfer(child(out,name),child(dst,name),sha)
        changes.append(dict(path=name,sha256=sha,action=action))
    report = verify(dst,load(child(dst,'catalog.json')))
    return {'files':changes,'failed':report['failed'],'matched':report['matched'],
            'unavailable':report['unavailable'],'scope':'shelf controls, result.json and archived materials'}

def delta(before,after):
    """Compare two preserved catalogs by registration, refusing a mismatched shelf."""
    def read_set(root):
        records=load(child(root,'catalog.json'))
        check(not verify(root,records)['failed'],'changed files in '+root.name)
        return {r['id']:r for r in records}
    a,b=read_set(before),read_set(after)
    changes=[]
    for key in sorted(a.keys() | b.keys()):
        left,right=a.get(key),b.get(key)
        labels=[]
        if not left or not right:
            labels.append('added' if right else 'removed_from_register')
        else:
            labels=[field for field in ('path','sha256','mode','target','aliases','tags','kind','state','canonical_id','title',
                                         'author','year','journal','doi','version','parent_id') if left.get(field)!=right.get(field)]
        if labels:
            changes.append({'id':key,'changed':labels,'before':left,'after':right})
    return {'before_count':len(a),'after_count':len(b),'changed_count':len(changes),'changes':changes}

def main(cmd,folder,*args):
    out = Path(folder).resolve()
    rows = load(child(out,'catalog.json'))
    if cmd=='restore' and len(args)==1:
        data = restore(out,rows,Path(args[0]))
    elif cmd=='migrate' and len(args)==1:
        data = migrate(out,rows,Path(args[0]))
    elif cmd=='diff' and len(args)==1:
        data = delta(out,Path(args[0]).resolve())
    elif cmd=='verify':
        data = verify(out,rows)
    elif cmd=='reindex':
        dest = child(out,'index.json')
        if dest.exists():
            previous = load(dest)
            check(isinstance(previous,dict) and isinstance(previous.get('postings'),dict),'foreign index, use clean copy')
        index = make_index(out,rows)
        replace(dest,encoded(index))
        data = dict(records=len(rows),warnings=index['warnings'],sha256=digest(dest))
    elif cmd=='find' and args:
        data = lookup(load(child(out,'index.json')),args)
    else:
        raise SystemExit('shelf.py verify OUT | reindex OUT | find OUT TERM ... | restore OUT NEW_DIRECTORY | migrate OUT NEW_DIRECTORY | diff OLD NEW')
    print(encoded(data,True).decode())
    if isinstance(data,dict) and data.get('failed'):
        sys.exit(2)

if __name__=='__main__':
    try:
        main(*sys.argv[1:])
    except (ValueError,KeyError,TypeError,OSError) as e:
        raise SystemExit(f'Shelf stopped ({type(e).__name__}): {e}. Preserve any damaged index. Run verify on a clean copy, then reindex without the damaged index.')
