"""Classify a research collection into a recoverable, portable shelf."""
import csv
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import unicodedata
from collections import defaultdict
from pathlib import Path
from inspect_files import META, digest, i_doi, inventory, view
from shelf import (check, child, encoded, load, lookup, make_index, norm, replace,
                   restore, transfer, verify)

def seq(x):
    return x if isinstance(x,list) else ([] if x is None else [x])

def clean(s,n=90):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',unicodedata.normalize('NFC',str(s)))
    s = re.sub(r'\s+',' ',s).strip('. ')
    s = s.encode()[:n].decode('utf8','ignore').rstrip('. ') or '_'
    return '_'+s if re.match(r'^(CON|NUL|AUX|PRN|LPT\d|COM\d)(\.|$)',s,re.I) else s

def ref_table(inv):
    refs = {r['path']:r for r in inv['sources']}
    refs.update({r['ref']:r for r in inv['sources']})
    return refs

def quote_at(row,loc,s):
    return {'source':row['path'],'loc':loc,'quote':s}

def auto_labels(row,lines,rules):
    """Positive mentions in front matter/body, ignoring simple negations and citations."""
    evidence = {}
    for loc,line in lines[:250]:
        if re.match(r'^(?:#+\s*)?(references\b|参考文献|bibliography\b)',line,re.I):
            break
        for label,terms in rules.items():
            for term in seq(terms):
                t = norm(term)
                if not t:
                    continue
                rx = (r'(?<![a-z0-9])' if re.match('[a-z0-9]',t) else '')+re.escape(t)+(
                    r'(?![a-z0-9])' if re.search('[a-z0-9]$',t) else '')
                for m in re.finditer(rx,norm(line)):
                    left = norm(line)[max(0,m.start()-40):m.start()]
                    right = norm(line)[m.end():m.end()+32]
                    if re.search(r'\b(no|not|without|excluding|unrelated to|unlike)\b[^.,;]{0,24}$|[未没非不无排除][^，。；]{0,8}$',left):
                        continue
                    if re.match(r'.{0,9}?(不在|未涉及|除外|无关|被排除|is excluded|was excluded)',right):
                        continue
                    pos = max(0,m.start()-52)
                    evidence.setdefault(label,quote_at(row,loc,line[pos:pos+155]))
    return evidence

class Curator:
    def __init__(self,root,work,plan,inv):
        self.root,self.work,self.plan,self.inv = root,work,plan,inv
        self.refs = ref_table(inv)
        self.rules = plan.get('rules',{})
        self.vocab = set(plan.get('vocabulary',[]))
        self.rows = []
        self.lines = {}
        self.relations = []
        self.seen = set()
        self.aux = set()
        self.by_id = {}

    def read(self,row):
        if row['path'] not in self.lines:
            self.lines[row['path']] = view(self.work,row) if row.get('ref') else []
        return self.lines[row['path']]

    def citation(self,row,q):
        raw = str(q)
        if '|' in raw and (raw.partition('|')[0] in self.refs or re.match(r'^S[0-9]+\|',raw)):
            ref,raw = raw.split('|',1)
            row = self.refs.get(ref)
        if row and norm(raw):
            for loc,s in self.read(row):
                if raw in s:
                    return quote_at(row,loc,raw)
                if norm(raw) in norm(s):
                    return quote_at(row,loc,s)
        return None

    def supports(self,row,ident,quote,field=None):
        """Only a propositional quote. A sidecar must explicitly identify this record."""
        if not quote:
            return False
        src = self.refs[quote['source']]
        line = next((v for loc,v in self.read(src) if loc==quote['loc']),'')
        own = src['path']==row['path'] or src['sha256'] and src['sha256']==row['sha256']
        if not own:
            named = src['path'] in self.aux and (Path(row['path']).name in line or
                     re.search(r'(?<![a-zA-Z0-9])'+re.escape(ident)+r'(?![a-zA-Z0-9])',line))
            if not named:
                return False
        if field in ('year','doi','journal','version'):
            if re.search(r'download|accessed|retrieved|local update|imported|administra|下载|行政|入库|复核日期|采集日期|借出',line,re.I):
                return False
        if own:
            for loc,txt in self.read(src):
                if re.match(r'^(?:#+\s*)?(references\b|参考文献|bibliography\b)',txt,re.I):
                    return False
                if loc==quote['loc']:
                    break
        return True

    def curate(self,d):
        key = d['src']
        row = self.refs.get(key)
        if not row and self.plan.get('material_root'):
            prefix = self.plan['material_root'].rstrip('/')+'/'
            if not key.startswith(prefix):
                key = prefix+key
            row = self.refs.get(key)
        if not row:
            check(d.get('missing') is True,'unknown src '+str(key)+' (mark confirmed absent with missing:true)')
            check(not child(self.root,key).exists(),'existing path marked missing '+key)
            row = dict(path=key,sha256=None,mode=None,bytes=None,reader=None,metadata={},metadata_evidence={},issues=['missing'])
        name = row['path']
        ident = str(d.get('id',row.get('ref',name)))
        check(ident.strip() and ident not in self.by_id,'duplicate/empty id '+ident)
        check(name not in self.seen,'repeated path, use aliases: '+name)
        check(name not in self.aux,'aux listed as primary '+name)
        self.seen.add(name)
        issues = list(row['issues'])
        evidence = []
        for q in seq(d.get('evidence')):
            hit = self.citation(row,q)
            if hit and (hit['source']==name or self.supports(row,ident,hit)):
                evidence.append(hit)
            else:
                issues.append('unbound_quote:'+str(q)[:70])
        fields = {f:row['metadata'].get(f) for f in META}
        field_sources = {f:[quote_at(row,m['loc'],m['quote']) for m in details]
                         for f,details in row['metadata_evidence'].items()}
        for f in META:
            if f in row['metadata_evidence'] and f not in row['metadata']:
                issues.append('conflicting_headers:'+f)
            if f not in d:
                continue
            val = d[f]
            if val is None:
                fields[f] = None
                continue
            if f=='doi':
                val = i_doi(val)
                if not val:
                    fields[f] = None
                    issues.append('invalid_doi')
                    continue
            if f=='year' and not re.fullmatch(r'\d{4}',str(val)):
                issues.append('invalid_year')
                fields[f] = None
                continue
            explicit = d.get('field_quotes',{}).get(f)
            proofs = ([self.citation(row,explicit)] if explicit else
                      [c for c in evidence if c['source']==name and norm(val) in norm(c['quote'])])
            proofs = [q for q in proofs if self.supports(row,ident,q,f) and norm(val) in norm(q['quote'])]
            if not explicit and f in ('year','doi','version'):
                labels = {'year':r'year|publish|copyright|年份|出版|年卷|©',
                          'doi':r'doi|10\.\d{4,9}/',
                          'version':r'version|版本|preprint|accepted|published|修订|正式版|预印本'}
                proofs = [q for q in proofs if re.search(labels[f],q['quote'],re.I)]
            if norm(fields[f])!=norm(val):
                if not proofs:
                    issues.append('unverified:'+f)
                    continue
                if fields[f]:
                    issues.append('different_value:'+f)
                fields[f] = val
                field_sources.setdefault(f,[]).extend(proofs)
        matched = auto_labels(row,self.read(row),self.rules)
        tag_sources = {}
        support = d.get('support',{})
        specified = 'tags' in d or bool(support)
        for tag in seq(d.get('tags',list(support) or list(matched))):
            tag = str(tag).strip()
            if not tag or self.vocab and tag not in self.vocab:
                issues.append('out_of_vocabulary:'+tag)
                continue
            if tag in support:
                possible = [self.citation(row,q) for q in seq(support[tag])]
            else:
                possible = [q for q in evidence if q['source']==name and norm(tag) in norm(q['quote'])]
                if tag in matched:
                    possible.append(matched[tag])
            bound = [q for q in possible if self.supports(row,ident,q)]
            if bound:
                tag_sources[tag] = bound
            else:
                issues.append('unverified_tag:'+tag)
        for proofs in tag_sources.values():
            for q in proofs:
                if q not in evidence:
                    evidence.append(q)
        if not tag_sources and not (self.plan.get('allow_untagged') and evidence):
            issues.append('insufficient_topic')
        primary = d.get('primary') or next(iter(tag_sources),'待核')
        if primary not in tag_sources and 'primary' in d and not self.plan.get('allow_untagged'):
            issues.append('check_primary:'+str(primary))
            primary = next(iter(tag_sources),'待核')
        if d.get('hold'):
            issues.append(str(d['hold']))
        if d.get('confidence') in ('low','低'):
            issues.append('low_confidence')
        if row.get('ref') and not specified and not self.rules:
            issues.append('needs_decision')
        kind = d.get('kind') or ('数据' if Path(name).suffix.lower() in ['.csv','.tsv'] else '资料')
        result = {**{k:row.get(k) for k in ('path','ref','sha256','mode','bytes','reader')},**fields,
                  'metadata_evidence':field_sources,'id':ident,'aliases':seq(d.get('aliases')),
                  'tags':list(tag_sources),'tag_evidence':tag_sources,'primary':primary,'kind':kind,
                  'evidence':evidence,'issues':issues,'reason':d.get('reason') or
                  ('rules: '+', '.join(tag_sources) if tag_sources else '待核实资料与主题'),
                  'missing_fields':[f for f in META if not fields[f]],
                  'canonical_id':ident,'target':None,'confidence':d.get('confidence','medium')}
        if self.plan.get('material_root'):
            rel = Path(name).relative_to(self.plan['material_root']).as_posix()
            check(rel!='.' and '..' not in Path(rel).parts,'check material_root')
            result['source'] = name
            result['path'] = rel
        if d.get('dest'):
            result['dest'] = d['dest']
        self.rows.append(result)
        self.by_id[ident] = result

    def connect(self,keep):
        buckets = defaultdict(list)
        for r in self.rows:
            if r['sha256']:
                buckets[r['sha256']].append(r)
        for sha,rows in buckets.items():
            winner = min(rows,key=lambda r:(r['id'] not in keep,len(r['issues']),r['path']))
            for r in rows:
                if r!=winner:
                    r['canonical_id'] = winner['id']
                    self.relations.append({'from':r['id'],'type':'identical_bytes','to':winner['id'],
                                           'basis':'sha256 '+sha,'action':'reuse one copy, retain both source paths'})
                    if 'needs_decision' in r['issues'] and winner['tags']:
                        for k in ('tags','tag_evidence','evidence','primary','kind','reason'):
                            r[k] = winner[k]
                        r['issues'] = [q for q in r['issues'] if q not in ('needs_decision','insufficient_topic')]
                    if set(r['tags'])!=set(winner['tags']):
                        winner['issues'].append('alias_tag_conflict')
                        r['issues'].append('alias_tag_conflict')
        confirmed = set()
        for link in self.plan.get('relations',[]):
            a,kind,b,note = link
            a,b = str(a),str(b)
            check(a in self.by_id and b in self.by_id and a!=b and str(note).strip(),'check relation '+str(link))
            confirmed.add(frozenset([a,b]))
            self.relations.append({'from':a,'type':kind,'to':b,'basis':note,'action':'retain individual records'})
        title_map,doi_map = defaultdict(list),defaultdict(list)
        for r in self.rows:
            if r['canonical_id']!=r['id']:
                continue
            if r['title']:
                title_map[re.sub(r'\W','',norm(r['title']))].append(r)
            if r['doi']:
                doi_map[norm(r['doi'])].append(r)
        for label,groups in [('title',title_map),('doi',doi_map)]:
            for key,group in groups.items():
                if not key or len(group)<2:
                    continue
                a = group[0]
                for b in group[1:]:
                    if frozenset([a['id'],b['id']]) in confirmed:
                        continue
                    self.relations.append({'from':a['id'],'type':'review_same_'+label,'to':b['id'],
                                           'basis':key,'action':'compare original and authority record, keep separate'})
                    if label=='doi' and norm(a['title'])!=norm(b['title']):
                        for c in (a,b):
                            c['issues'].append('doi_conflict')

    def prepare(self):
        for x in self.plan.get('aux',[]):
            check(x in self.refs,'unknown aux '+str(x))
            self.aux.add(self.refs[x]['path'])
        self.aux.update(r['path'] for r in self.inv['sources'] if r['path'] in ('case.json','task.md'))
        keep = set()
        for d in self.plan.get('items',[]):
            self.curate(d)
            if d.get('keep'):
                keep.add(self.rows[-1]['id'])
        for r in self.inv['sources']:
            if r['path'] not in self.aux and r['path'] not in self.seen:
                self.curate({'src':r['ref']})
        self.connect(keep)
        names = set()
        for r in self.rows:
            r['issues'] = sorted(set(r['issues']))
            r['state'] = ('missing' if 'missing' in r['issues'] else 'skipped' if not r['sha256']
                          else 'duplicate' if r['canonical_id']!=r['id'] else 'review' if r['issues'] else 'filed')
            if r['issues']:
                r['confidence'] = 'low'
            if r['state'] not in ('filed','review'):
                continue
            meta = {k:r.get(k) or v for k,v in dict(author='佚名',year='n.d.',title=Path(r['path']).stem,
                    doi='no-doi',version='unknown',id=r['id'],journal='unknown',primary=r['primary'],kind=r['kind']).items()}
            for k,v in meta.items():
                meta[k] = clean(v,40 if k=='author' else 95)
            template = self.plan.get('template','{author}-{year}-{title}')
            check(re.fullmatch(r'(?:[^{}]|\{[a-z_]+\})+',template),'invalid template')
            fname = clean(template.format(**meta),145)
            ext = Path(r['path']).suffix
            ext = '.'+clean(ext[1:],14) if ext else ''
            levels = self.plan.get('levels',['primary','kind'])
            category = [clean(meta[l],45) for l in levels]
            if r['state']=='review':
                category = ['待核',clean(r['kind'],45)]
            dest = r.pop('dest',None) or '/'.join(['library']+category+[fname+ext])
            check(dest.startswith('library/'),'dest must be under library/')
            if norm(dest) in names:
                base = Path(dest)
                dest = (base.parent/(base.stem+'--'+r['sha256'][:10]+base.suffix)).as_posix()
                r['collision'] = 'disambiguated with hash'
            check(norm(dest) not in names,'unresolved collision '+dest)
            names.add(norm(dest))
            r['target'] = dest
        for r in self.rows:
            if r['state']=='duplicate':
                r['target'] = self.by_id[r['canonical_id']]['target']
        return self.rows


def tsv(rows):
    columns = 'id path target state canonical_id primary tags kind title author year journal doi version aliases sha256 mode bytes issues reason'.split()
    fp = io.StringIO()
    writer = csv.writer(fp,delimiter='\t',lineterminator='\n')
    writer.writerow(columns)
    for r in rows:
        values = []
        for k in columns:
            v = r[k]
            text = '; '.join(map(str,v)) if isinstance(v,list) else str(v) if v is not None else ''
            values.append("'"+text if text.lstrip().startswith(('=','+','-','@')) else text)
        writer.writerow(values)
    return fp.getvalue()

def contract(case):
    spec = case.get('output_contract',{})
    if isinstance(spec,dict):
        for k in ('required','required_fields','fields','properties'):
            if isinstance(spec.get(k),(list,dict)):
                spec = spec[k]
                break
    if isinstance(spec,dict):
        return list(spec)
    if isinstance(spec,list):
        return [x if isinstance(x,str) else x.get('name') or x.get('field') for x in spec if isinstance(x,(str,dict))]
    return []

def check_result(case,path):
    obj = load(path)
    check(isinstance(obj,dict) and obj.get('case_id')==case.get('case_id'),'case_id mismatch')
    keys = [k for k in contract(case) if k and k not in obj]
    check(not keys,'missing fields (check original schema): '+str(keys))
    print('case_id and inferred top-level fields OK. Check inner types, paths and answers against the task.')

def snapshots(root,work,inv):
    for r in inv['sources']:
        if r['sha256']:
            check(digest(child(root,r['path']))==r['sha256'],'changed source, scan again '+r['path'])
        check(digest(work/'views'/(r['ref']+'.txt'))==r['view_sha256'],'changed text view '+r['ref'])

def build(root,work,out):
    inv = load(work/'inventory.json')
    plan = load(work/'plan.json') if (work/'plan.json').exists() else {}
    snapshots(root,work,inv)
    case = load(root/'case.json') if (root/'case.json').is_file() and not (root/'case.json').is_symlink() else {}
    cur = Curator(root,work,plan,inv)
    rows = cur.prepare()
    check(rows,'no materials found')
    out.mkdir(parents=True,exist_ok=True)
    check(os.access(out,os.W_OK),'output not writable')
    stamp = hashlib.sha256(encoded(inv)+json.dumps(plan,ensure_ascii=False).encode()).hexdigest()
    marker = child(out,'run.json')
    outputs = ['catalog.json','inventory.json','relations.json','changes.jsonl','index.json','catalog.tsv',
               'verify.json','recovery.json','lookups.json','shelf.py','inspect_files.py','result.json','plan.json']
    if marker.exists():
        old = load(marker)
        check(old.get('snapshot')==stamp,'new plan/input: use a fresh directory, preserve previous shelf')
        for name,sha in old.get('files',{}).items():
            f = child(out,name)
            check(not f.exists() or digest(f)==sha,'edited control file, preserve and build elsewhere '+name)
    else:
        for name in outputs:
            check(not child(out,name).exists(),'occupied control file '+name)
    for r in rows:
        if r['target']:
            target = child(out,r['target'])
            check(not target.exists() or target.is_file() and digest(target)==r['sha256'],
                  'destination changed, rebuild separately '+r['target'])
    def emit(name,b):
        replace(child(out,name),b if isinstance(b,(bytes,str)) else encoded(b,True))
    first = not marker.exists()
    if first:
        emit('run.json',{'snapshot':stamp,'phase':'copying'})
    emit('inventory.json',inv)
    emit('plan.json',json.dumps(plan,ensure_ascii=False,indent=2)+'\n')
    if not (out/'result.json').exists():
        emit('result.json',{'case_id':case.get('case_id',plan.get('case_id')),'status':'partial',
                            'resume':'inspect inventory.json, retry same build after resolving failure'})
    events = []
    logfile = child(out,'changes.jsonl')
    for r in sorted(rows,key=lambda x:x['state']=='duplicate'):
        event = {k:r[k] for k in ('id','path','mode','target','canonical_id','state','issues','sha256')}
        event['source'] = r.get('source',r['path'])
        if r['target']:
            try:
                action = transfer(child(root,event['source']),child(out,r['target']),r['sha256'])
                event.update(after_sha256=digest(child(out,r['target'])),action=action,
                             rollback='restore to separate root or switch back to unchanged original')
            except (OSError,ValueError) as e:
                if first:
                    events.append(dict(event,action='failed',reason=str(e)))
                    replace(logfile,b''.join(encoded(e) for e in events))
                raise
        else:
            event.update(action='no_copy',rollback='obtain missing data or permission, rescan in fresh directory')
        events.append(event)
    if first or not logfile.exists() or load(marker)['phase']!='ready':
        emit('changes.jsonl',b''.join(encoded(e) for e in events))
    emit('catalog.json',rows)
    emit('catalog.tsv',tsv(rows))
    emit('relations.json',cur.relations)
    for name in ('shelf.py','inspect_files.py'):
        emit(name,Path(__file__).with_name(name).read_bytes())
    index = make_index(out,rows)
    emit('index.json',encoded(index))
    index = load(out/'index.json')
    drill = {str(k):{'terms':seq(v),'hits':lookup(index,seq(v))} for k,v in plan.get('queries',{}).items() if v}
    emit('lookups.json',drill)
    with tempfile.TemporaryDirectory(dir=work) as directory:
        recovery = restore(out,rows,Path(directory))
    emit('recovery.json',recovery)
    report = verify(out,rows)
    report.update(input_snapshot=stamp,copies=len({r['target'] for r in rows if r['target']}),
                  paths=len(rows),aux=sorted(cur.aux),total_sources=len(inv['sources']),
                  source_folders_with_issues=[d for d in inv['folders'] if d['issues']],
                  unaccounted=sorted(set(r['path'] for r in inv['sources'])-cur.aux-cur.seen),
                  lookup_alias_failures=[(r['id'],a) for r in rows for a in r['aliases']
                                         if not any(m['id']==r['id'] for m in lookup(index,['alias:'+a]))])
    emit('verify.json',report)
    answers = plan.get('answers',{})
    result = {'case_id':case.get('case_id',plan.get('case_id')),'status':'partial',
              'items':rows,'relations':cur.relations,'answers':answers,
              'recovery':{'verified':recovery['matched'],'unavailable':recovery['unavailable'],'failed':recovery['failed'],
                          'test':'fresh temporary directory, per-source SHA-256 comparison, see recovery.json',
                          'command':'python -B -X utf8 shelf.py restore . ../new-empty-collection',
                          'scope':'original paths and bytes, no external systems, links, empty dirs, ACL or timestamps'},
              'uncertainty':{r['id']:r['issues'] for r in rows if r['issues']},
              'artifacts':dict(index='index.json',log='changes.jsonl',tool='shelf.py',manifest='catalog.tsv',
                               inventory='inventory.json',verification='verify.json',restore='recovery.json',
                               queries='lookups.json',relations='relations.json',records='catalog.json')}
    for k,v in plan.get('extra',{}).items():
        check(k not in result,'extra field conflicts with built-in '+k)
        result[k] = v
    pending = [k for k in contract(case) if k and k not in result]
    if pending:
        result['missing_contract_fields'] = pending
    if not (pending or result['uncertainty'] or report['failed'] or recovery['failed'] or
            report['unaccounted'] or report['lookup_alias_failures'] or report['source_folders_with_issues'] or
            case.get('questions') and not answers or plan.get('partial')):
        result['status'] = 'complete'
    if first or not (out/'result.json').exists() or load(marker)['phase']!='ready':
        emit('result.json',result)
    emit('run.json',dict(snapshot=stamp,phase='ready',
                         files={p:digest(out/p) for p in outputs if p!='result.json'}))
    print(json.dumps(dict(status=result['status'],paths=len(rows),copies=report['copies'],
                          restored=recovery['matched'],uncertainty=result['uncertainty'],
                          missing_fields=pending,queries={k:len(v['hits']) for k,v in drill.items()}),
                     ensure_ascii=False))

def main(cmd,source,workspace,output=None):
    root = Path(source).resolve(strict=True)
    work = Path(workspace).resolve()
    check(root.is_dir(),'input must be a directory')
    if cmd=='check':
        check_result(load(child(root,'case.json')),child(work,'result.json'))
        return
    dirs = [root,work]+([Path(output).resolve()] if output else [])
    for i,a in enumerate(dirs):
        for b in dirs[i+1:]:
            check(a!=b and a not in b.parents and b not in a.parents,'use separate input, work and output roots')
    if cmd=='scan':
        work.mkdir(parents=True,exist_ok=True)
        inv = inventory(root,work)
        for r in inv['sources']:
            r['view_sha256'] = digest(work/'views'/(r['ref']+'.txt'))
        replace(work/'inventory.json',encoded(inv,True))
        print('inventory.json + views/ saved in',work.name)
        if sum(r.get('bytes') or 0 for r in inv['sources'])<8_000_000:
            preview = []
            size = 0
            for r in inv['sources']:
                f = work/'views'/(r['ref']+'.txt')
                size += f.stat().st_size
                if size>38000:
                    break
                preview.append('--- '+r['ref']+' '+r['path']+' '+json.dumps(r['metadata'],ensure_ascii=False)+'\n'+f.read_text('utf8'))
            else:
                print('All nonempty extracted lines, including sidecars:')
                print(''.join(preview))
    elif cmd=='build' and output:
        build(root,work,dirs[-1])
    else:
        raise ValueError('desk.py scan INPUT WORK | build INPUT WORK OUTPUT | check INPUT OUTPUT')

if __name__=='__main__':
    try:
        main(*sys.argv[1:])
    except (ValueError,KeyError,TypeError,OSError) as e:
        raise SystemExit(f'Desk stopped ({type(e).__name__}): {e}. Inspect the plan and inventory; preserve prior outputs.')

