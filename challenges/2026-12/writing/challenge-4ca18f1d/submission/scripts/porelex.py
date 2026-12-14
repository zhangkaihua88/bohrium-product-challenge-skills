"""Offline terminology curation. Use Python 3.9+."""
import sys
sys.dont_write_bytecode=True
import argparse, hashlib, json, os, re, platform, time, tempfile, shutil
from pathlib import Path
from datetime import datetime,timezone
from collections import Counter
from concepts import RULES,BY_KEY,norm,identify,candidates,supports,mentions,conflicts

VERSION='1.0.0'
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
        self.index={};self.units=[];self.sources=[];self.old_checks=[]
        self.parent=self.p.parent
        self.allowed=self.parent.parent.parent if self.parent.parent.name=='cases' else self.parent
        self.data={}
        required=['source_index']
        if self.mode!='build':required+=['existing_library','evidence_file']
        if self.mode=='maintain':required+=['change_requests']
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
                    key={'source_index':'sources','existing_library':'terms','evidence_file':'evidence','change_requests':'requests'}.get(name)
                    if key and isinstance(value,dict) and not isinstance(value.get(key),list):raise ValueError
                    self.data[name]=value
            except FileNotFoundError:f['state']='missing'
            except OSError:f['state']='access_failed'
            except (UnicodeError,ValueError):f['state']='unread'
            if f['state']!='read':self.errors.append(f"{f['state']} · {rel}")
        self.load_sources()
        self.pairs=candidates(self.units)
        lib=self.data.get('existing_library',{})
        self.old=rows(lib,'terms')+(rows(lib,'pending') if isinstance(lib,dict) else [])
        self.oldver=str(lib.get('library_version','legacy')) if isinstance(lib,dict) else 'legacy'
        self.reserved={str(x.get('term_id')) for x in self.old}
        if isinstance(lib,dict):
            self.tomb=dict(lib.get('merged_ids',{}))
            self.reserved.update(self.tomb)
        self.old_evidence={e.get('evidence_id'):e for e in rows(self.data.get('evidence_file'),'evidence')}
        self.reqs=rows(self.data.get('change_requests'),'requests')
    def load_sources(self):
        src=rows(self.data.get('source_index'),'sources')
        sc=Counter(s.get('source_id') for s in src)
        for original in src:
            sid=original.get('source_id')
            if not sid or sc[sid]!=1:
                self.errors.append(f'unread · 重复或空来源 ID {sid}，隔离相关入口')
                continue
            s=dict(original)
            s['work_id']=work(s)
            if not s.get('citation'):s['citation']=s.get('title') or s.get('doi') or ''
            if not s.get('reading_scope'):s['reading_scope']=s.get('read_scope') or s.get('scope') or ''
            xs=rows(s,'excerpts')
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
                self.units.append(dict(x,source_id=sid,work_id=s['work_id']))
        self.works={s['work_id']:[t['source_id'] for t in self.sources if s['work_id']==t['work_id']] for s in self.sources}
        self.multi={k:v for k,v in self.works.items() if len(v)>1}
    def oldcheck(self,a):
        tid=a['term_id'];ids=a.get('evidence_ids') or []
        failures=[]
        for k in ids:
            e=self.old_evidence.get(k,{})
            x=self.index.get((e.get('source_id'),e.get('excerpt_id')))
            if not x or e.get('term_id')!=tid or any(e.get(f)!=x.get(f) for f in ('quote','locator')):
                failures.append(k)
        result='missing' if not ids else ('unmatched' if failures else 'matched')
        self.old_checks.append(dict(term_id=tid,state=result,unmatched=failures,original_evidence=[self.old_evidence.get(k) for k in ids]))
        return {'missing':'原条目未附证据','unmatched':'原引文或归属未通过，弃用并重新寻证','matched':'旧引文逐字匹配，另核概念'}[result]
    def attach(self,tid,x,kind,note):
        eid='E-'+uid(tid,x['source_id'],x['excerpt_id'],x['quote'],x['locator'])
        self.ev.setdefault(eid,dict(evidence_id=eid,term_id=tid,source_id=x['source_id'],work_id=x['work_id'],excerpt_id=x['excerpt_id'],quote=x['quote'],locator=x['locator'],support_type=kind,concept_note=note))
        return eid
    def new_id(self,key):
        base='PL-'+uid(self.d.get('domain'),self.d.get('subfield'),key)
        v=base;i=1
        while v in self.reserved:
            i+=1;v=base+'-'+str(i)
        self.reserved.add(v)
        return v
    def term(self,key,tid,old=None,problem=''):
        old=old or {}
        t=dict(term_id=tid,zh=old.get('zh',''),en=old.get('en',''),subfield=self.d.get('subfield',''),definition=old.get('definition',''),usage_boundary=old.get('usage_boundary','暂不用于写作'),aliases=old.get('aliases',[]),evidence_ids=[],status='pending',status_reason=problem,review_status='not_reviewed',origin='legacy' if old else 'new',evidence_work_count=0)
        if not key or problem:
            t['status_reason']=problem or '没有可核实该术语定义和中英对应的材料，需补相同测量条件下的双语用例和定义。'
            return t
        if old.get('origin') in ('new','legacy'):t['origin']=old['origin']
        r=BY_KEY[key]
        pairs=self.pairs[key]
        defs,extra,gaps=supports(r,self.units)
        ids=[];alts=[]
        conflicting=conflicts(r,self.units)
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
                alts.extend([a,b])
                for x in [z,e]:
                    ids.append(self.attach(tid,x,'bilingual_mapping',f"{a} ↔ {b}。{r.mapping} 同组 {z['excerpt_id']} / {e['excerpt_id']}。"))
                    if x is e:
                        alts.extend(m.lower() for m in mentions(r,e['quote']))
        if not pairs:
            if not old:
                z=next((w for w in r.zh if any(w in x['quote'] for x in self.units)),'')
                e=next((s.lower() for x in self.units for s in mentions(r,x['quote'])),'')
                t.update(zh=z,en=e)
            gaps.append('缺少同一位置可对齐的中英用例')
        for j,x in enumerate(defs):
            kind='definition'
            if key=='volume' and 'cm' in x['quote']:kind='term_usage'
            if key=='loop' and 'deviate' in x['quote']:kind='term_usage'
            note={'volume':'表头给出平均孔容的单位，不能外推为总量。' if kind=='term_usage' else '此定义仅限 specific pore volume，给出总内部空隙体积及质量基准。中文比孔容为整理性译名。','loop':'核对曲线分离与滞后现象，环形不能单独确定孔结构。','isotherm':'须合读单一吸附质、平衡压力和恒温三个片段。','distribution':'注意分布按体积或按面积加权。'}.get(key,'定义中的物理量及适用范围。'+r.meaning)
            ids.append(self.attach(tid,x,kind,note))
        for x in extra:
            if key=='meso':alts.append('中孔')
            ids.append(self.attach(tid,x,'term_usage','只说明具体文献的测量或分级约定，不外推。'))
        if key=='loop' and any('回滞环' in x['quote'] for x in defs):alts.append('回滞环')
        for word in [old.get('en')]+list(old.get('aliases') or []):
            if word and identify('',word)[1]==key:alts.append(word)
        if not gaps:
            t.update(status='collected',definition=r.meaning,usage_boundary=r.limit,status_reason='双语同段可对齐，另核定义与适用条件。'+r.mapping,aliases=[s for s in distinct(alts) if s and s not in (t['zh'],t['en'])])
        else:
            needs={'micro':['IUPAC 孔宽上限与近似语气'],'meso':['介孔的上下限与孔宽口径'],'volume':['体积的质量基准','原表孔容单位'],'area':['表面积与质量的比值定义'],'distribution':['体积加权定义','面积加权定义'],'isotherm':['单一吸附质','吸附量和平衡压力','温度恒定'],'loop':['两支曲线分离形成环的描述','吸附与脱附差异的定义']}
            detail='，'.join(needs[key][i-1] if isinstance(i,int) else i for i in gaps)
            t.update(status_reason='需补证 · '+detail+'。核对 '+r.part+' 的定义、单位与语境。',definition=old.get('definition','未核实'),usage_boundary='证据不足，暂不用于写作。')
        t.update(concept=key,scope=r.part,evidence_ids=distinct(ids),evidence_work_count=len({self.ev[k]['work_id'] for k in ids}))
        return t

    def change(self,op,before,t,why,**extra):
        self.changes.append(dict(action=op,actor='skill',term_id=t['term_id'],before=before,after=t,reason=why,evidence_ids=t['evidence_ids'],**extra))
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
                matches=[r.key for r in RULES if re.search(r.theme,str(topic),re.I)]
                if not matches:self.errors.append('unread · 新主题需定义核对规则 '+str(topic))
                found+=matches
            return distinct(found)
        if self.mode=='maintain':
            return distinct([r.key for req in self.reqs if req.get('action')=='add' for r in RULES if re.search(r.theme,str(req.get('request','')),re.I)])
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
            if z and e and z!=e:bad='concept_mismatch · 两种语言指不同的已知概念，需确认原意。'
            elif z=='volume' and norm(a.get('en'))=='porosity':
                if '体积' in a.get('definition','') or 'cm³/g' in a.get('definition',''):
                    check+='。concept_mismatch · 旧英文为无量纲孔隙率，中文及体积单位支持孔容'
                else:bad='concept_mismatch · 未明确体积或体积占比，需补量纲。'
            elif z!=e and a.get('zh') and a.get('en'):bad='未识别旧表一端的用词，保留两端待确认，勿按单侧自动改写。'
            key=z or e
            if key and not bad and key in leaders:
                keep=leaders[key]
                if keep['status']=='collected' and z==e and not re.search('指定|仅限|仅指|特定|restricted',a.get('definition',''),re.I):
                    word=a.get('en')
                    if word and word!=keep['en'] and word not in keep['aliases']:
                        keep['aliases'].append(word)
                    self.tomb[tid]=keep['term_id']
                    self.change('merge',a,keep,check+'。同一概念、同级别，归并单复数或已核别名。旧 ID 不再分配。',merged_from=tid,merged_into=keep['term_id'])
                    continue
                bad='疑似重复，但定义范围或证据未满足合并条件。'
            t=self.term(key,tid,a,bad)
            if t['status']=='collected':leaders[key]=t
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
        self.byid={t['term_id']:t for t in self.items}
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
            keys=[r.key for r in RULES if re.search(r.theme,req.get('request',''),re.I)]
            ids=[t['term_id'] for t in self.items if t.get('concept') in keys]
        selected=[self.byid.get(self.tomb.get(x,x)) for x in ids]
        ok=bool(selected) and all(t and t['status']=='collected' for t in selected)
        reason=' / '.join(distinct([t['zh']+' · '+(t['usage_boundary'] if t['status']=='collected' else t['status_reason']) for t in selected if t]))
        if action=='works':
            ok=bool(self.sources) and not any('来源 ID' in err for err in self.errors)
            reason=f'{len(self.sources)} 个入口归为 {len(self.works)} 个著作标识，同作不增票。共用入口 {list(self.multi.values())}'
        elif action=='limits':
            ok=bool(self.sources)
            reason='未读入口和访问失败项均未采证。仅见摘要时只认上下文用法，不推断全文图表、数值或机制。'+' '.join(self.notes)
        elif action=='merge':
            ok=ok and any(i in self.tomb for i in ids) and len({self.tomb.get(i,i) for i in ids})==1
            reason='合并去向 '+str({i:self.tomb[i] for i in ids if i in self.tomb})+'。'+reason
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
        limits=['只检查离线摘录，归纳定义和边界是编者判断，收录不代表审定。','摘要、题注及关键词只证明用法。未见全文的结论和无定位的摘录不采信。']+self.notes+self.errors
        partial=self.errors or self.short or any(x['status']!='done' for x in self.requests)
        result['run-log']=dict(case_id=self.case,mode=self.mode,profile=self.d.get('run_profile',{}).get('kind'),material_version=self.d.get('material_version'),state='partial' if partial else 'completed',model=self.model,engine='PoreLex '+VERSION,tools=['Python '+platform.python_version()+' stdlib'],network_used=False,inputs=self.files,started_at=self.started,ended_at=now(),elapsed_s=round(time.monotonic()-self.t0,6),timing_scope='脚本读取、决策、组表，不含 Agent 外层、写盘或事后复验',human_revision=False,human_edits=[],limits=limits,source_entries=len(self.sources),work_ids=len(self.works),cited_work_ids=len(cited),target=self.target,collected=len(self.col),pending=len(self.pen),shortfall=self.short)
        md=[f'# {self.case} · {self.d.get("subfield","")} · {self.version}', '',f'目标 {self.target} 条，收录 **{len(self.col)}** 条，待补证 **{len(self.pen)}** 条。{len(self.sources)} 个入口归并为 {len(self.works)} 个作品标识，其中 {len(cited)} 个实际用于证据。','',
            '## 写作用表','','| ID | 中文与英文 | 含义 | 使用边界 |','|---|---|---|---|']
        for t in self.col:
            md.append('| '+' | '.join(str(a).replace('|',r'\|').replace('\n',' ') for a in (t['term_id'],t['zh']+' · '+t['en'],t['definition'],t['usage_boundary']))+' |')
        md+=['','## 待补证与修订','']
        for t in self.pen:md.append(f"- {t['term_id']} {t['zh']} / {t['en']}　{t['status_reason']}")
        for c in self.changes:
            a=c.get('before') or {};b=c.get('after') or {}
            label={'modify':'修订','merge':'合并','pending':'待补证','add':'新增','quarantine':'隔离'}[c['action']]
            before=(a.get('term_id','')+' '+a.get('en','')).strip() or '∅'
            after=(b.get('term_id','')+' '+b.get('en','')).strip() or '∅'
            detail=before+' → '+after if before!=after else after
            if a.get('definition') and a.get('definition')!=b.get('definition'):
                detail+='。原释义“'+a['definition']+'”'
            md.append(f"- {label}　{detail}。{c['reason']}")
        if not self.changes and not self.pen:md.append('本轮没有旧表修订或待补证条目。')
        for q in self.requests:md.append(f"- {q['request_id']} {q['status']}　{q['resolution']}")
        md+=['','## 回查原文','','通过 evidence.json 的证据 ID 读取原句，按 source_id 与 excerpt_id 回查 sources.json。']
        for t in self.items:
            refs=distinct([self.ev[k]['source_id']+' / '+self.ev[k]['excerpt_id'] for k in t['evidence_ids']])
            md.append(f"- {t['term_id']} {t['zh']}　"+('，'.join(refs) or '尚缺可引用原文'))
        md+=['','## 范围与未完成项','']+['- '+s for s in limits]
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
        else:demand(t['status']=='pending' and t['status_reason'],'unexplained')
    demand(used==set(eb),'orphan evidence')
    for a,b in result['terms']['merged_ids'].items():
        demand(a not in byid and b in byid,'broken merge')
    demand(snap==result,'raw copy differs')
    j.curate()
    ref=j.compose()
    for k,v in result.items():
        if k=='run-log':
            for key in set(ref[k])-{'started_at','ended_at','elapsed_s','tools'}:
                demand(v.get(key)==ref[k][key],f'log differs {key}')
        else:demand(v==ref[k],k+' differs from a fresh source replay')
    return {k:result['run-log'][k] for k in ('case_id','mode','state','collected','pending','cited_work_ids','shortfall')}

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
    return {'query':query,'matches':rows,'evidence':[e for e in read(out/'evidence.json')['evidence'] if any(e['term_id']==t['term_id'] for t in rows)]}

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('action',choices=['run','batch','verify','lookup'])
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
    else:result=lookup(x.out,x.query)
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    try:main()
    except (OSError,KeyError,ValueError,TypeError,AttributeError) as exc:
        print('PoreLex:',exc,file=sys.stderr)
        sys.exit(2)

