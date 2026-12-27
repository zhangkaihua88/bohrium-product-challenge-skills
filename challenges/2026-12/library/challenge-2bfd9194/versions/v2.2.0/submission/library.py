"""Reconcile selected registry fields against stored bytes, without rereading originals."""
import csv
from collections import defaultdict
from pathlib import Path
from itertools import islice
import re
from vault import inside,read,Scope,selector,norm,require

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
        origins = defaultdict(list)
        fields = defaultdict(list)
        for c in claims:
            require(isinstance(c.get('aliases',[]),list), 'aliases must be an array')
            for a in c.get('aliases',[]):
                if not a:
                    continue
                aliases.append(str(a))
                if c.get('source'):
                    origins[str(a)].append(c['source'])
            for name,value in c.get('fields',{}).items():
                if value not in ('',None,[]):
                    fields[name].append({'value':value,'source':c.get('field_sources',{}).get(name,c.get('source'))})
        row.update(aliases=list(dict.fromkeys(aliases)),field_sources={},fields={},conflicts={})
        if origins:
            row['alias_sources']=dict(origins)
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
        if scope.status(path)!='read':
            problems.append(dict(id=r['id'],issue='outside authorized scope',path=path))
            continue
        require(path==selector(path),'record must use normalized relative path')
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
            r.update(matching_backups=matches[:16],match_count=len(matches),hash_sources=fingerprint_sources)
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
        if r['role']!='control':
            for alias in [r['id'],path]+r['aliases']:
                links[norm(alias)].append({'id':r['id'],'doc_id':r['doc_id'],'sha256':r['sha256']})
        r['source']=r.get('recovered_from',path)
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
    return records, actual, problems, collisions




def resolve_revisions(records, edges, problems, collisions):
    """Only an evidenced, unbranched content lineage may select among distinct editions."""
    by_id={r['id']:r for r in records}
    groups=defaultdict(list)
    evidence=defaultdict(list)
    for r in records:
        if r['role'] not in ('control','administrative','replica','attachment','supplement'):
            groups[r['doc_id']].append(r)
    for e in edges:
        if e.get('scope') not in ('content','publication'):
            continue
        touched={by_id[k]['doc_id'] for k in (e.get('from'),e.get('to')) if k in by_id}
        for doc in touched:
            evidence[doc].append(e)
    heads={}
    for doc,items in groups.items():
        hashes={r['sha256'] for r in items if r['sha256']}
        usable=[r for r in items if r['sha256']]
        if not usable:
            continue
        adj=defaultdict(set)
        reasons=[]
        for e in evidence[doc]:
            if e['status']!='documented' or e.get('before') not in hashes or e.get('after') not in hashes:
                reasons.append('unverified relation')
                continue
            adj[e['before']].add(e['after'])
        if len(usable)!=len(items):
            reasons.append('missing or disputed edition')
        if any(len(v)>1 for v in adj.values()):
            reasons.append('competing successors')
        leaves=hashes-set(adj)
        if len(leaves)!=1:
            reasons.append('no unique terminal content')
        # Two record IDs can have identical bytes. Check for cycles after that collapse too.
        if not reasons:
            end=next(iter(leaves))
            reachable={end}
            for _ in range(len(adj)):
                added={h for h,values in adj.items() if h not in reachable and values<=reachable}
                if not added:
                    break
                reachable.update(added)
            if reachable!=hashes:
                reasons.append('cycle or disconnected component')
        if reasons:
            for r in items:
                r['revision_state']='unresolved'
            problems.append(dict(issue='edition needs review',doc_id=doc,reason=sorted(set(reasons)),
                                 records=[r['id'] for r in items]))
            continue
        target_ids={e['to'] for e in evidence[doc] if e.get('after')==end}
        def priority(r):
            return (r['id'] not in target_ids,r['role']!='primary',r['id'])
        current=min((r for r in usable if r['sha256']==end),key=priority)
        heads[doc]=current['id']
        for row in items:
            row['revision_state']=('current' if row is current else
                                   'same_bytes' if row['sha256']==end else 'superseded')
            if row is current:
                continue
            row['current_id']=current['id']
            for alias in row['aliases']:
                if alias not in current['aliases']:
                    current.setdefault('prior_aliases',{}).setdefault(alias,[]).append(row['id'])
    for r in records:
        if r['role']=='replica' and r['doc_id'] in groups:
            ref=by_id.get(heads.get(r['doc_id']))
            r['revision_state']='unresolved' if not ref else (
                'same_bytes' if r['sha256']==ref['sha256'] else 'superseded')
            if ref:
                r['current_id']=ref['id']
    for a,rows in list(collisions.items()):
        ids={r['doc_id'] for r in rows}
        if len(ids)==1 and next(iter(ids)) in heads:
            del collisions[a]
        else:
            problems.append(dict(issue='ambiguous alias',alias=a,next='resolve by record ID and path'))
    return heads
