"""Bounded local library hand-off, one original read per authorized file."""
import json
from pathlib import Path
from handoff import finish
import sys
from collections import defaultdict
from vault import Scope,apart,census,check,checked_copy,dump,hashfile,inside,link,norm,read,require,restore,selector
from library import plan,resolve_revisions
from indexer import compile_queries,scan_text,search,relations


def projections(records,request):
    if isinstance(request,str):
        request={r['id']:request.rstrip('/')+'/'+r['path'] for r in records
                 if r.get('revision_state','current')=='current' and
                 (r['role'] in ('primary','attachment','supplement') or
                  (r['role']=='unclassified' and not r['doc_id'].startswith('sha256:')))}
    require(isinstance(request,dict),'handover must be a directory or an ID to path mapping')
    return dict(request)


def fresh(out):
    for name in ['shelf','result.json','index.json','audit.json','changes.json','inventory.json']:
        p=out/name
        require(not p.exists() and not link(p),'choose fresh output, collision at '+name)


def counts(rows):
    byhash=defaultdict(list)
    byname=defaultdict(dict)
    for row in rows:
        name=row['path']
        byhash[row['sha256']].append(name)
        byname[norm(Path(name).name)][name]=row['sha256']
    return ({k:v for k,v in byhash.items() if len(v)>1},
            {k:v for k,v in byname.items() if len(set(v.values()))>1})


def build(src,out,rules,repairs):
    queries=compile_queries(rules.get('queries',[]))
    require(len(rules.get('versions',[]))<=300 and len(rules.get('records',[]))<=5000,
            'split large lineage or metadata sets')
    shelf=out/'shelf'
    shelf.mkdir(mode=0o700)
    m=census(src,shelf,rules)
    m.update(version='2.2.0',case_id=rules.get('case_id'),limits=rules.get('limits',{}))
    # This early manifest survives a malformed later mapping. A seal is written only after success.
    dump(shelf/'manifest.json',m)
    records,actual,issues,aliases=plan(shelf,rules,m)
    lookup={r['sha256']:r['bytes'] for r in m['files']}
    text=scan_text(shelf,records,rules,queries)
    edges=relations(records,rules.get('versions',[]),text)
    for i,row in enumerate(edges):
        if row['status']=='review':
            issues.append(dict(issue='unconfirmed relation',edge=i,reason=row['reason']))
    heads=resolve_revisions(records,edges,issues,aliases)
    requested=projections(records,rules.get('handover',{}))
    requested.update(repairs or {})
    byid={r['id']:r for r in records}
    reserved={'shelf','before','audit.json','result.json','index.json','changes.json','inventory.json'}
    occupied=set()
    for ident,name in requested.items():
        require(isinstance(name,str) and name==selector(name) and name!='.' and norm(name.split('/')[0]) not in reserved,
                'invalid view name')
        key=norm(name)
        require(key not in occupied and not any(str(p) in occupied for p in Path(key).parents),
                'view collision at '+name)
        occupied.add(key)
        r=byid.get(ident)
        if not r or not r['sha256']:
            issues.append(dict(id=ident,issue='no verified bytes',omitted=name))
        else:
            r['current' if r.get('revision_state','current')=='current' else 'historical_export']=name
    for dest in occupied:
        require(not any(p.as_posix() in occupied for p in Path(dest).parents),'overlapping views')
    for r in records:
        if r.get('target_request') and not (r.get('current') or r.get('historical_export')):
            name='organized/'+r['target_request']
            require(selector(name)==name and norm(name) not in occupied,'invalid organized target')
            occupied.add(norm(name))
            if r['sha256']:
                r['current' if r.get('revision_state','current')=='current' else 'historical_export']=name
    results=search(records,queries,text)
    if any(r['incomplete_documents'] for r in results):
        issues.append(dict(issue='text not fully covered; inspect search status'))
    # Keep only the short preview and object link. Queries read the payload, not an echoed full text.
    docs={}
    subjects={}
    for r in records:
        h=r['sha256']
        if not h or r['role'] in ('control','administrative'):
            continue
        d=docs.setdefault(r['doc_id'],dict(id=r['doc_id'],current_id=heads.get(r['doc_id']),aliases=[],versions=[],replicas=[]))
        d['aliases']=list(dict.fromkeys(d['aliases']+r['aliases']))
        if r['role']=='replica':
            d['replicas'].append(r['path'])
        else:
            d['versions'].append(dict(id=r['id'],role=r['role'],revision_state=r.get('revision_state'),
                           aliases=r['aliases'],path=r.get('current') or r.get('historical_export') or 'shelf/'+r['target'],
                           source=r['source'],sha256=h,fields=r['fields'],field_sources=r['field_sources']))
        note=text.get(h,{})
        subjects[h]=dict(target='shelf/'+r['target'],preview=note.get('sample',''),text_status=note.get('status','not indexed'))
    for r in records:
        if r['sha256']:
            r['bytes']=lookup[r['sha256']]
    groups,names=counts(m['files'])
    for d in docs.values():
        d['versions'].sort(key=lambda v:(v['id']!=d['current_id'],v['id']))
    catalog=dict(records=records,current_ids=heads,issues=issues,ambiguous_aliases=aliases,equal_bytes=groups,
                 different_bytes_same_name=names)
    dump(shelf/'catalog.json',catalog)
    dump(shelf/'relations.json',dict(edges=edges))
    dump(shelf/'searches.json',results)
    dump(shelf/'index.json',dict(documents=docs,objects=subjects))
    meta={name:hashfile(shelf/name) for name in ('manifest.json','catalog.json','relations.json','index.json','searches.json')}
    dump(shelf/'seal.json',meta)
    return m,catalog,dict(source_paths=len(m['files']),unique=m['unique'],seal_sha256=hashfile(shelf/'seal.json'),
                          integrity='copied_and_rehashed',searches=[s['id'] for s in results])


def deliver(out,rollback,m,catalog,report):
    shelf=out/'shelf'
    inventory=[dict(r,target='shelf/'+r['target']) for r in m['files']]
    dump(out/'inventory.json',inventory)
    failures=list(catalog['issues'])
    actions=[]
    idx=read(shelf/'index.json')
    for r in catalog['records']:
        name=r.get('current') or r.get('historical_export')
        if not name:
            continue
        try:
            path=inside(out,name)
            require(rollback is None or not path.resolve().is_relative_to(Path(rollback).resolve()),'view inside rollback')
            checked_copy(inside(shelf,r['target']),path,r['bytes'],r['sha256'])
            actions.append(dict(id=r['id'],source=r['source'],target=name,sha256=r['sha256'],
                                action='history' if r.get('historical_export') else ('repair' if r.get('recovered_from') else 'copy')))
        except (ValueError,OSError) as e:
            failures.append(dict(id=r['id'],issue='view copy failed',target=name,error=str(e)[:170]))
            for v in idx['documents'].get(r['doc_id'],{}).get('versions',[]):
                if v['id']==r['id']:
                    v['path']='shelf/'+r['target']
            r.pop('current',None)
            r.pop('historical_export',None)
    dump(out/'index.json',idx)
    restored={'status':'on demand'}
    if rollback is not None:
        try:
            restored=restore(shelf,rollback,verified=True)
        except (ValueError,OSError) as exc:
            failures.append(dict(issue='rollback incomplete',error=str(exc)[:160]))
            restored=dict(status='failed')
    report.update(case_id=m.get('case_id'),status='partial' if failures else 'verified',
                  rollback=restored['status'],issues=len(failures),views=len(actions),index_sha256=hashfile(out/'index.json'))
    dump(out/'changes.json',dict(views=actions,issues=failures,undo='restore shelf into an empty tree; source unchanged'))
    dump(out/'audit.json',report)
    records={r['id']:dict(r,target='shelf/'+r['target'] if r.get('target') else None) for r in catalog['records']}
    return dict(inventory=inventory,records=records,documents=idx['documents'],index=idx,manifest=m,
                issues=failures,report=report,summary=report,changes=actions,restored=restored,
                relations=read(shelf/'relations.json'),searches=read(shelf/'searches.json'))


def transfer(src,out,recipe,rollback=None,repairs=None):
    Scope(recipe.get('include'),recipe.get('exclude',[]))
    src,out=apart(src,out)
    if rollback is not None:
        apart(src,rollback)
        require(not Path(rollback).exists(),'rollback exists')
    fresh(out)
    out.mkdir(mode=0o700,exist_ok=True,parents=True)
    m,c,report=build(src,out,recipe,repairs)
    return deliver(out,rollback,m,c,report)


def replay(store,queries):
    """Run a new batch against the sealed payloads."""
    c=read(store/'catalog.json')
    m=read(store/'manifest.json')
    req=compile_queries(queries)
    # Replay with identical text allocation priority, including administrative witnesses.
    m['versions']=read(store/'relations.json')['edges']
    text=scan_text(store,c['records'],m,req)
    return search(c['records'],req,text)


def receive(store,pin,dest):
    store,dest=apart(store,dest)
    require(not dest.exists(),'new output required')
    report=check(store,pin)
    target=dest/'shelf'
    target.mkdir(parents=True,mode=0o700)
    m=read(store/'manifest.json')
    payloads={r['target']:r['sha256'] for r in m['files']}
    meta=read(store/'seal.json')
    for name,h in {**payloads,**meta,'seal.json':pin}.items():
        p=inside(store,name)
        checked_copy(p,inside(target,name),p.stat().st_size,h)
    queries=read(target/'searches.json')
    if queries:
        require(queries==replay(target,[q['request'] for q in queries]),'query replay mismatch')
    report['searches']=[q['id'] for q in queries]
    return deliver(dest,dest/'before',m,read(target/'catalog.json'),report)


def main(a):
    if len(a)==4 and a[0]=='receive':
        report=receive(*a[1:])['report']
    elif len(a)==3 and a[0]=='restore':
        report=restore(a[1],a[2])
    elif len(a) in (2,3) and a[0]=='audit':
        report=check(*a[1:])
    elif len(a)==4 and a[0]=='search':
        check(a[1])
        rows=replay(Path(a[1]),read(a[2]))
        dump(a[3],rows)
        report=dict(queries=len(rows))
    elif len(a) in (3,4,5):
        src,dst,rules=a[:3]
        require(Path(rules).stat().st_size<=1048576,'split large rule file')
        report=transfer(src,dst,read(rules),a[3] if len(a)>=4 else None,read(a[4]) if len(a)>4 else None)['report']
    else:
        sys.exit('transfer.py SRC NEW_OUT RULES.json [NEW_BEFORE] | audit SHELF [PIN] | receive SHELF PIN NEW_OUT | restore SHELF NEW_BEFORE | search SHELF Q.json OUT.json')
    print(json.dumps({k:v for k,v in report.items() if k not in ('searches','skipped')},ensure_ascii=False)[:800])


if __name__=='__main__':
    try:
        main(sys.argv[1:])
    except (ValueError,OSError,KeyError,TypeError,IndexError,RuntimeError) as exc:
        sys.exit('Stopped. Keep earlier output; retry with a new target. '+str(exc)[:300])
