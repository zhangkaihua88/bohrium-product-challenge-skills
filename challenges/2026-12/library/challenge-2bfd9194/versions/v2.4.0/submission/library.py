"""Reconcile selected registry fields against stored bytes, without rereading originals."""
import csv
from collections import defaultdict
from pathlib import Path
from itertools import islice
import re
from vault import inside,read,Scope,selector,norm,require

def table_map(spec,columns):
    """Use only unambiguous column names. Explicit maps have priority over inference."""
    if spec.get('map'):
        return spec
    normalized={str(k).strip().casefold():k for k in columns}
    require(len(normalized)==len(columns),'ambiguous column names')
    names=dict(id=('id','record_id','记录编号','记录号'),doc_id=('doc_id','document_id','文献编号','文献号'),
               path=('path','file','filename','relative_path','文件路径','路径'),
               expected_sha256=('sha256','expected_sha256','sha-256','指纹'),
               aliases=('alias','aliases','别名','旧名'))
    mapping={}
    for key,choices in names.items():
        matches=[normalized[v] for v in choices if v in normalized]
        require(len(matches)<=1,'ambiguous field '+key+'; provide explicit map')
        if matches:
            mapping[key]=matches[0]
    require('path' in mapping,'unknown path header; provide map')
    fields=spec.get('fields',{k:normalized[k] for k in ('title','year','author','authors','doi','project','标题','作者','年份','项目')
                              if k in normalized})
    return dict(spec,map=mapping,fields=fields)


def claim_rows(src, recipe, inventory):
    """Read selected columns only. Bind each claim to its table and row."""
    result = list(recipe.get('records', []))
    require(len(recipe.get('tables',[]))<=32,'split metadata tables')
    for spec in recipe.get('tables',[]):
        name = spec['path']
        require(name in inventory, 'missing metadata table: '+name)
        p = inside(src,inventory[name]['target'])
        require(p.stat().st_size<=524288, 'metadata >512 KiB, split the table')
        if Path(name).suffix.lower() in ['.csv','.tsv']:
            sep = spec.get('delimiter','\t' if Path(name).suffix.lower()=='.tsv' else ',')
            with p.open(encoding='utf-8-sig',newline='') as f:
                reader = csv.DictReader(f,delimiter=sep)
                require(reader.fieldnames and len(reader.fieldnames)==len(set(reader.fieldnames)),
                        'missing or duplicate column header')
                require(len(reader.fieldnames)<=128, 'too many columns')
                data = list(islice(reader,5001))
        else:
            data = read(p)
            for part in spec.get('key',[]):
                data = data[part]
        require(isinstance(data,list), 'table rows must form an array')
        require(len(result)+len(data)<=5000 and len(spec.get('fields',{}))<=64,'too many registry rows or fields')
        if data:
            require(isinstance(data[0],dict),'table rows must be objects')
            spec=table_map(spec,data[0].keys())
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
        refs = defaultdict(list)
        fields = defaultdict(list)
        for c in claims:
            require(isinstance(c.get('aliases',[]),list), 'aliases must be an array')
            for alias in c.get('aliases',[]):
                if alias:
                    aliases.append(str(alias))
                    if c.get('source'):
                        refs[str(alias)].append(c['source'])
            for name,value in c.get('fields',{}).items():
                if value not in ('',None,[]):
                    fields[name].append({'value':value,'source':c.get('field_sources',{}).get(name,c.get('source'))})
        row.update(aliases=list(dict.fromkeys(aliases)),field_sources={},fields={},conflicts={})
        if refs:
            row['alias_sources']=dict(refs)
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
    actual = {r['path']:r for r in manifest['files']}
    scope = Scope(recipe.get('include'),recipe.get('exclude',[]))
    controls = set(recipe.get('controls', [])) | {t['path'] for t in recipe.get('tables',[])}
    by_hash = defaultdict(list)
    for path,row in actual.items():
        if path not in controls:
            by_hash[row['sha256']].append(path)
    for item in manifest['skipped']:
        if item['status']!='excluded':
            problems.append(dict(path=item['path'],issue=item['status'],reason=item['reason']))
    missing_controls = controls-actual.keys()
    if missing_controls:
        problems.append(dict(issue='missing control paths',paths=sorted(missing_controls)))
    try:
        rows = claim_rows(src,recipe,actual)
    except (ValueError,OSError,UnicodeError,KeyError,csv.Error,TypeError) as e:
        problems.append(dict(issue='registry not parsed',detail=str(e)[:180]))
        rows = list(recipe.get('records',[]))
        recipe = dict(recipe,registered_only=True)
    non_scientific = {r['path'] for r in rows if r.get('role') in ('administrative','control')}
    for h,paths in by_hash.items():
        by_hash[h] = [p for p in paths if p not in non_scientific]
    links = defaultdict(list)
    for r in grouped(rows,actual):
        path = r['path']
        require(path==selector(path),'record must use normalized relative path')
        # A register may name a recipient slot, not an authorized input file.
        # Never look up a non-authorized name in the source filesystem.
        listed=scope.status(path)=='read'
        explicit_deny=any(d=='.' or norm(path)==norm(d) or norm(path).startswith(norm(d)+'/') for d in scope.deny)
        logical=not listed and not explicit_deny and recipe.get('registry_targets') is True
        if not listed:
            r['location_role']='target_only' if logical else 'not_authorized'
        observed = actual.get(path,{}).get('sha256') if listed else None
        expected = r.get('expected_sha256','').lower()
        r.update(observed_sha256=observed,sha256=observed,target_request=r.pop('target',None))
        if expected:
            r['hash_sources']=[c['source'] for c in r['claims'] if c.get('source') and
                               str(c.get('expected_sha256','')).lower()==expected]
        if not listed and not logical:
            r.update(state='outside_scope',sha256=None)
            problems.append(dict(id=r['id'],issue='outside authorized scope',path=path))
        elif r.get('hash_conflicts'):
            r.update(sha256=None,state='untrusted_hash_claims')
            problems.append(dict(id=r['id'],issue=r['state'],claims=r['hash_conflicts'],
                                 next='resolve conflicting or invalid fingerprints before export'))
        elif (expected and observed!=expected) or not observed:
            donor = r.get('recover_from')
            # Require evidence for the expected fingerprint itself. Do not match names or dates.
            matches = sorted(by_hash.get(expected,[]))
            fingerprint_sources=r.get('hash_sources',[])
            r.update(matching_backups=matches[:16],match_count=len(matches))
            if not donor and matches and recipe.get('auto_recover') is True:
                donor = matches[0]
            if donor and donor in matches and fingerprint_sources:
                r.update(recovered_from=donor,sha256=expected,state='recovered' if not observed else 'replaced_in_copy')
            else:
                r.update(sha256=None,state='missing' if observed is None else 'checksum_conflict')
                problems.append(dict(id=r['id'],issue=r['state'],next='verify expected hash and authorized donor'))
        else:
            r['state'] = 'verified'
        r['doc_id'] = str(r.get('doc_id') or (r['id'] if r['id']!=path else None) or (('sha256:'+r['sha256']) if r['sha256'] else 'unbound:'+r['id']))
        r['role'] = 'control' if path in controls else r.get('role','unclassified')
        for k in recipe.get('required_fields', []):
            if r['role']!='control' and r['fields'].get(k) is None:
                problems.append(dict(id=r['id'],issue='missing or disputed field',field=k))
        for field in r['conflicts']:
            problems.append(dict(id=r['id'],issue='conflicting or unsourced metadata',field=field))
        if r['role'] not in ('control','administrative'):
            for alias in [r['id'],path]+r['aliases']:
                links[norm(alias)].append({'id':r['id'],'doc_id':r['doc_id'],'sha256':r['sha256']})
        r['source']=r.get('recovered_from',path) if r['sha256'] else None
        r['target']=actual[r['source']]['target'] if r['sha256'] else None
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
    for r in records:
        r.pop('claims',None)
        if r.get('target_request') is None:
            r.pop('target_request',None)
        if r['sha256']==r['observed_sha256']:
            r.pop('observed_sha256',None)
    if not actual:
        problems.append(dict(issue='no readable payload'))
    collisions = {a:vs for a,vs in links.items() if len({(v['doc_id'],v['sha256']) for v in vs})>1}
    for a in collisions:
        problems.append(dict(issue='ambiguous alias', alias=a, next='resolve by record ID and path'))
    return records, actual, problems, collisions


