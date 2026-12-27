"""Read-only library inventory, retrieval, exact evidence and replay. Python 3.9+."""
import argparse
import csv
import io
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
import evidence


def sha(b):
    return hashlib.sha256(b).hexdigest()


def load(p):
    return Path(p).read_text(encoding='utf-8-sig')


def read(p):
    return json.loads(load(p))


def dump(x, pretty=False):
    return json.dumps(x, ensure_ascii=False, indent=2 if pretty else None, separators=None if pretty else (',',':'), allow_nan=False)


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
    return key(s).replace('\u00ad','').replace('\u200b','')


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
    return str(meta.get('readable','')).casefold() in ('false','0','no','否') or bool(re.search(
        r'(?:deny|denied|restricted|forbidden|private|blocked|closed|no.access|no[_ -]?read|不可读|禁读|拒绝|无权限|受限|禁止访问|禁止读取|未授权|不可访问)',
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
                f.update(meta=meta.get(name,{}), state='excluded', permission='out of scope', remedy='review scope before any inclusion')
            elif link(p):
                f.update(meta=meta.get(name,{}), state='link_skipped', remedy='request an authorized regular copy')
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
        if hit(name, deny):
            files.append(dict(path=name, meta=meta[name], state='denied_record', permission='registry only',
                              remedy='request authorization; no filesystem access assumed'))
        elif not hit(name, exclude):
            files.append(dict(path=name, meta=meta[name], state='not_observed', remedy='check path, access and declared aliases'))
    normal = {}
    for digest, group in buckets.items():
        def priority(g):
            p = g['path']
            registered=any(g.get('meta',{}).get(k) for k in ('registry','id','version','status','valid_from','valid_to'))
            return (prefer.index(p) if p in prefer else len(prefer), not registered, -current(g), not g.get('meta'),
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
            main['first_text'] = pieces[0]['text'][:108]
            main['span'] = [len(rows)+1, len(rows)+len(pieces)]
            if path.lower().endswith(('.csv','.tsv')):
                main['nonempty_lines'] = len({x['loc'] for x in pieces})
            main['identity_hints'] = [{'at':x['loc'], 'value':x['text'][:130]} for x in pieces[:45] if
                                      re.match(r'(?i)^\s*(?:title|author|year|version|doi|标题|版本|作者|日期)\s*[:：=]',x['text'])][:5]
            text = '\n'.join(x['text'] for x in pieces)
            main['doi_candidates'] = list(dict.fromkeys(x.rstrip('.,;)') for x in re.findall(r'10\.\d{4,9}/[-._;()/:A-Za-z0-9]{1,120}', text)))[:5]
            normhash = sha(' '.join(key(text).split()).encode())
            if normhash in normal:
                main['same_normalized_text_as'] = normal[normhash]
            normal[normhash] = path
            for x in pieces:
                rows.append(dict(n=len(rows)+1, path=path, **x))
        except Exception as e:
            main.update(state='parse_failed', error=type(e).__name__ + ' ' + str(e)[:160],
                        remedy='check corruption, credentials or parser availability; obtain readable source')
    for f in files:
        expected = f.get('meta',{}).get('sha256')
        if expected and 'sha256' in f and str(expected).lower() != f['sha256']:
            f['integrity_issue'] = 'declared SHA-256 mismatch; quarantine pending review'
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
            expected = f.get('meta',{}).get('sha256')
            if expected and str(expected).lower() != f['sha256']:
                raise ValueError('declared SHA-256 disagrees with source')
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





def registry(root, path, policy):
    """Read an explicitly authorized ledger. Never infer access from a filename."""
    path = safe_rel(path)
    if hit(path, policy.get('deny', [])) or blocked(policy.get('meta',{}).get(path,{})):
        raise ValueError('registry blocked')
    p = under(Path(root), path)
    if p.stat().st_size > MAX:
        raise ValueError('oversized registry')
    text = load(p)
    policy.setdefault('meta',{}).setdefault(path,{}).setdefault('role','registry')
    if p.suffix.lower() == '.json':
        entries = json.loads(text)
        if isinstance(entries, dict):
            entries = next((entries[k] for k in ('files','items','records','documents') if k in entries), entries)
        if isinstance(entries, dict):
            entries = [dict(v, path=k) for k,v in entries.items()]
        start = 1
    elif p.suffix.lower() == '.jsonl':
        entries = [json.loads(s) for s in text.splitlines() if s.strip()]
        start = 1
    else:
        entries = csv.DictReader(io.StringIO(text), delimiter='\t' if '\t' in text.partition('\n')[0] else ',')
        start = 2
    fields = {
        'path':'path file_path filepath relative_path relpath filename file 路径 相对路径 文件名',
        'id':'id file_id doc_id record_id document_id identifier 编号 文档编号',
        'version':'version version_id revision rev 版本 版次',
        'status':'status state lifecycle 状态',
        'access':'access permissions permission acl 权限 访问权限',
        'readable':'readable can_read 可读',
        'source':'source origin provenance 来源',
        'valid_from':'valid_from effective_from effective_date 生效日 生效日期 有效自',
        'valid_to':'valid_to valid_through effective_to 有效至 截止日期',
        'valid_until':'valid_until exclusive_end',
        'supersedes':'supersedes replaces 取代',
        'superseded_by':'superseded_by replaced_by 被取代',
        'sha256':'sha256 sha_256',
        'alias':'alias aliases alias_of duplicate_of 别名',
        'title':'title 标题 题名', 'author':'author authors 作者','year':'year 年份',
        'doi':'doi','date':'date updated_at 日期','role':'role kind type 类型',
        'family':'family work_id parent_id group_id 组号'}
    names = {alias:k for k, words in fields.items() for alias in words.split()}
    meta = policy.setdefault('meta', {})
    seen = set()
    for i,row in enumerate(entries,start):
        if not isinstance(row, dict):
            raise ValueError('registry needs objects keyed by path')
        d = {names[k.strip().lower()]:v for k,v in row.items()
             if k and k.strip().lower() in names and v is not None and v != ''}
        if not d.get('path'):
            raise ValueError('map registry paths explicitly or supply --policy')
        name = safe_rel(d.pop('path'))
        if name in seen:
            raise ValueError('duplicate registry entry; reconcile first: ' + name)
        seen.add(name)
        d['registry'] = path+' record '+str(i)
        manual = meta.get(name,{})
        if blocked(d) or blocked(manual):
            policy.setdefault('deny',[]).append(name)
        meta[name] = {**d, **manual}


def question_set(data):
    pairs = []
    for group in ('questions','queries','searches','search_queries','qa_questions'):
        x = data.get(group,[])
        if isinstance(x,dict):
            x = [dict(v, qid=k) if isinstance(v,dict) else {'qid':k,'text':v} for k,v in x.items()]
        if not isinstance(x,list):
            continue
        for i, item in enumerate(x,1):
            qid = group+str(i)
            if isinstance(item,dict):
                qid = next((item[k] for k in ('qid','question_id','query_id','id','search_id') if k in item),qid)
                text = next((item[k] for k in ('question','query','text','prompt','keywords','description') if item.get(k)), '')
                if isinstance(text,str) and text and item.get('as_of') and not evidence.question_day(text):
                    text+=' '+str(item['as_of'])
            else:
                text = item
            if isinstance(text,list):
                text=' '.join(map(str,text))
            if isinstance(text,str) and text.strip():
                pairs.append((group, qid, text.strip()))
    return pairs


def current(f):
    return evidence.version(f)


def boundary(left,right):
    # Only an alternate retrieval view. The two raw segments stay separate.
    if left['path'] != right['path']:
        return '', ''
    if left['loc'] == right['loc']:
        return 'same', ''
    if left['path'].lower().endswith(('.csv','.tsv','.xlsx','.jsonl','.bib','.ris')):
        return '', ''
    line = re.fullmatch(r'(.*?)L(\d+)',left['loc'])
    if not line or right['loc'] != line[1]+'L'+str(int(line[2])+1):
        return '', ''
    a,b=left['text'].rstrip(),right['text'].lstrip()
    m = re.search(r'([^\W\d_]{2,})[-\u2010\u00ad]$',a)
    n = re.match(r'([^\W\d_]{2,})',b)
    if m and n:
        return 'dehyphen', searchable(m[1]+n[1])
    if re.search('[\u3400-\u9fff]$',a) and re.match('[\u3400-\u9fff]',b):
        return 'cjk',a[-1]+b[0]
    return 'space',''


class Lexicon:
    """Transient postings sit in memory; export only a navigable document index."""
    def __init__(self, rows, files):
        self.rows, self.files = rows, files
        self.words, self.freq, self.post = {}, {}, defaultdict(list)
        self.by_doc, self.terms, self.hints = defaultdict(list), defaultdict(Counter), {}
        self.boundaries, self.headings = {}, {}
        self.links,self.codes=defaultdict(list),{}
        for x in rows:
            n,p = x['n'],x['path']
            if p not in self.hints:
                names = [p]+files[p]['aliases']
                self.hints[p] = set(tokens(' '.join(t+' '+dump(files[t]['meta']) for t in names)))
            self.by_doc[p].append(n)
            self.words[n] = searchable(x['text'])
            if len(x['text'])<=260 and evidence.kind(files[p],x)=='text':
                codes=evidence.ids_in(x['text'])
                if 1<=len(codes)<=4:
                    self.codes[n]=codes
                    for code in codes:
                        self.links[code].append(n)
            if x['section'] not in self.headings:
                self.headings[x['section']] = set(tokens(x['section']))
            counts = Counter(tokens(x['text']))
            if n<len(rows):
                typ,joined=boundary(x,rows[n])
                if typ:
                    if typ=='same' and not (x['text'][-1].isspace() or rows[n]['text'][0].isspace()):
                        m=re.search(r'(\w{1,70})$',x['text'])
                        t=re.match(r'(\w{1,70})',rows[n]['text'])
                        if m and t:
                            joined=searchable(m[1]+t[1])
                    extra=set(tokens(joined)) - set(counts)
                    self.boundaries[n]=(typ,extra)
                    counts.update(extra)
            self.freq[n]=(counts,sum(counts.values()))
            self.terms[p].update(counts)
            for t in counts:
                self.post[t].append(n)

    def export(self):
        # Compact lookup connects aliases and catalog identifiers to a unique content span.
        idx=[]
        for p,ids in self.by_doc.items():
            f=self.files[p]
            weights=[(c*math.log(1+len(self.rows)/len(self.post[t])),t) for t,c in self.terms[p].items()
                     if 2<=len(t)<=38 and not t.isnumeric()]
            words=[t for _,t in sorted(weights,reverse=True)[:16]]
            idx.append(dict(path=p,aliases=f['aliases'],span=[ids[0],ids[-1]],
                            id=f['meta'].get('id'),version=f['meta'].get('version') or f['sha256'][:16],
                            keywords={w:[self.terms[p][w],next(n for n in self.post[w] if ids[0]<=n<=ids[-1])] for w in words}))
        return dict(unit='keywords: [frequency, first segment]; use original root for full-text search',documents=idx)

    def follow(self,q,keep,allowed,day):
        """Expand a distinctive seed through at most two exact, sparse cross-file IDs."""
        used=set()
        trails=[]
        seeds=[]
        # Dates and common numeric units must not act as identity links.
        labels={w for w in tokens(q) if len(w)>=2 and not w.isnumeric() and
                len(self.post.get(w,()))<=max(3,len(self.rows)//100)}
        for _,n,_ in keep:
            if n in self.codes and labels.intersection(self.freq[n][0]):
                seeds.append(([n],[]))
        for depth in range(2):
            step=[]
            for chain,via in seeds[:6]:
                paths={self.rows[j-1]['path'] for j in chain}
                for code in sorted(self.codes.get(chain[-1],set())):
                    if code in via or code in used:
                        continue
                    peers=[i for i in self.links[code] if self.rows[i-1]['path'] in allowed-paths]
                    if not peers or len(peers)>12:
                        continue
                    used.add(code)
                    def window(i):
                        return evidence.effective(self.files[self.rows[i-1]['path']]['meta'],day)
                    peers.sort(key=lambda i: (window(i)!='inside',window(i)=='outside',i))
                    for i in peers:
                        route=chain+[i]
                        codes=via+[code]
                        hit=dict(chain=route,via=codes)
                        if day:
                            hit['window']=window(i)
                        trails.append(hit)
                        step.append((route,codes))
                        if len(trails)>=10:
                            return trails
            seeds=step
        return trails

    def query(self,qid,q,k,only='*'):
        if k < 1 or not q.strip():
            raise ValueError('need nonempty query, k >= 1')
        paths = [p for p in self.by_doc if only=='*' or
                 any(glob_match(t,only) for t in [p]+self.files[p]['aliases'])]
        allowed=set(paths)
        terms=set(tokens(q))
        phrases=[searchable(t) for t in re.findall(r'["“]([^"”]+)["”]',q)]
        if len(terms)==1 and not phrases:
            single=next(iter(terms))
            if re.fullmatch(r'[\u3400-\u9fff]',single):
                phrases=[single]
        nrows=sum(len(self.by_doc[p]) for p in paths)
        average=sum(self.freq[n][1] for p in paths for n in self.by_doc[p])/max(1,nrows) or 1
        idf={t:math.log(1+(len(self.rows)-len(self.post.get(t,()))+.5)/(len(self.post.get(t,()))+.5)) for t in terms}
        candidates={n for t in terms for n in self.post.get(t,())}
        if phrases:
            candidates.update(n for p in paths for n in self.by_doc[p])
        hits=[]
        doc_counts=Counter()
        administrative=set()
        scope=evidence.Scope(q)
        kinds={}
        for n in sorted(candidates):
            x=self.rows[n-1]
            p=x['path']
            if p not in allowed:
                continue
            counts,length=self.freq[n]
            direct=terms.intersection(counts)
            phrase_hit=any(t in self.words[n] for t in phrases)
            typ,extra=self.boundaries.get(n,('',set()))
            joint=bool(extra.intersection(direct))
            if typ and phrases and not phrase_hit:
                left,right=self.words[n].rstrip(),self.words[n+1].lstrip()
                if typ=='dehyphen':
                    left=left.rstrip('-\u2010\u00ad')
                joined=left+(' ' if typ=='space' else '')+right
                for term in phrases:
                    start=joined.find(term)
                    if start>=0 and start<len(left)<start+len(term):
                        joint=phrase_hit=True
                        break
            if not direct and not phrase_hit:
                continue
            score=sum(idf[t]*counts[t]*2.3/(counts[t]+1.3*(.4+.6*length/average)) for t in sorted(direct))
            score+=4*phrase_hit + .3*len(terms & self.headings[x['section']]) + .2*len(terms & self.hints[p])
            if joint:
                score+=.25
            typ=evidence.kind(self.files[p],x)
            kinds[n]=typ
            if typ!='text':
                administrative.add(n)
            parts=[n,n+1] if joint else [n]
            header=evidence.table_header(self.rows,n)
            head_id=self.by_doc[p][0]
            if header and typ=='text' and self.rows[head_id-1]['text'].startswith(header):
                parts=[head_id]+parts
            context=' '.join(self.rows[i-1]['text'] for i in parts if i==n or i>n)
            score=scope.rerank(self.files[p],x,context,score,typ,len(terms & self.headings[x['section']]),bool(header))
            if typ=='text' and n==head_id and p.lower().endswith(('.csv','.tsv')) and len(self.by_doc[p])>1:
                score*=.45
            doc_counts[p]+=1
            hits.append((round(score,5),n,parts))
        hits.sort(key=lambda h:(-h[0],h[1]))
        selected, seen=[], set()
        for h in hits:
            p=self.rows[h[1]-1]['path']
            if p not in seen:
                seen.add(p)
                selected.append(h)
            if len(selected)>=max(1,(k+1)//2):
                break
        chosen={h[1] for h in selected}
        keep=(selected+[h for h in hits if h[1] not in chosen])[:k]
        result=[dict(n=n,parts=parts,score=score,kind=kinds[n])
                for score,n,parts in keep]
        hints=[p for p in paths if self.hints[p]&terms and p not in doc_counts]
        extra={}
        if scope.day:
            extra['date_hint']=scope.day
        trails=self.follow(q,keep,allowed,scope.day)
        if trails:
            extra['linked']=trails
        return dict(qid=qid,query=q,k=k,only=only,searched_files=len(paths),searched_segments=nrows,**extra,
                    intent=scope.intent,assessment=scope.summary(hits,self.files,self.rows,kinds),flags=dict(scope.flags),
                    body_hits=len(hits)-len(administrative),administrative_hits=len(administrative),by_file=dict(doc_counts),metadata_only=hints,top=result)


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





ARTIFACTS=('catalog.json','policy.json','index.json','operations.json','search.jsonl')


def build(root, out, policy):
    if link(Path(root)) or link(Path(out)):
        raise ValueError('use real directories')
    root,out=Path(root).resolve(),Path(out).resolve()
    if root.is_relative_to(out) or out.is_relative_to(root):
        raise ValueError('source and output must be separate')
    folder=under(out,'kb')
    if folder.exists() and any(folder.iterdir()):
        raise ValueError('existing kb preserved; build in a new output directory')
    catalog,rows=inventory(root,policy)
    folder.mkdir(parents=True,exist_ok=True)
    # Metadata is stored just once, on the corresponding file record.
    compact={k:v for k,v in policy.items() if k!='meta'}
    write(folder/'policy.json',dump(compact))
    write(folder/'catalog.json',dump(catalog))
    write(folder/'search.jsonl','')
    log=dict(originals='read only',recoveries=restore(root,out,catalog,policy.get('restore',{})),
             cleanup='keep original files; rebuild into a fresh folder if versions or access change')
    write(folder/'operations.json',dump(log))
    b=Book(out,root,rows)
    write(folder/'index.json',dump(b.lex.export()))
    print(dump(dict(counts=catalog['counts'],segments=len(rows),changes=log['recoveries'])))
    for f in catalog['files'][:52]:
        md=f.get('meta',{})
        print(f['state'],f['path'],md.get('id',''),md.get('version',''),md.get('status',''),
              f.get('span',''),f.get('first_text') or f.get('canonical','') or f.get('error',''))
    return b


def validate_questions(case,result):
    """Enforce ID completeness only when the task unambiguously declares an answers array."""
    expected=[str(qid) for group,qid,text in question_set(case) if group=='questions']
    answers=result.get('answers')
    source=case.get('questions')
    if not expected or not isinstance(answers,list):
        return
    if not isinstance(source,list) or not all(isinstance(x,dict) and any(k in x for k in ('qid','question_id','id')) for x in source):
        return
    actual=[str(next((a[k] for k in ('qid','question_id','id') if k in a),'')) for a in answers if isinstance(a,dict)]
    if len(answers)!=len(expected) or (any(actual) and Counter(expected)!=Counter(actual)):
        raise ValueError('missing, repeated or unknown question IDs: expected '+str(expected)+' got '+str(actual))


class Book:
    def __init__(self,out,root,rows=None):
        self.out=Path(out)
        self.root=Path(root)
        self.folder=self.out/'kb'
        self.catalog=read(self.folder/'catalog.json')
        self.by_path={f['path']: f for f in self.catalog['files']}
        self.operations=read(self.folder/'operations.json')
        self.policy=read(self.folder/'policy.json')
        self.policy['meta']={p:f['meta'] for p,f in self.by_path.items() if f.get('meta')}
        if rows is None:
            cat,rows=inventory(self.root,self.policy)
            if cat!=self.catalog:
                raise ValueError('source, parser or policy drift; compare and rebuild separately')
        self.rows=rows
        self.lex=Lexicon(self.rows,self.by_path)

    def row(self,n):
        if type(n) is not int or not 1<=n<=len(self.rows):
            raise ValueError('invalid segment '+str(n))
        return self.rows[n-1]

    def cite(self,n,phrase=None,alias=None):
        x=self.row(n)
        f=self.by_path[x['path']]
        chosen=f if alias is None else self.by_path[alias]
        if chosen.get('canonical')!=x['path'] or chosen.get('sha256')!=f['sha256']:
            raise ValueError('not an exact alias of this content')
        if chosen.get('integrity_issue'):
            raise ValueError('unresolved declared SHA-256 mismatch')
        text=x['text']
        phrase=text.strip() if phrase is None else phrase
        if not isinstance(phrase,str) or not phrase.strip() or phrase not in text:
            raise ValueError('quote does not match segment '+str(n))
        start=x['offset']+text.index(phrase)
        md=chosen['meta']
        ref=dict(segment=n,path=chosen['path'],sha256=f['sha256'],
                 version=md.get('version') or 'sha256:'+f['sha256'][:16],locator=x['loc'],
                 chars=[start,start+len(phrase)],quote=phrase)
        if 'id' in md:
            ref['source_id']=md['id']
        for k in ('valid_from','valid_to','valid_until'):
            if md.get(k):
                ref[k]=md[k]
                if md.get('registry'):
                    ref['registry']=md['registry']
        if alias and chosen['path']!=x['path']:
            ref['indexed_as']=x['path']
        return ref

    def refs(self,*ids):
        return [self.cite(*n) if isinstance(n,(tuple,list)) else self.cite(n) for n in ids]

    def measure(self,request):
        return evidence.measure(self,request,glob_match)

    def expand(self,data,dates=None,day=None):
        if isinstance(data,list):
            return [self.expand(x,dates,day) for x in data]
        if isinstance(data,dict):
            if dates:
                ident=next((str(data[k]) for k in ('qid','question_id','id') if k in data),None)
                day=dates.get(ident,day)
            if set(data)=={'$measure'}:
                spec=dict(data['$measure'])
                if day and spec.get('mode','eligible')=='eligible' and 'as_of' not in spec:
                    if not any(str(v)==day and str(k).lower() in ('date','day','measurement_date','日期','测量日')
                               for k,v in spec.get('where',{}).items()):
                        spec['as_of']=day
                return self.measure(spec)
            if set(data)=={'$refs'}:
                return self.refs(*data['$refs'])
            if set(data)=={'$cite'}:
                return self.refs(data['$cite'])[0]
            return {k:self.expand(v,dates,day) for k,v in data.items()}
        return data

    def show(self,n,full=False,q=''):
        x=self.row(n)
        text=x['text']
        if not full and len(text)>210:
            words=set(tokens(q))
            low=searchable(text)
            pos=max((low.find(t) for t in words if low.find(t)>=0),default=0)
            a=min(len(text)-210,max(0,pos-80))
            text=('…' if a else '')+text[a:a+210]+('…' if a+210<len(text) else '')
        f=self.by_path[x['path']]
        stamp=' '.join(str(f['meta'][k]) for k in ('id','version','status') if k in f['meta'])
        dates=' '.join(k+'='+str(f['meta'][k]) for k in ('valid_from','valid_to','valid_until') if k in f['meta'])
        hint=evidence.reading_hint(x['section'],x['text'],Path(x['path']).suffix.lower())
        print(n,x['path'],stamp,dates,x['loc'],'|',text+hint)

    def search(self,qid,query,k=6,only='*',show=True):
        rec=self.lex.query(qid,query,k,only)
        if not (self.folder/'check.json').exists():
            with (self.folder/'search.jsonl').open('a',encoding='utf-8',newline='\n') as fp:
                fp.write(dump(rec)+'\n')
        if show:
            print('Q',qid,rec['intent'],rec['assessment'],'text hits',rec['body_hits'],'administrative hits',rec['administrative_hits'],'jointly in',len(rec['by_file']),
                  'docs of',rec['searched_files'],'metadata only',rec['metadata_only'][:6])
            seen=set()
            for h in rec['top']:
                if h['kind']!='text':
                    print('['+h['kind']+']')
                for n in h['parts']:
                    if n not in seen:
                        self.show(n,q=query)
                        seen.add(n)
            for link in rec.get('linked',[]):
                print('Cross-file lead',link['chain'],link['via'],link.get('window',''))
                for n in link['chain']:
                    path=self.row(n)['path']
                    head=self.lex.by_doc[path][0]
                    if path.lower().endswith(('.csv','.tsv')) and head not in seen:
                        self.show(head)
                        seen.add(head)
                    if n not in seen:
                        self.show(n,q=query)
                        seen.add(n)
        return rec

    def validate(self,result,case=None):
        if read(self.folder/'index.json')!=self.lex.export():
            raise ValueError('document index drift')
        planned=self.policy.get('restore',{})
        if {r['target']:r['source'] for r in self.operations['recoveries']}!=planned:
            raise ValueError('recovery plan mismatch')
        for rec in self.operations['recoveries']:
            if rec.get('checked'):
                dst=under(self.out,rec['target'])
                if sha(dst.read_bytes())!=rec['sha256'] or self.by_path[rec['source']]['sha256']!=rec['sha256']:
                    raise ValueError('recovery mismatch '+rec['target'])
        records=[json.loads(x) for x in load(self.folder/'search.jsonl').split('\n') if x.strip()]
        for r in records:
            if self.lex.query(r['qid'],r['query'],r['k'],r['only'])!=r:
                raise ValueError('search drift '+str(r['qid']))
        question_map={}
        if case is not None:
            data=case if isinstance(case,dict) else read(case)
            if 'case_id' in data and result.get('case_id')!=data['case_id']:
                raise ValueError('case_id mismatch')
            missing=fields(data.get('output_contract',{}))-set(result)
            if missing:
                raise ValueError('missing contract keys '+str(sorted(missing)))
            validate_questions(data,result)
            question_map={str(qid):q for group,qid,q in question_set(data)
                          if group in ('questions','qa_questions')}
        refs=[]

        def check(obj,at):
            if isinstance(obj,dict):
                if {'selection','matched_rows','state','distinct_values','evidence'}<=set(obj):
                    if self.measure(obj['selection'])!=obj:
                        raise ValueError('table result changed at '+at)
                if obj.get('quote') and 'segment' not in obj:
                    raise ValueError('unanchored quote at '+at)
                if 'segment' in obj and any(k in obj for k in ('quote','locator','chars','sha256')):
                    ref=self.cite(obj['segment'],obj.get('quote'),obj.get('path'))
                    if any(obj.get(k)!=v for k,v in ref.items()):
                        raise ValueError('citation mismatch at '+at)
                    refs.append(obj['segment'])
                for k,x in obj.items():
                    check(x,at+'/'+str(k))
            elif isinstance(obj,list):
                for i,x in enumerate(obj):
                    check(x,at+'/'+str(i))
        check(result,'')
        review=evidence.semantics(self,question_map,result.get('answers'))
        return dict(contract_checked=case is not None, checked_entries=len(self.by_path),
                    unique_hashes=self.catalog['unique_hashes'],queries_replayed=len(records),
                    checked_citations=len(refs),distinct_segments=len(set(refs)),
                    answer_checks=review,
                    caveat='Location and scope checks do not replace scientific judgement.')

    def publish(self,result,case=None):
        data=read(case) if case and not isinstance(case,dict) else case or {}
        dates={str(i):evidence.question_day(q) for group,i,q in question_set(data)
               if group in ('questions','qa_questions') and not re.search(
                   r'次日|前一天|翌日|当天和|今天|现在|今日|上月|次月|previous day|next day|today',q,re.I)}
        payload=dump(self.expand(result,dates))
        fresh=Book(self.out,self.root)
        report=fresh.validate(json.loads(payload),case)
        print(dump(report))
        report['result_sha256']=sha(payload.encode())
        report['artifacts']={n:sha((self.folder/n).read_bytes()) for n in ARTIFACTS}
        write(self.out/'result.json',payload)
        write(self.folder/'check.json',dump(report))
        if (sha((self.out/'result.json').read_bytes())!=report['result_sha256']
                or read(self.folder/'check.json')!=report):
            raise ValueError('post-write readback mismatch')
        saved=read(self.out/'result.json')
        if isinstance(saved.get('answers'),list):
            for row in saved['answers']:
                if isinstance(row,dict):
                    print('逐题复读',dump({k:v for k,v in row.items() if k not in ('evidence','sources','citations')}))
        if not report['checked_citations']:
            print('No typed citations; verify abstentions or externally bound evidence.')
        return report


def replay(root,out,case=None):
    folder=Path(out)/'kb'
    audit=read(folder/'check.json')
    if sha((Path(out)/'result.json').read_bytes())!=audit['result_sha256']:
        raise ValueError('result changed')
    for name in ARTIFACTS:
        if audit['artifacts'].get(name)!=sha((folder/name).read_bytes()):
            raise ValueError('artifact changed '+name)
    report=Book(out,root).validate(read(Path(out)/'result.json'),case)
    if any(audit.get(k)!=v for k,v in report.items() if k!='contract_checked' and (case is not None or k!='answer_checks')):
        raise ValueError('verification record drift')
    print(dump(report))
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='op',required=True)
    for name in ['batch','search','show','finish','verify','measure']:
        cmd=sub.add_parser(name)
        cmd.add_argument('root')
        cmd.add_argument('out')
        if name in ('batch','finish','verify'):
            cmd.add_argument('--case')
        if name in ('batch','search'):
            cmd.add_argument('-k',type=int,default=6)
            cmd.add_argument('--only',default='*')
        if name=='batch':
            cmd.add_argument('--policy')
            cmd.add_argument('--registry')
            for opt in ('deny','prefer','exclude','restore','query'):
                cmd.add_argument('--'+opt, action='append',default=[])
        elif name=='measure':
            cmd.add_argument('table')
            cmd.add_argument('column')
            cmd.add_argument('--as-of')
            cmd.add_argument('--to-unit')
            cmd.add_argument('filters',nargs='+')
            cmd.add_argument('--mode',choices=['eligible','current','history','all'],default='eligible')
        elif name=='search':
            cmd.add_argument('query',nargs='+')
        elif name=='show':
            cmd.add_argument('ids',type=int,nargs='+')
            cmd.add_argument('-r',type=int,default=1)
        elif name=='finish':
            cmd.add_argument('draft')
    args=p.parse_args()
    if args.op=='measure':
        where=dict(s.split('=',1) for s in args.filters)
        if len(where)!=len(args.filters):
            raise ValueError('do not repeat a filter field')
        req=dict(files=args.table,field=args.column,where=where,mode=args.mode)
        if args.as_of:
            req['as_of']=args.as_of
        if args.to_unit:
            req['to_unit']=args.to_unit
        m=Book(args.out,args.root).measure(req)
        print(dump(m))
        return
    if args.op=='verify':
        replay(args.root,args.out,args.case)
        return
    if args.op=='finish':
        Book(args.out,args.root).publish(read(args.draft),args.case)
        return
    if args.op=='show':
        b=Book(args.out,args.root)
        seen=set()
        for n in args.ids:
            path=b.row(n)['path']
            for i in range(max(1,n-args.r),min(len(b.rows),n+args.r)+1):
                if i not in seen and b.row(i)['path']==path:
                    b.show(i,True)
                    seen.add(i)
        return
    if args.op=='batch':
        policy=read(args.policy) if args.policy else {}
        for field in ('deny','prefer','exclude'):
            if getattr(args,field):
                policy.setdefault(field,[]).extend(getattr(args,field))
        for s in args.restore:
            name,source=s.split('=',1)
            policy.setdefault('restore',{})[name]=source
        if args.registry:
            registry(args.root,args.registry,policy)
        case=read(args.case) if args.case else {}
        b=build(args.root,args.out,policy)
        pending=[(qid,query) for _,qid,query in question_set(case)]
    else:
        b=Book(args.out,args.root)
        pending=[]
    for s in args.query:
        qid,sep,query=s.partition('=')
        pending.append((qid if sep else '',query if sep else s))
    if not pending:
        print('No question recognized; use search ROOT OUT "id=terms".')
    for i,(qid,text) in enumerate(pending):
        b.search(qid,text,args.k,args.only,show=i<15)
    if len(pending)>15:
        print('Further questions logged in kb/search.jsonl')


if __name__=='__main__':
    main()
