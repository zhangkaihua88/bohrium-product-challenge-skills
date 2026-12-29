"""Offline terminology curation. Use Python 3.9+."""
import sys
sys.dont_write_bytecode=True
import argparse, hashlib, json, os, re, platform, time, tempfile, shutil
from pathlib import Path
from datetime import datetime,timezone
from collections import Counter
from concepts import RULES,BY_KEY,norm,identify,candidates,supports,mentions,conflicts,fold,inline,abbreviations,topics as find_topics,old_meaning,generic_volume,foreign_scope

from concepts import draft_rules, scan_draft
VERSION='2.3.0'
JSONS=('terms','pending','sources','evidence','changes','run-log')
FIELDS='term_id zh en subfield definition usage_boundary aliases evidence_ids status status_reason'.split()
def now():return datetime.now(timezone.utc).isoformat()
def sha(data):return hashlib.sha256(data).hexdigest()
def uid(*s):return sha(json.dumps(s,ensure_ascii=False,separators=(',',':')).encode())[:14]
def read(p):return json.loads(p.read_bytes().decode('utf-8-sig'))
def encode(obj):return (json.dumps(obj,ensure_ascii=False,indent=2)+'\n').encode('utf8')
def rows(obj,key):
    if isinstance(obj,dict):obj=obj.get(key,[])
    return [x for x in obj if isinstance(x,dict)] if isinstance(obj,list) else []
def distinct(xs):return list(dict.fromkeys(xs))
def unique(xs,key):
    found=set()
    for x in xs:
        k=x[key]
        if k not in found:
            yield x
            found.add(k)
def work(s):
    doi=str(s.get('doi') or '').strip()
    if not doi:
        m=re.match(r'https?://(?:dx\.)?doi\.org/(.+)',s.get('url',''),re.I)
        if m:doi=m.group(1)
    doi=re.sub(r'^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)','',doi,flags=re.I).strip().lower()
    return ('doi:'+doi) if doi else str(s.get('work_id') or s['source_id'])
def withheld(x):
    return (x.get('quote_allowed') is False or x.get('share_allowed') is False or
            str(x.get('reuse','')).lower() in ('metadata_only','internal_only','restricted','prohibited','no_quote'))
def nextver(v):
    m=re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)',v)
    return f'{m[1]}.{int(m[2])+1}.0' if m else v+'+rev1'

class Job:
    def __init__(self,p,model):
        self.p=p.resolve()
        self.started=now()
        self.t0=time.monotonic()
        self.model=model
        self.d=read(self.p)
        d=self.d
        self.mode=d['mode']
        if self.mode not in ('audit','build','maintain'):raise ValueError('unknown mode')
        self.case=str(d.get('case_id') or self.mode)
        if not re.fullmatch(r'[\w.-]+',self.case) or self.case in ('.','..'):raise ValueError('unsafe case name')
        self.paths={self.p}
        self.notes=[]
        self.files={'input':dict(path=self.p.name,state='read',sha256=sha(self.p.read_bytes()))}
        self.ev={};self.changes=[];self.tomb={};self.items=[];self.requests=[]
        self.errors=[]
        self.index={};self.units=[];self.sources=[];self.old_checks=[];self.skipped=set();self.redacted=set()
        self.parent=self.p.parent
        self.allowed=self.parent.parent.parent if self.parent.parent.name=='cases' else self.parent
        self.data={}
        required=['source_index']
        if self.mode!='build':required+=['existing_library','evidence_file']
        if self.mode=='maintain':required+=['change_requests']
        previous=d.get('previous_output')
        if self.mode!='build' and previous and not d.get('existing_library'):
            required+=['existing_pending']
            for key,filename in [('existing_library','terms'),('existing_pending','pending'),('evidence_file','evidence')]:
                d[key]=str(Path(previous)/ (filename+'.json')).replace(chr(92),'/')
            if (self.parent/previous/'changes.json').is_file():
                d['previous_changes']=(Path(previous)/'changes.json').as_posix()
                required.append('previous_changes')
        self.delta='source_delta' in d
        self.source_revision=None
        if self.delta:
            if self.mode=='build' or not previous or 'existing_pending' not in required or d.get('source_index'):
                raise ValueError('source_delta 只能与 previous_output 配合使用。不要同时指定 source_index 或手填旧表。')
            required.remove('source_index')
            d['previous_sources']=(Path(previous)/'sources.json').as_posix()
            required+=['previous_sources','source_delta']
        if self.mode=='build' and (d.get('brief') or (self.parent/'materials/brief.json').exists() or d.get('run_profile',{}).get('kind')=='reference_fixture'):required+=['brief']
        for name in required+[k for k in ('instructions','output_requirements') if d.get(k)]:
            rel=d.get(name) or {'brief':'materials/brief.json'}.get(name)
            if not rel:rel='materials/'+name.replace('_','-')+'.json'
            path=(self.parent/rel).resolve()
            self.paths.add(path)
            f=self.files[name]=dict(path=rel)
            try:
                if not path.is_relative_to(self.allowed):raise PermissionError
                b=path.read_bytes()
                f.update(state='read',sha256=sha(b))
                if name not in ('instructions','output_requirements'):
                    value=json.loads(b.decode('utf-8-sig'))
                    if not isinstance(value,(list,dict)):raise ValueError
                    key={'source_index':'sources','source_delta':'sources','previous_sources':'sources','existing_library':'terms','existing_pending':'terms','evidence_file':'evidence','change_requests':'requests'}.get(name)
                    if key and isinstance(value,dict) and not isinstance(value.get(key),list):raise ValueError
                    self.data[name]=value
            except FileNotFoundError:f['state']='missing'
            except OSError:f['state']='access_failed'
            except (UnicodeError,ValueError):f['state']='unread'
            if f['state']!='read':self.errors.append(f"{f['state']} · {rel}")
        if self.delta:self.update_sources()
        self.load_sources()
        self.pairs=candidates([x for x in self.units if not foreign_scope(x)])
        self.origin={(x['source_id'],x['excerpt_id']):x for x in self.units}
        self.abbr=abbreviations(self.units)
        self.inline=list(inline(self.units))
        lib=self.data.get('existing_library',{})
        self.old=rows(lib,'terms')+(rows(lib,'pending') if isinstance(lib,dict) else [])
        self.old+=rows(self.data.get('existing_pending'),'terms')
        self.prior_forms={}
        for c in rows(self.data.get('previous_changes'),'changes'):
            before=c.get('before') or {};after=c.get('after') or {}
            a,b=identify(before.get('zh'),before.get('en'))
            if c.get('action')=='modify' and a and b and a!=b and after.get('status')=='collected' and identify(after.get('zh'),after.get('en'))==(a,a):
                history=self.data['previous_changes']
                parent=history.get('parent_version','legacy') if isinstance(history,dict) else 'legacy'
                self.prior_forms[after.get('term_id')]=dict(en=before['en'],zh=before['zh'],from_version=parent)
        if self.old and not self.d.get('subfield'):
            self.d['subfield']=self.old[0].get('subfield','')
        self.oldver=str(lib.get('library_version','legacy')) if isinstance(lib,dict) else 'legacy'
        self.reserved={str(x.get('term_id')) for x in self.old}
        if isinstance(lib,dict):
            self.tomb=dict(lib.get('merged_ids',{}))
            self.reserved.update(self.tomb)
        self.old_evidence={e.get('evidence_id'):e for e in rows(self.data.get('evidence_file'),'evidence')}
        self.reqs=rows(self.data.get('change_requests'),'requests')
    def update_sources(self):
        """Replace each named source as a whole. An omitted source retains its last approved content."""
        if not all(name in self.data for name in ('previous_sources','source_delta')):
            raise ValueError('缺少上轮来源或本次增量。未沿用上轮引文。')
        prior=rows(self.data['previous_sources'],'sources')
        delta=rows(self.data['source_delta'],'sources')
        for cards,k in ((prior,'previous_sources'),(delta,'source_delta')):
            if len(cards)!=len(self.data[k] if isinstance(self.data[k],list) else self.data[k]['sources']):
                raise ValueError(k+' 的条目格式错误')
            ids=[s.get('source_id') for s in cards]
            if not all(ids) or len(set(ids))!=len(ids):raise ValueError(k+' 的来源号为空或重复')
        merged={s['source_id']:s for s in prior}
        added=[];replaced=[]
        for card in delta:
            sid=card['source_id']
            if sid not in merged:added.append(sid)
            else:replaced.append(sid)
            merged[sid]=card
        self.source_revision=dict(added=added,replaced=replaced,inherited=len(prior)-len(replaced))
        self.data['source_index']=dict(sources=list(merged.values()))
        self.notes.append(f'按来源号替换 {len(replaced)} 个入口，新增 {len(added)} 个，其余 {len(prior)-len(replaced)} 个沿用上次资料重新核对。')
    def load_sources(self):
        src=rows(self.data.get('source_index'),'sources')
        sc=Counter(s.get('source_id') for s in src)
        by_work={}
        for card in src:
            wk=card.get('work_id')
            if wk and card.get('source_id') and work(card).startswith('doi:'):
                by_work.setdefault(wk,set()).add(work(card))
        for original in src:
            sid=original.get('source_id')
            if not sid or sc[sid]!=1:
                self.errors.append(f'unread · 重复或空来源 ID {sid}，隔离相关入口')
                continue
            s=dict(original)
            ids=by_work.get(s.get('work_id'),set())
            if len(ids)>1:
                self.errors.append(f'unread · {sid} 同一 work_id 对应多个 DOI，停止引用该入口')
                continue
            s['work_id']=next(iter(ids),work(s))
            if not s.get('citation'):s['citation']=s.get('title') or s.get('doi') or ''
            if not s.get('reading_scope'):s['reading_scope']=s.get('read_scope') or s.get('scope') or ''
            xs=rows(s,'excerpts')
            allowed=self.d.get('allowed_source_ids')
            if withheld(s) or (isinstance(allowed,list) and sid not in allowed):
                self.skipped.add(sid)
                self.notes.append(f'{sid} · 仅登记书目，当前未获准用于引文。')
                self.sources.append({k:s[k] for k in ['source_id','work_id','citation','doi','url','language','license','license_url'] if k in s} |
                                    {'access_status':'unread','reading_scope':'仅登记书目','excerpts':[]})
                continue
            hidden=[x for x in xs if withheld(x)]
            if hidden:
                self.redacted.update((sid,x.get('excerpt_id')) for x in hidden)
                xs=[x for x in xs if not withheld(x)]
                s['excerpts']=xs
                self.notes.append(f'{sid} · 按使用范围排除 {len(hidden)} 段，旧引文同步遮除。')
            state=s.get('access_status',s.get('access_state','read' if xs else 'unread'))
            s['access_status']=state
            self.sources.append(s)
            if state!='read':
                s['excerpts']=[]
                self.notes.append(f"{sid} · {state} · {s['reading_scope'] or '不采证'}")
                continue
            if not all(s.get(k) for k in ('citation','reading_scope','language','url')):
                self.errors.append(f'unread · {sid} 书目、链接、语言或阅读范围不全')
                continue
            if not xs:self.errors.append(f'missing · {sid} 未提供摘录')
            ec=Counter(x.get('excerpt_id') for x in xs)
            for x in xs:
                eid=x.get('excerpt_id')
                if not eid or ec[eid]!=1 or not all(isinstance(x.get(k),str) and x[k].strip() for k in ('quote','locator')):
                    self.errors.append(f'unread · {sid}/{eid} 摘录重复或缺引文、定位')
                    continue
                key=(sid,eid)
                self.index[key]=x
                self.units.append(dict(x,source_id=sid,work_id=s['work_id'],_citation=s['citation']))
        self.works={s['work_id']:[t['source_id'] for t in self.sources if s['work_id']==t['work_id']] for s in self.sources}
        self.multi={k:v for k,v in self.works.items() if len(v)>1}
    def oldcheck(self,a):
        tid=a['term_id'];ids=a.get('evidence_ids') or []
        failures=[];verified=[];originals=[];issues={}
        for k in ids:
            e=self.old_evidence.get(k,{})
            coord=e.get('source_id'),e.get('excerpt_id')
            x=self.origin.get(coord)
            hidden=coord[0] in self.skipped or coord in self.redacted
            if hidden:originals.append(dict(evidence_id=k,source_id=coord[0],excerpt_id=coord[1],withheld=True))
            else:originals.append(e or None)
            issue=''
            if hidden:issue='权限已撤回'
            elif not e:issue='旧证据号无对应记录'
            elif not x:issue='本轮未取得该片段'
            elif e.get('term_id')!=tid:issue='原证据属于其他词条'
            elif e.get('work_id') and e['work_id']!=x['work_id']:issue='对应作品标识已变'
            elif e.get('quote')!=x['quote']:issue='引文有出入'
            elif e.get('locator')!=x['locator']:issue='位置不符，原记 '+str(e.get('locator') or '未标')+'，现为 '+x['locator']
            if issue:failures.append(k);issues[k]=issue
            else:verified.append(dict(x,support_type=e.get('support_type')))
        result='missing' if not ids else ('unmatched' if failures else 'matched')
        judgment,why=old_meaning(a,verified)
        detail={'missing':'原条目未附证据。','unmatched':'，'.join(distinct(issues.values()))+'。','matched':'旧引文与位置相符。'}[result]+why
        self.old_checks.append(dict(term_id=tid,state=result,unmatched=failures,issues=issues,original_evidence=originals,assessment=judgment,reason=detail))
        return detail.rstrip('。')
    def attach(self,tid,x,kind,note):
        # Changing work, location, exact words, or claim role creates a different evidence reference.
        eid='E-'+uid(tid,x['work_id'],x['source_id'],x['excerpt_id'],x['quote'],x['locator'],kind)
        self.ev.setdefault(eid,dict(evidence_id=eid,term_id=tid,source_id=x['source_id'],work_id=x['work_id'],excerpt_id=x['excerpt_id'],quote=x['quote'],locator=x['locator'],support_type=kind,concept_note=note))
        return eid
    def new_id(self,key):
        base='PL-'+uid(self.d.get('domain'),self.d.get('subfield'),key)
        v=base;i=1
        while v in self.reserved:
            i+=1;v=base+'-'+str(i)
        self.reserved.add(v)
        return v
    def short_forms(self,key,tid,ids,alts):
        '''Keep a contested short form searchable without authorizing it as a synonym.'''
        records=[]
        for code,forms in self.abbr.items():
            if not any(identify('',a)[1]==key for a in forms):continue
            related=[]
            for form,xs in forms.items():
                match=identify('',form)[1]==key
                note=f'{code} 在此处展开为 {form}。'+('仅在该语境中成立。' if match else '仅作同形缩写的辨析，不能用此句给本词下定义。')
                for x in xs:
                    existing=next((e for e in ids if (self.ev[e]['source_id'],self.ev[e]['excerpt_id'])==(x['source_id'],x['excerpt_id'])),None)
                    if existing:
                        eid=existing
                        if note not in self.ev[eid]['concept_note']:self.ev[eid]['concept_note']+=' '+note
                    else:eid=self.attach(tid,x,'term_usage',note)
                    related.append(dict(expansion=form,applies=match,evidence_id=eid))
                    ids.append(eid)
            ambiguous=any(not x['applies'] for x in related)
            if not ambiguous:alts.append(code)
            records.append(dict(code=code,ambiguous=ambiguous,readings=related))
        return records
    def unconfirmed(self,t):
        tid=t['term_id']
        for zh,en,x in self.inline:
            if t['zh'] and t['en'] and zh==t['zh'] and norm(en)==norm(t['en']):
                t['evidence_ids'].append(self.attach(tid,x,'term_usage','仅作候选用例，不证明定义和限定条件。'))
        if t['evidence_ids']:
            t.update(evidence_work_count=len({self.ev[k]['work_id'] for k in t['evidence_ids']}),
                     status_reason='见到双语名称，尚缺该限定范围内可引用的定义和判据。不要套用上位词的定义。')
        return t
    def term(self,key,tid,old=None,problem=''):
        old=old or {}
        t=dict(term_id=tid,zh=old.get('zh',''),en=old.get('en',''),subfield=self.d.get('subfield',''),definition=old.get('definition',''),usage_boundary=old.get('usage_boundary','暂不用于写作'),aliases=old.get('aliases',[]),evidence_ids=[],status='pending',status_reason=problem,review_status='not_reviewed',origin='legacy' if old else 'new',evidence_work_count=0)
        if old.get('origin') in ('legacy','new'):t['origin']=old['origin']
        if old.get('corrected_forms'):
            t['corrected_forms']=old['corrected_forms']
        elif tid in self.prior_forms and old.get('zh')==self.prior_forms[tid]['zh']:
            t['corrected_forms']=[self.prior_forms[tid]]
        if not key or problem:
            t['status_reason']=problem or '没有可核实该术语定义和中英对应的材料，需补相同测量条件下的双语用例和定义。'
            if not problem:return self.unconfirmed(t)
            return t
        r=BY_KEY[key]
        pairs=self.pairs[key]
        defs,extra,gaps=supports(r,self.units)
        ids=[];alts=[];pairing=[]
        conflicting=conflicts(r,[x for x in self.units if not foreign_scope(x)])
        if conflicting:
            gaps.append('concept_conflict · 阈值、几何量、分母或肯否表述冲突，核对 '+', '.join(x['excerpt_id'] for x in conflicting))
            for x in conflicting:
                ids.append(self.attach(tid,x,'term_usage','异议原句，暂不作为正向依据。核对限定条件、量纲和分类标准。'))
            rejected={(x['source_id'],x['excerpt_id']) for x in conflicting}
            pairs=[p for p in pairs if all((x['source_id'],x['excerpt_id']) not in rejected for x in p[2:])]
        if pairs:
            pairs=sorted(pairs,key=lambda p:r.zh.index(p[0]))
            zh,en=pairs[0][:2]
            if key=='volume' and not any('平均' not in z['quote'] for a,b,z,e in pairs):gaps.append('仅见平均值')
            if key=='loop' and en=='hysteresis loop' and zh=='吸附回滞环':gaps.append('吸附限定语')
            t.update(zh=zh,en=en)
            for a,b,z,e in pairs:
                alts.extend([a,b]);links=[]
                for x in [z,e]:
                    ids.append(self.attach(tid,x,'bilingual_mapping',f"{a} ↔ {b}。"+('原文括注。' if z is e else f"相应位置 {z['excerpt_id']} / {e['excerpt_id']}。")+('平均值用例，仅支持中心词。' if key=='volume' and '平均' in z['quote'] else '')))
                    links.append(ids[-1])
                    if x is e:
                        alts.extend(m.lower() for m in mentions(r,e['quote']))
                pairing.append(dict(by=z.get('_alignment','marked'),zh_evidence=links[0],en_evidence=links[1]))
            t['usage_pairs']=pairing
        if not pairs:
            if not old:
                z=next((w for w in r.zh if any(w in x['quote'] for x in self.units)),'')
                e=next((s.lower() for x in self.units for s in mentions(r,x['quote'])),'')
                t.update(zh=z,en=e)
            nearby=[x for x in self.units if not x.get('parallel_group') and
                    (any(w in x['quote'] for w in r.zh) or mentions(r,x['quote']))]
            if nearby:
                for x in nearby[:4]:
                    if not any(self.ev[k]['excerpt_id']==x['excerpt_id'] and self.ev[k]['source_id']==x['source_id'] for k in ids):
                        ids.append(self.attach(tid,x,'term_usage','相关片段，不能唯一配成同位置、同限定条件的中英用例。'))
            gaps.append('未找到唯一同位置、同对象、同顺序的中英用例。请核对图表号、分图、区间与气体')
        broad=any(generic_volume(x) for x in defs) if key=='volume' else False
        for x in defs:
            kind='definition'
            note='定义所用物理量和条件。'+r.meaning
            if key=='volume':
                if generic_volume(x):note='本词的一般定义。孔容指空隙所占体积。'
                elif re.search(r'cm\s*3',fold(x['quote']),re.I):
                    kind='term_usage';note='列单位说明质量归一，不能单凭单位断定总量。'
                else:
                    if broad:kind='term_usage'
                    note='限定词 specific 的定义。只适用于单位质量的总内部空隙体积，比孔容为整理性译名。'
            elif key=='loop':
                if 'deviate' in x['quote']:kind='term_usage'
                note='区分曲线分离形成的图形和吸脱附差异的现象。不能仅凭图形推断孔形。'
            elif key=='isotherm':
                note='同一条气体定义内核对单组分、平衡压力、恒温。'
            elif key=='distribution':note='按孔体积或按孔面积加权是不同分布口径。'
            ids.append(self.attach(tid,x,kind,note))
        for x in extra:
            if key=='meso':alts.append('中孔')
            note='此表头所列为面积除以质量，按 m²/g 表示。' if key=='area' else '只说明具体文献的测量或分级约定，不外推。'
            ids.append(self.attach(tid,x,'term_usage',note))
        if key=='volume':
            other=BY_KEY['porosity']
            contrast,_,missing=supports(other,self.units)
            if contrast and not missing and not conflicts(other,self.units):
                for x in contrast:
                    ids.append(self.attach(tid,x,'term_usage','对照概念 porosity 的分母是总体积。这里只用于排除旧译，不能作孔容定义。'))
                for a,b,z,e in self.pairs['porosity']:
                    for x in [z,e]:
                        ids.append(self.attach(tid,x,'term_usage',f'对照用法 {a} / {b}。只说明另一概念，勿当作本词别名。'))
        if key=='loop' and any('回滞环' in x['quote'] for x in defs):alts.append('回滞环')
        for word in [old.get('en')]+list(old.get('aliases') or []):
            if word and identify('',word)[1]==key:alts.append(word)
        if not gaps:
            forms=self.short_forms(key,tid,ids,alts)
            limit,meaning=r.limit,r.meaning
            if key=='area':
                if not extra:
                    meaning='固体的表面积除以该固体的质量。'
                if not any('BET' in self.ev[i]['quote'] for i in ids):
                    limit='以质量为分母。单位与测量方法按原报告注明，不能用总面积代替。'
            if key=='micro':
                if any(re.search(r'below|小于|[<＜]',x['quote'],re.I) for x in defs):
                    meaning='本处按严格孔宽小于 2 nm 的口径划为微孔。'
                    limit='按孔宽判别，不能代入半径。恰为 2 nm 时不在这里的严格小于范围内，勿在相邻两档重复计数。'
            if key=='volume':
                if not any('internal void volume' in x['quote'].lower() for x in defs):
                    meaning='所考察孔隙占有的体积。'
                elif not any('cm' in x['quote'].lower() for x in defs):
                    meaning=meaning.replace('，可用 cm³/g 表示','')
            if key=='isotherm' and any(foreign_scope(x) and re.search(r'isotherm|等温线',x['quote'],re.I) for x in self.units):
                limit+=' 色谱中固定相与流动相之间的同名关系另论。'
            if key=='volume' and not any('porosity' in self.ev[i]['quote'].lower() for i in ids):
                limit='写明孔径段与归一基准。体积和每单位质量的体积均有量纲，不可与无量纲的体积分数混写。平均孔容、分段孔容和总孔容分别报告。'
            if key=='porosity':
                if not any('%' in x['quote'] or '百分比' in x['quote'] for x in [self.ev[i] for i in ids]):
                    meaning=meaning.replace('，可用百分数表示','')
                if any('particle or agglomerate' in x['quote'] for x in defs):
                    limit='这里的总体积指颗粒或团聚体的体积。'+limit
                elif not self.pairs['volume']:
                    limit='孔隙体积在此只作分子，孔隙率还要除以试样总体积。未提供独立孔容的定义或换算依据，不套用于有效孔隙率。'
            if key=='distribution' and not any('dV/d' in x['quote'] for x in self.units):
                limit='写明分布按孔体积还是孔面积加权，勿用单一平均孔径代替。'
            for a in forms:
                if a['ambiguous']:
                    other=distinct([x['expansion'] for x in a['readings'] if not x['applies']])
                    gloss={'particle size distribution':'粒径分布','power spectral density':'功率谱密度'}
                    limit+=f" {a['code']} 还可指"+'、'.join(gloss.get(w,'')+'（'+w+'）' if w in gloss else w for w in other)+'，混用时写全称。'
                else:limit+=f" 本批 {a['code']} 用作缩写，首次出现先写全称。"
            if forms:t['abbreviations']=forms
            if key=='volume':
                t['sense_note']='分段或平均孔容须保留对应范围和平均方式。不要仅凭 cm³/g 把它写成单位质量总孔容。' if broad else '一般义为编者根据不同用例归纳，原定义只覆盖总内部空隙体积按质量归一。'
            if key=='loop':
                t['sense_note']='图形释义据两支曲线的分离描述整理。英文定义只界定滞后现象，尚缺回滞环的独立标准定义。'
            t.update(status='collected',definition=meaning,usage_boundary=limit,status_reason='双语同段可对齐，另核定义与适用条件。'+r.mapping,aliases=[s for s in distinct(alts) if s and s not in (t['zh'],t['en'])])
        else:
            needs={'porosity':['孔隙体积与总体积之比的定义'],'micro':['IUPAC 孔宽上限与近似语气'],'meso':['介孔的上下限与孔宽口径'],'volume':['体积的质量基准','原表孔容单位'],'area':['表面积与质量的比值定义'],'distribution':['体积加权定义','面积加权定义'],'isotherm':['单一吸附质','吸附量和平衡压力','温度恒定'],'loop':['两支曲线分离形成环的描述','吸附与脱附差异的定义']}
            detail='，'.join(needs[key][i-1] if isinstance(i,int) else i for i in gaps)
            t.update(status_reason='需补证 · '+detail+'。核对 '+r.part+' 的定义、单位与语境。',definition=old.get('definition','未核实'),usage_boundary='证据不足，暂不用于写作。')
        t.update(concept=key,scope=r.part,evidence_ids=distinct(ids),evidence_work_count=len({self.ev[k]['work_id'] for k in ids}))
        return t

    def change(self,op,before,t,why,**extra):
        was=(before or {}).get('evidence_ids',[]) or []
        now=t['evidence_ids']
        delta=dict(removed=[i for i in was if i not in now],added=[i for i in now if i not in was])
        self.changes.append(dict(action=op,actor='skill',term_id=t['term_id'],before=before,after=t,reason=why,evidence_ids=now,evidence_delta=delta,**extra))
    def requested(self):
        if self.mode=='build':
            brief=self.data.get('brief',self.d)
            if not isinstance(brief,dict):brief={'themes':brief}
            topics=brief.get('themes') or brief.get('topics') or brief.get('concepts')
            if not topics and 'brief' in self.files:return []
            if not topics:
                target=int(self.d.get('target_term_count',len(RULES)))
                return [r.key for r in RULES if self.pairs[r.key] and (not self.d.get('scope') or r.part in self.d['scope'])][:target]
            found=[]
            for topic in topics:
                matches=find_topics(str(topic))
                if not matches:self.errors.append('unread · 新主题需定义核对规则 '+str(topic))
                found+=matches
            return distinct(found)
        if self.mode=='maintain':
            return distinct([k for req in self.reqs if req.get('action')=='add' for k in find_topics(str(req.get('request','')),True)])
        return []
    def curate(self):
        leaders={};legacy=set()
        for a in self.old:
            tid=a.get('term_id')
            if not tid or tid in legacy or tid in self.tomb:
                self.errors.append('unread · 旧 ID 为空、重复或已合并，保留原行待核对')
                self.changes.append(dict(action='quarantine',term_id=tid,actor='skill',before=a,after=None,reason=self.errors[-1],evidence_ids=[]))
                continue
            legacy.add(tid)
            check=self.oldcheck(a)
            z,e=identify(a.get('zh'),a.get('en'))
            bad=''
            code=str(a.get('en','')).strip()
            if not e and code in self.abbr:
                matches={identify('',form)[1] for form in self.abbr[code]}
                if z in matches:
                    e=z
                    check+='。依据中文对象和已查得的英文全称展开旧缩写'
                else:bad='旧缩写的对象不明。请找出本条的英文全称。'
            if z=='volume' and e=='porosity':
                if re.search(r'cm\s*3\s*/\s*g|mm\s*3\s*/\s*g|mL\s*/\s*g|孔(?:隙|空间)?体积',fold(a.get('definition','')),re.I) and not re.search(r'比值|分数|比例|百分|%|无量纲|之比|占|总体积',a.get('definition','')):
                    check+='。concept_mismatch · 旧英文为无量纲孔隙率，中文及体积单位支持孔容'
                else:bad='concept_mismatch · 未明确体积或体积占比，需补量纲。'
            elif z and e and z!=e:bad='concept_mismatch · 两种语言指不同的已知概念，需确认原意。'
            elif z and z==e and not a.get('concept') and re.search(r'指定|仅限|仅指|特定|restricted|only for|仅统计|专指',a.get('definition',''),re.I):
                bad='旧表只定义了特定范围，不能直接并入一般概念。请补同一范围的定义与双语例句。'
            elif z!=e and a.get('zh') and a.get('en'):bad='未识别旧表一端的用词，保留两端待确认，勿按单侧自动改写。'
            key=z or e
            if key and not bad and key in leaders:
                keep=leaders[key]
                if keep['status']=='collected' and z==e and not re.search('指定|仅限|仅指|特定|restricted',a.get('definition',''),re.I):
                    word=a.get('en')
                    if word and identify('',word)[1]==key and word!=keep['en'] and word not in keep['aliases']:
                        keep['aliases'].append(word)
                    self.tomb[tid]=keep['term_id']
                    self.change('merge',a,keep,check+'。同一概念、同级别，归并单复数或已核别名。旧 ID 不再分配。',merged_from=tid,merged_into=keep['term_id'])
                    continue
                bad='疑似重复，但定义范围或证据未满足合并条件。'
            t=self.term(key,tid,a,bad)
            if t['status']=='collected':
                leaders[key]=t
                if z and e and z!=e and e!=key:
                    # A rejected translation belongs only to this sense. Inflections stay aliases.
                    records=t.setdefault('corrected_forms',[])
                    if not any(norm(c['en'])==norm(a['en']) for c in records):
                        records.append(dict(en=a['en'],zh=a['zh'],from_version=self.oldver))

            self.items.append(t)
            if t!=a:self.change('pending' if t['status']=='pending' else 'modify',a,t,check+'。'+t['status_reason'])
        for key in self.requested():
            if key in leaders or any(t.get('concept')==key for t in self.items):continue
            if not self.units or (self.mode=='maintain' and 'existing_library' not in self.data):continue
            t=self.term(key,self.new_id(key))
            if not t['zh'] and not t['en']:
                self.errors.append('missing · 目标主题没有出现可回查的词形 '+key)
                continue
            self.items.append(t)
            if self.mode!='build':self.change('add' if t['status']=='collected' else 'pending',None,t,t['status_reason'])
        # Unfamiliar headwords stay visible. No automatic promotion on a parenthetical alone.
        requests=[q.get('request','') for q in self.reqs if q.get('action')=='add']
        if self.mode=='build':
            brief=self.data.get('brief',self.d)
            if isinstance(brief,dict):
                requests+=[str(x) for x in brief.get('themes',[]) if not find_topics(str(x))]
        for req in requests:
            if find_topics(req,True):continue
            for zh,en,x in self.inline:
                if (zh in req or norm(en) in norm(req)) and not any(t['zh']==zh and norm(t['en'])==norm(en) for t in self.items):
                    t=self.term(None,self.new_id('candidate:'+zh+norm(en)),dict(zh=zh,en=en,origin='new'))
                    self.items.append(t)
                    if self.mode!='build':self.change('pending',None,t,t['status_reason'])
        self.byid={t['term_id']:t for t in self.items}
        for checked in self.old_checks:
            keep=self.tomb.get(checked['term_id'],checked['term_id'])
            checked['resolved_id']=keep
            checked['current_evidence_ids']=self.byid[keep]['evidence_ids']
        for req in self.reqs:self.respond(req)
        self.col=[t for t in self.items if t['status']=='collected']
        self.pen=[t for t in self.items if t['status']=='pending']
        self.version='1.0.0' if self.mode=='build' else (nextver(self.oldver) if self.changes else self.oldver)
        if self.mode!='build' and 'existing_library' not in self.data:self.version='unavailable'
        self.target=int(self.d.get('target_term_count',0))
        self.short=max(0,self.target-len(self.col))
        if self.short:self.notes.append(f'距离数量目标还有 {self.short} 条。仅保留证据满足要求的候选，缺口见材料状态和待补证表。')
    def respond(self,req):
        action=req.get('action')
        ids=req.get('term_ids',[])
        if action=='add':
            keys=find_topics(req.get('request',''),True)
            ids=[t['term_id'] for t in self.items if t.get('concept') in keys]
            if not keys:ids=[t['term_id'] for t in self.items if t['zh'] and t['zh'] in req.get('request','')]
        selected=[self.byid.get(self.tomb.get(x,x)) for x in ids]
        ok=bool(selected) and all(t and t['status']=='collected' for t in selected)
        reason=' / '.join(distinct([t['zh']+' · '+(t['usage_boundary'] if t['status']=='collected' else t['status_reason']) for t in selected if t]))
        if action=='mapping':
            reason=' '.join([x['term_id']+' '+x['reason'] for x in self.old_checks if x['term_id'] in ids])+' '+reason
        if action=='works':
            ok=bool(self.sources) and not any('来源 ID' in err for err in self.errors)
            reason=f'{len(self.sources)} 个入口对应 {len(self.works)} 个作品标识。'
            if self.multi:reason+='合并入口 '+ '，'.join(' / '.join(group) for group in self.multi.values())+'。'
        elif action=='limits':
            ok=bool(self.sources)
            reason='仅见摘要时只认语境，不推断全文数值或机制。未读和访问失败均不采证。'+' '.join(self.notes)
        elif action=='merge':
            ok=ok and any(i in self.tomb for i in ids) and len({self.tomb.get(i,i) for i in ids})==1
            route='，'.join(i+' → '+self.tomb[i] for i in ids if i in self.tomb)
            reason=('合并去向 '+route+'。' if route else '尚未确认可合并。')+reason
        elif action not in ('mapping','boundary','add'):ok=False;reason='未支持的请求，保留原请求供复核。'
        self.requests.append(dict(request_id=req.get('request_id'),request=req,term_ids=ids,status='done' if ok else 'pending',resolution=reason or '缺少已核候选或目标行。',evidence_ids=distinct([k for t in selected if t for k in t['evidence_ids']])))
    def compose(self):
        used={e['source_id'] for e in self.ev.values()}
        cited={e['work_id'] for e in self.ev.values()}
        result={
        'terms':dict(library_version=self.version,terms=self.col,merged_ids=self.tomb),
        'pending':dict(library_version=self.version,terms=self.pen),
        'sources':dict(sources=self.sources,work_groups=self.works,used_source_count=len(used),cited_work_count=len(cited)),
        'evidence':dict(evidence=list(self.ev.values())),
        'changes':dict(parent_version=None if self.mode=='build' else self.oldver,library_version=self.version,changes=self.changes,requests=self.requests,old_evidence_checks=self.old_checks,merged_ids=self.tomb)}
        if self.source_revision is not None:result['changes']['source_revision']=self.source_revision
        limits=['只检查离线摘录，归纳定义和边界是编者判断，收录不代表审定。','摘要、题注及关键词只证明用法。未见全文的结论和无定位的摘录不采信。']+self.notes+self.errors
        partial=self.errors or self.short or any(x['status']!='done' for x in self.requests)
        result['run-log']=dict(case_id=self.case,mode=self.mode,profile=self.d.get('run_profile',{}).get('kind'),material_version=self.d.get('material_version'),state='partial' if partial else 'completed',model=self.model,engine='PoreLex '+VERSION,tools=['Python '+platform.python_version()+' stdlib'],network_used=False,inputs=self.files,started_at=self.started,ended_at=now(),elapsed_s=round(time.monotonic()-self.t0,6),timing_scope='脚本读取、决策、组表，不含 Agent 外层、写盘或事后复验',human_revision=False,human_edits=[],limits=limits,source_entries=len(self.sources),work_ids=len(self.works),cited_work_ids=len(cited),target=self.target,collected=len(self.col),pending=len(self.pen),shortfall=self.short)
        result['run-log']['excerpts_consulted']=len(self.units)
        def row(*parts):
            return '| '+' | '.join(str(s).replace('|',r'\|').replace('\n',' ') for s in parts)+' |'
        md=[f"# {self.d.get('subfield','')} · {self.case}",'',
            f"词表 {self.version}。目标 {self.target} 条，收录 **{len(self.col)}** 条，待补 **{len(self.pen)}** 条。阅读 {len(self.units)} 段离线摘录，实际引用 {len(cited)} 个作品标识。",'',
            '## 作者用表','','按末列摘录号查 evidence.json 中的原文和位置。名称与定义分开列，便于核对译法和适用范围。','',
            row('编号','中文 / 英文','简义','写作边界','用例 / 定义'),row('---','---','---','---','---')]
        for t in self.col:
            ev=[self.ev[eid] for eid in t['evidence_ids']]
            def ids(k):return '、'.join(distinct(e['excerpt_id'] for e in ev if e['support_type']==k))
            md.append(row(t['term_id'],t['zh']+' / '+t['en'],t['definition'],t['usage_boundary'],ids('bilingual_mapping')+' / '+ids('definition')))
        for t in self.col:
            if t.get('sense_note'):md+=['',f"**{t['zh']}**　"+t['sense_note']]
        if self.col:
            pairs={}
            for t in self.col:
                for pair in t['usage_pairs']:
                    a=self.ev[pair['zh_evidence']];b=self.ev[pair['en_evidence']]
                    key=(a['source_id'],a['excerpt_id'],b['excerpt_id'])
                    pairs[key]=(a,b)
            md+=['','## 原文用法','','下列为正文、表题或关键词中的短摘，保留原有限定。','',row('位置','中文原文','对应英文原文'),row('---','---','---')]
            for a,b in pairs.values():
                where=a['source_id']+' · '+' / '.join(distinct([a['locator'],b['locator']]))
                md.append(row(where,a['quote'],b['quote'] if a['excerpt_id']!=b['excerpt_id'] else '同一括注'))
        for t in self.col:
            for old in t.get('corrected_forms',[]):
                md+=['',f"**旧译辨析**　{old['from_version']} 的 {old['zh']} / {old['en']} 已改。这里用 {t['zh']} / {t['en']}。限本词义，不作批量替换。"]
        if self.old_checks:
            md+=['','## 旧稿核查','','原句命中后仍单独核对含义。修改前后值与证据号变化见 changes.json。','',
                 row('旧号','原说法','本轮判断','现用词或去向'),row('---','---','---','---')]
            prior={a['term_id']:a for a in self.old if a.get('term_id')}
            for check in self.old_checks:
                tid=check['term_id'];original=prior[tid];t=self.byid[check['resolved_id']]
                old_sources=distinct([e.get('excerpt_id','') for e in check['original_evidence'] if e])
                verdict=('、'.join(old_sources)+' · ' if old_sources else '')+check['reason']
                if t['status']=='pending':target='保留待补证'
                elif t['term_id']!=tid:target='并入 '+t['term_id']
                else:target=t['en']
                md.append(row(tid,original.get('en','')+' · '+original.get('definition',''),verdict,target))
        if self.pen:
            md+=['','## 尚不能采用','']
            for t in self.pen:md.append(f"- {t['term_id']} {t['zh']} / {t['en']}　{t['status_reason']}")
        if self.requests:
            md+=['','## 编辑请求','']
            for q in self.requests:
                action=q['request'].get('action','未指定')
                labels={'mapping':'对应和口径','boundary':'分类边界','merge':'词形合并','limits':'未读影响','works':'入口去重','add':'新增'}
                text=q['resolution']
                if q['status']=='done' and action in ('mapping','boundary','add'):
                    entries=[self.byid[self.tomb.get(i,i)] for i in q['term_ids']]
                    text='，'.join([t['term_id']+' '+t['zh']+' / '+t['en'] for t in entries])+'。'
                    if action=='boundary' and any(t.get('concept') in ('micro','meso') for t in entries):
                        text+='2 nm 附近按实际分箱约定归一档，写明端点是否包含。'
                md.append('- '+str(q['request_id'] or '未编号')+' '+str(labels.get(action,action))+' · '+('完成' if q['status']=='done' else '待补')+'　'+text)
        md+=['','## 阅读范围','',f"{len(self.sources)} 个入口对应 {len(self.works)} 个作品标识。书目、原文与阅读范围见 sources.json。收录是整理者判断，未作外部审定。"]
        if not any(q['request'].get('action')=='limits' for q in self.requests):md+=['- '+n for n in self.notes]
        md+=['- '+n for n in self.errors]
        result['summary']='\n'.join(md)+'\n'
        return result


def demand(condition,msg):
    if not condition:raise ValueError(msg)

def validate(p,out):
    """Read actual delivered values. Match source text at the submitted coordinates before replay."""
    snap=read(out/'raw/snapshot.json')
    result={k:read(out/(k+'.json')) for k in JSONS}
    result['summary']=(out/'summary.md').read_bytes().decode('utf8')
    j=Job(p,result['run-log']['model'])
    idx=j.index
    terms=result['terms']['terms']+result['pending']['terms']
    byid={x['term_id']:x for x in terms}
    demand(len(terms)==len(byid),'duplicate term ID')
    ev=result['evidence']['evidence'];eb={e['evidence_id']:e for e in ev}
    demand(len(ev)==len(eb),'duplicate evidence')
    used=set()
    for t in terms:
        demand(all(k in t for k in FIELDS),'missing field')
        for k in t['evidence_ids']:
            demand(k in eb and eb[k]['term_id']==t['term_id'],'broken reverse link')
            e=eb[k];used.add(k)
            origin=idx.get((e['source_id'],e['excerpt_id']))
            demand(origin and all(origin[f]==e[f] for f in ('quote','locator')),'quote or locator wrong '+k)
            demand(e['support_type'] in ('definition','bilingual_mapping','term_usage') and e['concept_note'],'invalid support')
        if t['status']=='collected':
            demand(all(t[k] for k in ('zh','en','definition','usage_boundary','status_reason')),'empty value')
            demand({'definition','bilingual_mapping'}<={eb[k]['support_type'] for k in t['evidence_ids']},'incomplete proof')
            a,b=identify(t['zh'],t['en'])
            demand(a and a==b,'wrong pair')
            for pair in t.get('usage_pairs',[]):
                ze,ee=(eb[pair[k]] for k in ('zh_evidence','en_evidence'))
                demand(ze['term_id']==ee['term_id']==t['term_id'] and ze['source_id']==ee['source_id'] and ze['support_type']==ee['support_type']=='bilingual_mapping','bad translation link')
        else:demand(t['status']=='pending' and t['status_reason'],'unexplained')
    demand(used==set(eb),'orphan evidence')
    for a,b in result['terms']['merged_ids'].items():
        demand(a not in byid and b in byid,'broken merge')
    for change in result['changes']['changes']:
        if change['action']=='quarantine':continue
        before=(change['before'] or {}).get('evidence_ids',[]) or []
        after=change['after']['evidence_ids'];delta=change['evidence_delta']
        demand(set(delta['removed'])==set(before)-set(after) and set(delta['added'])==set(after)-set(before),'broken evidence history')
    demand(snap==result,'raw copy differs')
    j.curate()
    ref=j.compose()
    for k,v in result.items():
        if k=='run-log':
            for key in set(ref[k])-{'started_at','ended_at','elapsed_s','tools'}:
                demand(v.get(key)==ref[k][key],f'log differs {key}')
        else:demand(v==ref[k],k+' differs from a fresh source replay')
    return {**{k:result['run-log'][k] for k in ('case_id','mode','state','collected','pending','cited_work_ids','shortfall')},
            'verified_evidence':len(used),'version':result['terms']['library_version'],'redirects':result['terms']['merged_ids'],
            'decisions':{x['term_id']:x['assessment'] for x in result['changes']['old_evidence_checks'] if x['assessment']!='recheck'},
            'remaining':[t['zh'] for t in result['pending']['terms']]}

def run(p,out,model):
    job=Job(p,model)
    job.curate()
    result=job.compose()
    out=out.resolve()
    demand(not out.exists() or (out.is_dir() and not any(out.iterdir())),'choose a fresh output directory')
    demand(not any(k.is_relative_to(out) for k in job.paths),'output contains input')
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.porelex-',dir=out.parent) as base:
        tmp=Path(base)/'run'
        (tmp/'raw').mkdir(parents=True)
        (tmp/'raw/snapshot.json').write_bytes(encode(result))
        for k in JSONS:(tmp/(k+'.json')).write_bytes(encode(result[k]))
        (tmp/'summary.md').write_bytes(result['summary'].encode('utf8'))
        report=validate(p,tmp)
        if out.exists():out.rmdir()
        tmp.replace(out)
    return report

def batch(root,out,model):
    demand(not out.exists() or not any(out.iterdir()),'choose a fresh batch directory')
    paths=sorted(root.glob('cases/*/input.json'))
    demand(paths,'no cases/*/input.json')
    if (root/'manifest.json').is_file():
        for key,h in read(root/'manifest.json')['sha256'].items():
            src=(root/key).resolve()
            demand(src.is_relative_to(root.resolve()) and src.is_file() and sha(src.read_bytes())==h,'freeze mismatch '+key)
    results=[]
    for p in paths:
        r=run(p,out/p.parent.name,model)
        results.append(dict(r,output_directory=p.parent.name))
    (out/'result.json').write_bytes(encode({'cases':results,'network_used':False}))
    return results

def lookup(out,query):
    table=read(out/'terms.json')
    terms=table['terms']+read(out/'pending.json')['terms']
    q=table.get('merged_ids',{}).get(query,query)
    rows=[t for t in terms if norm(q) in [norm(v) for v in [t['term_id'],t['zh'],t['en']]+t['aliases']]]
    ambiguous=[(t,a) for t in terms for a in t.get('abbreviations',[]) if norm(a['code'])==norm(query) and a['ambiguous']]
    if ambiguous:
        links={r['evidence_id'] for t,a in ambiguous for r in a['readings']}
        ev=[e for e in read(out/'evidence.json')['evidence'] if e['evidence_id'] in links]
        used={e['source_id'] for e in ev}
        refs=[{k:s.get(k) for k in ['source_id','citation','url','reading_scope','license'] if s.get(k)} for s in read(out/'sources.json')['sources'] if s['source_id'] in used]
        return dict(query=query,matches=[],warning='同一缩写对应多个对象。先核全称，再查正式词条。',alternatives=[dict(term_id=t['term_id'],**a) for t,a in ambiguous],evidence=ev,sources=refs)
    edits=read(out/'changes.json')
    retired=[dict(term_id=t['term_id'],was=c['en'],now=t['en'],why=t['usage_boundary'],from_version=c['from_version'],evidence_ids=t['evidence_ids'])
             for t in terms if t['status']=='collected' for c in t.get('corrected_forms',[]) if norm(c['en'])==norm(query)]
    # Readers may still point to output saved before corrections were carried forward.
    if not retired:
        retired=[dict(term_id=c['term_id'],was=c['before']['en'],now=c['after']['en'],why=c['reason'],evidence_ids=c['evidence_ids'])
                 for c in edits['changes'] if c['action']=='modify' and c.get('before') and c['after']['status']=='collected' and
                 norm(c['before'].get('en'))==norm(query) and norm(c['after']['en'])!=norm(query) and
                 norm(query) not in [norm(a) for a in c['after']['aliases']]]
    mode='term'
    if not rows:
        rows=[t for t in terms if any(needle and (needle in norm(q) if re.search(r'[\u4e00-\u9fff]',needle) else
              bool(re.search(r'(?<![a-z])'+re.escape(needle)+r'(?![a-z])',norm(q)))) for needle in map(norm,[t['zh'],t['en']]+t['aliases']))]
        mode='context'
        # Prefer the entire qualified label over an embedded generic word.
        rows=[t for t in rows if not any(u is not t and
             any(norm(t[k]) and norm(t[k]) in norm(u[k]) and norm(t[k])!=norm(u[k]) and norm(u[k]) in norm(q) for k in ('zh','en'))
             for u in rows)]
    pool=read(out/'evidence.json')['evidence']
    notices=scan_draft(query,draft_rules(terms,pool))
    ids={t['term_id'] for t in rows+retired+notices}
    evidence=[e for e in pool if e['term_id'] in ids]
    used={e['source_id'] for e in evidence}
    refs=[{k:s.get(k) for k in ['source_id','citation','url','reading_scope','license'] if s.get(k)} for s in read(out/'sources.json')['sources'] if s['source_id'] in used]
    warning=''
    if any(t['status']=='pending' for t in rows):warning='含待补证条目，不能直接采用。'
    elif mode=='context' and rows:warning='按句内词形检索。保留修饰语，不能将命中词当作整句的译法。'
    if retired:warning='此词曾误配给其他概念，限原词义核对，不要全局替换。'+warning
    if notices:warning=notices[0]['action']+' '+warning
    return dict(query=query,mode=mode,matches=rows,warning=warning.strip(),corrections=retired,notices=notices,evidence=evidence,sources=refs,prior_checks=[x for x in edits.get('old_evidence_checks',[]) if x.get('resolved_id') in ids])

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('action',choices=['run','batch','verify','lookup','check'])
    a.add_argument('--input',type=Path,help='input.json or batch root')
    a.add_argument('--out',type=Path,required=True,help='one case directory or batch root')
    a.add_argument('--model',default='deterministic Python, no model in runner',help='actual invoking agent, if any')
    a.add_argument('--query')
    x=a.parse_args()
    if x.action!='lookup' and not x.input:a.error('--input required')
    if x.action=='lookup' and not x.query:a.error('--query required')
    if x.action=='run':result=run(x.input,x.out,x.model)
    elif x.action=='batch':result=batch(x.input,x.out,x.model)
    elif x.action=='verify':result=validate(x.input,x.out)
    elif x.action=='check':
        report=lookup(x.out,x.input.read_text('utf-8-sig'))
        ids={eid for item in report.get('notices',[]) for eid in item['evidence_ids']}
        result=dict(notices=report.get('notices',[]),evidence=[e for e in report['evidence'] if e['evidence_id'] in ids],scope='逐行核对部分物理量、标注及待补证词。未命中仍须人工审校。')
    else:result=lookup(x.out,x.query)
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    try:main()
    except (OSError,KeyError,ValueError,TypeError,AttributeError) as exc:
        print('PoreLex:',exc,file=sys.stderr)
        sys.exit(2)

