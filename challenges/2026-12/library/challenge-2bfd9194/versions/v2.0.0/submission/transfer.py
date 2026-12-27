"""Receive one authorized research batch or replay a relocated shelf."""
import json
from pathlib import Path
import sys
import library as L
from indexer import citation


def transfer(src,out,recipe,rollback,repairs=None):
    L.Scope(recipe.get('include'),recipe.get('exclude',[]))
    src,out = L.apart(src,out)
    L.apart(src,rollback)
    out.mkdir(mode=0o700,parents=True,exist_ok=True)
    for name in ('shelf','inventory.json','audit.json','restore.json','index.json','changes.json'):
        L.require(not (out/name).exists(),'choose a fresh destination; would collide with '+name)
    L.require(not Path(rollback).exists(),'rollback must be a new path')
    recipe = dict(recipe)
    if repairs:
        recipe['handover'] = {**recipe.get('handover',{}),**repairs}
    L.build(src,recipe,out/'shelf')
    return deliver(out,rollback)


def receive(shelf,seal_sha256,dest):
    """Independently verify and reconstruct from a relocated shelf. No source tree needed."""
    shelf,dest = L.apart(shelf,dest)
    L.require(not dest.exists(),'receive requires a fresh output root')
    L.require(L.hashfile(L.inside(shelf,'seal.json'))==seal_sha256,'independent seal mismatch')
    report = L.check(shelf)
    L.require(report['seal_sha256']==seal_sha256,'seal changed')
    dest.mkdir(parents=True,mode=0o700)
    store = dest/'shelf'
    store.mkdir(mode=0o700)
    for path,h in L.read(shelf/'seal.json').items():
        L.copy_checked(L.inside(shelf,path),L.inside(store,path),h)
    L.copy_checked(shelf/'seal.json',store/'seal.json',seal_sha256)
    return deliver(dest,dest/'before')


def plan_views(out,rollback,rules,index):
    requested = rules.get('handover',{})
    if isinstance(requested,str):
        requested = {r['id']:requested.rstrip('/')+'/'+r['path'] for r in index['records']
                     if r['role'] in ('primary','attachment','supplement') or
                     (r['role']=='unclassified' and not r['doc_id'].startswith('sha256:'))}
    L.require(isinstance(requested,dict),'handover expects a directory or id to relative path object')
    occupied = {}
    for item,name in requested.items():
        L.require(isinstance(name,str) and name,'empty handover target')
        L.require(L.norm(name.split('/')[0]) not in ('shelf','result.json','index.json','restore.json',
                  'audit.json','inventory.json','before','changes.json'),'reserved handover target')
        target = L.inside(out,name)
        L.require(not target.resolve().is_relative_to(Path(rollback).resolve()), 'separate current and rollback trees')
        key = L.norm(name)
        L.require(key not in occupied and not any(key.startswith(k+'/') or k.startswith(key+'/') for k in occupied),
                  'colliding handover targets '+name)
        occupied[key] = item
    return requested


def deliver(out,rollback):
    store = out/'shelf'
    report = L.audit(store)
    summary = dict(L.read(store/'summary.json'),seal_sha256=report['seal_sha256'])
    rules = L.read(store/'recipe.json')
    manifest = L.read(store/'manifest.json')
    index = L.read(store/'index.json')
    catalog = L.read(store/'catalog.json')
    requested = plan_views(out,rollback,rules,index)
    changes,inventory,exported = [],[],[]
    for row in manifest['entries']:
        if row['status']!='hashed':
            continue
        inv = dict(path=row['source'],sha256=row['sha256'],bytes=row['fs_bytes'],
                   mode=row['mode'],mtime_utc=row['mtime_utc'],target='shelf/'+row['target'])
        inventory.append(inv)
        changes.append(dict(action=row['action'],source=inv['path'],target=inv['target'],
                            sha256=inv['sha256'],status='verified',undo='restore sealed source snapshot'))
    L.dump(out/'inventory.json',inventory)
    docs,records = {},{}
    for r in index['records']:
        d,ident = r['doc_id'],r['id']
        target = 'shelf/'+r['target'] if r['target'] else None
        records[ident] = dict(r,target=target)
        if ident in requested:
            name = requested[ident]
            if not r['sha256']:
                summary['inventory_status'] = 'partial'
                summary['issues'].append(dict(id=ident,path=name,issue='no verified bytes, handover omitted'))
            else:
                L.copy_checked(L.inside(out,target),L.inside(out,name),r['sha256'])
                exported.append(dict(id=ident,target=name,sha256=r['sha256']))
                records[ident]['current'] = name
                changes.append(dict(action='recover' if r.get('recovered_from') else 'export',
                                     id=ident,source=r.get('recovered_from',r['path']),
                                     previous_sha256=r['observed_sha256'],target=name,
                                     sha256=r['sha256'],status='verified',undo='original kept in snapshot'))
        if r['role'] in ('control','administrative') or not r['sha256']:
            continue
        doc = docs.setdefault(d,dict(id=d,aliases=[],versions=[],paths=[]))
        doc['aliases'] = list(dict.fromkeys(doc['aliases']+r['aliases']))
        doc['paths'].append(r['path'])
        if r['role']=='replica':
            doc.setdefault('replicas',[]).append(dict(path=r['path'],sha256=r['sha256'],target=target))
            doc['aliases'] = list(dict.fromkeys(doc['aliases']+[r['path']]))
            continue
        doc['versions'].append(dict(id=ident,role=r['role'],target=target,aliases=r['aliases'],
                                   sha256=r['sha256'],fields=r['fields'],source=r.get('recovered_from',r['path']),
                                   registered=r['path'],current=records[ident].get('current'),
                                   field_sources=r['field_sources']))
    for ident in sorted(set(requested)-records.keys()):
        summary['inventory_status'] = 'partial'
        summary['issues'].append(dict(id=ident,issue='unbound handover request',path=requested[ident]))
    objids = {v['sha256'] for doc in docs.values() for v in doc['versions']}
    output_index = dict(documents=docs,objects={h:dict(index['objects'][h],target='shelf/'+index['objects'][h]['target'])
                                              for h in sorted(objids)})
    L.dump(out/'index.json',output_index)
    L.require(L.read(out/'index.json')==output_index,'index readback failed')
    changes.append(dict(action='reindex',source='shelf/data',target='index.json',status=report['index'],
                        sha256=L.hashfile(out/'index.json'),undo='regenerate from verified payloads and catalog'))
    restored = L.restore(store,rollback)
    L.dump(out/'restore.json',restored)
    changes.append(dict(action='restore',source='shelf',target=Path(rollback).name,
                        status=restored['status'],scope=restored['scope']))
    report['current'] = exported
    report['index_sha256'] = L.hashfile(out/'index.json')
    L.dump(out/'audit.json',report)
    L.dump(out/'changes.json',dict(current=exported,events=changes,issues=summary['issues'],
                                  excluded=restored['out_of_scope'],queries=report['searches_replayed']))
    return dict(summary=summary, inventory=inventory, manifest=manifest, documents=docs,records=records,
                relations=L.read(store/'relations.json'), changes=changes, report=report, restored=restored,
                searches=L.read(store/'searches.json'), issues=summary['issues'],index=output_index,
                ambiguous_aliases=catalog['ambiguous_aliases'])


def answer(packet,question_id,text,record,page,line,quote):
    index = dict(records=list(packet['records'].values()),objects=packet['index']['objects'])
    evidence = citation(index,dict(id=record,page=page,line=line,quote=quote))
    r = packet['records'][record]
    return dict(id=question_id,answer=text,path=r.get('recovered_from',evidence['path']),
                page=page,line=line,quote=quote,sha256=evidence['sha256'])


def finish(case,result,target,*,coverage=(),missing=()):
    """Validate contract and optional no-evidence rules before first write."""
    from handoff import fields,validate
    L.require(result['case_id']==case['case_id'],'wrong case ID')
    contract = case['output_contract']
    L.require(not (set(fields(contract))-set(result)), 'missing contract fields')
    validate(result,contract)
    for key,idkey,expected in coverage:
        seen = [r[idkey] for r in result[key]]
        L.require(len(set(seen))==len(seen)==len(expected) and set(seen)==set(expected),key+' ID mismatch')
    for key,idkey,rowid,expected in missing:
        rows = [r for r in result[key] if r[idkey]==rowid]
        L.require(len(rows)==1 and all(k in rows[0] and rows[0][k]==v for k,v in expected.items()),
                  'review missing-evidence representation for '+str(rowid))
    json.dumps(result,ensure_ascii=False,allow_nan=False)
    L.dump(target,result)
    L.require(L.read(target)==result,'result readback mismatch')
    return L.hashfile(Path(target))


if __name__=='__main__':
    if len(sys.argv)==5 and sys.argv[1]=='receive':
        packet = receive(*sys.argv[2:])
        print(json.dumps(packet['report'],ensure_ascii=False,indent=2))
        sys.exit(0)
    if len(sys.argv) not in (5,6):
        sys.exit('transfer.py SRC OUT RULES.json NEW_ROLLBACK [REPAIR_TARGETS.json]')
    src,out,rules,rollback,*targets = sys.argv[1:]
    packet = transfer(src,out,L.read(rules),rollback,L.read(targets[0]) if targets else None)
    print(json.dumps(packet['summary'],ensure_ascii=False,indent=2))
