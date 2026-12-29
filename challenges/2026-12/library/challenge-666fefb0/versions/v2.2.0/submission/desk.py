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

def read_order(root,work):
    """Check declared access first. Keep paths relative and registrations distinct."""
    case=load(child(root,'case.json')) if (root/'case.json').exists() else {}
    plan=load(work/'plan.json') if (work/'plan.json').is_file() else {}
    def relative(path):
        p=Path(str(path).replace('\\','/'))
        if p.is_absolute():
            p=p.relative_to(root)
        check('..' not in p.parts and ':' not in str(p) and p.parts,'unsafe path')
        return p.as_posix()
    items,denied,aux=[],{},set(plan.get('aux',[]))
    for path in seq(plan.get('deny'))+seq(case.get('restricted_paths')):
        denied[relative(path)]='restricted'
    def add(record,origin):
        if not isinstance(record,dict):
            return False
        d={norm(k):v for k,v in record.items() if v is not None and v!=''}
        def first(*keys):return next((d[k] for k in keys if k in d),None)
        src=first('path','file_path','relative_path','filename','file','路径')
        if not isinstance(src,str):
            return False
        src=relative(src)
        access=first('access','permission','permissions','readable','权限')
        if ((access is not None and norm(access) not in ('open','read','r','rw','yes','true','public','allowed','read_only','只读','可读'))
          or any(norm(d.get(k,'')) in ('false','no','0') for k in ('can_copy','can_read','readable'))
          or any(norm(d.get(k,'')) in ('true','yes','1') for k in ('restricted','metadata_only'))):
            denied[src]=origin+' '+str(access or 'denied')
        ident=first('id','doc_id','file_id','record_id','编号')
        aliases=[a.strip() for x in seq(first('aliases','alias','old_name','别名','旧名'))
                 for a in re.split('[;；|]',str(x)) if a.strip()]
        parent=first('parent_id','attachment_of','supplement_to','parent','主件编号')
        row=dict(src=src,aliases=aliases,origin=origin)
        if ident is not None:row['id']=str(ident)
        if parent is not None:row['parent_id']=str(parent)
        for key in META:
            if key in d:row.setdefault('registered',{})[key]=str(d[key])
        items.append(row)
        return True
    for key in ('documents','files','materials','records'):
        if isinstance(case.get(key),list):
            for i,r in enumerate(case[key]):add(r,f'case.json#/{key}/{i}')
    for path,rule in case.get('permissions',{}).items() if isinstance(case.get('permissions'),dict) else []:
        if norm(rule) not in ('read','open','yes','allowed','public','true','可读','只读'):
            denied[relative(path)]='case.json permissions'
    table=plan.get('registry')
    names=[table] if table else [p.name for p in sorted(root.iterdir()) if
        re.fullmatch(r'(?:registry|manifest|register|catalog|inventory|metadata|files|documents|登记表|清单)\.(csv|tsv|json)',p.name,re.I)]
    for name in names:
        if norm(name) in {norm(p) for p in denied}:
            continue
        path=child(root,name)
        check(path.stat().st_mode & 0o444,'cannot inspect registry')
        if name.lower().endswith('.json'):
            data=load(path)
            if isinstance(data,dict):
                data=next((data[k] for k in ('records','documents','files','items') if isinstance(data.get(k),list)),[])
            rows=[(r,f'{name}#/{j}') for j,r in enumerate(data)]
        else:
            with path.open(encoding='utf-8-sig',newline='') as f:
                it=csv.DictReader(f,delimiter='\t' if name.lower().endswith('.tsv') else ',')
                rows=[(r,f'{name}:L{it.line_num}') for r in it]
        if sum(add(r,loc) for r,loc in rows):
            aux.add(name)
        elif table:
            raise ValueError('missing path in registry')
    plan['aux']=sorted(aux)
    return case,plan,items,denied

def bind_order(inv,case,plan,items,denied):
    refs=ref_table(inv)
    existing={r['path'] for r in inv['sources']}
    extra=list(plan.get('items',[]))
    if any(r.get('sha256') and r['path'] in denied for r in inv['sources']):
        raise ValueError('access changed; repeat scan in a clean work directory')
    order={}
    for row in items:
        path=row['src']
        if path in plan['aux'] or path in ('case.json','task.md'):
            continue
        ident=str(row.get('id',refs.get(path,{}).get('ref',path)))
        row['id']=ident
        if path not in existing:row['missing']=True
        if path in denied:
            row.pop('registered',None)
            row['aliases']=[]
        for edit in extra[:]:
            value=edit.get('src')
            if (not value or refs.get(value,{}).get('path',value)==path) and str(edit.get('id',ident))==ident:
                row.update(edit,src=path)
                extra.remove(edit)
        if ident in order:
            prior=order[ident]
            if path==prior['src']:
                prior['aliases']=list(dict.fromkeys(prior['aliases']+row['aliases']))
                if prior.get('parent_id')!=row.get('parent_id'):
                    prior['hold']='conflicting_parents'
                    prior.pop('parent_id',None)
                continue
            row['source_id']=ident
            row['id']=ident+'@'+refs.get(path,{}).get('ref',str(len(order)))
            if refs.get(path,{}).get('sha256')!=refs.get(prior['src'],{}).get('sha256'):
                row['hold']=prior['hold']='same_id_different_files'
        order[row['id']]=row
    plan['items']=list(order.values())+extra
    if not plan.get('rules'):
        rules=case.get('tag_rules') or case.get('topics')
        if isinstance(rules,dict):
            plan['rules']={k:seq(v) for k,v in rules.items() if isinstance(v,(str,list))}
    if 'inherit' not in plan and isinstance(case.get('inherit'),bool):
        plan['inherit']=case['inherit']
    if isinstance(case.get('queries'),dict):
        plan.setdefault('queries',{k:v for k,v in case['queries'].items() if all(isinstance(x,str) for x in seq(v))})
    return plan

def kind_for(r,fields):
    version=norm(fields.get('version') or '')
    if re.search(r'preprint|预印本',version):return '预印本'
    if re.search(r'published version|version of record|正式版',version):return '正式版'
    if fields.get('journal'):return '期刊论文'
    return '数据' if Path(r['path']).suffix.lower() in ('.csv','.tsv','.jsonl') else '资料'

def attach(rows,by_id,links,inherit):
    """Only explicit links carry context. No inferred authorship or publishing status."""
    for row in rows:
        parent=row.get('parent_id')
        if not parent:
            continue
        main=by_id.get(parent)
        if not main or main is row or main.get('parent_id') or not main['sha256'] or any(t.get('source_id')==parent for t in rows):
            row['issues'].append('unresolved_parent:'+str(parent))
            continue
        origin=row.get('origin','plan.json')
        links.append(dict(type='attachment_of',**{'from':row['id'],'to':parent},basis=origin,action='retain both'))
        row['kind']='附件'
        row['parent_title']=main['title']
        if not row['sha256']:
            continue
        if inherit and not row['tags'] and main['tags'] and not main['issues'] and not row.get('hold_empty'):
            row['tags']=list(main['tags'])
            row['primary']=main['primary']
            row['tag_basis']='parent'
            row['tag_evidence']=main['tag_evidence']
            row['evidence']=[q for q in main['evidence']]
            row['evidence'].append({'source':origin,'loc':'parent_id','quote':parent})
            row['reason']=f'沿用主件 {parent} 的研究主题，归属见 {origin}。附件自身书目独立。'
            row['issues']=[x for x in row['issues'] if x not in ('insufficient_topic','needs_decision')]
        if not row['title']:
            row['file_label']=parent+'-'+Path(row['path']).stem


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
                    clause=re.split(r'[.。；;!?！？]',s[:m.start()])[-1]+s[m.start():].split('.')[0][:55]
                    if re.search(r'analogy|metaphor|as an example|future work|not investigated|outside (our|the) scope|仅作类比|仅举例|不属本研究|未来工作|背景介绍',clause):
                        continue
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
            wanted=raw.lstrip('@')
            if re.fullmatch(r'(?:[^\s:]+:)?L\d+',wanted):
                for loc,s in self.read(row):
                    if wanted==loc:
                        return quote_at(row,loc,s)
                return None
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
        for field,value in d.get('registered',{}).items():
            if field in d or field in row['metadata_evidence'] and field not in row['metadata']:
                continue
            citation=value
            value=i_doi(value) if field=='doi' else value
            if not value or norm(value) in ('none','unknown','n/a','未知','-','待查') or (field=='year' and not re.fullmatch(r'\d{4}',value)):
                continue
            if fields.get(field) and norm(fields[field])!=norm(value):
                issues.append('registry_conflict:'+field+'='+value+' @'+d['origin'])
            elif not fields.get(field):
                fields[field]=value
                origin,loc=re.split('(?=#/|:L[0-9]+$)',d['origin'],maxsplit=1)
                field_sources[field]=[dict(source=origin,loc=loc.lstrip(':'),quote=citation,origin='registry')]
        matched = auto_labels(row,self.read(row),self.rules)
        tag_sources = {}
        focus=self.plan.get('focus',{})
        manual=next((focus[k] for k in (ident,name,row.get('ref')) if k in focus),None)
        if manual is not None:
            check(isinstance(manual,dict),'focus maps a record to {tag:line}')
            d=dict(d,support=manual,tags=list(manual))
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
        kind=d.get('kind') or kind_for(row,fields)
        if not row['sha256']:
            fields=dict.fromkeys(META)
            field_sources,tag_sources,evidence={}, {}, []
            primary='待核'
        reason=' / '.join(f"{tag} ← {each[0]['loc']}" for tag,each in tag_sources.items())
        result = {**{k:row.get(k) for k in ('path','ref','sha256','mode','bytes','reader')},**fields,
                  'metadata_evidence':field_sources,'id':ident,'aliases':seq(d.get('aliases')),
                  'tags':list(tag_sources),'tag_evidence':tag_sources,'primary':primary,'kind':kind,
                  'evidence':evidence,'issues':issues,'reason':d.get('reason') or
                  reason or '待核实原件、授权或正文依据',
                  'missing_fields':[f for f in META if not fields[f]],
                  'canonical_id':ident,'target':None,'confidence':d.get('confidence','medium')}
        if self.plan.get('material_root'):
            rel = Path(name).relative_to(self.plan['material_root']).as_posix()
            check(rel!='.' and '..' not in Path(rel).parts,'check material_root')
            result['source'] = name
            result['path'] = rel
        for k in ('parent_id','origin','source_id'):
            if d.get(k):result[k]=d[k]
        if manual=={} or d.get('hold') or d.get('tags')==[]:result['hold_empty']=True
        if d.get('origin'):result['registration']=[d['origin']]
        if d.get('dest'):
            result['dest'] = d['dest']
        self.rows.append(result)
        self.by_id[ident] = result

    def connect(self,keep):
        buckets = defaultdict(list)
        for r in self.rows:
            if r['sha256']:
                buckets[r['sha256']].append(r)
        for sha,rows in buckets.items():
            winner = min(rows,key=lambda r:(r['id'] not in keep,len(r['issues'])))
            for r in rows:
                if r!=winner:
                    r['canonical_id'] = winner['id']
                    self.relations.append({'from':r['id'],'type':'same_path' if r['path']==winner['path'] else 'identical_bytes','to':winner['id'],
                                           'basis':'sha256 '+sha,'action':'reuse one copy, retain both source paths'})
                    if 'needs_decision' in r['issues'] and winner['tags']:
                        for k in ('tags','tag_evidence','evidence','primary','kind','reason'):
                            r[k] = winner[k]
                        r['issues'] = [q for q in r['issues'] if q not in ('needs_decision','insufficient_topic')]
                    if set(r['tags'])!=set(winner['tags']) and not (r.get('parent_id') and winner.get('parent_id')):
                        winner['issues'].append('alias_tag_conflict')
                        r['issues'].append('alias_tag_conflict')
        confirmed = set()
        for link in self.plan.get('relations',[]):
            a,kind,b,note = link
            a,b = str(a),str(b)
            check(a in self.by_id and b in self.by_id and a!=b and str(note).strip(),'check relation '+str(link))
            confirmed.add(frozenset([a,b]))
            self.relations.append({'from':a,'type':kind,'to':b,'basis':note,'action':'retain individual records'})
        title_map,doi_map = defaultdict(list),defaultdict(list)
        for r in self.rows:
            if r['canonical_id']!=r['id']:
                continue
            if r['title']:
                title_map[re.sub(r'\W','',norm(r['title']))].append(r)
            if r['doi']:
                doi_map[norm(r['doi'])].append(r)
        for label,groups in [('title',title_map),('doi',doi_map)]:
            for key,group in groups.items():
                if not key or len(group)<2:
                    continue
                a = group[0]
                for b in group[1:]:
                    if frozenset([a['id'],b['id']]) in confirmed:
                        continue
                    relation='review_same_'+label
                    if label=='title' and a['author'] and b['author'] and norm(a['author'])!=norm(b['author']):
                        relation='homonym'
                    elif label=='title' and a['author'] and norm(a['author'])==norm(b['author']) and {a['kind'],b['kind']}=={'正式版','预印本'}:
                        relation='version_candidate'
                    self.relations.append({'from':a['id'],'type':relation,'to':b['id'],
                                           'basis':key,'action':'compare original and authority record, keep separate'})
                    if label=='doi' and norm(a['title'])!=norm(b['title']):
                        for c in (a,b):
                            c['issues'].append('doi_conflict')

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
        attach(self.rows,self.by_id,self.relations,self.plan.get('inherit',False))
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
            meta = {k:r.get(k) or v for k,v in dict(author='佚名',year='n.d.',title=r.get('file_label') or Path(r['path']).stem,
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


def browse(rows,links):
    """Portable offline catalog. Quote both markup and local URL components."""
    from html import escape
    from urllib.parse import quote
    h=lambda s:escape(str(s),quote=True)
    records={r['id']:r for r in rows}
    keys={r['id']:'r'+str(i) for i,r in enumerate(rows)}
    neighbors=defaultdict(list)
    for edge in links:
        a,b=edge['from'],edge['to']
        if a in keys and b in keys:
            typ=edge['type']
            labels={'homonym':('同名异作','同名异作'),'version_candidate':('版本待核','版本待核'),'attachment_of':('主文','附件'),'identical_bytes':('同内容主件','同内容副本'),
                    'same_path':('共用路径','共用路径'),'review_same_title':('同名待核','同名待核'),
                    'review_same_doi':('同 DOI','同 DOI')}
            f,g=labels.get(typ,(typ,typ))
            neighbors[a].append((f,b))
            neighbors[b].append((g,a))
    def card(r):
        ident=r['id']
        state={'duplicate':'同内容','review':'待核','filed':'归档','skipped':'未读','missing':'缺件'}[r['state']]
        title=r['title'] or Path(r['path']).name
        if r.get('parent_id'):
            title=f"{title} · {r['parent_id']} 的附件"
        aliases=' / '.join(map(str,r['aliases']))
        old='旧名 '+aliases if aliases else '无旧名'
        if r.get('parent_id') in records:
            base=records[r['parent_id']]
            old+='　·　所属主文 '+' · '.join([str(v) for v in [*base['aliases'],base['author'],base['title']] if v])
        tags=''.join('<button class="tag">'+h(t)+'</button>' for t in r['tags'])
        nav=''.join(f'<a class="jump" href="#{keys[t]}">{h(kind)} {h(t)} ↗</a>' for kind,t in neighbors[ident])
        meta=' · '.join(str(x) for x in (r['author'],r['year'],r['journal'],r['version'],r['doi']) if x)
        target=r['target']
        action='<span>无可用副本</span>'
        if target:
            url=quote(target,safe='/')
            action=f'<a class="open" href="{url}" download>取回原件 ↓</a>'
            if Path(target).suffix.lower() in ('.pdf','.md','.txt','.csv','.json','.tsv'):
                action+=f'<a class="preview" href="{url}">查看文件 ↗</a>'
        evidence=''.join('<li>'+h(x['source'])+' · '+h(x['loc'])+'　'+h(x['quote'])+'</li>' for x in r['evidence'])
        warnings=' / '.join(r['issues'])
        detail=' '.join(h(str(x)) for x in r.get('registration',[]))
        return f"""<article id="{keys[ident]}" data-id="{h(ident)}" data-state="{h(r['state'])}">
        <div class="num"><b>{h(ident)}</b><small>{h(state)} · {h(r['kind'])}</small></div>
        <div class="record"><h2>{h(title)}</h2><div class="old">{h(old)}</div><div>{h(meta)}</div>
        <div class="tags">{tags}</div><nav>{nav}</nav>
        <p>{h(r['reason'])}</p><strong>{h(warnings)}</strong>
        <details><summary>来源与证据</summary><div>{h(r['path'])} → {h(target or '未复制')}</div>
        <div>{detail}　{h(r.get('mode') or '')}</div><code>{h(r.get('sha256') or '')}</code><ul>{evidence}</ul></details></div>
        <div class="get">{action}</div></article>"""
    count=sum(r['target'] is not None for r in rows)
    objects=len({r['sha256'] for r in rows if r['target']})
    start='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>研究资料目录</title><link rel="icon" href="data:,"><style>
*{box-sizing:border-box}body{margin:0;background:#f5f5f0;color:#193831;font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif}main{max-width:1060px;margin:auto;padding:32px}
header{border-top:5px solid #194b43;padding:26px 0 12px}h1{font-size:34px;margin:0}h2{font-size:19px;line-height:1.35;margin:0 0 6px}header small{letter-spacing:.18em;color:#537064}
.bar{display:flex;gap:12px;align-items:center;position:sticky;top:0;background:#f5f5f0;padding:14px 0;z-index:1}
input,button,select,a.open{font:inherit;border:1px solid #a9beb2;padding:8px 14px;background:white;border-radius:6px;color:inherit}
input{flex:1;min-width:90px}article{display:grid;grid-template-columns:16% minmax(0,1fr) 132px;gap:18px;padding:24px;background:white;border-top:1px solid #d7dbd5;scroll-margin-top:90px;overflow-wrap:anywhere}
article[hidden]{display:none}article:target{background:#fff8e3;box-shadow:inset 4px 0 #ae741c}a{color:#006552;text-underline-offset:3px}
.num b{font:600 17px ui-monospace,monospace;display:block}.num small{display:block;color:#60746d;margin:6px 0}.get{display:flex;align-items:stretch;flex-direction:column;text-align:center;gap:9px}
.get a.open{background:#0e594d;color:white;text-decoration:none;border:0}.old{font-size:14px;color:#71541f}.tags,nav{display:flex;flex-wrap:wrap;gap:10px;margin-top:8px}
button{cursor:pointer}.tag{font-size:13px;color:#135749;background:#e3f1eb;border:0;padding:2px 9px}.record p{margin:10px 0 0}details{margin-top:10px;color:#445c55;font-size:14px}
summary{cursor:pointer}code{font-size:12px}strong{color:#a04829}#empty{padding:16px}footer{margin-top:18px;color:#65766f}
@media(max-width:650px){main{padding:15px}.bar{gap:5px;flex-wrap:wrap}.bar input{flex-basis:100%}article{grid-template-columns:1fr;padding:17px;gap:10px}.get,.num{display:flex;align-items:center;gap:12px}.bar>*{font-size:14px}}
</style><main><header><small>LOCAL COLLECTION · 离线资料库</small><h1>研究资料目录</h1>'''
    end=r'''<footer>文件均来自本次交接。打开前请确认来源可信。离线保存时请连同 library 目录一起复制。</footer></main>
<script>
const q=document.querySelector('input'),mode=document.querySelector('select'),items=[...document.querySelectorAll('article')];
function filter(){
const words=q.value.trim().toLowerCase().split(/\s+/);let n=0;
for(const el of items){
el.hidden=!!((mode.value && el.dataset.state!==mode.value)||!words.every(w=>el.textContent.toLowerCase().includes(w)));
if(!el.hidden)n++;
}
document.querySelector('output').textContent=n+' 条';document.querySelector('#empty').hidden=n!==0;
}
function reset(){q.value='';mode.value='';filter()}
q.addEventListener('input',filter);mode.onchange=filter;document.querySelector('#reset').onclick=reset;
for (const link of document.querySelectorAll('.jump'))link.addEventListener('click',reset);
for(const button of document.querySelectorAll('.tag'))button.onclick=()=>{reset();q.value=button.textContent;filter()};
filter()
</script></html>'''
    return start+f'{len(rows)} 条登记　·　{count} 条可取　·　{objects} 份不同内容</header>'+'''
<div class="bar"><input type="search" aria-label="查找资料" placeholder="输入旧名、编号、题名或关键词">
<select aria-label="状态"><option value="">所有状态</option><option value="filed">归档</option><option value="review">待核</option>
<option value="duplicate">同内容</option><option value="missing">缺件</option><option value="skipped">未读</option></select>
<button id="reset">清除</button><output></output></div><div id="empty" hidden>没有匹配的登记。请检查旧名或清除筛选。</div>'''+''.join(card(r) for r in rows)+end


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
    for r in inv['sources']:
        if r['sha256']:
            check(digest(child(root,r['path']))==r['sha256'],'changed source, scan again '+r['path'])
        check(digest(work/'views'/(r['ref']+'.txt'))==r['view_sha256'],'changed text view '+r['ref'])

def build(root,work,out):
    inv = load(work/'inventory.json')
    case,plan,items,blocked=read_order(root,work)
    plan=bind_order(inv,case,plan,items,blocked)
    snapshots(root,work,inv)
    cur = Curator(root,work,plan,inv)
    rows = cur.prepare()
    check(rows,'no materials found')
    out.mkdir(parents=True,exist_ok=True)
    check(os.access(out,os.W_OK),'output not writable')
    stamp = hashlib.sha256(encoded(inv)+json.dumps(plan,ensure_ascii=False).encode()).hexdigest()
    marker = child(out,'run.json')
    outputs = ['index.html','catalog.json','inventory.json','relations.json','changes.jsonl','index.json','catalog.tsv',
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
        event['registration']=r.get('origin')
        event['parent_id']=r.get('parent_id')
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
    emit('index.html',browse(rows,cur.relations))
    emit('catalog.tsv',tsv(rows))
    emit('relations.json',cur.relations)
    for name in ('shelf.py','inspect_files.py'):
        emit(name,Path(__file__).with_name(name).read_bytes())
    index = make_index(out,rows)
    emit('index.json',encoded(index))
    index = load(out/'index.json')
    drill = {str(k):{'terms':seq(v),'hits':lookup(index,seq(v))} for k,v in plan.get('queries',{}).items() if v}
    if not drill and len(rows)<=40:
        for r in rows:
            for alias in r['aliases']:
                q='alias:'+alias
                drill[q]=dict(terms=[q],hits=lookup(index,[q]))
            if r.get('parent_id'):
                q='parent:'+r['parent_id']
                drill[q]=dict(terms=[q],hits=lookup(index,[q]))
    emit('lookups.json',encoded(drill))
    with tempfile.TemporaryDirectory(dir=work) as directory:
        recovery = restore(out,rows,Path(directory))
    emit('recovery.json',recovery)
    report = verify(out,rows)
    report.update(input_snapshot=stamp,copies=len({r['target'] for r in rows if r['target']}),
                  records=len(rows),paths=len({r['path'] for r in rows}),aux=sorted(cur.aux),total_sources=len(inv['sources']),
                  source_folders_with_issues=[d for d in inv['folders'] if d['issues']],
                  unaccounted=sorted(set(r['path'] for r in inv['sources'])-cur.aux-cur.seen),
                  lookup_alias_failures=[(r['id'],a) for r in rows for a in r['aliases']
                                         if not any(m['id']==r['id'] for m in lookup(index,['alias:'+a]))])
    emit('verify.json',report)
    answers = plan.get('answers',{})
    result = {'case_id':case.get('case_id',plan.get('case_id')),'status':'partial',
              'items':rows,'relations':cur.relations,'answers':answers,
              'recovery':{'verified':recovery['matched'],'unavailable':recovery['unavailable'],'failed':recovery['failed'],
                          'test':'fresh temporary directory, per-source SHA-256 comparison, see recovery.json',
                          'command':'python -B -X utf8 shelf.py restore . ../new-empty-collection',
                          'scope':'original paths and bytes, no external systems, links, empty dirs, ACL or timestamps'},
              'uncertainty':{r['id']:r['issues'] for r in rows if r['issues']},
              'artifacts':dict(browse='index.html',index='index.json',log='changes.jsonl',tool='shelf.py',manifest='catalog.tsv',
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
    print(json.dumps(dict(status=result['status'],paths=report['paths'],records=len(rows),copies=report['copies'],
                          restored=recovery['matched'],uncertainty=result['uncertainty'],
                          missing_fields=pending,queries={k:len(v['hits']) for k,v in drill.items()}),
                     ensure_ascii=False))
    for r in rows[:25]:
        print(r['id'],r['state'],r.get('parent_id') or '-',','.join(r['tags']),r['target'])
    print('Open index.html; verify result.json against the original work order.')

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
        case,_,_,blocked=read_order(root,work)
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

