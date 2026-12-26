"""Read-only library inventory, retrieval, exact evidence and replay. Python 3.9+."""
import argparse
import fnmatch
import hashlib
import json
import math
from functools import lru_cache
import os
import re
import stat
import tempfile
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
from readers import MAX, extract


def sha(b):
    return hashlib.sha256(b).hexdigest()


def load(p):
    return Path(p).read_text(encoding='utf-8-sig')


def read(p):
    return json.loads(load(p))


def dump(x, pretty=False):
    return json.dumps(x, ensure_ascii=False, indent=2 if pretty else None, allow_nan=False)


def write(path, s):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False, encoding='utf-8', newline='\n') as f:
        f.write(s)
    os.replace(f.name, path)


def key(s):
    return unicodedata.normalize('NFKC', s).casefold()


def searchable(s):
    # Decode escaped Unicode for the search view only; citations remain in the source coordinates.
    if r'\u' in s:
        s = re.sub(r'\\u([a-fA-F0-9]{4})', lambda m: chr(int(m[1], 16)), s)
        s = s.encode('utf-8', 'replace').decode()
    return key(s)


def tokens(s):
    words = re.findall(r'[\u3400-\u9fff]+|[^\W_]+?(?=[\u3400-\u9fff]|[\W_]|$)', searchable(s))
    for word in words:
        if '\u3400' <= word[0] <= '\u9fff' and len(word) > 1:
            yield from (word[i:i+2] for i in range(len(word)-1))
        elif word not in {'a', 'the', 'and', 'of', 'for', 'to', 'is', 'are', 'in', 'with', 'on'}:
            yield word
            if re.fullmatch(r'\d+[a-zμ]+', word):
                yield from re.findall(r'\d+|[a-zμ]+', word)


def safe_rel(p):
    s = str(p).replace('\\', '/')
    if not s or ':' in s or s.startswith('/') or '..' in s.split('/') or not PurePosixPath(s).parts:
        raise ValueError('unsafe relative path ' + s)
    return str(PurePosixPath(s))


def link(p):
    return p.is_symlink() or (hasattr(p, 'is_junction') and p.is_junction())


def under(root, name):
    p = root
    for part in safe_rel(name).split('/'):
        p = p / part
        if link(p):
            raise ValueError('symlink/junction: ' + name)
    if not p.resolve().is_relative_to(root.resolve()):
        raise ValueError('outside root')
    return p


def glob_match(rel, pattern):
    parts = rel.split('/')
    rules = pattern.replace('\\', '/').split('/')
    while rules[:1] == ['.']:
        rules.pop(0)

    @lru_cache(maxsize=None)
    def match(i, j):
        if j == len(rules):
            return i == len(parts)
        if rules[j] == '**':
            return match(i, j+1) or (i < len(parts) and match(i+1, j))
        return i < len(parts) and fnmatch.fnmatchcase(parts[i], rules[j]) and match(i+1, j+1)
    return match(0, 0)


def hit(rel, masks):
    parts = rel.casefold().split('/')
    for m in masks:
        pat = m.replace('\\', '/').rstrip('/').casefold()
        if not pat or pat.startswith('/') or '..' in pat.split('/'):
            raise ValueError('use a relative path in deny/exclude')
        if any(glob_match('/'.join(parts[:i+1]), pat) for i in range(len(parts))):
            return True
    return False


def blocked(meta):
    return meta.get('readable') is False or bool(re.search(
        r'(?:denied|restricted|forbidden|private|no[_ -]?read|不可读|禁读|拒绝|无权限|受限)',
        ' '.join(str(meta.get(k,'')) for k in ('access', 'permission', 'status')), re.I))


def inventory(root, policy):
    root = Path(root)
    if link(root) or not root.is_dir():
        raise ValueError('need a real input directory')
    unknown = set(policy) - {'meta', 'prefer', 'deny', 'exclude', 'restore', 'scope'}
    if unknown:
        raise ValueError('unknown policy fields: ' + str(unknown))
    meta = {safe_rel(k): v for k, v in policy.get('meta', {}).items()}
    deny = policy.get('deny', []) + [p for p, m in meta.items() if blocked(m)]
    exclude = policy.get('exclude', []) + ['case.json', 'task.md']
    prefer = [safe_rel(x) for x in policy.get('prefer', [])]
    rows, files, directories = [], [], []
    buckets = defaultdict(list)

    def walk(folder):
        rel_dir = folder.relative_to(root).as_posix()
        try:
            children = sorted(folder.iterdir(), key=lambda f: f.name)
            directories.append(dict(path=rel_dir, listed=True, entries=len(children)))
        except OSError as e:
            directories.append(dict(path=rel_dir, listed=False, issue=type(e).__name__, remedy='obtain listing permission'))
            return
        for p in children:
            name = p.relative_to(root).as_posix()
            f = dict(path=name, parent=rel_dir, type=p.suffix.lower() or 'unknown')
            if blocked(meta.get(name, {})) or hit(name, deny):
                f.update(state='denied', permission='policy', meta=meta.get(name, {}), remedy='request authorization; do not read or hash')
            elif hit(name, exclude):
                f.update(state='excluded', permission='out of scope', remedy='review scope before any inclusion')
            elif link(p):
                f.update(state='link_skipped', remedy='request an authorized regular copy')
            elif p.is_dir():
                walk(p)
                continue
            else:
                f['meta'] = meta.get(name, {})
                try:
                    st = p.stat()
                    mode = st.st_mode
                    f.update(mode=stat.filemode(mode), bytes=st.st_size)
                    if not stat.S_ISREG(mode):
                        f.update(state='special_skipped', remedy='obtain a regular file')
                    elif not mode & 0o444 or not os.access(p, os.R_OK):
                        f.update(state='denied', permission='filesystem', remedy='request read access')
                    elif st.st_size > MAX:
                        f.update(state='size_limit', remedy='process authorized chunks separately')
                    else:
                        raw = p.read_bytes()
                        f.update(sha256=sha(raw), permission='read ok; source untouched')
                        buckets[f['sha256']].append(f)
                except OSError as e:
                    f.update(state='unreadable', error=type(e).__name__, remedy='check file and access')
            files.append(f)
    walk(root)
    known = {x['path'] for x in files}
    for name in sorted(set(meta) - known):
        if not hit(name, deny+exclude):
            files.append(dict(path=name, meta=meta[name], state='not_observed', remedy='check path, access and declared aliases'))
    normal = {}
    for digest, group in buckets.items():
        def priority(g):
            p = g['path']
            return (prefer.index(p) if p in prefer else len(prefer), not g.get('meta'),
                    bool(re.search('backup|copy|copies|mirror|副本|备份', p, re.I)), len(p), p)
        main = min(group, key=priority)
        path = main['path']
        for f in group:
            f['canonical'] = path
            if f is not main:
                f.update(state='byte_alias', remedy='retain path and provenance; shared content indexed once')
        main['aliases'] = [f['path'] for f in group if f is not main]
        try:
            raw = under(root, path).read_bytes()
            if sha(raw) != digest:
                raise ValueError('source changed during inventory')
            pieces, parser, warnings = extract(raw, path)
            main.update(parser=parser, warnings=warnings, segments=len(pieces))
            if not pieces:
                main.update(state='empty' if not raw else 'no_text', remedy='inspect original, request machine-readable text or OCR')
                continue
            main['state'] = 'indexed' if not warnings else 'indexed_with_limits'
            main['first_text'] = pieces[0]['text'][:160]
            text = '\n'.join(x['text'] for x in pieces)
            main['doi_candidates'] = sorted({x.rstrip('.,;)') for x in re.findall(r'10\.\d{4,9}/[-._;()/:A-Za-z0-9]+', text)})[:8]
            normhash = sha(' '.join(key(text).split()).encode())
            if normhash in normal:
                main['same_normalized_text_as'] = normal[normhash]
            normal[normhash] = path
            for x in pieces:
                rows.append(dict(n=len(rows)+1, path=path, **x))
        except Exception as e:
            main.update(state='parse_failed', error=type(e).__name__ + ' ' + str(e)[:160],
                        remedy='check corruption, credentials or parser availability; obtain readable source')
    return dict(scope=policy.get('scope', 'relative to supplied root'), directories=directories, files=files,
                counts=dict(Counter(f['state'] for f in files)), unique_hashes=len(buckets), segments=len(rows)), rows


def restore(root, out, catalog, plan):
    by_path = {f['path']: f for f in catalog['files']}
    log = []
    for target, source in plan.items():
        rec = dict(source=source, target=target)
        log.append(rec)
        try:
            source, target = safe_rel(source), safe_rel(target)
            if target.split('/')[0].casefold() in {'kb', 'result.json'}:
                raise ValueError('reserved output')
            f = by_path[source]
            if 'sha256' not in f or by_path[f['canonical']]['state'] not in {'indexed', 'indexed_with_limits'}:
                raise ValueError('no readable, validated source')
            data = under(root, source).read_bytes()
            if sha(data) != f['sha256']:
                raise ValueError('source drift')
            dst = under(out, target)
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                if sha(dst.read_bytes()) != f['sha256']:
                    raise ValueError('different destination already exists; left untouched')
                action = 'already_identical'
            else:
                with dst.open('xb') as fp:
                    fp.write(data)
                action = 'copied'
            if sha(dst.read_bytes()) != f['sha256']:
                raise ValueError('re-read mismatch; inspect incomplete destination')
            rec.update(action=action, sha256=f['sha256'], checked=True,
                       rollback='remove only this new copy after matching hash' if action == 'copied' else 'no changes')
        except (KeyError, OSError, ValueError) as e:
            rec.update(action='blocked', checked=False, reason=str(e), remedy='check authority, path, integrity and destination')
    return log


def build(root, out, policy):
    if link(Path(root)) or link(Path(out)):
        raise ValueError('use real directories')
    root, out = Path(root).resolve(), Path(out).resolve()
    if root.is_relative_to(out) or out.is_relative_to(root):
        raise ValueError('use disjoint source and output directories')
    folder = under(out, 'kb')
    if folder.exists() and any(folder.iterdir()):
        raise ValueError('nonempty kb/ protected; use a fresh output directory')
    catalog, rows = inventory(root, policy)
    folder.mkdir(parents=True, exist_ok=True)
    write(folder/'policy.json', dump(policy, True))
    write(folder/'catalog.json', dump(catalog, True))
    write(folder/'index.jsonl', ''.join(dump(x)+'\n' for x in rows))
    write(folder/'search.jsonl', '')
    log = dict(originals='read only', indexed=catalog['counts'],
               recoveries=restore(root, out, catalog, policy.get('restore', {})))
    write(folder/'operations.json', dump(log, True))
    print(dump(dict(counts=catalog['counts'], segments=len(rows), changes=log['recoveries'])))
    for x in catalog['files'][:60]:
        print(x['state'], x['path'], x.get('first_text', x.get('canonical', x.get('error', '')))[:100])
    return catalog


def rank(rows, by_path, q, k=10, only='*'):
    # Body score and separate section/path hints. One strong hit per document first.
    query = set(tokens(q))
    terms = [key(x) for x in re.findall(r'"([^"]+)"', q)]
    pools, df, hints = [], Counter(), {}
    for x in rows:
        p = x['path']
        if p not in hints:
            f = by_path[p]
            all_paths = [p] + f['aliases']
            if only != '*' and not any(glob_match(path, only) for path in all_paths):
                hints[p] = None
            else:
                hints[p] = set(tokens(' '.join(name+' '+dump(by_path[name]['meta']) for name in all_paths)))
        if hints[p] is None:
            continue
        counts = Counter(tokens(x['text']))
        df.update(counts.keys())
        pools.append((x, counts, sum(counts.values())))
    size = len(pools)
    avg = sum(z[2] for z in pools)/max(1, size) or 1
    idf = {w: math.log(1+(size-df[w]+0.5)/(df[w]+0.5)) for w in query}
    matches = []
    for x, counts, length in pools:
        direct = query.intersection(counts)
        heading = query.intersection(tokens(x['section'])) - direct
        meta = query.intersection(hints[x['path']]) - direct - heading
        phrases = [t for t in terms if t in searchable(x['text'])]
        if not direct and not heading and not meta and not phrases:
            continue
        score = sum(idf[w]*counts[w]*2.3/(counts[w]+1.3*(0.4+0.6*length/avg)) for w in sorted(direct))
        score += 4*len(phrases) + 0.25*len(heading) + 0.10*len(meta)
        matches.append(dict(n=x['n'], score=round(score, 5), matched=sorted(direct), phrases=phrases,
                            section_terms=sorted(heading), metadata_terms=sorted(meta)))
    matches.sort(key=lambda a: (-a['score'], a['n']))
    selected, seen = [], set()
    for a in matches:
        path = rows[a['n']-1]['path']
        if path not in seen and (a['matched'] or a['phrases']):
            selected.append(a)
            seen.add(path)
        if len(selected) >= max(1, (k+1)//2):
            break
    result = (selected + [a for a in matches if a not in selected])[:k]
    return dict(query=q, terms=sorted(query), only=only, k=k, searched_segments=size,
                searched_files=sum(v is not None for v in hints.values()), hits=len(matches),
                body_hits=sum(bool(a['matched'] or a['phrases']) for a in matches), top=result)


class Book:
    def __init__(self, out):
        self.out = Path(out)
        self.folder = self.out/'kb'
        self.catalog = read(self.folder/'catalog.json')
        self.by_path = {f['path']: f for f in self.catalog['files']}
        self.rows = [json.loads(line) for line in load(self.folder/'index.jsonl').split('\n') if line]
        self.operations = read(self.folder/'operations.json')

    def row(self, n):
        if type(n) != int or not 1 <= n <= len(self.rows) or self.rows[n-1]['n'] != n:
            raise ValueError('invalid segment ' + str(n))
        return self.rows[n-1]

    def cite(self, n, phrase=None):
        x = self.row(n)
        f = self.by_path[x['path']]
        text = x['text']
        if phrase is None:
            phrase = text.strip()
        if not phrase.strip() or phrase not in text:
            raise ValueError('not a verbatim substring at segment ' + str(n))
        start = x['offset'] + text.index(phrase)
        return dict(segment=n, path=x['path'], sha256=f['sha256'],
                    version=f['meta'].get('version') or 'sha256:' + f['sha256'][:16],
                    locator=x['loc'], chars=[start, start+len(phrase)], quote=phrase)

    def refs(self, *ids):
        return [self.cite(n) for n in ids]

    def show(self, n, full=False):
        x = self.row(n)
        t = x['text']
        print('%s %s %s | %s' % (n, x['path'], x['loc'], t if full or len(t) < 205 else t[:200]+'…'))

    def search(self, qid, query, k=10, only='*', show=True):
        if not query.strip() or k < 1:
            raise ValueError('empty query or invalid k')
        record = dict(qid=qid, **rank(self.rows, self.by_path, query, k, only))
        if (self.folder/'check.json').exists():
            if show:
                print('Read-only search of published snapshot; query log preserved.')
        else:
            with (self.folder/'search.jsonl').open('a', encoding='utf-8', newline='\n') as f:
                f.write(dump(record)+'\n')
        if show:
            print(qid, 'body', record['body_hits'], '/', record['searched_segments'],
                  'hits incl. hints', record['hits'])
            for h in record['top']:
                self.show(h['n'])
        return record

    def verify(self, root, result=None, case=None):
        # Re-extract the authorized originals; a matching substring elsewhere is insufficient.
        cat, rows = inventory(Path(root), read(self.folder/'policy.json'))
        if cat != self.catalog or rows != self.rows:
            raise ValueError('inventory/index drift: compare source, policy, parser and access; rebuild separately')
        for change in self.operations['recoveries']:
            if change['checked']:
                dst = under(self.out, change['target'])
                if sha(dst.read_bytes()) != change['sha256'] or self.by_path[change['source']]['sha256'] != change['sha256']:
                    raise ValueError('copy mismatch: ' + change['target'])
        searches = [json.loads(x) for x in load(self.folder/'search.jsonl').split('\n') if x]
        for rec in searches:
            replay = rank(self.rows, self.by_path, rec['query'], rec['k'], rec['only'])
            if rec != dict(qid=rec['qid'], **replay):
                raise ValueError('search drift ' + str(rec['qid']))
        refs = []

        def check(obj, address):
            if isinstance(obj, dict):
                if obj.get('quote') and 'segment' not in obj:
                    raise ValueError('unanchored quote at ' + address + '; use Book.cite or Book.refs')
                if 'segment' in obj and any(k in obj for k in ('quote','locator','chars','sha256')):
                    if 'quote' not in obj:
                        raise ValueError('missing quote at ' + address)
                    ref = self.cite(obj['segment'], obj['quote'])
                    if any(obj.get(k) != v for k, v in ref.items()):
                        raise ValueError('citation mismatch at ' + address)
                    refs.append(dict(at=address, **ref))
                for name, obj2 in obj.items():
                    check(obj2, address+'/'+str(name))
            elif isinstance(obj, list):
                for i, obj2 in enumerate(obj):
                    check(obj2, address+'/'+str(i))

        if result is not None:
            if case is not None:
                data = read(case) if not isinstance(case, dict) else case
                if 'case_id' in data and data['case_id'] != result.get('case_id'):
                    raise ValueError('wrong case_id')
                missing = fields(data.get('output_contract', {})) - set(result)
                if missing:
                    raise ValueError('missing contract keys ' + str(sorted(missing)))
            check(result, '')
        return dict(contract_checked=case is not None, checked_files=len(cat['files']), unique_hashes=cat['unique_hashes'],
                    queries_replayed=len(searches), checked_citations=len(refs), citations=refs,
                    limits='Physical anchors and query replay only. Review support, permissions, metadata and answer coverage separately.')

    def publish(self, root, result, case=None):
        payload = dump(result, True)
        report = self.verify(root, json.loads(payload), case)
        report['result_sha256'] = sha(payload.encode())
        report['artifacts'] = {n: sha((self.folder/n).read_bytes()) for n in
                               ('catalog.json', 'index.jsonl', 'operations.json', 'search.jsonl', 'policy.json')}
        write(self.out/'result.json', payload)
        write(self.folder/'check.json', dump(report, True))
        print(dump({k: v for k, v in report.items() if k not in ('citations', 'artifacts')}))
        if not report['checked_citations']:
            print('Warning: no typed citations inside result. Check external references or absence of evidence.')
        return report


def fields(contract):
    """Conservative top-level names; nested requirements and natural-language schemas require inspection."""
    if isinstance(contract, dict):
        if isinstance(contract.get('required'), list):
            return {x for x in contract['required'] if isinstance(x, str)}
        for name in ('required_fields', 'fields', 'properties'):
            if isinstance(contract.get(name), (dict, list)):
                return fields(contract[name])
        return {k for k in contract if k not in {'$schema', 'additionalProperties', 'description', 'schema_version'}}
    if isinstance(contract, list):
        return {x if isinstance(x, str) else x.get('name') for x in contract
                if (isinstance(x, str) and re.fullmatch(r'[\w.-]+', x)) or (isinstance(x, dict) and x.get('name'))}
    return set()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='op', required=True)
    b = sub.add_parser('build')
    b.add_argument('root')
    b.add_argument('out')
    b.add_argument('--policy')
    q = sub.add_parser('search')
    q.add_argument('out')
    q.add_argument('queries', nargs='+', metavar='QID=words')
    q.add_argument('-k', type=int, default=10)
    q.add_argument('--only', default='*')
    v = sub.add_parser('show')
    v.add_argument('out')
    v.add_argument('ids', nargs='+', type=int)
    v.add_argument('-r', '--radius', type=int, default=1)
    a = sub.add_parser('verify')
    a.add_argument('root')
    a.add_argument('out')
    a.add_argument('--case')
    args = p.parse_args()
    if args.op == 'build':
        build(args.root, args.out, read(args.policy) if args.policy else {})
        return
    book = Book(args.out)
    if args.op == 'show':
        seen = set()
        for n in args.ids:
            path = book.row(n)['path']
            for i in range(max(1, n-args.radius), min(len(book.rows), n+args.radius)+1):
                if i not in seen and book.row(i)['path'] == path:
                    book.show(i, True)
                    seen.add(i)
    if args.op == 'search':
        for s in args.queries:
            qid, sep, query = s.partition('=')
            book.search(qid if sep else '', query if sep else s, args.k, args.only)
    if args.op == 'verify':
        res = book.out/'result.json'
        audit = read(book.folder/'check.json')
        if not res.is_file() or sha(res.read_bytes()) != audit['result_sha256']:
            raise ValueError('result.json missing or changed since publish')
        for name in ('catalog.json', 'index.jsonl', 'operations.json', 'search.jsonl', 'policy.json'):
            if sha((book.folder/name).read_bytes()) != audit['artifacts'][name]:
                raise ValueError(name + ' changed since publish; re-publish after review')
        report = book.verify(args.root, read(res), args.case)
        if not args.case:
            print('No --case supplied: contract and case ID not checked on replay.')
        if any(audit.get(k) != v for k, v in report.items() if k != 'contract_checked'):
            raise ValueError('verification record drift')
        print(dump({k: v for k, v in report.items() if k not in ('citations', 'artifacts')}))
        print('result.json present:', res.exists())


if __name__ == '__main__':
    main()
