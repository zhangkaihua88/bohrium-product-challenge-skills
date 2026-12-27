"""Classify a research collection into a recoverable, portable shelf."""
import csv
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import unicodedata
from collections import defaultdict
from pathlib import Path
from inspect_files import META, digest, i_doi, inventory, view
from shelf import (check, child, encoded, load, lookup, make_index, norm, replace,
                   restore, transfer, verify)

def seq(x):
    return x if isinstance(x,list) else ([] if x is None else [x])

def clean(s,n=90):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',unicodedata.normalize('NFC',str(s)))
    s = re.sub(r'\s+',' ',s).strip('. ')
    s = s.encode()[:n].decode('utf8','ignore').rstrip('. ') or '_'
    return '_'+s if re.match(r'^(CON|NUL|AUX|PRN|LPT\d|COM\d)(\.|$)',s,re.I) else s

def ref_table(inv):
    refs = {r['path']:r for r in inv['sources']}
    refs.update({r['ref']:r for r in inv['sources']})
    return refs

def quote_at(row,loc,s):
    return {'source':row['path'],'loc':loc,'quote':s}

def intake(root,work):
    """Bind registrations to paths before any material reads. All mappings come from this batch."""
    case = load(child(root,'case.json')) if (root/'case.json').is_file() else {}
    plan = load(work/'plan.json') if (work/'plan.json').is_file() else {}
    policies = {}
    prefix = (plan.get('material_root') or case.get('material_root') or '').strip('/')
    if prefix:
        plan['material_root'] = prefix
    def path_of(path):
        p = str(path).strip().replace('\\','/').removeprefix('./')
        if Path(p).is_absolute():
            check(Path(p).is_relative_to(root),'registered source outside input')
            p=Path(p).relative_to(root).as_posix()
        check(p and '..' not in Path(p).parts and ':' not in p and not p.startswith('/'),'unsafe input path')
        return prefix+'/'+p if prefix and not p.startswith(prefix+'/') else p
    rows,aux = {},set(plan.get('aux',[]))
    for path in seq(plan.get('deny')) + seq(case.get('restricted_paths')):
        policies[path_of(path)]='denied by work order'
    def add(src,loc):
        if not isinstance(src,dict):
            return
        d = {norm(k):v for k,v in src.items() if v is not None and v!=''}
        def take(*keys):
            return next((d[k] for k in keys if k in d),None)
        name = take('path','relative_path','file_path','filename','file','路径','文件名')
        if not isinstance(name,str):
            return
        path = path_of(name)
        permission = take('access','permission','permissions','权限','can_read','readable')
        if ((permission is not None and norm(permission) not in
             ('allow','allowed','read','open','public','read_only','read-only','readable','1','yes','true','可读','只读','rw','r'))
            or any(norm(d.get(k,'')) in ('true','1','yes') for k in ('metadata_only','restricted','no_read'))
            or any(norm(d.get(k,'')) in ('false','0','no') for k in ('can_copy','can_read','allow_copy','readable'))):
            policies[path]=loc+' '+str(permission or 'restricted')
        ident = take('id','doc_id','file_id','record_id','编号')
        key = (path,str(ident)) if ident is not None else next((k for k in rows if k[0]==path),(path,''))
        record=rows.setdefault(key,dict(src=path,registration=[],aliases=[]))
        if key[1]:
            record['id']=key[1]
        record['registration'].append(loc)
        for value in seq(take('alias','aliases','old_name','旧名','别名')):
            record['aliases'].extend(x.strip() for x in re.split('[;|；]',str(value)) if x.strip())
        record['aliases']=list(dict.fromkeys(record['aliases']))
        for field,cn in zip(META,('标题','作者','年份','期刊','doi','版本')):
            value=take(field,cn)
            if value is not None and not isinstance(value,(dict,list)):
                record.setdefault('declared',{}).setdefault(field,[]).append([loc,str(value)])
    for name in ('records','files','documents','materials'):
        if isinstance(case.get(name),list):
            for n,d in enumerate(case[name]):
                add(d,f'case.json#/{name}/{n}')
    permissions=case.get('permissions',{})
    for path,mode in permissions.items() if isinstance(permissions,dict) else []:
        if '/' in path or '.' in path:
            if norm(mode) not in ('open','read','public','allow','true','read_only','可读'):
                policies[path_of(path)]='case.json#/permissions'
    specified=plan.get('registry',case.get('registry'))
    tables=[specified] if isinstance(specified,str) else [f.name for f in sorted(root.iterdir()) if re.fullmatch(
        r'(?:registry|manifest|register|library_manifest|catalog|inventory|metadata|files|documents|清单|登记表)\.(?:json|csv|tsv)',f.name,re.I)]
    for name in tables:
        if any(norm(name)==norm(k) for k in policies):
            continue
        p=child(root,name)
        check(p.is_file() and p.stat().st_mode & 0o444,'cannot inspect registry '+name)
        if p.suffix.lower()=='.json':
            data=load(p)
            if isinstance(data,dict):
                data=next((data[k] for k in ('records','items','files','documents') if isinstance(data.get(k),list)),[])
            entries=[(item,f'{name}#/{j}') for j,item in enumerate(data)]
        else:
            with p.open(encoding='utf-8-sig',newline='') as f:
                it=csv.DictReader(f,delimiter='\t' if p.suffix.lower()=='.tsv' else ',')
                entries=[(entry,f'{name}:L{it.line_num}') for entry in it]
        if any(isinstance(r,dict) and set(map(norm,r)) & {'path','relative_path','file_path','filename','file','路径','文件名'} for r,_ in entries):
            aux.add(name)
            for entry,loc in entries:
                add(entry,loc)
        elif name==specified:
            raise ValueError('map the actual register path column first')
    for field in ('topics','tag_rules','taxonomy','allowed_tags','vocabulary'):
        data=case.get(field)
        if 'rules' not in plan and data and isinstance(data,(list,dict)):
            if isinstance(data,list):
                data={t:[t] for t in data if isinstance(t,str)}
            plan['rules']={k:[k]+[x for x in seq(v.get('synonyms') if isinstance(v,dict) else v)
                                   if isinstance(x,str) and x!=k] for k,v in data.items()}
    if isinstance(case.get('queries'),dict):
        plan.setdefault('queries',{k:v for k,v in case['queries'].items() if v and all(isinstance(x,str) for x in seq(v))})
    plan['aux']=sorted(aux)
    return case,plan,list(rows.values()),policies

def bind(work,inv,plan,records,blocked):
    refs=ref_table(inv)
    paths={r['path'] for r in inv['sources']}
    if any(r['path'] in blocked and r.get('sha256') for r in inv['sources']):
        raise ValueError('permissions changed. Rescan with a fresh work directory')
    aux=plan.get('aux',[])
    declared={d['src'] for d in records}
    for name in ('notes.txt','notes.md','versions.md','version_notes.md','version_notes.txt','versions.csv','行政说明.md'):
        if name in paths and name not in declared and name not in aux and declared:
            if any(re.search(r'馆|administra|刊发|修订|出版|version|catalog|revision',s,re.I) for _,s in view(work,refs[name])):
                aux.append(name)
    edits = list(plan.get('items',[]))
    used = {}
    material = []
    for item in records:
        path=item['src']
        if path in aux or path in ('case.json','task.md'):
            continue
        key=item.get('id',refs.get(path,{}).get('ref',path))
        item['id']=key
        for delta in edits[:]:
            candidate=refs.get(delta.get('src'),{}).get('path',delta.get('src'))
            if (candidate==path and delta.get('id',key)==key) or (not candidate and delta.get('id')==key):
                item.update(delta,src=path)
                edits.remove(delta)
        if path in blocked:
            item.pop('declared',None)
            item['aliases']=[]
        if path not in paths:
            item['missing']=True
        if key in used:
            other=used[key]
            item['source_id']=other['source_id']=key
            item['id']=key+'@'+refs.get(path,{}).get('ref',str(len(material)))
            if refs.get(path,{}).get('sha256')!=refs.get(other['src'],{}).get('sha256'):
                item['hold']=other['hold']='same_id_different_files:'+key
        used[item['id']]=item
        material.append(item)
    plan['items']=material+edits
    plan['aux']=aux
    return plan

def infer_kind(row,lines,fields):
    v=norm(fields['version'] or '')
    if re.search('preprint|预印本',v):
        return '预印本'
    if re.search('version of record|published version|正式版',v):
        return '正式版'
    if re.search('supplement|补充',v) or re.search('supplementary material|supporting information|补充材料',str(fields['title']),re.I):
        return '补充材料'
    if v:
        return str(fields['version'])
    if fields['journal']:
        return '期刊论文'
    if Path(row['path']).suffix.casefold() in ('.csv','.tsv','.xlsx'):
        return '数据'
    return '资料'

def annotate_fields(d,row,fields,sources,issues):
    if not row.get('sha256'):
        return
    for k,entries in d.get('declared',{}).items():
        if k in d or k in sources and not fields[k]:
            continue
        for loc,raw in entries:
            value = i_doi(raw) if k=='doi' else raw
            if not value or norm(value) in ('n/a','unknown','none','待核','未知','-','?'):
                continue
            if k=='year' and not re.fullmatch(r'(1[5-9]|20)\d\d',value):
                continue
            if fields[k] and norm(fields[k])!=norm(value):
                issues.append('registry_conflict:'+k+'='+str(value)[:90]+' @'+loc)
            else:
                fields[k]=value
                fname,key=re.split('(?=:L[0-9]+$|#/)',loc,maxsplit=1)
                sources.setdefault(k,[]).append(dict(source=fname,loc=key.lstrip(':'),quote=raw,origin='registry'))


def auto_labels(row,lines,rules):
    """Select clauses from the current study. Keep the best actual quote per label."""
    evidence,scores = {},{}
    heading = ''
    for loc,line in lines[:450]:
        s = norm(line).strip('#* ')
        if re.match(r'^(?:\d+[. ]+)?(references\b|参考文献|bibliography\b|works cited)',s):
            break
        if re.match(r'^(author|authors|journal|doi|year|version|作者|年份|期刊|馆藏|下载|出版日期)\s*[:：]',s):
            continue
        if re.fullmatch(r'(background|related work|背景|相关工作|methods?|results?|摘要|方法|结果|abstract|discussion)',s):
            heading=s
            continue
        if not rules:
            keys = re.match(r'^(keywords?|key words|主题词|关键词|主题|研究对象|subject)\s*[:：]\s*(.+)',line.strip('#* '),re.I)
            if keys:
                for label in re.split('[;,，；、|]',keys[2]):
                    label=label.strip()
                    if 1<len(label)<=48 and len(evidence)<6:
                        evidence.setdefault(label,quote_at(row,loc,line))
            continue
        if (re.match(r'^(background|related work|prior work|previous studies|prior studies|背景|前人研究|相关工作|已有研究)\b',s)
            or heading in ('background','related work','背景','相关工作') and not re.search(r'we |本研究|本文|我们|methods?:|results?:|方法:|结果:',s)):
            continue
        if re.match(r'^(?:keywords?|abstract|methods?|results?|摘要|方法|结果|关键词) *:',s):
            heading=''
        for label,terms in rules.items():
            for term in seq(terms):
                t=norm(term)
                if not t:
                    continue
                pattern=(r'(?<![a-z0-9])' if t[0].isascii() and t[0].isalnum() else '')+re.escape(t)+(
                    r'(?![a-z0-9])' if t[-1].isascii() and t[-1].isalnum() else '')
                for m in re.finditer(pattern,s):
                    left=s[max(0,m.start()-65):m.start()]
                    right=s[m.end():m.end()+36]
                    left=re.split(r'[.;。；，,]|\b(?:but|instead|whereas)\b|但是|而是|但用',left)[-1]
                    if re.search(r'\b(?:no|not|without|excluded?|excluding|unrelated to|unlike|prior studies|previous work)\b.{0,35}$|(?:未|没|非|不|无|排除).{0,12}$',left):
                        continue
                    if re.match(r'[^.,;，。；]{0,18}?(?:不在|未涉及|除外|无关|被排除|was not|were not|is excluded|was excluded|not studied|not used|was omitted)',right):
                        continue
                    rank=3 if re.match(r'^(title|keywords?|主题|题名|标题|关键词) *[:：]',s) else 2 if re.search(
                        r'methods?|measured|results?|we (used|estimated|found)|本研究|本文|实测|采用|测量|方法|结果',s) else 1
                    if scores.get(label,0)<rank:
                        pos=max(0,m.start()-50)
                        evidence[label]=quote_at(row,loc,line[pos:pos+max(155,len(t)+70)])
                        scores[label]=rank
    order={k:n for n,k in enumerate(rules)}
    return dict(sorted(evidence.items(),key=lambda q:(-scores.get(q[0],0),order.get(q[0],0))))


class Curator:
    def __init__(self,root,work,plan,inv):
        self.root,self.work,self.plan,self.inv = root,work,plan,inv
        self.refs = ref_table(inv)
        self.rules = plan.get('rules',{})
        self.vocab = set(plan.get('vocabulary',[]))
        self.rows = []
        self.lines = {}
        self.relations = []
        self.seen = set()
        self.aux = set()
        self.by_id = {}

    def read(self,row):
        if row['path'] not in self.lines:
            self.lines[row['path']] = view(self.work,row) if row.get('ref') else []
        return self.lines[row['path']]

    def citation(self,row,q):
        raw = str(q)
        if '|' in raw and (raw.partition('|')[0] in self.refs or re.match(r'^S[0-9]+\|',raw)):
            ref,raw = raw.split('|',1)
            row = self.refs.get(ref)
        if row and norm(raw):
            for loc,s in self.read(row):
                if raw in s:
                    return quote_at(row,loc,raw)
                if norm(raw) in norm(s):
                    return quote_at(row,loc,s)
        return None

    def supports(self,row,ident,quote,field=None):
        """Only a propositional quote. A sidecar must explicitly identify this record."""
        if not quote:
            return False
        src = self.refs[quote['source']]
        line = next((v for loc,v in self.read(src) if loc==quote['loc']),'')
        own = src['path']==row['path'] or src['sha256'] and src['sha256']==row['sha256']
        if not own:
            named = src['path'] in self.aux and (Path(row['path']).name in line or
                     re.search(r'(?<![a-zA-Z0-9])'+re.escape(ident)+r'(?![a-zA-Z0-9])',line))
            if not named:
                return False
        if field in ('year','doi','journal','version'):
            if re.search(r'download|accessed|retrieved|local update|imported|administra|下载|行政|入库|复核日期|采集日期|借出',line,re.I):
                return False
        if own:
            for loc,txt in self.read(src):
                if re.match(r'^(?:#+\s*)?(references\b|参考文献|bibliography\b)',txt,re.I):
                    return False
                if loc==quote['loc']:
                    break
        return True

    def curate(self,d):
        key = d['src']
        row = self.refs.get(key)
        if not row and self.plan.get('material_root'):
            prefix = self.plan['material_root'].rstrip('/')+'/'
            if not key.startswith(prefix):
                key = prefix+key
            row = self.refs.get(key)
        if not row:
            check(d.get('missing') is True,'unknown src '+str(key)+' (mark confirmed absent with missing:true)')
            check(not child(self.root,key).exists(),'existing path marked missing '+key)
            row = dict(path=key,sha256=None,mode=None,bytes=None,reader=None,metadata={},metadata_evidence={},issues=['missing'])
        name = row['path']
        ident = str(d.get('id',row.get('ref',name)))
        check(ident.strip() and ident not in self.by_id,'duplicate/empty id '+ident)
        check(name not in self.aux,'aux listed as primary '+name)
        self.seen.add(name)
        issues = list(row['issues'])
        evidence = []
        for q in seq(d.get('evidence')):
            hit = self.citation(row,q)
            if hit and (hit['source']==name or self.supports(row,ident,hit)):
                evidence.append(hit)
            else:
                issues.append('unbound_quote:'+str(q)[:70])
        fields = {f:row['metadata'].get(f) for f in META}
        field_sources = {f:[quote_at(row,m['loc'],m['quote']) for m in details]
                         for f,details in row['metadata_evidence'].items()}
        for f in META:
            if f in row['metadata_evidence'] and f not in row['metadata']:
                issues.append('conflicting_headers:'+f)
            if f not in d:
                continue
            val = d[f]
            if val is None:
                fields[f] = None
                continue
            if f=='doi':
                val = i_doi(val)
                if not val:
                    fields[f] = None
                    issues.append('invalid_doi')
                    continue
            if f=='year' and not re.fullmatch(r'\d{4}',str(val)):
                issues.append('invalid_year')
                fields[f] = None
                continue
            explicit = d.get('field_quotes',{}).get(f)
            proofs = ([self.citation(row,explicit)] if explicit else
                      [c for c in evidence if c['source']==name and norm(val) in norm(c['quote'])])
            proofs = [q for q in proofs if self.supports(row,ident,q,f) and norm(val) in norm(q['quote'])]
            if not explicit and f in ('year','doi','version'):
                labels = {'year':r'year|publish|copyright|年份|出版|年卷|©',
                          'doi':r'doi|10\.\d{4,9}/',
                          'version':r'version|版本|preprint|accepted|published|修订|正式版|预印本'}
                proofs = [q for q in proofs if re.search(labels[f],q['quote'],re.I)]
            if norm(fields[f])!=norm(val):
                if not proofs:
                    issues.append('unverified:'+f)
                    continue
                if fields[f]:
                    issues.append('different_value:'+f)
                fields[f] = val
                field_sources.setdefault(f,[]).extend(proofs)
        annotate_fields(d,row,fields,field_sources,issues)
        matched = auto_labels(row,self.read(row),self.rules)
        tag_sources = {}
        support = d.get('support',{})
        specified = 'tags' in d or bool(support)
        for tag in seq(d.get('tags',list(support) or list(matched))):
            tag = str(tag).strip()
            if not tag or self.vocab and tag not in self.vocab:
                issues.append('out_of_vocabulary:'+tag)
                continue
            if tag in support:
                possible = [self.citation(row,q) for q in seq(support[tag])]
            else:
                possible = [q for q in evidence if q['source']==name and norm(tag) in norm(q['quote'])]
                if tag in matched:
                    possible.append(matched[tag])
            bound = [q for q in possible if self.supports(row,ident,q)]
            if bound:
                tag_sources[tag] = bound
            else:
                issues.append('unverified_tag:'+tag)
        for proofs in tag_sources.values():
            for q in proofs:
                if q not in evidence:
                    evidence.append(q)
        if not tag_sources and not (self.plan.get('allow_untagged') and evidence):
            issues.append('insufficient_topic')
        primary = d.get('primary') or next(iter(tag_sources),'待核')
        if primary not in tag_sources and 'primary' in d and not self.plan.get('allow_untagged'):
            issues.append('check_primary:'+str(primary))
            primary = next(iter(tag_sources),'待核')
        if d.get('hold'):
            issues.append(str(d['hold']))
        if d.get('confidence') in ('low','低'):
            issues.append('low_confidence')
        if row.get('ref') and not specified and not self.rules and not matched:
            issues.append('needs_decision')
        kind = d.get('kind') or infer_kind(row,self.read(row),fields)
        if not row['sha256']:
            evidence,tag_sources,primary,kind = [],{},'待核','未读取'
            fields,field_sources = dict.fromkeys(META),{}
        reason='；'.join(f"{tag} ← {qs[0]['loc']} {qs[0]['quote'][:42]}" for tag,qs in tag_sources.items())
        if not reason:
            reason='原文没有足够的主题依据，待核实正文或权限'
        result = {**{k:row.get(k) for k in ('path','ref','sha256','mode','bytes','reader')},**fields,
                  'metadata_evidence':field_sources,'id':ident,'aliases':seq(d.get('aliases')),
                  'tags':list(tag_sources),'tag_evidence':tag_sources,'primary':primary,'kind':kind,
                  'evidence':evidence,'issues':issues,'reason':d.get('reason') or
                  reason,'registration':d.get('registration',[]),
                  'missing_fields':[f for f in META if not fields[f]],
                  'canonical_id':ident,'target':None,'confidence':d.get('confidence','medium')}
        if d.get('source_id'):
            result['source_id']=d['source_id']
        if self.plan.get('material_root'):
            rel = Path(name).relative_to(self.plan['material_root']).as_posix()
            check(rel!='.' and '..' not in Path(rel).parts,'check material_root')
            result['source'] = name
            result['path'] = rel
        if d.get('dest'):
            result['dest'] = d['dest']
        self.rows.append(result)
        self.by_id[ident] = result

    def connect(self,keep):
        """One row per registration, one transfer per unique physical location."""
        content,aliases,shared=defaultdict(list),defaultdict(list),defaultdict(list)
        for r in self.rows:
            if r['sha256']:
                content[r['sha256']].append(r)
            shared[r['path']].append(r)
            for old in r['aliases']:
                aliases[norm(old)].append(r)
        confirmed=set()
        def link(a,kind,b,note,action='keep both records'):
            self.relations.append({'from':a['id'],'type':kind,'to':b['id'],'basis':note,'action':action})
        for path,group in shared.items():
            for row in group[1:]:
                link(row,'same_path',group[0],path,'restore path once, keep all registrations')
        for sha,group in content.items():
            winner=min(group,key=lambda r:(r['id'] not in keep,len(r['issues']),not r.get('registration')))
            metadata_conflicts = [key for key in ('year','title','author','doi','journal','version')
                                  if len({norm(x[key]) for x in group if x.get(key)})>1]
            for row in group:
                row['issues'].extend('conflicting_registration:'+field for field in metadata_conflicts)
                if row is winner:
                    continue
                row['canonical_id']=winner['id']
                if row['path']!=winner['path']:
                    link(row,'identical_bytes',winner,'sha256 '+sha,'retain source paths, share one target')
                if 'needs_decision' in row['issues'] and winner['tags']:
                    for k in ('tags','tag_evidence','evidence','primary','kind','reason'):
                        row[k]=winner[k]
                    row['issues']=[s for s in row['issues'] if s not in ('needs_decision','insufficient_topic')]
                if set(row['tags'])!=set(winner['tags']):
                    for x in (row,winner):
                        x['issues'].append('alias_tag_conflict')
        for alias,group in aliases.items():
            if len({r['canonical_id'] for r in group})>1:
                for r in group[1:]:
                    link(r,'ambiguous_alias',group[0],alias,'query all matches and compare versions')
        for a,kind,b,note in self.plan.get('relations',[]):
            a,b=str(a),str(b)
            check(a in self.by_id and b in self.by_id and a!=b and str(note).strip(),'unresolved relation '+a+' / '+b)
            confirmed.add(frozenset([a,b]))
            link(self.by_id[a],kind,self.by_id[b],note)
        main=[r for r in self.rows if r['sha256'] and r['id']==r['canonical_id']]
        # Remove administrative lines only for comparison, never from archived bytes.
        bodies=defaultdict(list)
        for r in main:
            body,admin=[],[]
            for loc,s in self.read(self.refs[r['ref']]):
                if re.match(r'^(馆内|馆藏|本馆|归档日期|行政复核|catalog(?:ue)? (check|update|note)|administrative|local revision)',s,re.I):
                    admin.append(loc+' '+s[:100])
                else:
                    body.append(norm(s))
            if len(body)>=2:
                bodies[hashlib.sha256(encoded(body)).hexdigest()].append((r,admin))
        for group in bodies.values():
            originals=[r for r,extra in group if not extra]
            if len(originals)!=1:
                continue
            main_doc=originals[0]
            for row,extra in group:
                pair=frozenset([row['id'],main_doc['id']])
                if extra and pair not in confirmed:
                    link(row,'administrative_copy',main_doc,row['path']+' / '+' | '.join(extra[:2]),
                         '除馆内注记外提取文本一致，不能推断出版方更正。保留两件')
                    confirmed.add(pair)
                    if not self.plan.get('levels') and row['kind']==main_doc['kind']:
                        row['kind']='馆内复核件'
        titles,dois=defaultdict(list),defaultdict(list)
        for r in main:
            if r['title']:
                titles[re.sub(r'\W','',norm(r['title']))].append(r)
            if r['doi']:
                dois[norm(r['doi'])].append(r)
        for title,group in titles.items():
            if len(group)<2 or not title:
                continue
            main_doc=next((r for r in group if r['kind']=='正式版'),group[0])
            for r in group:
                pair=frozenset([r['id'],main_doc['id']])
                if r is main_doc or pair in confirmed:
                    continue
                same=bool(r['author'] and norm(r['author'])==norm(main_doc['author']))
                kind='review_same_title'
                reason='题名相同，保留各件，核对作者、内容与版本'
                if same and r['kind']=='预印本' and main_doc['kind']=='正式版':
                    kind='preprint_of_candidate'
                    reason='同题名、同作者且阶段不同，先查正式版，沿革以版本声明为准'
                elif r['author'] and main_doc['author'] and not same:
                    kind='homonym'
                    reason='同题异作者，不据此合并'
                link(r,kind,main_doc,str(r['title'])+' / '+str(r['author'])+' / '+str(main_doc['author']),reason)
        for doi,group in dois.items():
            a=group[0]
            for b in group[1:]:
                if frozenset([a['id'],b['id']]) in confirmed:
                    continue
                different=norm(a['title'])!=norm(b['title']) or a['author'] and b['author'] and norm(a['author'])!=norm(b['author'])
                if different:
                    for x in (a,b):
                        x['issues'].append('doi_conflict')
                link(b,'doi_conflict' if different else 'review_same_doi',a,doi,'retain separately; verify identity')


    def prepare(self):
        for x in self.plan.get('aux',[]):
            check(x in self.refs,'unknown aux '+str(x))
            self.aux.add(self.refs[x]['path'])
        self.aux.update(r['path'] for r in self.inv['sources'] if r['path'] in ('case.json','task.md'))
        keep = set()
        for d in self.plan.get('items',[]):
            self.curate(d)
            if d.get('keep'):
                keep.add(self.rows[-1]['id'])
        for r in self.inv['sources']:
            if r['path'] not in self.aux and r['path'] not in self.seen:
                self.curate({'src':r['ref']})
        self.connect(keep)
        names = set()
        for r in self.rows:
            r['issues'] = sorted(set(r['issues']))
            r['state'] = ('missing' if 'missing' in r['issues'] else 'skipped' if not r['sha256']
                          else 'duplicate' if r['canonical_id']!=r['id'] else 'review' if r['issues'] else 'filed')
            if r['issues']:
                r['confidence'] = 'low'
            if r['state'] not in ('filed','review'):
                continue
            meta = {k:r.get(k) or v for k,v in dict(author='佚名',year='n.d.',title=Path(r['path']).stem,
                    doi='no-doi',version='unknown',id=r['id'],journal='unknown',primary=r['primary'],kind=r['kind']).items()}
            for k,v in meta.items():
                meta[k] = clean(v,40 if k=='author' else 95)
            template = self.plan.get('template','{author}-{year}-{title}')
            check(re.fullmatch(r'(?:[^{}]|\{[a-z_]+\})+',template),'invalid template')
            fname = clean(template.format(**meta),145)
            ext = Path(r['path']).suffix
            ext = '.'+clean(ext[1:],14) if ext else ''
            levels = self.plan.get('levels',['primary','kind'])
            category = [clean(meta[l],45) for l in levels]
            if r['state']=='review':
                category = ['待核',clean(r['kind'],45)]
            dest = r.pop('dest',None) or '/'.join(['library']+category+[fname+ext])
            check(dest.startswith('library/'),'dest must be under library/')
            if norm(dest) in names:
                base = Path(dest)
                dest = (base.parent/(base.stem+'--'+r['sha256'][:10]+base.suffix)).as_posix()
                r['collision'] = 'disambiguated with hash'
            check(norm(dest) not in names,'unresolved collision '+dest)
            names.add(norm(dest))
            r['target'] = dest
        for r in self.rows:
            if r['state']=='duplicate':
                r['target'] = self.by_id[r['canonical_id']]['target']
        return self.rows


def tsv(rows):
    columns = 'id path target state canonical_id primary tags kind title author year journal doi version aliases sha256 mode bytes issues reason'.split()
    fp = io.StringIO()
    writer = csv.writer(fp,delimiter='\t',lineterminator='\n')
    writer.writerow(columns)
    for r in rows:
        values = []
        for k in columns:
            v = r[k]
            text = '; '.join(map(str,v)) if isinstance(v,list) else str(v) if v is not None else ''
            values.append("'"+text if text.lstrip().startswith(('=','+','-','@')) else text)
        writer.writerow(values)
    return fp.getvalue()

def contract(case):
    spec = case.get('output_contract',{})
    if isinstance(spec,dict):
        for k in ('required','required_fields','fields','properties'):
            if isinstance(spec.get(k),(list,dict)):
                spec = spec[k]
                break
    if isinstance(spec,dict):
        return list(spec)
    if isinstance(spec,list):
        return [x if isinstance(x,str) else x.get('name') or x.get('field') for x in spec if isinstance(x,(str,dict))]
    return []

def check_result(case,path):
    obj = load(path)
    check(isinstance(obj,dict) and obj.get('case_id')==case.get('case_id'),'case_id mismatch')
    keys = [k for k in contract(case) if k and k not in obj]
    check(not keys,'missing fields (check original schema): '+str(keys))
    print('case_id and inferred top-level fields OK. Check inner types, paths and answers against the task.')

def snapshots(root,work,inv):
    # A directory can acquire or lose files between scan and build, even when every old digest matches.
    names={r['path'] for r in inv['sources']+inv['folders']}
    for folder in inv['folders']:
        if not folder['issues']:
            directory=root if folder['path']=='.' else child(root,folder['path'])
            for entry in directory.iterdir():
                name=entry.relative_to(root).as_posix()
                check(name in names,'source added after scan: '+name+'; rescan into a fresh workspace')
    for r in inv['sources']:
        if r['sha256']:
            check(digest(child(root,r['path']))==r['sha256'],'changed source, scan again '+r['path'])
        check(digest(work/'views'/(r['ref']+'.txt'))==r['view_sha256'],'changed text view '+r['ref'])

def build(root,work,out):
    inv = load(work/'inventory.json')
    case,plan,records,blocked=intake(root,work)
    plan=bind(work,inv,plan,records,blocked)
    snapshots(root,work,inv)
    cur = Curator(root,work,plan,inv)
    rows = cur.prepare()
    check(rows,'no materials found')
    out.mkdir(parents=True,exist_ok=True)
    check(os.access(out,os.W_OK),'output not writable')
    stamp = hashlib.sha256(encoded(inv)+json.dumps(plan,ensure_ascii=False).encode()).hexdigest()
    marker = child(out,'run.json')
    outputs = ['catalog.json','inventory.json','relations.json','changes.jsonl','index.json','catalog.tsv',
               'verify.json','recovery.json','lookups.json','shelf.py','inspect_files.py','result.json','plan.json']
    if marker.exists():
        old = load(marker)
        check(old.get('snapshot')==stamp,'new plan/input: use a fresh directory, preserve previous shelf')
        for name,sha in old.get('files',{}).items():
            f = child(out,name)
            check(not f.exists() or digest(f)==sha,'edited control file, preserve and build elsewhere '+name)
    else:
        for name in outputs:
            check(not child(out,name).exists(),'occupied control file '+name)
    for r in rows:
        if r['target']:
            target = child(out,r['target'])
            check(not target.exists() or target.is_file() and digest(target)==r['sha256'],
                  'destination changed, rebuild separately '+r['target'])
    def emit(name,b):
        replace(child(out,name),b if isinstance(b,(bytes,str)) else encoded(b,True))
    first = not marker.exists()
    if first:
        emit('run.json',{'snapshot':stamp,'phase':'copying'})
    emit('inventory.json',encoded(inv))
    emit('plan.json',json.dumps(plan,ensure_ascii=False)+'\n')
    if not (out/'result.json').exists():
        emit('result.json',{'case_id':case.get('case_id',plan.get('case_id')),'status':'partial',
                            'resume':'inspect inventory.json, retry same build after resolving failure'})
    events = []
    logfile = child(out,'changes.jsonl')
    for r in sorted(rows,key=lambda x:x['state']=='duplicate'):
        event = {k:r[k] for k in ('id','path','mode','target','canonical_id','state','issues','sha256')}
        event['source'] = r.get('source',r['path'])
        event['registration']=r.get('registration',[])
        if r['target']:
            try:
                action = transfer(child(root,event['source']),child(out,r['target']),r['sha256'])
                event.update(after_sha256=digest(child(out,r['target'])),action=action,
                             rollback='restore to separate root or switch back to unchanged original')
            except (OSError,ValueError) as e:
                if first:
                    events.append(dict(event,action='failed',reason=str(e)))
                    replace(logfile,b''.join(encoded(e) for e in events))
                raise
        else:
            event.update(action='no_copy',rollback='obtain missing data or permission, rescan in fresh directory')
        events.append(event)
    if first or not logfile.exists() or load(marker)['phase']!='ready':
        emit('changes.jsonl',b''.join(encoded(e) for e in events))
    emit('catalog.json',encoded(rows))
    emit('catalog.tsv',tsv(rows))
    emit('relations.json',cur.relations)
    for name in ('shelf.py','inspect_files.py'):
        emit(name,Path(__file__).with_name(name).read_bytes())
    index = make_index(out,rows)
    emit('index.json',encoded(index))
    index = load(out/'index.json')
    drill = {str(k):{'terms':seq(v),'hits':lookup(index,seq(v))} for k,v in plan.get('queries',{}).items() if v}
    if not drill and len(rows)<=40:
        # Probe the persisted index once per old name, including collisions;
        # keep compact ID projections in addition to any explicit work-order queries.
        requests={}
        for record in rows:
            for alias in record['aliases']:
                requests['alias:'+alias]=['alias:'+alias]
            if 1<len(record['tags'])<=4:
                group=['tag:'+term for term in record['tags']]
                requests[' & '.join(group)]=group
        for query,terms in list(requests.items())[:100]:
            if query not in drill:
                drill[query]={'terms':terms,'hits':lookup(index,terms)}
    for key,entry in drill.items():
        entry['distinct_content']=list(dict.fromkeys(h['canonical_id'] for h in entry['hits'] if h['target']))
        entry['paths']=list(dict.fromkeys(h['path'] for h in entry['hits'] if h['target']))
    emit('lookups.json',encoded(drill))
    with tempfile.TemporaryDirectory(dir=work) as directory:
        recovery = restore(out,rows,Path(directory))
    emit('recovery.json',recovery)
    report = verify(out,rows)
    report.update(input_snapshot=stamp,copies=len({r['target'] for r in rows if r['target']}),
                  records=len(rows),paths=len({r['path'] for r in rows}),
                  readable_paths=len({r['path'] for r in rows if r['target']}),
                  aux=sorted(cur.aux),total_sources=len(inv['sources']),
                  source_folders_with_issues=[d for d in inv['folders'] if d['issues']],
                  unaccounted=sorted(set(r['path'] for r in inv['sources'])-cur.aux-cur.seen),
                  lookup_alias_failures=[(r['id'],a) for r in rows for a in r['aliases']
                                         if not any(m['id']==r['id'] for m in lookup(index,['alias:'+a]))])
    emit('verify.json',report)
    answers = plan.get('answers',{})
    result = {'case_id':case.get('case_id',plan.get('case_id')),'status':'partial',
              'items':rows,'relations':cur.relations,'answers':answers,
              'counts':{k:report[k] for k in ('records','paths','readable_paths','copies')},
              'recovery':{'verified':recovery['matched'],'unavailable':recovery['unavailable'],'failed':recovery['failed'],
                          'test':'fresh temporary directory, per-source SHA-256 comparison, see recovery.json',
                          'command':'python -B -X utf8 shelf.py restore . ../new-empty-collection',
                          'scope':'original paths and bytes, no external systems, links, empty dirs, ACL or timestamps'},
              'uncertainty':{r['id']:r['issues'] for r in rows if r['issues']},
              'artifacts':dict(index='index.json',log='changes.jsonl',tool='shelf.py',manifest='catalog.tsv',
                               inventory='inventory.json',verification='verify.json',restore='recovery.json',
                               queries='lookups.json',relations='relations.json',records='catalog.json')}
    for k,v in plan.get('extra',{}).items():
        check(k not in result,'extra field conflicts with built-in '+k)
        result[k] = v
    pending = [k for k in contract(case) if k and k not in result]
    if pending:
        result['missing_contract_fields'] = pending
    if not (pending or result['uncertainty'] or report['failed'] or recovery['failed'] or
            report['unaccounted'] or report['lookup_alias_failures'] or report['source_folders_with_issues'] or
            case.get('questions') and not answers or plan.get('partial')):
        result['status'] = 'complete'
    if first or not (out/'result.json').exists() or load(marker)['phase']!='ready':
        emit('result.json',result)
    emit('run.json',dict(snapshot=stamp,phase='ready',
                         files={p:digest(out/p) for p in outputs if p!='result.json'}))
    print('case',result['case_id'],result['status'],result['counts'],'restored',recovery['matched'],'missing fields',pending)
    for r in rows[:25]:
        print(r['id'],r['path'],'/'.join(r['aliases']),r['state'],'→',r['canonical_id'],r['kind'],','.join(r['tags']),r['issues'][:2])
        if r['sha256'] and r['id']==r['canonical_id']:
            print(' '.join(loc+' '+text[:170] for loc,text in cur.read(cur.refs[r['ref']])[:12])[:510])
    for link in cur.relations[:20]:
        print(link['from'],link['type'],link['to'],str(link['basis'])[:100])
    for path in sorted(cur.aux)[:15]:
        if path!='case.json':
            print(path,' '.join(k+' '+s[:130] for k,s in cur.read(cur.refs[path])[:8])[:470])
    print('queries', {k:[m['id'] for m in q['hits']][:15] for k,q in list(drill.items())[:15]})
    if case.get('questions') and not answers:
        print('Add answers with citations to result.json:',str(case['questions'])[:700])

def main(cmd,source,workspace,output=None):
    root = Path(source).resolve(strict=True)
    work = Path(workspace).resolve()
    check(root.is_dir(),'input must be a directory')
    if cmd=='check':
        check_result(load(child(root,'case.json')),child(work,'result.json'))
        return
    dirs = [root,work]+([Path(output).resolve()] if output else [])
    for i,a in enumerate(dirs):
        for b in dirs[i+1:]:
            check(a!=b and a not in b.parents and b not in a.parents,'use separate input, work and output roots')
    if cmd in ('scan','run'):
        work.mkdir(parents=True,exist_ok=True)
        case,_,_,blocked=intake(root,work)
        inv = inventory(root,work,blocked,cmd=='run')
        for r in inv['sources']:
            r['view_sha256'] = digest(work/'views'/(r['ref']+'.txt'))
        replace(work/'inventory.json',encoded(inv,True))
        if cmd=='run':
            check(output,'run requires output directory')
            build(root,work,dirs[-1])
            return
        print('inventory.json + views/ saved in',work.name)
        if sum(r.get('bytes') or 0 for r in inv['sources'])<8_000_000:
            preview = []
            size = 0
            for r in inv['sources']:
                f = work/'views'/(r['ref']+'.txt')
                size += f.stat().st_size
                if size>38000:
                    break
                preview.append('--- '+r['ref']+' '+r['path']+' '+json.dumps(r['metadata'],ensure_ascii=False)+'\n'+f.read_text('utf8'))
            else:
                print('All nonempty extracted lines, including sidecars:')
                print(''.join(preview))
    elif cmd=='build' and output:
        build(root,work,dirs[-1])
    else:
        raise ValueError('desk.py run INPUT WORK OUTPUT | scan INPUT WORK | build INPUT WORK OUTPUT | check INPUT OUTPUT')

if __name__=='__main__':
    try:
        main(*sys.argv[1:])
    except (ValueError,KeyError,TypeError,OSError) as e:
        raise SystemExit(f'Desk stopped ({type(e).__name__}): {e}. Inspect the plan and inventory; preserve prior outputs.')

