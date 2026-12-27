"""Read-only census, content store and reconstruction of original paths."""
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import unicodedata
from datetime import datetime, timezone

CHUNK = 1 << 20


def read(p):
    return json.loads(Path(p).read_text(encoding='utf-8-sig'))


def dump(p, value):
    p = Path(p)
    with p.open('x', encoding='utf-8', newline='\n') as f:
        json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)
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


def hashfile(p, to=None):
    require(not link(p) and stat.S_ISREG(p.stat().st_mode), 'not regular: ' + str(p))
    h = hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda: f.read(CHUNK), b''):
            h.update(block)
            if to is not None:
                to.write(block)
    return h.hexdigest()


def copy_checked(p, to, digest):
    """Only write into a fresh owned snapshot. Never replace a file."""
    to.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with to.open('xb') as f:
        observed = hashfile(p, f)
        f.flush()
        os.fsync(f.fileno())
    require(observed == digest == hashfile(to), f'hash mismatch for {to}')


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


def scan(root, exclude=(), include=('.',)):
    scope = Scope(include,exclude)
    root = Path(root)
    require(root.is_dir() and not link(root), 'need a real directory')
    rows, byhash, byname = [], {}, {}
    todo = [root]
    while todo:
        p = todo.pop()
        rel = p.relative_to(root).as_posix()
        row = dict(source=rel, status='pending')
        rows.append(row)
        access = scope.status(rel)
        if access=='excluded':
            row.update(kind='out-of-scope', status='excluded', reason='excluded before inspection')
            continue
        try:
            s = p.lstat()
            row.update(mode=oct(stat.S_IMODE(s.st_mode)), mtime_ns=s.st_mtime_ns,
                       mtime_utc=datetime.fromtimestamp(s.st_mtime, timezone.utc).isoformat(),
                       fs_bytes=s.st_size)
            if link(p):
                row.update(kind='link', status='skipped', reason='link not followed')
            elif stat.S_ISDIR(s.st_mode):
                row.update(kind='directory')
                if access=='parent':
                    # Enumerate only explicitly named descendants on a restricted path.
                    prefix = '' if rel=='.' else rel+'/'
                    children = sorted({p/d[len(prefix):].split('/')[0] for d in scope.allow if d.startswith(prefix)},
                                      key=lambda x:x.name)
                else:
                    children = sorted(p.iterdir(), key=lambda x: x.name)
                todo.extend(reversed(children))
                row.update(status='listed', children=len(children))
            elif access=='parent':
                row.update(kind='out-of-scope',status='excluded',reason='expected ancestor directory')
            elif stat.S_ISREG(s.st_mode):
                row.update(kind='file', readable=os.access(p, os.R_OK), nlink=s.st_nlink, device=s.st_dev, inode=s.st_ino)
                inside(root, rel)
                h = hashfile(p)
                after = p.stat()
                require((s.st_size, s.st_mtime_ns, s.st_ino) ==
                        (after.st_size, after.st_mtime_ns, after.st_ino), 'changed during read')
                row.update(sha256=h, status='hashed')
                byhash.setdefault(h, []).append(rel)
                byname.setdefault(norm(p.name), {})[rel] = h
            else:
                row.update(kind='special', status='skipped', reason='non-regular')
        except (OSError, ValueError, OverflowError) as exc:
            row.update(status='failed', reason=str(exc))
    return dict(scan_version=2,access=dict(include=scope.allow,exclude=scope.deny),root_name=root.name,permissions_scope='mode bits + access hint + observed read; not ACL',entries=rows, unique=len(byhash),
                equal_bytes={k:v for k,v in byhash.items() if len(v)>1},
                different_bytes_same_name={k:v for k,v in byname.items() if len(set(v.values()))>1},
                incomplete=[r['source'] for r in rows if r['status'] in ('failed','skipped')])


def restore(store, dest):
    """Require sealed payloads, then reconstruct original files into a new private tree."""
    store, dest = apart(store, dest)
    require(not dest.exists(), 'restore target already exists')
    check(store)
    manifest = read(store/'manifest.json')
    for row in manifest['entries']:
        if row['source'] != '.' and row['status'] in ('hashed','listed'):
            inside(dest, row['source'])
    dest.mkdir(mode=0o700, parents=True, exist_ok=False)
    restored = []
    for row in manifest['entries']:
        rel = row['source']
        if rel == '.':
            continue
        if row['status'] == 'listed':
            inside(dest, rel).mkdir(mode=0o700, exist_ok=True, parents=True)
        elif row['status'] == 'hashed':
            target = inside(dest, rel)
            copy_checked(inside(store,row['target']), target, row['sha256'])
            restored.append(dict(source=row['target'], restored=rel, sha256=row['sha256']))
    actual = scan(dest)
    require(not actual['incomplete'], 'restore read error')
    require({(r['source'], r.get('sha256')) for r in actual['entries']} ==
            {(r['source'], r.get('sha256')) for r in manifest['entries'] if r['status'] in ('hashed','listed')},
            'restore mismatch')
    return dict(status='partial' if manifest['incomplete'] else 'verified',
                counts=len(restored), restored=restored, omitted=manifest['incomplete'],
                out_of_scope=[r['source'] for r in manifest['entries'] if r['status']=='excluded'],
                scope='paths + bytes + empty directories; no ownership, ACL or time rewrite')


def snapshot(root):
    root = Path(root)
    rows = scan(root)
    require(not rows['incomplete'], rows['incomplete'])
    return {r['source']:r['sha256'] for r in rows['entries']
            if r['status']=='hashed' and r['source']!='seal.json'}


def seal(root):
    dump(root/'seal.json',snapshot(root))
    return hashfile(root/'seal.json')


def check(root):
    root = Path(root)
    found, wanted = snapshot(root), read(inside(root,'seal.json'))
    missing, extra = wanted.keys()-found.keys(), found.keys()-wanted.keys()
    changed = [p for p in sorted(wanted.keys() & found.keys()) if found[p]!=wanted[p]]
    require(not (missing or extra or changed),
            dict(missing=sorted(missing), unexpected=sorted(extra), changed=changed))
    m = read(root/'manifest.json')
    for row in m['entries']:
        if row['status']=='hashed':
            require(found.get(row['target'])==row['sha256'], row['source'])
    return dict(integrity='verified', files=len(found), seal_sha256=hashfile(root/'seal.json'),
                inventory_omissions=m['incomplete'])


if __name__ == '__main__':
    try:
        cmd, *args = sys.argv[1:]
        if cmd=='scan':
            rules = read(args[1])
            result = scan(args[0],rules.get('exclude',[]),rules.get('include'))
        else:
            result = {'check':check, 'restore':restore}[cmd](*args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        sys.exit('Stopped; preserve any incomplete work and retry in a new directory. ' + str(exc))
