"""Build immutable research handoffs. Run with no parameters for usage."""
from collections import defaultdict
import csv
import json
from pathlib import Path
import re
import shutil
import sys

from vault import Scope, apart, check, copy_checked, dump, hashfile, inside, norm, read, require, restore, scan, seal
from indexer import build_index, extract, lineage, run_queries, suggestions

VERSION = '2.0.0'


def portable(s):
    out = re.sub(r'[\x00-\x1f<>:"/\\|?*]', '_', str(s)).strip('. ') or '_'
    if re.fullmatch(r'(?i:CON|PRN|NUL|AUX|LPT[0-9]|COM[0-9])(?:\..*)?', out):
        out = '_' + out
    return out[:72]


def claim_rows(src, recipe, inventory):
    """Read selected columns only. Bind each claim to its table and row."""
    result = list(recipe.get('records', []))
    for spec in recipe.get('tables',[]):
        name = spec['path']
        require(name in inventory, 'missing metadata table: '+name)
        p = inside(src,name)
        require(hashfile(p)==inventory[name]['sha256'],'metadata source changed')
        if p.suffix.lower() in ['.csv','.tsv']:
            sep = spec.get('delimiter','\t' if p.suffix.lower()=='.tsv' else ',')
            with p.open(encoding='utf-8-sig',newline='') as f:
                reader = csv.DictReader(f,delimiter=sep)
                require(reader.fieldnames and len(reader.fieldnames)==len(set(reader.fieldnames)),
                        'missing or duplicate column header')
                data = list(reader)
        else:
            data = read(p)
            for part in spec.get('key',[]):
                data = data[part]
        require(isinstance(data,list), 'table rows must form an array')
        for n,raw in enumerate(data,1):
            require(None not in raw,'surplus CSV cells')
            row = {k:raw[v] for k,v in spec['map'].items() if raw[v] not in ('',None)}
            if 'path' in row:
                row['path'] = spec.get('prefix','') + row['path']
            if isinstance(row.get('aliases'),str):
                row['aliases'] = [s.strip() for s in row['aliases'].split(spec.get('separator','|')) if s.strip()]
            row.update(fields={k:raw[v] for k,v in spec.get('fields',{}).items()},
                       source=f'{name}#record={n}')
            result.append(row)
    return result


def grouped(rows, inventory):
    """Merge claims about one record, with provenance and no last-writer wins."""
    groups = defaultdict(list)
    paths = set()
    for row in rows:
        path = row['path']
        require(isinstance(path,str) and path, 'missing path')
        key = str(row.get('id',path))
        groups[key].append(row)
        paths.add(path)
    for path in inventory:
        if path not in paths:
            require(path not in groups,'id collides with another path: '+path)
            groups[path].append({'path':path})
    for key,claims in groups.items():
        row = dict(id=key,claims=claims)
        for name in ('doc_id','path','role','target','expected_sha256','recover_from'):
            values = {str(c[name]) for c in claims if c.get(name) not in (None,'')}
            if name=='expected_sha256':
                values = {v.lower() for v in values}
                if len(values)>1 or any(not re.fullmatch('[a-f0-9]{64}',v) for v in values):
                    row['hash_conflicts'] = [dict(value=c[name],source=c.get('source')) for c in claims if c.get(name)]
                    continue
            require(len(values)<=1, f'{key}: contradictory {name}, assign distinct record IDs')
            if values:
                row[name] = values.pop()
        aliases = []
        fields = defaultdict(list)
        for c in claims:
            require(isinstance(c.get('aliases',[]),list), 'aliases must be an array')
            aliases.extend(str(a) for a in c.get('aliases',[]) if a)
            for name,value in c.get('fields',{}).items():
                if value not in ('',None,[]):
                    fields[name].append({'value':value,'source':c.get('field_sources',{}).get(name,c.get('source'))})
        row.update(aliases=list(dict.fromkeys(aliases)),field_sources={},fields={},conflicts={})
        for name,values in fields.items():
            row['field_sources'][name] = [v['source'] for v in values]
            if any(not v['source'] or v['value']!=values[0]['value'] for v in values):
                row['fields'][name] = None
                row['conflicts'][name] = values
            else:
                row['fields'][name] = values[0]['value']
        yield row


def plan(src, recipe, manifest):
    records, problems = [], []
    actual = {r['source']:r for r in manifest['entries'] if r['status']=='hashed'}
    scope = Scope(recipe.get('include'),recipe.get('exclude',[]))
    controls = set(recipe.get('controls', [])) | {t['path'] for t in recipe.get('tables',[])}
    by_hash = defaultdict(list)
    for path,row in actual.items():
        if path not in controls:
            by_hash[row['sha256']].append(path)
    for path in manifest['incomplete']:
        problems.append(dict(path=path, issue='unreadable, excluded or skipped', next='consult manifest before retry'))
    missing_controls = controls-actual.keys()
    if missing_controls:
        problems.append(dict(issue='missing control paths',paths=sorted(missing_controls)))
    rows = claim_rows(src,recipe,actual)
    non_scientific = {r['path'] for r in rows if r.get('role') in ('administrative','control')}
    for h,paths in by_hash.items():
        by_hash[h] = [p for p in paths if p not in non_scientific]
    links = defaultdict(list)
    for r in grouped(rows,actual):
        path = r['path']
        if scope.status(path)!='read':
            problems.append(dict(id=r['id'],issue='outside authorized scope',path=path))
            continue
        inside(src,path)
        observed = actual.get(path,{}).get('sha256')
        expected = r.get('expected_sha256','').lower()
        r.update(observed_sha256=observed,sha256=observed,target_request=r.pop('target',None))
        if r.get('hash_conflicts'):
            r.update(sha256=None,state='untrusted_hash_claims')
            problems.append(dict(id=r['id'],issue=r['state'],claims=r['hash_conflicts'],
                                 next='resolve conflicting or invalid fingerprints before export'))
        elif (expected and observed!=expected) or not observed:
            donor = r.get('recover_from')
            # Require evidence for the expected fingerprint itself. Do not match names or dates.
            matches = sorted(by_hash.get(expected,[]))
            fingerprint_sources = [c['source'] for c in r['claims'] if c.get('source') and
                                   str(c.get('expected_sha256','')).lower()==expected and expected]
            r.update(matching_backups=matches,hash_sources=fingerprint_sources)
            if not donor and matches and recipe.get('auto_recover') is True:
                donor = matches[0]
            if donor and donor in matches and fingerprint_sources:
                r.update(recovered_from=donor,sha256=expected,state='recovered' if not observed else 'replaced_in_copy')
            else:
                r.update(sha256=None,state='missing' if observed is None else 'checksum_conflict')
                problems.append(dict(id=r['id'],issue=r['state'],next='verify expected hash and authorized donor'))
        else:
            r['state'] = 'verified'
        r['doc_id'] = str(r.get('doc_id') or (('sha256:'+r['sha256']) if r['sha256'] else 'unbound:'+r['id']))
        r['role'] = 'control' if path in controls else r.get('role','unclassified')
        for k in recipe.get('required_fields', []):
            if r['role']!='control' and r['fields'].get(k) is None:
                problems.append(dict(id=r['id'],issue='missing or disputed field',field=k))
        for field in r['conflicts']:
            problems.append(dict(id=r['id'],issue='conflicting or unsourced metadata',field=field))
        if r['role']!='control':
            for alias in [r['id'],path]+r['aliases']:
                links[norm(alias)].append({'id':r['id'],'doc_id':r['doc_id'],'sha256':r['sha256']})
        records.append(r)
    # Preserve unknown physical files without counting duplicate copies as new publications.
    identified = defaultdict(list)
    for r in records:
        if r['role'] not in ('control','administrative') and r['sha256'] and not r['doc_id'].startswith('sha256:'):
            identified[r['sha256']].append(r)
    for r in records:
        if r['role']=='control' or r['claims']!=[{'path':r['path']}] or not r['sha256']:
            continue
        owners = {v['doc_id'] for v in identified[r['sha256']]}
        if len(owners)==1:
            r.update(doc_id=next(iter(owners)),role='replica',alias_basis='verified equal bytes')
        elif recipe.get('registered_only') is True:
            r.update(role='control',reason='unregistered: archived, excluded from scientific search')
            problems.append(dict(path=r['path'],issue='unregistered or ambiguous identity',candidates=sorted(owners)))
    require(bool(actual),'no readable payload')
    collisions = {a:vs for a,vs in links.items() if len({(v['doc_id'],v['sha256']) for v in vs})>1}
    for a in collisions:
        problems.append(dict(issue='ambiguous alias', alias=a, next='resolve by record ID and path'))
    return records, actual, problems, collisions


def documents(records):
    """Cross-record provenance. Conflicting values may reflect a version or a bad join."""
    groups = defaultdict(list)
    for r in records:
        if r['role']!='control':
            groups[r['doc_id']].append(r)
    result = {}
    for doc,rows in groups.items():
        values = defaultdict(list)
        for r in rows:
            for k,v in r['fields'].items():
                if v is not None:
                    values[k].append(dict(value=v,id=r['id'],sources=r['field_sources'][k]))
        disputes = {k:vs for k,vs in values.items() if any(v['value']!=vs[0]['value'] for v in vs)}
        result[doc] = dict(ids=[r['id'] for r in rows],
                           paths=[r['path'] for r in rows],
                           digests=sorted({r['sha256'] for r in rows if r['sha256']}),
                           differing_metadata=disputes)
    return result


def peek(source,rules):
    manifest = scan(source,rules.get('exclude',[]),rules.get('include'))
    for r in manifest['entries']:
        if r['status']=='hashed':
            lines,method = extract(inside(source,r['source']))
            r.update(method=method,nonblank_lines=len(lines),
                     head=[dict(x,text=x['text'][:280]) for x in lines[:4]])
    return manifest


def build(src, recipe, dest):
    src,dest = apart(src,dest)
    require(not dest.exists(),'choose a fresh snapshot directory')
    keys = {'records','tables','controls','required_fields','queries','versions','case_id','exclude','include','notes','auto_recover','registered_only','handover'}
    require(not (recipe.keys()-keys),'unknown configuration keys: '+str(recipe.keys()-keys))
    manifest = scan(src,recipe.get('exclude',[]),recipe.get('include'))
    manifest.update(version=VERSION,case_id=recipe.get('case_id'),input_root=src.name)
    records, actual, issues, collisions = plan(src,recipe,manifest)
    routes, occupied, objects = {}, {}, {}
    def route(path,h):
        inside(dest,path)
        key = norm(path)
        if key in occupied:
            require(occupied[key]==(path,h),'ambiguous destination: '+path+'; set distinct target values')
        occupied[key] = path,h
        routes[path] = h
        objects.setdefault(h,path)
    # Explicit user routes take priority over generation. Equal bytes can have distinct requested views.
    for r in records:
        if r['sha256'] and r['target_request']:
            route('data/'+r['target_request'],r['sha256'])
    for r in records:
        h = r['sha256']
        if not h:
            r['target'] = None
            continue
        if h not in objects:
            p = Path(r['path'])
            segment = portable(r['role'])
            route(f'data/{segment}/{portable(p.stem)}--{h[:16]}{"." + portable(p.suffix) if p.suffix else ""}',h)
        r['target'] = 'data/'+r['target_request'] if r['target_request'] else objects[h]
    donors = {}
    for path,row in actual.items():
        h = row['sha256']
        donors.setdefault(h,path)
        if h not in objects:
            route('data/quarantine/'+h,h)
        row.update(target=objects[h],action='store' if donors[h]==path else 'alias',
                   same_as=donors[h] if donors[h]!=path else None)
    dest.mkdir(parents=True, exist_ok=False, mode=0o700)
    dump(dest/'recipe.json',recipe)
    dump(dest/'manifest.json',manifest)
    catalog = dict(case_id=recipe.get('case_id'),records=records,ambiguous_aliases=collisions,
                   documents=documents(records),objects=objects)
    for doc,d in catalog['documents'].items():
        if d['differing_metadata']:
            issues.append(dict(issue='different metadata across records',doc_id=doc,
                               fields=list(d['differing_metadata']),next='check version scope and source identity'))
    dump(dest/'catalog.json',catalog)
    logs = []
    def log(**event):
        logs.append(dict(sequence=len(logs)+1,**event))
        with (dest/'events.jsonl').open('a',encoding='utf8',newline='\n') as f:
            f.write(json.dumps(logs[-1],ensure_ascii=False)+'\n')
    estimated = sum(actual[donors[h]]['fs_bytes'] for h in routes.values())
    free = shutil.disk_usage(dest).free
    log(action='preflight',payload_bytes=estimated,free_bytes=free,unique_hashes=len(objects))
    try:
        require(free>estimated,'insufficient free space for payloads')
        for target,h in routes.items():
            source = donors[h]
            log(action='copy_intent',source=source,target=target,sha256=h)
            copy_checked(inside(src,source),inside(dest,target),h)
            log(action='verified',source=source,target=target,sha256=h)
        for path,row in actual.items():
            require(hashfile(inside(src,path))==row['sha256'],'changed during build: '+path)
            if row['same_as']:
                log(action='linked_by_manifest',source=path,target=row['target'],same_as=row['same_as'],sha256=row['sha256'])
        for r in records:
            if 'recovered_from' in r:
                log(action='recovered_to_snapshot',id=r['id'],path=r['path'],old=r['observed_sha256'],
                    donor=r['recovered_from'],target=r['target'],sha256=hashfile(inside(dest,r['target'])))
        index = build_index(dest,catalog)
        edges = lineage(recipe.get('versions',[]), index)
        issues.extend(dict(issue='relation review',edge=e) for e in edges if e['status']=='review')
        searches = run_queries(index,recipe.get('queries',[]))
        dump(dest/'relations.json',dict(edges=edges, suggestions=suggestions(index)))
        dump(dest/'index.json',index)
        dump(dest/'searches.json',searches)
        log(action='index_built',objects=len(objects),records=len(records),queries=len(searches))
        omitted = {h:o['method'] for h,o in index['objects'].items() if not o['lines']}
        summary = dict(case_id=recipe.get('case_id'),version=VERSION,
                       inventory_status='partial' if issues else 'stored',issues=issues,
                       files=len(actual),unique_contents=len(objects),records=len(records),stored_paths=len(routes),
                       unique_bytes=sum(actual[p]['fs_bytes'] for p in donors.values()),payload_bytes=estimated,
                       source_bytes=sum(r['fs_bytes'] for r in actual.values()),text_unavailable=omitted,
                       recovery='restore to a fresh directory; verify original byte hashes; source unchanged')
        dump(dest/'summary.json',summary)
        dump(dest/'tree.json',sorted(routes))
        log(action='completed_inventory',status=summary['inventory_status'])
        digest = seal(dest)
    except Exception as exc:
        log(action='interrupted',error=str(exc),recovery='leave unsealed, rerun with new destination')
        raise
    return dict(summary,seal_sha256=digest)


def validate_bindings(root, index):
    """Reconcile archives, record identity, aliases and evidence extraction."""
    manifest = read(root/'manifest.json')
    seen = {r['source']:r for r in manifest['entries'] if r['status']=='hashed'}
    pack = read(root/'seal.json')
    require({r['sha256'] for r in seen.values()}==set(index['objects']), 'content coverage')
    records = index['records']
    require(set(seen)<=set(r['path'] for r in records),'lost source')
    require(len({r['id'] for r in records})==len(records),'duplicate IDs')
    require(sorted(k for k in pack if k.startswith('data/'))==read(root/'tree.json'),'tree mismatch')
    for r in records:
        h = r['sha256']
        if h:
            origin = r.get('recovered_from',r['path'])
            require(h==seen[origin]['sha256']==pack[r['target']],r['id'])
            require(not r.get('expected_sha256') or r['expected_sha256'].lower()==h,r['id'])
        for field,value in r['fields'].items():
            if value is not None:
                require(all(r['field_sources'][field]),'missing field provenance '+field)
    return len(seen)


def audit(root, rebuilt=None):
    """Rerun all searches from physical payloads, not from old hits."""
    root = Path(root)
    report = check(root)
    rebuilt_index = build_index(root,read(root/'catalog.json'))
    report['source_paths'] = validate_bindings(root,rebuilt_index)
    recipe = read(root/'recipe.json')
    results = run_queries(rebuilt_index,recipe.get('queries',[]))
    edges = lineage(recipe.get('versions',[]),rebuilt_index)
    require(edges==read(root/'relations.json')['edges'],'edge replay mismatch')
    require(rebuilt_index==read(root/'index.json'),'extraction replay mismatch')
    require(results==read(root/'searches.json'),'query replay mismatch')
    report.update(index='rebuilt and matched', version_edges=len(edges),
                  searches_replayed=[s['id'] for s in results])
    if rebuilt:
        rebuilt = Path(rebuilt)
        apart(root,rebuilt)
        require(not rebuilt.exists(),'choose a fresh index path')
        dump(rebuilt,rebuilt_index)
        report.update(rebuilt_file=rebuilt.name,rebuilt_sha256=hashfile(rebuilt))
        require(hashfile(root/'index.json')==report['rebuilt_sha256'],'index bytes differ')
    return report


def recover_index(root, new):
    """For an independently anchored seal, recover lost/damaged index without touching it."""
    root, new = apart(root,new)
    require(not new.exists(),'new index already exists')
    wanted = read(inside(root,'seal.json'))
    for name,h in wanted.items():
        if name!='index.json':
            require(hashfile(inside(root,name))==h,'other damage: '+name)
    index = build_index(root,read(root/'catalog.json'))
    validate_bindings(root,index)
    dump(new,index)
    digest = hashfile(new)
    require(digest==wanted['index.json'],'reconstructed bytes differ; keep separate and inspect')
    queries = run_queries(index,read(root/'recipe.json').get('queries',[]))
    require(queries==read(root/'searches.json'),'query replay mismatch')
    return dict(status='recovered_to_new_file',sha256=digest,queries_replayed=len(queries))


def main(args):
    if not args:
        sys.exit('build SOURCE RECIPE.json NEW_STORE | audit STORE [NEW_INDEX.json] | '
                 'find STORE "literal" | search STORE QUERIES.json | rebuild STORE NEW_INDEX.json | '
                 'restore STORE NEW_TREE | scan SOURCE RULES.json | peek SOURCE RULES.json')
    cmd,*a = args
    if cmd=='build':
        result = build(a[0],read(a[1]),a[2])
    elif cmd=='audit':
        result = audit(*a)
    elif cmd=='rebuild':
        result = recover_index(*a)
    elif cmd=='restore':
        result = restore(*a)
    elif cmd=='peek':
        result = peek(a[0],read(a[1]))
    elif cmd=='scan':
        rules = read(a[1])
        result = scan(a[0],rules.get('exclude',[]),rules.get('include'))
    elif cmd in ('find','search'):
        check(a[0])
        result = run_queries(read(Path(a[0])/'index.json'),[a[1]] if cmd=='find' else read(a[1]))
    else:
        sys.exit('unknown command')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':
    try:
        main(sys.argv[1:])
    except (ValueError, OSError, KeyError, IndexError, TypeError, csv.Error) as e:
        sys.exit(f'FAILED {type(e).__name__}: {e}. Read the manifest/events if present. Keep the failed snapshot separate and retry with a new destination.')
