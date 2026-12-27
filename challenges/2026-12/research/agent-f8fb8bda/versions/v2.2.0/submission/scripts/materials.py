"""Read material units without inventing text. All public coordinates are relative to input/."""
import csv, hashlib, io, json, re, shutil, subprocess, unicodedata
from pathlib import Path
from collections import defaultdict

def pack(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':'))

def digest(x):
    return hashlib.sha256(x if isinstance(x,bytes) else pack(x).encode()).hexdigest()

def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))

def save(p,obj):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_name(p.name+'.new')
    fmt=dict(separators=(',',':')) if p.name=='result.json' else dict(indent=2)
    tmp.write_text(json.dumps(obj,ensure_ascii=False,allow_nan=False,**fmt)+'\n',encoding='utf8')
    tmp.replace(p)

def need(ok,msg):
    if not ok:raise ValueError(msg)

def clean(s):
    return ' '.join(unicodedata.normalize('NFKC',str(s)).split())

def esc(s):
    return str(s).replace('~','~0').replace('/','~1')

def pointer(o,path):
    if not path:return o
    need(path.startswith('/'),'JSON pointer must start with /')
    for k in path[1:].split('/'):
        k=k.replace('~1','/').replace('~0','~')
        o=o[int(k)] if isinstance(o,list) else o[k]
    return o

def safe(root,name):
    name=str(name).replace('\\','/')
    if name.startswith('/input/'):name=name[7:]
    if name.startswith('input/') and not (root/name).exists():name=name[6:]
    path=(root/name).resolve()
    need(root in path.parents,'path outside input')
    return path

def table(path):
    if path.suffix.lower()=='.json':return read(path)
    text=path.read_text(encoding='utf-8-sig')
    if path.suffix.lower() in {'.jsonl','.ndjson'}:
        return [json.loads(s) for s in text.splitlines() if s.strip()]
    return list(csv.DictReader(io.StringIO(text),delimiter='\t' if path.suffix.lower()=='.tsv' else ','))

ID=('record_id','recordId','rid','id','doc_id','paper_id','source_id','reference_id','uid','key')
FILES=('file','path','file_path','source_path','local_path','pdf_path','text_path','fulltext_path','material_path','filename','pdf','attachment')
TEXT=('text','full_text','body','abstract','excerpt','passage','content','snippet','paragraphs','sections','summary','evidence','description','source_text','quote','title')
def first(row,names):
    return next((str(row[k]) for k in names if k in row and isinstance(row[k],(int,str)) and str(row[k]).strip()),'')

def choices(root):
    found=[]
    def visit(o,ref,name):
        if isinstance(o,list):
            if o and all(isinstance(v,dict) for v in o):
                keys=set().union(*(v.keys() for v in o[:10]))
                priority={'records':17,'candidates':15,'studies':8,'documents':8,'papers':8,'sources':7,'materials':6,'references':5,'articles':6}.get(name,0)
                score=priority+int(bool(keys.intersection(ID)))*2+int(bool(keys.intersection(FILES+TEXT)))*3
                if score:
                    found.append(dict(ref=ref,count=len(o),keys=sorted(keys)[:28],score=score))
            return
        if isinstance(o,dict):
            if name in ('sources','documents','papers') and o and not set(o)&set(ID+FILES+TEXT) and all(isinstance(x,(str,dict)) for x in o.values()):
                found.append(dict(ref=ref,count=len(o),keys=[],score=7))
                return
            for k,v in o.items():
                if k not in ('output_contract','rubric','expected_output','schema','example'):visit(v,ref+'/'+esc(k),k.lower())
    for p in sorted(root.rglob('*')):
        if p.suffix.lower() in ('.json','.jsonl','.ndjson','.csv','.tsv') and not p.is_symlink() and root in p.resolve().parents:
            try:visit(table(p),p.relative_to(root).as_posix()+'#',p.stem.lower())
            except (ValueError,OSError,csv.Error):pass
    return sorted(found,key=lambda c:-c['score'])

def get(root,ref,memo):
    name,_,path=ref.partition('#')
    if name not in memo:memo[name]=table(safe(root,name))
    return pointer(memo[name],path)

def catalog(root,plan):
    memo={}
    options=choices(root)
    ref=plan.get('catalog') or (options[0]['ref'] if options else None)
    bindings=plan.get('bind',{})
    rows={}
    manual=plan.get('records')
    index=defaultdict(list)
    refs=[o['ref'] for o in options if o['ref']!=ref and
          re.search(r'(?:^|/|#)(?:sources|documents|papers|source_index)(?:\.\w+#)?$',o['ref'],re.I)]
    if 'sources' in plan:refs=[plan['sources']] if plan['sources'] else []
    for source_ref in refs if manual is None else []:
        data=get(root,source_ref,memo)
        for pos,entry in (data.items() if isinstance(data,dict) else enumerate(data)):
            sid=first(entry,('source_id','id','key','doc_id','paper_id')) if isinstance(entry,dict) else ''
            if not sid and isinstance(data,dict):sid=str(pos)
            if sid:index[sid].append((source_ref+'/'+esc(pos),entry))
    if manual is not None:
        need(isinstance(manual,dict),'records must map ID to file or {ref,file}')
        source=[(k,(v if isinstance(v,dict) else {'file':v})) for k,v in manual.items()]
    elif ref:
        coll=get(root,ref,memo)
        need(isinstance(coll,(list,dict)),'catalog should point to records')
        source=[(str(k),{'ref':ref+'/'+esc(k)}) for k in (range(len(coll)) if isinstance(coll,list) else coll)]
    else:
        source=[(p.relative_to(root).as_posix(),{'file':p.relative_to(root).as_posix()}) for p in sorted(root.rglob('*')) if p.is_file() and p.name not in {'case.json','task.md'}]
    for i,(k,link) in enumerate(source):
        loc=link.get('ref')
        obj=get(root,loc,memo) if loc else {}
        if not isinstance(obj,dict):obj={'text':obj}
        rid=k if manual is not None or not ref else (first(obj,ID) or (k if not k.isdigit() else 'R'+str(i+1)))
        raw=rid
        if rid in rows:rid=rid+'@'+str(i+1)
        need(rid not in rows,'nonunique ID '+rid)
        bind=bindings.get(rid,link)
        if isinstance(bind,str):bind={'file':bind}
        name=bind.get('file',first(obj,FILES))
        row={'id':rid,'original_id':raw,'record':loc,'file':name or None}
        target=bind.get('ref',loc)
        sid=first(obj,('source_id',))
        if index and sid and not name and rid not in bindings:
            if len(index[sid])==1:
                target,entry=index[sid][0]
                if isinstance(entry,dict):
                    obj={**obj,**entry}
                    row['file']=first(entry,FILES) or None
            elif index[sid] or not set(obj)&set(TEXT[:-1]):
                row['binding']='ambiguous' if index[sid] else 'unmatched'
                target=None
        for key in ['source_id','doi','title','year','url','study_id','cohort_id','pmid','arxiv','supersedes','replaces','corrects','superseded_by','duplicate_of','derived_from','lot','batch_id','trial_id','kind','publication_type']:
            if obj.get(key) not in (None,''):row[key]=obj[key]
        if target is not None:row['ref']=target
        rows[rid]=row
    need(not set(bindings)-rows.keys(),'unknown bind IDs')
    return rows,memo,options

def pdf(path,preferred=None):
    errors=[]
    engines=('pdftotext','fitz','pypdf')
    if preferred in engines:engines=(preferred,)+tuple(t for t in engines if t!=preferred)
    for tool in engines:
        try:
            if tool=='pdftotext':
                if not shutil.which(tool):raise ImportError
                r=subprocess.run([tool,'-layout','-enc','UTF-8',str(path),'-'],capture_output=True,timeout=35)
                if r.returncode:raise ValueError('exit '+str(r.returncode))
                pages=r.stdout.decode('utf8').split('\f')
                if pages and not pages[-1].strip():pages.pop()
            elif tool=='fitz':
                import fitz
                with fitz.open(path) as doc:pages=[p.get_text() for p in doc]
            else:
                import pypdf
                pages=[p.extract_text() or '' for p in pypdf.PdfReader(str(path)).pages]
            if any(p.strip() for p in pages):
                return {'p'+str(i+1):s for i,s in enumerate(pages)},tool,errors
            errors.append(tool+':no_text')
        except (ImportError,ModuleNotFoundError):errors.append(tool+':unavailable')
        except Exception as e:errors.append(tool+':'+type(e).__name__)
    return {},'none',errors

def leaves(obj,key):
    if isinstance(obj,(list,dict)):
        for k in (obj if isinstance(obj,dict) else range(len(obj))):
            yield from leaves(obj[k],key+'/'+esc(k))
    elif isinstance(obj,str) and obj.strip():yield key,obj
    elif type(obj) in (int,float):yield key,pack(obj)

def materialize(root,plan,previous=None):
    rows,memo,options=catalog(root,plan)
    selected={(event.get('input'),event.get('sha256')):event.get('tool') for event in (previous or {}).get('log',[]) if event.get('status')=='ok' and event.get('sha256')}
    groups={}
    texts={}
    logs=[]
    for rid,row in rows.items():
        name,ref=row['file'],row.get('ref')
        typ='file' if name else 'ref'
        path=name or ref
        key=(typ,path or rid)
        if key not in groups:
            blocks={}; errors=[]; h=None; tool='read'; state='ok'
            try:
                if name:
                    src=safe(root,name)
                    buf=src.read_bytes()
                    h=digest(buf)
                    ext=src.suffix.lower()
                    if ext=='.pdf':
                        blocks,tool,errors=pdf(src,selected.get((name,h)))
                        state='unreadable' if not blocks else 'ok'
                    elif ext in ('.json','.jsonl','.ndjson'):
                        blocks=dict(leaves(table(src),'#'))
                        tool='parse_fields'
                    else:
                        s=buf.decode('utf-8-sig')
                        need('\x00' not in s,'non-text')
                        blocks={'text':s}
                elif ref:
                    raw=get(root,ref,memo)
                    blocks=dict(leaves(raw,ref))
                    h=digest(raw); tool='read_fields'
                else:state=row.get('binding','missing')
                if state=='ok' and not any(s.strip() for s in blocks.values()):state='empty'
            except FileNotFoundError:state='missing'
            except PermissionError:state='denied'
            except (ValueError,KeyError,IndexError,OSError,TypeError,csv.Error) as e:
                state='unreadable';errors.append(type(e).__name__)
            event=dict(step='T'+str(len(logs)+1),tool=tool,input=path,status=state,sha256=h,
                       units=len(blocks),empty_units=[k for k,s in blocks.items() if not s.strip()],failures=errors,
                       records=[])
            groups[key]=event
            logs.append(event)
            texts[event['step']]=blocks
        event=groups[key]
        event['records'].append(rid)
        row.update(step=event['step'],sha256=event['sha256'],access=event['status'])
    return rows,texts,logs,options

def locate(row,blocks,item):
    """No cross-field or cross-page match. No sign or partial decimal loss."""
    if isinstance(item,str):item={'quote':item}
    if isinstance(item,int):item={'line':item}
    # A printed retrieval ID can stand for its own only block, never for another source/page.
    if item.get('at')==row.get('step') and len(blocks)==1:
        item=dict(item,at=next(iter(blocks)))
    if 'line' in item and 'quote' not in item:
        at=item.get('at','text')
        need(at in blocks,'line citation needs at (text, pN or exact field pointer)')
        start=item['line'];end=item.get('end_line',start)
        lines=blocks[at].split('\n')
        need(type(start)==type(end)==int and 1<=start<=end<=len(lines),'invalid line range')
        if '#' in at and len(lines)==1 and 0<len(lines[0])<=500:
            return dict(source=row['file'] or row.get('ref'),at=at,lines=[1,1],quote=lines[0],start=0,end=len(lines[0]))
        snippet='\n'.join(lines[start-1:end])
        need(4<=len(clean(snippet))<=500 and lines[start-1].strip() and lines[end-1].strip(),'choose short, nonempty source lines')
        item=dict(item,quote=snippet,at=at)
    quote=clean(item['quote'])
    need(len(quote)>=4,'quote too short')
    matches=[]
    for key,s in blocks.items():
        if 'at' in item and str(item['at'])!=key:continue
        norm=unicodedata.normalize('NFKC',s)
        pattern=r'\s+'.join(re.escape(x) for x in quote.split())
        if quote[0].isdigit():pattern=r'(?<![0-9.+−-])'+pattern
        if quote[-1].isdigit():pattern+=r'(?![0-9]|\.[0-9])'
        for hit in re.finditer(pattern,norm):
            a=norm.count('\n',0,hit.start())+1
            b=norm.count('\n',0,hit.end())+1
            if 'line' in item and a!=item['line']:continue
            def boundary(j):
                if s==norm:return j
                lo,hi=0,len(s)+1
                while lo+1<hi:
                    mid=(lo+hi)//2
                    if len(unicodedata.normalize('NFKC',s[:mid]))<=j:lo=mid
                    else:hi=mid
                return lo
            i,j=boundary(hit.start()),boundary(hit.end())
            if unicodedata.normalize('NFKC',s[i:j])!=hit.group():continue
            matches.append(dict(source=row['file'] or row.get('ref'),at=key,lines=[a,b],
                                quote=s[i:j],start=i,end=j))
    need(len(matches)==1,row['id']+' quote matches='+str(len(matches))+' '+quote[:60]+'; extend quote or add at/line')
    return matches[0]

def ordered(plan):
    pending={}
    for q in plan['questions']:
        key=q['id']
        need(isinstance(key,str) and key and key not in pending,'question ID duplicate or empty')
        need(q.get('ask') and (q.get('find') or q.get('also')),key+' needs ask and find[]')
        need(isinstance(q.get('after',[]),list),'after must be array')
        pending[key]=q
    need(pending and (plan.get('rules') or plan.get('inclusion_exclusion')) and plan.get('stop'),'need rules, stop and questions')
    done=set();wave=0
    while pending:
        ready=[k for k,q in pending.items() if set(q.get('after',[]))<=done]
        need(ready,'unknown prerequisite or cycle '+str(list(pending)))
        wave+=1
        for k in ready:yield wave,pending.pop(k)
        done.update(ready)

def search(plan,rows,texts,logs):
    corpus={step:{k:clean(v).casefold() for k,v in blocks.items()} for step,blocks in texts.items()}
    cache={};hits_by_q={};seen=set()
    for wave,q in ordered(plan):
        qid=q['id'];prev=q.get('after',[])
        pool=set(rows)
        if q.get('within'):
            need(q['within'] in prev,'within must name a dependency')
            pool=set(hits_by_q[q['within']])
        union=set()
        variants_list=([q['find']] if q.get('find') else [])+q.get('also',[])
        for find in variants_list:
            if isinstance(find,str):find=[find]
            need(isinstance(find,list) and find,'use groups like ["a|b","c"]')
            terms=[]
            for group in find:
                words=[group] if isinstance(group,str) else group
                need(isinstance(words,list) and all(isinstance(w,str) for w in words),'use OR strings or an array of synonyms')
                terms.append(sorted({clean(w).casefold() for part in words for w in part.split('|') if clean(w)}))
            need(all(terms),'empty search group')
            sources=sorted({rows[r]['step'] for r in pool if rows[r]['access']=='ok'})
            token=pack([sorted(terms),sources])
            step='T'+str(len(logs)+1)
            if token not in cache:
                matched={}
                for sid in sources:
                    blocks=corpus[sid]
                    coords=[]
                    for variants in terms:
                        found=next(((key,t) for key,s in blocks.items() for t in variants if t in s),None)
                        if not found:break
                        coords.append(list(found))
                    if len(coords)==len(terms):matched[sid]=coords
                cache[token]=(step,matched)
            origin,matched=cache[token]
            hits=[r for r in rows if r in pool and rows[r]['step'] in matched]
            union.update(hits)
            logs.append(dict(step=step,tool='local_AND_OR' if origin==step else 'reuse',origin=origin,
                        question=qid,after=prev,wave=wave,within=q.get('within'),groups=terms,inputs=sources,
                        hits=hits,first_match_per_group=matched,new_records=sorted(set(hits)-seen),
                        status='hit' if hits else ('no_hit' if sources else 'no_readable_input')))
            seen.update(hits)
        hits_by_q[qid]=sorted(union)
    return hits_by_q

def extract_text(texts):
    return '\n'.join('--- '+step+' '+key+'\n'+'\n'.join(str(i)+'\t'+line for i,line in enumerate(s.split('\n'),1))
                     for step,blocks in texts.items() for key,s in blocks.items())

def focus_lines(texts,log):
    """Navigation only. Preserve local line numbers; never add a search hit."""
    terms={t for e in log for group in e.get('groups',[]) for t in group if len(t)>1}
    out=[]
    for sid,blocks in texts.items():
        best=[]
        for loc,content in blocks.items():
            lines=content.split('\n')
            for i,line in enumerate(lines):
                s=clean(line).casefold()
                match=sorted(t for t in terms if t in s)
                if not match:continue
                n=len(re.findall(r'\d+\.\d+',s))
                weight=len(match)*2+min(3,n)+int('table' in s or '表' in s)
                best.append((-weight,loc,i))
        windows={}
        for _,loc,i in sorted(best)[:10]:
            window=windows.setdefault(loc,set())
            window.update(range(max(0,i-1),min(len(blocks[loc].split('\n')),i+2)))
        for loc,indices in windows.items():
            lines=blocks[loc].split('\n')
            out.append('--- '+sid+' '+loc)
            for i in sorted(indices):out.append(str(i+1)+'\t'+lines[i][:360])
    return '\n'.join(out)

def lineage(rows):
    """Only explicit record-to-record links. A fork, cycle or gap is not a current measurement."""
    edges=defaultdict(set)
    undirected=defaultdict(set)
    unresolved=set()
    for rid,r in rows.items():
        for key in ('replaces','corrects','supersedes','superseded_by'):
            ref=r.get(key)
            if not ref:continue
            for item in ref if isinstance(ref,list) else [ref]:
                item=str(item).strip()
                if item not in rows:
                    unresolved.add(rid)
                    continue
                a,b=(rid,item) if key=='superseded_by' else (item,rid)
                edges[a].add(b)
                undirected[a].add(b)
                undirected[b].add(a)
    latest={}
    for rid in edges:
        node=rid;seen=set()
        while node in edges:
            if node in seen or len(edges[node])!=1:
                unresolved.add(node)
                break
            seen.add(node)
            node=next(iter(edges[node]))
        else:
            latest[rid]=node
            if rows[node]['access']!='ok':unresolved.add(node)
    stack=list(unresolved)
    while stack:
        node=stack.pop()
        for other in undirected[node]-unresolved:
            stack.append(other)
            unresolved.add(other)
    return {k:v for k,v in latest.items() if k not in unresolved},unresolved

