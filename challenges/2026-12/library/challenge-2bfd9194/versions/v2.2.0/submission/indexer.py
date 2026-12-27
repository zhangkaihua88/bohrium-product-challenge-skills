"""Search archived objects once per batch of queries, keeping compact line witnesses."""
from collections import defaultdict
from pathlib import Path
from io import StringIO
import shutil
import subprocess
from threading import Timer
import re
from vault import require,inside,norm,limit


def text_stream(path,budget):
    """Bound decoder memory even for a file with millions of very short lines."""
    size=path.stat().st_size
    if not budget or not size:
        return '',0,'text budget exhausted' if size else 'empty'
    with path.open('rb') as f:
        head=f.read(512)
        if head.startswith(b'%PDF-'):
            cmd=shutil.which('pdftotext')
            if not cmd:
                return '',0,'PDF converter unavailable'
            with subprocess.Popen([cmd,'-layout','-enc','UTF-8',str(path.resolve()),'-'],
                    stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,stdin=subprocess.DEVNULL) as proc:
                timer=Timer(15,proc.kill)
                timer.start()
                try:
                    raw=proc.stdout.read(budget+1)
                    if len(raw)>budget:
                        proc.kill()
                    code=proc.wait()
                finally:
                    timer.cancel()
                if code and len(raw)<=budget:
                    return '',len(raw),'PDF conversion failed or timed out'
            size=len(raw)
        elif b'\0' in head and not head.startswith((b'\xff\xfe',b'\xfe\xff')):
            return '',0,'binary'
        else:
            raw=head+f.read(max(0,budget-len(head)))
    encoding='utf-16' if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig'
    truncated=size>budget
    try:
        import codecs
        text=codecs.getincrementaldecoder(encoding)().decode(raw[:budget],final=not truncated)
    except UnicodeError:
        return '',min(len(raw),budget),'unsupported encoding'
    return text,min(len(raw),budget),('partial: prefix only' if truncated else ('ok' if text.strip() else 'no text'))


def compile_queries(queries):
    require(isinstance(queries,list) and len(queries)<=64,'use at most 64 queries per batch')
    prepared=[]
    for i,q in enumerate(queries):
        if isinstance(q,str):
            q=dict(query=q)
        terms=q.get('terms') or [q.get('query','')]
        require(isinstance(terms,list) and 1<=len(terms)<=12 and
                all(isinstance(t,str) and t.strip() and len(t)<=160 for t in terms),'invalid literal query')
        require(q.get('scope','all') in ('all','text','metadata','alias','path'),'unknown scope')
        require(q.get('mode','any') in ('all','any'),'unknown mode')
        require(type(q.get('history',False))==bool,'history must be boolean')
        require(q.get('match','contains') in ('contains','exact'),'match must be contains or exact')
        prepared.append((q.get('id',str(i+1)),q,list(dict.fromkeys(norm(t.strip()) for t in terms))))
    require(len({str(a) for a,_,_ in prepared})==len(prepared),'duplicate query IDs')
    require(len({t for _,_,ts in prepared for t in ts})<=128,'too many distinct terms')
    return prepared


def witness(s,t):
    folded=norm(s)
    offset=folded.find(t)
    if offset<0:
        return None
    if len(s)<=340:
        return s
    if len(folded)==len(s):
        return s[max(0,offset-72):offset+len(t)+72]
    for i in range(0,len(s),128):
        excerpt=s[i:i+192+len(t)]
        if t in norm(excerpt):
            return excerpt


def scan_text(root,records,rules,compiled):
    wants=defaultdict(set)
    paths={r['path']:r for r in records}
    ids={r['id']:r for r in records}
    endpoints=set()
    for edge in rules.get('versions',[]):
        endpoints.update([edge.get('from'),edge.get('to')])
        ref=edge.get('source',{})
        if isinstance(ref,str):
            m=re.fullmatch(r'(.+)#L([0-9]+)',ref)
            ref=dict(path=m[1],line=int(m[2])) if m else {}
        if isinstance(ref,dict):
            r=ids.get(ref.get('id')) or paths.get(ref.get('path'))
            if r and r['sha256']:
                wants[r['sha256']].add((ref.get('page',1),ref.get('line')))
    terms={t for _,q,ts in compiled if q.get('scope','all') in ('all','text') for t in ts}
    per_file=limit(rules,'text_bytes',1<<20,4<<20)
    budget=limit(rules,'all_text_bytes',16<<20,64<<20)
    nlines=limit(rules,'lines',60000,150000)
    results={}
    remaining_witnesses=4096
    # Give referenced administrative evidence and primary texts first access to the shared budget.
    for r in sorted(records,key=lambda r:(r['sha256'] not in wants,r['role']!='primary',r['role']=='control')):
        h=r['sha256']
        if not h or h in results:
            continue
        if h not in wants and r['id'] not in endpoints and r['role']=='control':
            continue
        path=inside(root,r['target'])
        note=results[h]=dict(sample='',status='ok',found={},cites={},head=[])
        try:
            raw,cost,state=text_stream(path,min(per_file,budget))
            budget-=cost
            note['status']=state
            page=1
            line=seen=0
            for block in StringIO(raw,newline=None):
                for i,s in enumerate(block.rstrip('\n').split('\f')):
                    if i:
                        page+=1
                        line=0
                    line+=1
                    seen+=1
                    if seen>nlines:
                        note['status']='partial: line limit'
                        break
                    if len(s)>8192:
                        note['status']='partial: long lines'
                        s=s[:8192]
                    if not s.strip():
                        continue
                    if not note['sample']:
                        note['sample']=s[:170]
                    if len(note['head'])<4:
                        note['head'].append(s[:160])
                    if (page,line) in wants[h]:
                        note['cites'][page,line]=s
                    for t in terms:
                        if not remaining_witnesses:
                            note['status']='partial: witness limit'
                            break
                        if t not in note['found']:
                            match=witness(s,t)
                            if match:
                                remaining_witnesses-=1
                                note['found'][t]=dict(term=t,kind='text',page=page,line=line,quote=match)
                if seen>nlines:
                    break
        except (OSError,ValueError,subprocess.SubprocessError) as e:
            note['status']='unavailable: '+type(e).__name__
    return results


def search(records,compiled,texts):
    results=[]
    by_id={r['id']:r for r in records}
    for ident,q,terms in compiled:
        scope=q.get('scope','all')
        docs=set()
        hits=[]
        matched=0
        history=q.get('history',False)
        exact=q.get('match','exact' if scope=='alias' else 'contains')=='exact'
        incomplete=set()
        aliases_only=scope in ('alias','path','metadata')
        for r in records:
            if not r['sha256'] or r['role']=='control':
                continue
            if r['role']=='administrative' and 'administrative' not in (q.get('roles') or []):
                continue
            if q.get('roles') and r['role'] not in q['roles']:
                continue
            if q.get('documents') and r['doc_id'] not in q['documents']:
                continue
            if any(r['fields'].get(k)!=v for k,v in q.get('where',{}).items()):
                continue
            if history and r['role']=='replica' and 'replica' not in (q.get('roles') or []):
                continue
            if not history and r.get('revision_state')=='unresolved':
                incomplete.add(r['doc_id'])
                continue
            if not history and r.get('revision_state') in ('same_bytes','superseded'):
                continue
            note=texts.get(r['sha256'],{})
            pieces=[('alias',r['id']),('alias',r['doc_id']),('path',r['path'])]
            pieces.extend(('alias',a) for a in r['aliases'])
            if not history:
                pieces.extend(('alias',a) for a in r.get('prior_aliases',{}))
            pieces.extend(('metadata',str(v)) for v in r['fields'].values() if v is not None)
            evidence=[]
            if not aliases_only and note.get('status')!='ok':
                incomplete.add(r['doc_id'])
            for t in terms:
                if not aliases_only and t in note.get('found',{}):
                    evidence.append(note['found'][t])
                else:
                    for kind,s in pieces:
                        if scope not in ('all',kind):
                            continue
                        if exact and kind=='alias' and norm(s.strip())!=t:
                            continue
                        fragment=witness(s,t)
                        if fragment:
                            item=dict(term=t,kind=kind,quote=fragment)
                            if kind=='alias' and s in r.get('prior_aliases',{}):
                                ids=r['prior_aliases'][s]
                                item.update(alias_from=ids[:8],sources=[by_id[k].get('alias_sources',{}).get(s,[]) for k in ids[:8]])
                            elif kind=='alias' and s in r.get('alias_sources',{}):
                                item['sources']=r['alias_sources'][s][:8]
                            evidence.append(item)
                            break
            if not evidence or (q.get('mode')=='all' and len(evidence)!=len(terms)):
                continue
            d=r['doc_id']
            if history or d not in docs:
                matched+=1
            if (history or d not in docs) and len(hits)<24:
                hits.append(dict(id=r['id'],doc_id=d,revision_state=r.get('revision_state'),source=r['source'],registered=r['path'],
                                target='shelf/'+r['target'],sha256=r['sha256'],evidence=evidence))
            docs.add(d)
        results.append(dict(id=ident,request=q,documents=sorted(docs),hits=hits,
                            evidence_limited=matched>len(hits),incomplete_documents=sorted(incomplete),
                            status='partial' if incomplete else ('candidates' if docs else 'no_match')))
    return results


def relations(records,edges,texts):
    by={r['id']:r for r in records}
    graphs=defaultdict(lambda:defaultdict(set))
    out=[]
    for edge in edges:
        row=dict(edge,status='review')
        out.append(row)
        a,b=by.get(edge.get('from')),by.get(edge.get('to'))
        scope=edge.get('scope')
        ref=edge.get('source',{})
        if isinstance(ref,str):
            m=re.fullmatch(r'(.+)#L(\d+)',ref)
            ref=dict(path=m[1],line=int(m[2]),quote=edge.get('quote')) if m else {}
        src=by.get(ref.get('id')) or next((r for r in records if r['path']==ref.get('path')),None)
        loc=(ref.get('page',1),ref.get('line'))
        quote=ref.get('quote')
        if not a or not b or not a['sha256'] or not b['sha256'] or a==b:
            row['reason']='missing or invalid endpoint'
        elif not src or not quote or quote not in texts.get(src['sha256'],{}).get('cites',{}).get(loc,''):
            row['reason']='citation not verified'
        elif scope not in ('administrative','content','publication','attachment'):
            row['reason']='unknown type'
        elif scope in ('content','publication') and (a['sha256']==b['sha256'] or a['doc_id']!=b['doc_id']):
            row['reason']='identity mismatch or identical bytes'
        else:
            row.update(status='documented',before=a['sha256'],after=b['sha256'],
                       verified_quote=dict(path=src['source'],sha256=src['sha256'],page=loc[0],line=loc[1],quote=quote))
            row['first_lines']=[texts.get(x['sha256'],{}).get('head',[]) for x in (a,b)]
            if scope!='attachment':
                graphs['admin' if scope=='administrative' else 'scientific'][a['id']].add(b['id'])
    for row in out:
        if row['status']!='documented' or row['scope']=='attachment':
            continue
        graph=graphs['admin' if row['scope']=='administrative' else 'scientific']
        seen=set()
        pending=[row['to']]
        while pending:
            k=pending.pop()
            if k not in seen:
                seen.add(k)
                pending.extend(graph[k])
        if row['from'] in seen:
            row.update(status='review',reason='cycle')
        elif len(graph[row['from']])>1:
            row['branch']=True
    return out
