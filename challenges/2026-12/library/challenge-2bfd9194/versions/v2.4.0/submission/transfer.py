"""Bounded local library hand-off, one original read per authorized file."""
import json
from pathlib import Path
from handoff import finish
import sys
from collections import defaultdict
from vault import Scope,apart,census,check,checked_copy,dump,hashfile,inside,link,norm,read,require,restore,selector
from library import plan
from indexer import compile_queries,scan_text,search,relations


def select(records,request,issues):
    """Explicit release IDs win. Shared names or dated filenames never select different bytes."""
    groups=defaultdict(list)
    for r in records:
        if r['role'] not in ('control','administrative','attachment','supplement','replica'):
            groups[r['doc_id']].append(r)
    require(isinstance(request,dict),'active must map document IDs to authorized record IDs')
    selected={}
    for doc,rows in groups.items():
        hashes={r['sha256'] for r in rows}
        chosen=None
        if doc in request:
            chosen=next((r for r in rows if r['id']==request[doc] and r['sha256']),None)
        elif len(hashes)==1 and None not in hashes:
            chosen=min(rows,key=lambda r:(r['role']!='primary',r['id']))
        if not chosen:
            if len(rows)>1 or doc in request:
                issues.append(dict(issue='no unambiguous approved version',doc_id=doc,
                                   candidates=[r['id'] for r in rows]))
            selected[doc]=None
        else:
            selected[doc]=chosen['id']
        for r in rows:
            r['selection']='unresolved' if not chosen else 'active' if r is chosen else 'retained'
            if chosen and r is not chosen:
                for a in r['aliases']:
                    if a not in chosen['aliases']:
                        chosen['aliases'].append(a)
                        chosen.setdefault('alias_sources',{})[a]=r.get('alias_sources',{}).get(a,[r['id']])
    for r in records:
        if r['role']=='replica' and r['doc_id'] in groups:
            r['selection']='retained'
    for doc in request.keys()-groups.keys():
        issues.append(dict(issue='unknown document requested',doc_id=doc))
    return selected


def directory_index(data,records):
    """Small reverse index: every returned path is output-relative, including on a moved copy."""
    lookup=defaultdict(list)
    for r in records:
        if not r['sha256'] or r.get('selection')!='active':
            continue
        address=r.get('current','shelf/'+r['target'])
        entry=dict(id=r['id'],doc_id=r['doc_id'],path=address,sha256=r['sha256'],
                   source=r['source'],stored='shelf/'+r['target'])
        for alias in dict.fromkeys([r['id'],r['doc_id']]+r['aliases']):
            key=norm(alias.strip())
            if not any(x['id']==r['id'] for x in lookup[key]):
                lookup[key].append(dict(entry,alias=alias,origin=r.get('alias_sources',{}).get(alias,[])))
    data['lookup']={a:dict(status='unique' if len(rows)==1 else 'ambiguous',matches=rows) for a,rows in lookup.items()}
    return data


def locate(packet,alias):
    """Do not return a guessed record when an exact label names multiple documents."""
    group=packet['index']['lookup'].get(norm(alias.strip()),{})
    if group.get('status')!='unique':
        return None
    return packet['records'][group['matches'][0]['id']]


def citation(packet,query_id):
    """A unique, continuous source witness. Otherwise return None and inspect the hits."""
    q=next((x for x in packet['searches'] if x['id']==query_id),None)
    if not q or q['status']!='candidates' or len(q['hits'])!=1 or q['evidence_limited']:
        return None
    hit=q['hits'][0]
    snippets=[e for e in hit['evidence'] if e['kind']=='text']
    if len(snippets)!=1:
        return None
    loc=snippets[0]
    # Alias-only or metadata-only matches do not establish a quotation in the file.
    return dict(id=query_id,record=hit['id'],source=hit['source'],sha256=hit['sha256'],
                quote=loc['quote'],**{k:loc[k] for k in ('page','line','table','row','cell','paragraph') if k in loc})


def projections(records,request):
    if isinstance(request,str):
        request={r['id']:request.rstrip('/')+'/'+r['path'] for r in records
                 if r.get('selection','active')=='active' and (r['role'] in ('primary','attachment','supplement') or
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
    m.update(version='2.4.0',case_id=rules.get('case_id'),limits=rules.get('limits',{}))
    # This early manifest survives a malformed later mapping. A seal is written only after success.
    dump(shelf/'manifest.json',m)
    records,actual,issues,aliases=plan(shelf,rules,m)
    active=select(records,rules.get('active',{}),issues)
    lookup={r['sha256']:r['bytes'] for r in m['files']}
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
        if not r or not r['sha256'] or r.get('selection') in ('retained','unresolved'):
            issues.append(dict(id=ident,issue='no verified bytes',omitted=name))
        else:
            r['current']=name
    for dest in occupied:
        require(not any(p.as_posix() in occupied for p in Path(dest).parents),'overlapping views')
    for r in records:
        if r.get('target_request') and 'current' not in r and r.get('selection','active')=='active':
            name='organized/'+r['target_request']
            require(selector(name)==name and norm(name) not in occupied,'invalid organized target')
            occupied.add(norm(name))
            if r['sha256']:
                r['current']=name
    text=scan_text(shelf,records,rules,queries)
    edges=relations(records,rules.get('versions',[]),text)
    for i,row in enumerate(edges):
        if row['status']=='review':
            issues.append(dict(issue='unconfirmed relation',edge=i,reason=row['reason']))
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
        d=docs.setdefault(r['doc_id'],dict(id=r['doc_id'],current_id=active.get(r['doc_id']),aliases=[],versions=[],replicas=[]))
        d['aliases']=list(dict.fromkeys(d['aliases']+r['aliases']))
        if r['role']=='replica':
            d['replicas'].append(r['path'])
        else:
            d['versions'].append(dict(id=r['id'],role=r['role'],path=r.get('current','shelf/'+r['target']),
                           source=r['source'],sha256=h,fields=r['fields'],field_sources=r['field_sources'],
                           conflicts=r['conflicts'],state=r['state'],selection=r.get('selection')))
        note=text.get(h,{})
        subjects[h]=dict(target='shelf/'+r['target'],preview=note.get('sample',''),text_status=note.get('status','not indexed'))
    for r in records:
        if r['sha256']:
            r['bytes']=lookup[r['sha256']]
    groups,names=counts(m['files'])
    catalog=dict(records=records,issues=issues,ambiguous_aliases=aliases,equal_bytes=groups,
                 different_bytes_same_name=names)
    dump(shelf/'catalog.json',catalog)
    dump(shelf/'relations.json',dict(edges=edges))
    dump(shelf/'searches.json',results)
    dump(shelf/'index.json',directory_index(dict(documents=docs,objects=subjects),records))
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
        if not r.get('current'):
            continue
        name=r['current']
        try:
            path=inside(out,name)
            require(rollback is None or not path.resolve().is_relative_to(Path(rollback).resolve()),'view inside rollback')
            checked_copy(inside(shelf,r['target']),path,r['bytes'],r['sha256'])
            actions.append(dict(id=r['id'],source=r['source'],target=name,sha256=r['sha256'],
                                action='repair' if r.get('recovered_from') else 'copy'))
        except (ValueError,OSError) as e:
            failures.append(dict(id=r['id'],issue='view copy failed',target=name,error=str(e)[:170]))
            for v in idx['documents'].get(r['doc_id'],{}).get('versions',[]):
                if v['id']==r['id']:
                    v['path']='shelf/'+r['target']
            r.pop('current',None)
    dump(out/'index.json',directory_index(idx,catalog['records']))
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
    recipe=dict(recipe,tables=[{'path':t} if isinstance(t,str) else t for t in recipe.get('tables',[])])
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


def verify(out,pin,rollback=None):
    """Verify the actual delivered views, not just the sealed copy. Never open original paths."""
    out=Path(out)
    shelf=inside(out,'shelf')
    check(shelf,pin)
    rows=read(shelf/'manifest.json')['files']
    expected=[dict(r,target='shelf/'+r['target']) for r in rows]
    require(read(inside(out,'inventory.json'))==expected,'inventory and sealed source records disagree')
    require(hashfile(inside(out,'index.json'))==hashfile(shelf/'index.json'),'index differs from sealed plan')
    bypath={r['path']:r['sha256'] for r in rows}
    records=read(shelf/'catalog.json')['records']
    views=[]
    for r in records:
        if not r.get('current'):
            continue
        source=r['source']
        h=r['sha256']
        require(bypath.get(source)==h==hashfile(inside(out,r['current'])),'wrong source or bytes at '+r['current'])
        views.append(dict(id=r['id'],source=source,target=r['current'],sha256=h,
                          action='repair' if r.get('recovered_from') else 'copy'))
    require(read(inside(out,'changes.json'))['views']==views,'operation log disagrees with actual views')
    if rollback is not None:
        for name,h in bypath.items():
            require(hashfile(inside(rollback,name))==h,'rollback mismatch '+name)
    return dict(integrity='verified',sources=len(rows),views=len(views),originals_checked=rollback is not None)


def main(a):
    if len(a) in (3,4) and a[0]=='verify':
        report=verify(*a[1:])
    elif len(a)==4 and a[0]=='receive':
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
        sys.exit('transfer.py SRC NEW_OUT RULES.json [NEW_BEFORE] | verify OUTPUT PIN [BEFORE] | audit SHELF [PIN] | receive SHELF PIN NEW_OUT | restore SHELF NEW_BEFORE | search SHELF Q.json OUT.json')
    print(json.dumps({k:v for k,v in report.items() if k not in ('searches','skipped')},ensure_ascii=False)[:800])


if __name__=='__main__':
    try:
        main(sys.argv[1:])
    except (ValueError,OSError,KeyError,TypeError,IndexError,RuntimeError) as exc:
        sys.exit('Stopped. Keep earlier output; retry with a new target. '+str(exc)[:300])
