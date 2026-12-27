"""Read-only census, content store and reconstruction of original paths."""
import hashlib
import re
import json
import os
from pathlib import Path
import stat
import sys
import unicodedata
import tempfile
import shutil
from itertools import islice

CHUNK = 65536


def read(p):
    return json.loads(Path(p).read_text(encoding='utf-8-sig'))


def dump(p, value):
    p = Path(p)
    with p.open('x', encoding='utf-8', newline='\n') as f:
        json.dump(value, f, ensure_ascii=False, separators=(',',':'), allow_nan=False)
        f.write('\n')


def norm(s):
    return unicodedata.normalize('NFKC', s).casefold()


def link(p):
    if p.is_symlink() or getattr(p, 'is_junction', lambda: False)():
        return True
    try:
        return bool(getattr(p.lstat(), 'st_file_attributes',0) & 0x400)
    except FileNotFoundError:
        return False


def require(cond, detail):
    if not cond:
        raise ValueError(str(detail))


def inside(root, path):
    """A portable relative name, no traversal or symlink components."""
    root = Path(root)
    require(not link(root), root)
    parts = str(path).split('/')
    require(all(s not in ('', '.', '..') and not any(x in s for x in (':', '\\', '\0')) for s in parts),
            'unsafe relative path: ' + repr(path))
    out = root
    for s in parts:
        out = out / s
        require(not link(out), 'link at ' + str(out))
    require(out.resolve().is_relative_to(root.resolve()), path)
    return out


def apart(src, dest):
    a, b = Path(src), Path(dest)
    require(a.is_dir() and not link(a) and not link(b), 'invalid root')
    a, b = a.resolve(), b.resolve()
    require(not b.is_relative_to(a) and not a.is_relative_to(b), 'roots must be disjoint')
    return a, b


def hashfile(p, to=None, maximum=None):
    require(not link(p) and stat.S_ISREG(p.stat().st_mode), 'not regular: ' + str(p))
    h = hashlib.sha256()
    total = 0
    with p.open('rb') as f:
        for block in iter(lambda: f.read(CHUNK), b''):
            total += len(block)
            require(maximum is None or total<=maximum,'source grew during copy')
            h.update(block)
            if to is not None:
                to.write(block)
    return h.hexdigest()


def selector(value):
    """Only literal relative paths. Normalize before any source access."""
    require(isinstance(value,str) and value and not value.startswith(('/', '\\')), 'invalid scope')
    parts = [v for v in value.replace('\\','/').split('/') if v not in ('','.')]
    require('..' not in parts and not any(c in value for c in '*?:\0'),
            'use literal relative paths only: '+repr(value))
    return '/'.join(parts) or '.'


class Scope:
    def __init__(self, grants, exclude):
        require(isinstance(grants,(list,tuple)) and grants,'include must explicitly authorize one or more paths')
        require(isinstance(exclude,(list,tuple)), 'exclude must be a list')
        self.allow = [selector(s) for s in grants]
        self.deny = [selector(s) for s in exclude]

    def status(self, path):
        if any(d=='.' or norm(path)==norm(d) or norm(path).startswith(norm(d)+'/') for d in self.deny):
            return 'excluded'
        if any(d=='.' or path==d or path.startswith(d+'/') for d in self.allow):
            return 'read'
        if path=='.' or any(d.startswith(path+'/') for d in self.allow):
            return 'parent'
        return 'excluded'



def limit(rules,key,default,ceiling):
    n=rules.get("limits",{}).get(key,default)
    require(type(n)==int and 0<n<=ceiling, f"bad limit {key}")
    return n


def checked_copy(source, target, size, expected=None):
    """Read once, verify temporary bytes, commit to a never-overwritten destination."""
    target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    require(not target.exists() and not link(target), 'target exists')
    require(shutil.disk_usage(target.parent).free >= size+65536,'not enough free space')
    before=source.stat()
    require(before.st_size==size,'size changed')
    stage=None
    try:
        with tempfile.NamedTemporaryFile('wb',delete=False,dir=target.parent,prefix='.copy-') as f:
            stage=Path(f.name)
            digest=hashfile(source,f,size)
            f.flush()
            os.fsync(f.fileno())
        after=source.stat()
        require((before.st_mtime_ns,before.st_ino,size)==(after.st_mtime_ns,after.st_ino,after.st_size),
                'file changed while copying')
        require(expected is None or digest==expected,'source fingerprint mismatch')
        require(stage.stat().st_size==size and digest==hashfile(stage),'copy mismatch')
        # A same-directory hard link publishes only verified bytes, without replacing a prior file.
        try:
            os.link(stage,target)
        except FileExistsError:
            raise
        except OSError:
            made=False
            try:
                with target.open('xb') as f:
                    made=True
                    require(hashfile(stage,f,size)==digest,'staging drift')
                require(hashfile(target)==digest,'destination drift')
            except Exception:
                if made:
                    target.unlink(missing_ok=True)
                raise
        return digest
    finally:
        if stage is not None:
            stage.unlink(missing_ok=True)


def census(src,store,rules):
    """Store one payload per digest. Do not enumerate ungranted siblings."""
    scope=Scope(rules.get('include'),rules.get('exclude',[]))
    nmax=limit(rules,'entries',3000,10000)
    depth=limit(rules,'depth',40,96)
    max_one=limit(rules,'file_bytes',256<<20,2<<30)
    byte_budget=limit(rules,'total_bytes',512<<20,4<<30)
    require(len(scope.allow)<=nmax and len(scope.deny)<=nmax,'scope over capacity')
    rows=[]; dirs=[]; skipped=[]; hashes={}; used=0; stack=[src]
    data=store/'data'
    data.mkdir(mode=0o700)
    while stack:
        p=stack.pop()
        rel=p.relative_to(src).as_posix()
        if len(rows)+len(dirs)+len(skipped)>=nmax:
            skipped.append(dict(path=rel,status='limit',reason='entry count reached; batch incomplete'))
            break
        access=scope.status(rel)
        if access=='excluded':
            skipped.append(dict(path=rel,status='excluded',reason='scope rule'))
            continue
        try:
            require(len(rel.split('/'))<=depth and len(rel)<=1600,'depth/path bound')
            require(not link(p),'link skipped')
            s=p.lstat()
            mode=oct(stat.S_IMODE(s.st_mode))
            if stat.S_ISDIR(s.st_mode):
                dirs.append(dict(path=rel,mode=mode))
                if access=='parent':
                    stem='' if rel=='.' else rel+'/'
                    children={p/d[len(stem):].split('/')[0] for d in scope.allow if d.startswith(stem)}
                else:
                    remaining=max(0,nmax-len(rows)-len(dirs)-len(skipped)-len(stack))
                    with os.scandir(p) as it:
                        children=[p/d.name for d in islice(it,remaining+1)]
                    if len(children)>remaining:
                        skipped.append(dict(path=rel,status='limit',reason='directory truncated to capacity'))
                        children=children[:remaining]
                stack.extend(sorted(children,key=lambda c:c.name,reverse=True))
                continue
            require(access=='read' and stat.S_ISREG(s.st_mode),'not a regular authorized file')
            inside(src,rel)
            require(s.st_size<=max_one,'file_bytes limit')
            require(used+s.st_size<=byte_budget,'total_bytes limit')
            used+=s.st_size
            suffix=p.suffix if re.fullmatch(r'\.[A-Za-z0-9]{1,12}',p.suffix) else ''
            target='data/f'+str(len(rows)+1).zfill(5)+suffix
            path=store/target
            h=checked_copy(p,path,s.st_size)
            if h in hashes:
                path.unlink()
            else:
                hashes[h]=target
            rows.append(dict(path=rel,sha256=h,mode=mode,bytes=s.st_size,mtime_ns=s.st_mtime_ns,
                             target=hashes[h],action='store' if target==hashes[h] else 'alias'))
        except (OSError,ValueError) as e:
            reason=str(e)[:200] if isinstance(e,ValueError) else type(e).__name__+' '+str(e.errno)
            skipped.append(dict(path=rel,status='missing' if isinstance(e,FileNotFoundError) else 'failed',reason=reason))
    return dict(files=rows,dirs=dirs,skipped=skipped,unique=len(hashes),
                access=dict(include=scope.allow,exclude=scope.deny))


def check(store,anchor=None):
    store=Path(store)
    seal=inside(store,'seal.json')
    h=hashfile(seal)
    require(anchor is None or h==anchor,'seal mismatch')
    require(seal.stat().st_size<=4096,'oversized seal')
    refs=read(seal)
    require(set(refs)=={'manifest.json','catalog.json','relations.json','searches.json','index.json'},'unexpected seal')
    for name,digest in refs.items():
        require(hashfile(inside(store,name))==digest,'metadata changed '+name)
    m=read(store/'manifest.json')
    payloads={}
    for row in m['files']:
        t=row['target']
        require(t.startswith('data/') and t.count('/')==1 and payloads.setdefault(t,row['sha256'])==row['sha256'],'invalid payload')
    require({x.name for x in islice(store.iterdir(),len(refs)+3)}==set(refs)|{'data','seal.json'},'unexpected files')
    require({'data/'+x.name for x in islice(inside(store,'data').iterdir(),len(payloads)+1)}==set(payloads),'payload set differs')
    for t,digest in payloads.items():
        require(hashfile(inside(store,t))==digest,'payload changed '+t)
    return dict(integrity='verified',seal_sha256=h,source_paths=len(m['files']),unique=len(payloads))


def restore(store,dest,verified=None):
    store,dest=apart(store,dest)
    require(not dest.exists(),'restore target exists')
    if verified is None:
        check(store)
    m=read(store/'manifest.json')
    dest.mkdir(parents=True,mode=0o700)
    for d in m['dirs']:
        if d['path']!='.':
            inside(dest,d['path']).mkdir(parents=True,exist_ok=True,mode=0o700)
    for r in m['files']:
        checked_copy(inside(store,r['target']),inside(dest,r['path']),r['bytes'],r['sha256'])
    return dict(count=len(m['files']),skipped=m['skipped'],status='partial' if any(x['status']!='excluded' for x in m['skipped']) else 'verified',
                scope='paths, file bytes and listed empty directories; no ACLs, ownership or timestamps')
