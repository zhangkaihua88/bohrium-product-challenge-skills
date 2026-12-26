"""One-call handoff for an Agent. Keep domain decisions in the supplied work order."""
import json
from pathlib import Path
import sys
import library as L
from indexer import citation


def transfer(src,out,recipe,rollback,repairs=None):
    """Build and verify one handoff; return reusable, output-relative data."""
    src,out = L.apart(src,out)
    L.apart(src,rollback)
    out.mkdir(mode=0o700,parents=True,exist_ok=True)
    store = out/'shelf'
    for name in ('shelf','inventory.json','audit.json','restore.json','index.json'):
        L.require(not (out/name).exists(),'choose a fresh destination; would collide with '+name)
    L.require(not Path(rollback).exists(),'rollback must be a new path')
    summary = L.build(src,recipe,store)
    report = L.audit(store)
    L.dump(out/'audit.json',report)
    manifest = L.read(store/'manifest.json')
    index = L.read(store/'index.json')
    catalog = L.read(store/'catalog.json')
    changes = []
    inventory = []
    for row in manifest['entries']:
        if row['status']!='hashed':
            continue
        inv = dict(path=row['source'],sha256=row['sha256'],bytes=row['fs_bytes'],
                   mode=row['mode'],mtime_utc=row['mtime_utc'],target='shelf/'+row['target'])
        inventory.append(inv)
        changes.append(dict(action=row['action'],source=inv['path'],target=inv['target'],
                            sha256=inv['sha256'],status='verified',undo='restore sealed source snapshot'))
    L.dump(out/'inventory.json',inventory)
    docs, records, repaired = {}, {}, []
    repairs = repairs or {}
    for r in index['records']:
        d = r['doc_id']
        target = 'shelf/'+r['target'] if r['target'] else None
        records[r['id']] = dict(r,target=target)
        if r['id'] in repairs:
            L.require(r.get('recovered_from') and r['sha256']==r['expected_sha256'].lower(),
                      'no verified repair for '+r['id'])
            name = repairs[r['id']]
            L.require(name.split('/')[0] not in ('shelf','result.json','index.json','restore.json',
                      'audit.json','inventory.json'),'reserved repair target')
            L.copy_checked(L.inside(out,target),L.inside(out,name),r['sha256'])
            repaired.append(dict(action='recover',id=r['id'],source=r['recovered_from'],target=name,
                                 sha256=r['sha256'],status='verified',undo='original kept in snapshot'))
        if r['role']=='control' or not r['sha256']:
            continue
        doc = docs.setdefault(d,dict(id=d,aliases=[],versions=[],paths=[]))
        doc['aliases'] = list(dict.fromkeys(doc['aliases']+r['aliases']))
        doc['paths'].append(r['path'])
        obj = index['objects'][r['sha256']]
        doc['versions'].append(dict(id=r['id'],role=r['role'],target=target,aliases=r['aliases'],
                                   sha256=r['sha256'],fields=r['fields'],source=r['path'],
                                   field_sources=r['field_sources']))
    L.require(set(repairs)=={r['id'] for r in repaired},'requested repair record missing')
    changes.extend(repaired)
    # Each text object appears once, regardless of the number of aliases.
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
    if len(sys.argv) not in (5,6):
        sys.exit('transfer.py SRC OUT RULES.json NEW_ROLLBACK [REPAIR_TARGETS.json]')
    src,out,rules,rollback,*targets = sys.argv[1:]
    packet = transfer(src,out,L.read(rules),rollback,L.read(targets[0]) if targets else None)
    print(json.dumps(packet['summary'],ensure_ascii=False,indent=2))
