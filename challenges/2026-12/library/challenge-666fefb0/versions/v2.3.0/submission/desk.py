"""Read-only study library handover. Run desk.py INPUT OUTPUT [OPTIONS.json]."""
from pathlib import Path
import csv, io, json, re, sys, tempfile, unicodedata
from collections import defaultdict
from inspect_files import inventory, view, META, i_doi
from shelf import child, check, copy, find, index, norm, read, restore, sha

def load(p):return json.loads(p.read_text('utf-8-sig'))
def many(v):return v if isinstance(v,list) else ([] if v is None or v=='' else [v])
def clean(s,n=70):
    v=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',unicodedata.normalize('NFC',str(s)))
    v=v.encode()[:n].decode('utf8','ignore').strip('. ') or '_'
    return '_'+v if re.match(r'^(?:aux|con|prn|nul|com\d|lpt\d)(?:\.|$)',v,re.I) else v

def manifest(src,opt):
    case=load(child(src,'case.json')) if (src/'case.json').is_file() else {}
    aux=set(many(opt.get('aux'))+['case.json','task.md'])
    registered={}
    denied={str(v):'no access' for v in many(opt.get('deny'))+many(case.get('restricted_paths'))}
    def record(raw,ref):
        if not isinstance(raw,dict):return
        d={norm(k):v for k,v in raw.items() if v is not None and v!=''}
        get=lambda *keys:next((d[k] for k in keys if k in d),None)
        p=get('path','relative_path','file_path','路径','file','filename')
        if not isinstance(p,str):return
        path=Path(p.replace('\\','/'))
        if path.is_absolute():path=path.relative_to(src)
        p=path.as_posix()
        check(p!='.' and '..' not in path.parts and ':' not in p,'bad registry path')
        mode=get('access','permission','权限','readable')
        if ((mode is not None and norm(mode) not in ('read','allow','open','r','rw','true','yes','1','read-only','read_only','allowed','public','只读','可读'))
            or any(norm(d.get(k,'')) in ('true','yes','1') for k in ('metadata_only','restricted'))
            or any(norm(d.get(k,'')) in ('false','no','0') for k in ('can_read','can_copy'))):
            denied[p]=ref+' restricted'
        ident=get('id','doc_id','record_id','file_id','编号')
        key=str(ident) if ident is not None else p
        entry=registered.setdefault((key,p),dict(id=key,path=p,aliases=[],refs=[],meta={}))
        entry['refs'].append(ref)
        for value in many(get('aliases','alias','old_name','旧名','别名')):
            for a in re.split('[;；|]',str(value)):
                if a.strip() and a.strip() not in entry['aliases']:entry['aliases'].append(a.strip())
        if 'attachment_of' in d:d.setdefault('parent_id',d['attachment_of'])
        for field in (*META,'parent_id','version_of'):
            if field in d:entry['meta'].setdefault(field,[]).append((str(d[field]),ref))
    for path,rule in case.get('permissions',{}).items() if isinstance(case.get('permissions'),dict) else []:
        if norm(rule) not in ('read','allow','open','true','public','可读'):denied[path]='case permission'
    for k in ('documents','records','files','materials'):
        if isinstance(case.get(k),list):
            for j,r in enumerate(case[k]):record(r,f'case.json#/{k}/{j}')
    for path in sorted(src.iterdir()):
        if norm(path.name) in {norm(k) for k in denied} or not re.fullmatch(r'(registry|manifest|catalog|metadata|register|inventory|登记表|清单)\.(csv|tsv|json)',path.name,re.I):
            continue
        f=child(src,path.name)
        check(f.stat().st_mode & 0o444,'cannot read register')
        if f.suffix.lower()=='.json':
            data=load(f)
            if isinstance(data,dict):
                data=next((v for k,v in data.items() if k in ('files','records','items','documents') and isinstance(v,list)),[])
            entries=[(r,f'{path.name}#/{j}') for j,r in enumerate(data)]
        else:
            with f.open(encoding='utf-8-sig',newline='') as stream:
                it=csv.DictReader(stream,delimiter='\t' if f.suffix.lower()=='.tsv' else ',')
                entries=[(r,f'{path.name}:L{it.line_num}') for r in it]
        if any(isinstance(r,dict) and set(map(norm,r)) & {'path','file_path','relative_path','file','filename','路径'} for r,_ in entries):
            aux.add(path.name)
            for r,ref in entries:record(r,ref)
    if registered:
        for p in ('notes.md','notes.txt','version_notes.md','versions.csv','aliases.csv','questions.json'):
            if not any(path==p for k,path in registered):aux.add(p)
    return case,list(registered.values()),denied,aux

def labels(lines,rules,decision):
    """Authored keywords first, then study claims. External choices must point to real text."""
    hits={}
    usable=[]
    for loc,s in lines:
        if re.match(r'^(?:#+\s*)?(?:references\b|bibliography\b|参考文献)',s,re.I):break
        usable.append((loc,s))
    if decision is not None:
        for tag,needle in decision.items():
            for loc,s in usable:
                if str(needle) in (loc,loc.removeprefix('L')) or str(needle).strip() and str(needle) in s:
                    hits[tag]=(loc,s); break
        return hits
    for loc,s in usable[:80]:
        m=re.match(r'^(?:keywords?|key words|关键词|主题词|主题|研究对象)\s*[:：]\s*(.+)',s.strip('#* '),re.I)
        if m:
            for word in re.split('[,;，、；|]',m[1]):
                word=word.strip()
                if not word:continue
                if not rules:hits.setdefault(word,(loc,s))
                for tag,terms in rules.items():
                    if norm(word) in {norm(t) for t in [tag]+many(terms)}:hits.setdefault(tag,(loc,s))
    if hits:return hits
    background=False
    for loc,s in usable[:400]:
        if re.match(r'^(background|related work|引言|背景|相关工作)\s*[:：]?',s,re.I):
            background=True;continue
        if re.match(r'^(results?|methods?|讨论|结论|结果|方法|we |本文|本研究)',s,re.I):background=False
        if background or re.match(r'^(doi|author|journal|year|version|作者|期刊|馆藏)',s,re.I):continue
        for clause in re.split(r'[。；;!?！？]|\.\s+',s):
            if re.search(r'\b(?:without|no|not|unlike|background|metaphor|analogy|prior work|outside|future work)\b|未采用|不涉及|未使用|仅作|引用|未复现|不在|无关',clause,re.I):continue
            for tag,terms in rules.items():
                if any(re.search((r'(?<![a-z0-9])' if t.isascii() else '')+re.escape(t)+(r'(?![a-z0-9])' if t.isascii() else ''),clause,re.I)
                       for t in [str(x) for x in [tag]+many(terms)] if t):
                    hits.setdefault(tag,(loc,s))
    return hits

def curate(src,tmp,case,reg,aux,inv,opt):
    files={f['path']:f for f in inv['sources']}
    listed={r['path'] for r in reg}
    for path,f in files.items():
        if path not in aux|listed:reg.append(dict(id=f['ref'],path=path,refs=[],aliases=[],meta={}))
    rules=opt.get('rules',case.get('topics') or case.get('tag_rules') or {})
    if isinstance(rules,list):rules={s:[s] for s in rules if isinstance(s,str)}
    if not isinstance(rules,dict):rules={}
    rows=[]; by={}; rel=[]
    def link(a,kind,b,basis):
        rel.append({'from':a['id'],'type':kind,'to':b['id'],'basis':basis})
    for d in reg:
        path=d['path'];key=d['id']
        if path in aux:continue
        f=files.get(path,{})
        row={k:f.get(k) for k in ('sha256','mode','bytes','reader')}
        issues=list(f.get('issues',['missing']))
        row.update(id=key,path=path,origin=d['refs'],aliases=d['aliases'],issues=issues,
                   tags=[],evidence=[],target=None,canonical_id=key,parent_id=None)
        if key in by:
            row['source_id']=key
            row['id']=key+'@'+str(f.get('ref',len(rows)))
            if by[key]['sha256']!=row['sha256']:
                issues.append('id_conflict');by[key]['issues'].append('id_conflict')
        check(row['id'] not in by,'ambiguous registry id')
        by[row['id']]=row;rows.append(row)
        row.update(dict.fromkeys(META))
        if not row['sha256']:
            row.update(kind='未读',aliases=[] if 'missing' not in issues else row['aliases'])
            continue
        row.update(f['metadata'])
        provenance={k:v[0]['loc'] for k,v in f['metadata_evidence'].items() if k in f['metadata']}
        for k in f['metadata_evidence']:
            if k not in provenance:issues.append('conflicting_header:'+k)
        for field,values in d['meta'].items():
            for raw,ref in values:
                value=i_doi(raw) if field=='doi' else raw
                if not value or norm(value) in ('unknown','none','n/a','-','未知') or field=='year' and not re.fullmatch(r'(?:1[5-9]|20)\d\d',value):continue
                if field in f['metadata_evidence'] and field not in f['metadata']:continue
                if row.get(field) and norm(row[field])!=norm(value):issues.append(f'{field} conflict: {value} @ {ref}')
                else:
                    row[field]=value
                    provenance.setdefault(field,ref)
        row['sources']=provenance
        lines=view(tmp,f)
        choice=opt.get('assign',{}).get(key,opt.get('assign',{}).get(path))
        found=labels(lines,rules,choice)
        if choice is not None and set(found)!=set(choice):issues.append('unresolved_evidence')
        row['tags']=list(found)
        for tag,(loc,s) in found.items():
            pos=max(0,s.find(tag)-42)
            row['evidence'].append(dict(tag=tag,source=path,loc=loc,quote=s[pos:pos+175]))
        version=norm(row['version'] or '')
        row['kind']=('预印本' if re.search('preprint|预印本',version) else '正式版' if re.search('version of record|published|正式版',version)
                     else '期刊论文' if row['journal'] else '数据' if path.lower().endswith(('.csv','.tsv')) else '资料')
        for loc,s in lines:
            if re.match(r'^(馆内|馆藏|行政|local revision|catalog(?:ue)? note)',s,re.I):
                row['kind']='馆内副本';row['admin_note']=loc+' '+s[:120];break
        if choice=={}:issues.append('held_by_review')
    for r in rows:
        for field,typ in [('parent_id','attachment_of'),('version_of','version_of')]:
            if not r.get(field):continue
            p=by.get(r[field])
            if not p or p is r or not p['sha256'] or p.get('parent_id') or 'id_conflict' in p['issues'] or any(x.startswith(field+' conflict') for x in r['issues']):
                r['issues'].append('unresolved_'+field);continue
            link(r,typ,p,r['sources'][field])
            if field=='parent_id':
                r['kind']='附件'
                if not r['tags'] and not r['issues'] and not p['issues'] and opt.get('inherit',True):
                    r['tags']=p['tags'][:]
                    r['evidence']=[dict(q,via=p['id']) for q in p['evidence']]
    return rows,rel,link


def clean(value,n):
    s=re.sub(r'[\x00-\x1f<>:"/\\|?*]','_',unicodedata.normalize('NFC',str(value)))
    s=s.encode()[:n].decode('utf8','ignore').strip(' .') or '_'
    return '_'+s if re.fullmatch(r'con|prn|aux|nul|com\d|lpt\d',s,re.I) else s

def arrange(rows,link,opt):
    unique={};titles={};dois={};aliases={};paths={}
    for r in rows:
        for old in r['aliases']:
            prev=aliases.setdefault(norm(old),r)
            if prev!=r:link(r,'shared_alias',prev,old)
        if not r['sha256']:continue
        if not r['tags']:r['issues'].append('no_positive_evidence')
        if r['path'] in paths:link(r,'same_path',paths[r['path']],r['path'])
        paths.setdefault(r['path'],r)
        p=unique.setdefault(r['sha256'],r)
        if p!=r:
            r['canonical_id']=p['id']
            link(r,'identical_bytes',p,'SHA-256 '+r['sha256'][:16])
            if r['tags']!=p['tags'] and not (r.get('parent_id') and p.get('parent_id')):
                r['issues'].append('tag_conflict');p['issues'].append('tag_conflict')
            continue
        if r['title']:
            t=norm(r['title'])
            for a in titles.get(t,[])[:8]:
                if r['author'] and a['author'] and norm(r['author'])!=norm(a['author']):
                    link(r,'same_title_other_author',a,'题名相同、作者不同，分开保留')
                elif r['author'] and a['author']:
                    if {r['kind'],a['kind']}=={'预印本','正式版'}:
                        early,later=(r,a) if r['kind']=='预印本' else (a,r)
                        link(early,'preprint_candidate',later,'题名、作者相同且刊发阶段不同，核对版本声明')
                    elif '馆内副本' in (r['kind'],a['kind']):
                        note,other=(r,a) if 'admin_note' in r else (a,r)
                        link(note,'catalog_note_candidate',other,note['admin_note']+'，不能证明出版社修订')
                    else:link(r,'review_same_title',a,'同作者、同题名、字节不同')
            titles.setdefault(t,[]).append(r)
        if r['doi']:
            a=dois.setdefault(norm(r['doi']),r)
            if a!=r and norm(a['title'])!=norm(r['title']):
                a['issues'].append('doi_conflict');r['issues'].append('doi_conflict')
                link(r,'doi_conflict',a,r['doi'])
    occupied=set()
    for r in rows:
        r['state']=('missing' if 'missing' in r['issues'] else 'skipped' if not r['sha256'] else
                    'duplicate' if r['canonical_id']!=r['id'] else 'review' if r['issues'] else 'filed')
        r['primary']=r['tags'][0] if r['tags'] else '待核'
        if r['state'] in ('filed','review'):
            title=r['title'] or (str(r['parent_id'])+'-' if r['parent_id'] else '')+Path(r['path']).stem
            fields={k:clean(r.get(k) or default,40 if k!='title' else 78) for k,default in
                    dict(author='佚名',year='n.d.',title=title,primary=r['primary'],kind=r['kind'],id=r['id'],doi='no-doi',version='unknown').items()}
            folder=['待核',fields['kind']] if r['issues'] else [fields[k] for k in opt.get('levels',['primary','kind'])]
            template=opt.get('template','{author}-{year}-{title}')
            check(re.fullmatch(r'(?:[^{}]|\{[a-z_]+\})+',template),'invalid filename template')
            base='/'.join(['library']+folder+[clean(template.format(**fields),132)])
            ext=Path(r['path']).suffix
            ext='.'+clean(ext[1:],15) if ext else ''
            if norm(base+ext) in occupied:base+='--'+r['sha256'][:12]
            r['target']=base+ext
            check(norm(r['target']) not in occupied,'filename collision')
            occupied.add(norm(r['target']))
    for r in rows:
        if r['state']=='duplicate':r['target']=unique[r['sha256']]['target']

def table(rows):
    fp=io.StringIO()
    cols='id path target sha256 aliases tags primary kind title author year journal doi version parent_id canonical_id state mode action after_sha256 origin issues'.split()
    writer=csv.writer(fp,lineterminator='\n'); writer.writerow(cols)
    for row in rows:
        line=[]
        for k in cols:
            x=row.get(k)
            v=json.dumps(x,ensure_ascii=False) if isinstance(x,list) else str(x or '')
            line.append("'"+v if v.startswith("'") or v.lstrip().startswith(('=','@','+','-')) else v)
        writer.writerow(line)
    return fp.getvalue()

def main(src,out,opts=None):
    src=Path(src).resolve(strict=True);out=Path(out).resolve()
    check(src!=out and src not in out.parents and out not in src.parents,'use separate roots')
    opt=load(Path(opts)) if opts else {}
    case,reg,denied,aux=manifest(src,opt)
    out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as job:
        tmp=Path(job)
        inv=inventory(src,tmp,denied,True)
        rows,rel,link=curate(src,tmp,case,reg,aux,inv,opt)
        check(rows,'no source files')
        arrange(rows,link,opt)
        for ref in inv['sources']:
            if ref['path'] in aux and ref['path']!='case.json' and ref.get('sha256'):
                print(ref['path'],' '.join(loc+' '+s[:130] for loc,s in view(tmp,ref)[:10])[:520])
        for r in rows[:30]:
            print(r['id'],r['path'],r['state'],','.join(r['tags']),r['kind'],r['issues'][:2])
            if r['sha256'] and r['state']!='duplicate':
                f=next(f for f in inv['sources'] if f['path']==r['path'])
                print(' '.join(k+' '+s[:155] for k,s in view(tmp,f)[:10])[:460])
        def publish(name,data):
            f=child(out,name)
            if f.exists():check(f.read_bytes()==data,'control differs; use a new output directory: '+name)
            else:
                with f.open('xb') as stream:stream.write(data)
        for r in rows:
            r['action']='no_copy' if not r['target'] else 'reuse' if r['state']=='duplicate' else 'archive_copy'
            r['after_sha256']=r['sha256'] if r['target'] else None
        catalog=table(rows).encode('utf-8-sig')
        dest=child(out,'catalog.csv')
        if dest.exists():check(dest.read_bytes()==catalog,'changed input or plan; keep old output and use a new folder')
        for name in ('result.json','index.md','shelf.py'):
            check(dest.exists() or not child(out,name).exists(),'preserve existing '+name)
        for r in rows:
            if r['target']:
                target=child(out,r['target'])
                if target.exists():check(target.is_file() and sha(target)==r['sha256'],'different destination preserved')
                check(sha(child(src,r['path']))==r['sha256'],'changed source')
        for r in rows:
            if r['target']:copy(child(src,r['path']),child(out,r['target']),r['sha256'])
        publish('catalog.csv',catalog)
        publish('shelf.py',Path(__file__).with_name('shelf.py').read_bytes())
        loaded=read(out)
        publish('index.md',index(loaded).encode('utf8'))
        recovery=restore(out,loaded,tmp/'restored',internal=True)
        queries=opt.get('queries',case.get('queries',{}))
        if not isinstance(queries,dict):queries={}
        for r in rows[:60]:
            for alias in r['aliases']:
                q='alias:'+alias
                queries.setdefault(q,[q])
        hits={k:[r['id'] for r in find(loaded,many(v))] for k,v in queries.items() if v and all(isinstance(t,str) for t in many(v))}
        controls=[{k:r.get(k) for k in ('path','mode','sha256','issues')} for r in inv['sources'] if r['path'] in aux]
        result=dict(case_id=case.get('case_id',opt.get('case_id')),items=rows,relations=rel,
                    answers=opt.get('answers',{}),queries=hits,recovery=recovery,controls=controls,folders=inv['folders'],
                    artifacts=dict(index='index.md',operations='catalog.csv',tool='shelf.py'),
                    uncertainty={r['id']:r['issues'] for r in rows if r['issues']})
        result.update({k:v for k,v in opt.get('extra',{}).items() if k not in result})
        spec=case.get('output_contract') or {}
        needed=spec.get('required',spec.get('fields',spec)) if isinstance(spec,dict) else spec
        absent=[key for key in needed if isinstance(key,str) and key!='status' and key not in result] if isinstance(needed,(list,dict)) else []
        if absent:print('Complete additional contract fields:',absent)
        result['status']='partial' if absent or result['uncertainty'] or recovery['failed'] or any(f['issues'] for f in inv['folders']) or case.get('questions') and not result['answers'] else 'complete'
        target=child(out,'result.json')
        if not target.exists():publish('result.json',(json.dumps(result,ensure_ascii=False,indent=2)+'\n').encode('utf8'))
        print('Verified paths:',recovery['matched'],'failed:',recovery['failed'],'alias and query hits:',str(hits)[:700])
        for item in rel[:16]:print(item['from'],item['type'],item['to'])
        print('Finish questions and check output_contract in result.json.')

if __name__=='__main__':
    try:main(*sys.argv[1:])
    except (ValueError,KeyError,TypeError,OSError) as e:raise SystemExit(f'Incomplete: {e}. Keep originals; retry in a new folder.')

