"""Portable reader for a handed-over folder. Python standard library."""
import csv, hashlib, json, re, shutil, sys, unicodedata
from pathlib import Path
from urllib.parse import quote

def check(ok,msg):
    if not ok: raise ValueError(msg)

def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda:f.read(1048576),b''):h.update(chunk)
    return h.hexdigest()

def child(root,rel):
    path=Path(rel)
    check(path.parts and not path.is_absolute() and '..' not in path.parts and
          ':' not in rel and '\\' not in rel,'unsafe relative path')
    p=root
    for part in path.parts:
        p=p/part
        check(not p.is_symlink() and not getattr(p,'is_junction',lambda:False)(),'link refused '+rel)
    check(root.resolve() in p.resolve().parents,'outside collection')
    return p

def copy(source,dest,expected):
    check(source.is_file() and sha(source)==expected,'source changed')
    dest.parent.mkdir(parents=True,exist_ok=True)
    if dest.exists():
        check(dest.is_file() and sha(dest)==expected,'different destination preserved')
        return 'same'
    with source.open('rb') as src,dest.open('xb') as out:shutil.copyfileobj(src,out)
    check(sha(dest)==expected,'destination checksum mismatch')
    return 'copied'

def read(root):
    with child(root,'catalog.csv').open(encoding='utf-8-sig',newline='') as f:
        rows=list(csv.DictReader(f))
    for r in rows:
        for k,val in r.items():
            if val.startswith("'"):r[k]=val[1:]
        for k in ('aliases','tags'):r[k]=json.loads(r[k])
    return rows

def restore(root,rows,dest=None,internal=False):
    if dest:
        check(internal or root!=dest and root not in dest.parents and dest not in root.parents,'restore outside collection')
        dest.mkdir(parents=True,exist_ok=True)
    report={}
    for r in rows:
        path=r['path']
        if path in report:
            check(report[path]['expected']==r['sha256'],'same path with conflicting content')
            report[path]['ids'].append(r['id'])
            continue
        entry={'ids':[r['id']],'expected':r['sha256'],'from':r['target'],'action':'unavailable'}
        report[path]=entry
        if not r['target']:continue
        try:
            src=child(root,r['target'])
            dst=child(dest,path) if dest else src
            entry['action']=copy(src,dst,r['sha256']) if dest else 'verified'
            entry['actual']=sha(dst)
            check(entry['actual']==r['sha256'],'changed archive')
        except (ValueError,OSError) as e:
            entry.update(action='blocked',reason=str(e))
    count=lambda *actions:sum(r['action'] in actions for r in report.values())
    return dict(matched=count('verified','copied','same'),copied=count('copied'),reused=count('same'),
                unavailable=count('unavailable'),failed=count('blocked'),paths=report)

def norm(value):
    return ' '.join(unicodedata.normalize('NFKC',str(value)).casefold().split())

def find(rows,terms,root=None):
    def hit(row,s):
        key,colon,value=s.partition(':')
        if root and key=='text' and colon and row.get('target'):
            f=child(root,row['target'])
            if f.suffix.lower() not in ('.md','.csv','.txt','.tsv','.json','.jsonl','.bib','.rst'):return False
            with f.open('rb') as stream:body=stream.read(4000000)
            return norm(value) in norm(body.decode('utf-8-sig','replace'))
        field={'alias':'aliases','tag':'tags','parent':'parent_id'}.get(key,key)
        if not colon or field not in row:
            return norm(s) in norm(' '.join(map(str,row.values())))
        item=row[field]
        return any(norm(v)==norm(value) for v in (item if isinstance(item,list) else [item]))
    return [r for r in rows if all(hit(r,s) for s in terms)]

def index(rows):
    def safe(s):return re.sub(r'([\\*_\x60\[\]<>|])',r'\\\1',str(s)).replace('\n',' ')
    lines=['# 资料交接','', '按编号、旧名或主题搜索本页。主件和附件分别列出，原文件位于 library。','',
           '| 登记与旧名 | 资料 | 主题 | 主件 | 归档状态 |','|---|---|---|---|---|']
    for r in rows:
        name=safe(r['title'] or Path(r['path']).name)
        if r['target']:name='['+name+']('+quote(r['target'],safe='/')+')'
        lines.append('| '+' | '.join((safe(' / '.join([r['id']]+r['aliases'])),name,
            safe('、'.join(r['tags'])),safe(r.get('parent_id') or '—'),safe(r['state']+' · '+r['kind'])))+' |')
    return '\n'.join(lines+['','在本目录运行以下命令，恢复时指定独立新目录。','',
        '    python -B -X utf8 shelf.py verify','    python -B -X utf8 shelf.py restore ../restored',''])

def main(cmd,*args):
    root=Path(__file__).resolve().parent
    rows=read(root)
    if cmd=='verify':
        result=restore(root,rows)
    elif cmd=='restore' and len(args)==1:
        result=restore(root,rows,Path(args[0]).resolve())
    elif cmd=='find' and args:
        result=find(rows,args,root)
    elif cmd=='reindex':
        result=restore(root,rows)
        check(not result['failed'],'repair archive first')
        f=child(root,'index.md')
        mark=index(rows)
        if f.exists():check(f.read_text('utf8')==mark,'keep edited index and rebuild in a clean copy')
        else:
            with f.open('x',encoding='utf8',newline='') as stream:stream.write(mark)
    else:raise SystemExit('shelf.py find alias:OLD | find tag:T parent:ID | verify | restore NEW_DIRECTORY | reindex')
    print(json.dumps(result,ensure_ascii=False))
    if isinstance(result,dict) and result.get('failed'):sys.exit(2)

if __name__=='__main__':main(*sys.argv[1:])
