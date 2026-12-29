"""Read two article files in place. Extract narrow, inspectable statements or add evidence directly."""
import re
import sys
from pathlib import Path
import corpus
from corpus import flat,packed,read
from engine import CONCEPT,INSTANCE,VOCAB,mentions,compile_graph,WEAK,NEG,demand,key
from kg import produce
from search import query

ABBR=re.compile(r'(.{2,90}?)\s*[(（]([A-Z][A-Z0-9-]{1,11})[)）]')
# A number may be a value, a version, or just a citation. Require a unit for automatic measurements.
VALUE=r'[+−-]?\d+(?:\.\d+)?(?:\s*±\s*\d+(?:\.\d+)?)?\s*(?:%|[a-zA-Zμµ°Ω][a-zA-Zμµ°Ω0-9./^⁻²³-]{0,10})'
NOUN=r'[^,;:!?。\n]{1,70}?'
def sentences(text):
    for s in re.split(r'(?<!Fig\.)(?<!et al\.)(?<=[.!?])\s+(?=[A-Z0-9])|(?<=[。！？])\s*',text):
        if s.strip():yield s.strip()
def pieces(text):
    for s in sentences(text):
        for c in re.split('[;；]',s):
            if c.strip():yield c.strip()
def expand(name):
    m=ABBR.fullmatch(name.strip())
    if m:
        full=m[1].strip()
        initials=''.join(t[0].upper() for t in re.findall('[A-Za-z0-9]+',full))
        if len(initials)>1 and initials==m[2]:return full,m[2]
    return name.strip(),None
def infer(name,default='concept'):
    if re.match(r'^(?:film|foil|rod|panel|batch|sample|specimen|coupon|wafer|strip|beam|plate|coating|crystal)\b',name,re.I):return 'sample'
    if re.search(r'\b(?:chip|rig|instrument|device|detector|sensor|meter|scanner|laser|probe|camera|bench)\b',name,re.I) and not re.search(r'\b(?:imaging|method|processing|modulation|scan)\b',name,re.I):return 'instrument'
    if re.search(r'\b(?:model|models|encoder|network|classifier|v\d+(?:\.\d+)*)$',name,re.I):return 'model'
    if re.search(r'\b(?:error|intensity|delay|resistance|temperature|latency|accuracy|width|efficiency|power)$',name,re.I):return 'metric'
    if re.fullmatch(VALUE,name):return 'result'
    return default

def extract(phrase):
    """Only short, simple clauses. A reader handles attribution, anaphora and richer constructions."""
    raw=phrase.strip().rstrip('.。')
    if len(raw)>170 or re.search(r'[,;:，；]|(?:\band\b|\bor\b|\bwhich\b|\bthat\b|\bexcept\b|\bmay\b|\bcould\b|\bmight\b|\bhypoth\w*|\bprior\b|\bstud(?:y|ies)\b|\baccording\b|\bet al\b)',raw,re.I):return
    safe=lambda t: (len(t.split())<=8 and not re.search(r'\b(?:I|we|they|he|she|it|this|these|those|is|are|was|were|then|not|without|our|their|while|from|than|but|at|by|as|to|for|with)\b',t,re.I))
    m=re.fullmatch(r'We (?:used|applied|employed) ('+NOUN+') (?:on|to) ('+NOUN+')(?: at ('+NOUN+'))?',raw)
    if m and safe(m[1]) and safe(m[2]):return m[1],'applied_to',m[2],({'condition':m[3]} if m[3] else {})
    m=re.fullmatch('('+NOUN+r') (?:is|are|was|were) (trained|tested|evaluated|validated) on ('+NOUN+')',raw)
    if m and safe(m[1]) and not WEAK.search(raw):return m[1],'trained_on' if m[2]=='trained' else 'evaluated_on',m[3],{}
    m=re.fullmatch('('+NOUN+r') (?:is|are|was|were) (?:then )?(?:used|employed|utilized) to ('+NOUN+')',raw)
    if m and safe(m[1]) and not WEAK.search(raw):return m[1],'applied_to',m[2],{}
    # Retain the original verb direction even for passive and explicitly absent tests.
    m=re.fullmatch('('+NOUN+r') (?:was|were) (not )?measured (?:on|for|in) ('+NOUN+')',raw)
    if m and safe(m[1]) and safe(m[3]):return m[1],'measured_on',m[3],{'mode':'negated' if m[2] else 'direct'}
    m=re.fullmatch('('+NOUN+r') (?:was|were) (not )?(?:used|employed) by ('+NOUN+')',raw)
    if m and safe(m[1]) and safe(m[3]):return m[3],'uses',m[1],{'mode':'negated' if m[2] else 'direct'}
    m=re.fullmatch('('+NOUN+r') (did not )?(?:use|uses|used|employed) ('+NOUN+')',raw)
    if m and safe(m[1]) and safe(m[3]):return m[1],'uses',m[3],{'mode':'negated' if m[2] else 'direct'}
    if WEAK.search(raw) or NEG.search(raw.lower()):return
    m=re.fullmatch('('+NOUN+r') (measured|recorded|reached|achieved|reported|yielded) (?:(?:a |an |the )?([a-zA-Z -]{1,34}) of )?('+VALUE+')(?: (?:on|for) ('+NOUN+'))?(?: (?:at|under) ('+NOUN+'))?',raw)
    if m and safe(m[1]) and (not m[5] or safe(m[5])):
        attrs={k:v for k,v in [('metric',m[3]),('value',m[4]),('sample',m[5]),('condition',m[6])] if v}
        return m[1],'measures' if m[2] in ('measured','recorded') else 'reports',m[4],attrs

def find(text,term):
    m=mentions(term,text)
    if m:return m[0]
    if re.fullmatch(r'[A-Za-z]+(?:[ -][A-Za-z]+)+',term):
        m=mentions(term[:1].swapcase()+term[1:],text)
        if m:return m[0]

def attributed(row):
    return bool(re.search(r'\bet al\.|\b(?:prior|previous|earlier)\s+(?:work|research|stud\w+)|\baccording to\b|前人|文献综述',row['text'],re.I)
        or re.search(r'introduction|related work|literature|background|review|引言|背景|综述',row['section'],re.I))

class Papers:
    def __init__(self,root,topic='',types=None,layout=None):
        self.root=Path(root);self.layout=layout
        self.data=corpus.inspect(self.root,layout)
        self.case,self.sources,self.rows=self.data[:3]
        self.topic=topic or self.case.get('topic') or self.case.get('task') or '文献方法与测量条件'
        self.types=types or {}
        self.items=[];self.defs=[];self.shared=[];self.pairs=[];self.notes=[]
        self.queries=[];self.conflicts=[]
        self.rejected=[];self.skipped=[]
    def text(self,ref):
        return self.rows[tuple(ref.split('#',1))]['text']
    def auto(self,*paragraphs):
        take=set(paragraphs)
        for (s,p),row in self.rows.items():
            ref=s+'#'+p
            if take and ref not in take:continue
            if attributed(row):
                self.skipped.append(ref)
                continue
            for c in pieces(row['text']):
                fact=extract(c)
                if fact:self.edge(ref,*fact[:3],quote=c,**fact[3])
        return self
    def edge(self,ref,subject,relation,obj,mode='direct',quote=None,note='',**conditions):
        """A grounded reader decision. No copied sentence necessary for unique local evidence."""
        try:
            sid,pid=ref.split('#',1)
            raw=self.text(ref)
            terms=[subject,obj,*[str(t) for t in conditions.values()]]
            if quote is None:
                choices=[c for c in pieces(raw) if all(find(c,x) for x in terms)]
                demand(len(choices)==1,'select one contiguous quote with all terms and qualifiers')
                quote=choices[0]
            demand(quote in raw and len(quote)<=550,'supply a short exact quote')
            hits=[find(quote,x) for x in terms]
            demand(all(hits),'missing words '+str([x for x,h in zip(terms,hits) if not h]))
            x,y=hits[:2];attrs=dict(zip(conditions,hits[2:]))
            for term in (x,y):
                full,abbr=expand(term)
                if not abbr:
                    m=re.search(re.escape(term)+r'\s*[(（][A-Z][A-Z0-9-]{1,11}[)）]',quote)
                    if m:full,abbr=expand(m[0])
                if abbr:self.alias(ref,full,abbr,'同段括注明确给出全称与简称')
            known='e'+str(len(self.items)+1)
            item=[ref,x,relation,y,quote,mode,attrs,note]
            for i,old in enumerate(self.items):
                if old==item:return 'e'+str(i+1)
            self.items.append(item)
            return known
        except (ValueError,KeyError,TypeError,AttributeError) as err:
            self.rejected.append([ref,subject,relation,obj,str(err)])
    def alias(self,ref,full,abbr,why):
        text=self.text(ref)
        demand(mentions(full,text) and mentions(abbr,text) and why,'check alias at '+ref)
        if not any(r[0]==ref and r[1]==full and r[2]==abbr for r in self.defs):self.defs.append((ref,full,abbr,why))
    def share(self,term,reason):
        self.shared.append((expand(term)[0],reason))
    def align(self,a,x,b,y,reason,decision='merge'):
        self.pairs.append((decision,a,x,b,y,reason))
    def contrast(self,e1,e2,decision,reason):
        self.conflicts.append([decision,e1,e2,reason])
    def ask(self,question,**options):
        if 'start' in options:options['from']=options.pop('start')
        if 'source' in options:options['source_id']=options.pop('source')
        self.queries.append(dict(question=question,**options))
    def plan(self):
        p=dict(topic=self.topic,nodes=[],edges=[],aliases=[],align=[],queries=self.queries,relations={},conflicts=self.conflicts,
               compact=True,changes=['逐篇依据原段建立节点和关系，保留本地称谓、跨篇对齐与未决差异。'])
        names={};index={};kinds={};alias={};proof={}
        spelling=lambda t: key(t) if re.fullmatch(r'[A-Za-z]+(?:[ -][a-z]+)+',t) else flat(t)
        for ref,full,ab,why in self.defs:
            src=ref.split('#',1)[0]
            if (src,ab) in alias and spelling(alias[src,ab])!=spelling(full):
                self.notes.append('同源简称歧义 '+src+' '+ab+'，请改用已核实的完整称谓')
                alias[src,ab]=ab
            else:alias[src,ab]=full
            proof[src,spelling(full)]=(ref,full)
        def node(ref,word,kind,context=None):
            src=ref.split('#',1)[0]
            plain=expand(word)[0]
            bracket=ABBR.fullmatch(word)
            if bracket and alias.get((src,bracket[2]))==bracket[1].strip():plain=bracket[1].strip()
            name=alias.get((src,plain),plain)
            code=spelling(name)
            ref0,label=proof.get((src,code),(ref,name))
            t=self.types.get(label,self.types.get(word,self.types.get(code,infer(label,kind))))
            if t not in CONCEPT|INSTANCE:t='concept'
            identity=(src,code,context if t in ('result','quantity','observation') else None)
            if identity not in index:
                k='n'+str(len(p['nodes'])+1)
                index[identity]=k
                p['nodes'].append([k,t,ref0,label]);kinds[k]=t
                names[k]=[src,label]
            k=index[identity]
            if kinds[k]=='concept' and kind!='concept':
                kinds[k]=kind;p['nodes'][int(k[1:])-1][1]=kind
            for args in self.defs:
                r0,full,ab,why=args
                if src==r0.split('#',1)[0] and spelling(full)==code and ab not in names[k][1:]:
                    names[k].append(ab);p['aliases'].append([k,r0,ab,why])
            if word not in names[k][1:]:
                names[k].append(word);p['aliases'].append([k,ref,word,'同一来源内的原文称谓，保留大小写与括注'])
            return k
        for j,(ref,x,rel,y,quote,mode,attrs,note) in enumerate(self.items,1):
            if rel not in VOCAB:p['relations'][rel]='主语 → '+rel+' → 宾语'
            a=node(ref,x,{'uses':'system','measures':'method','measured_on':'metric','applied_to':'method','trained_on':'model','evaluated_on':'model'}.get(rel,'concept'))
            b=node(ref,y,{'uses':'method','measured_on':'sample','applied_to':'task','trained_on':'dataset','evaluated_on':'dataset'}.get(rel,'result' if attrs.get('value') else 'concept'),(ref,a,tuple(sorted(attrs.items()))))
            p['edges'].append(['e'+str(j),a,rel,b,ref,quote,mode,attrs,dict(note=note)])
        def match(s,t):
            return [k for k,(paper,*terms) in names.items() if (not s or paper==s) and any(key(t)==key(w) for w in terms)]
        pairs=set()
        def pair(action,a,b,why):
            if frozenset((a,b)) in pairs:return
            pairs.add(frozenset((a,b)))
            if action=='merge' and not (kinds[a]==kinds[b] and kinds[a] in CONCEPT):
                self.notes.append('禁止合并不同类型或具体实例 '+a+' / '+b)
                action='separate';why='保留不同类型或不同来源的实验实例'
            p['align'].append([action,a,b,why])
        for term,why in self.shared:
            ids=match('',term)
            if len(ids)<2 or len({names[i][0] for i in ids})!=len(ids):
                self.notes.append('跨文名称不足或多义 '+term+'，请按各自全称显式对齐')
                continue
            for k in ids[1:]:
                if key(names[ids[0]][1])!=key(names[k][1]):
                    self.notes.append('仅缩写相同，需显式判断是否同义 '+term)
                    continue
                pair('merge',ids[0],k,why)
        for action,s,x,t,y,why in self.pairs:
            a,b=match(s,x),match(t,y)
            if len(a)==len(b)==1:pair(action,a[0],b[0],why)
            else:self.notes.append('对齐词未唯一定位 '+x+' / '+y)
        for j,(i,(s,*left)) in enumerate(names.items()):
            for k,(t,*right) in list(names.items())[j+1:]:
                if frozenset((i,k)) in pairs:continue
                common=set(map(key,left)) & set(map(key,right))
                if not common:continue
                if s==t and kinds[i] in ('result','quantity','observation'):reason='同文读数同形，但归属、段落或条件不同，分开回查'
                elif s==t:continue
                elif key(left[0])!=key(right[0]):reason='缩写同形但展开不同，分别为 '+left[0]+' 和 '+right[0]
                elif kinds[i] not in CONCEPT or kinds[k] not in CONCEPT:reason='同名具体对象仅在各自研究中成立，无跨文身份依据'
                else:reason='仅有同形名称，需核对定义和口径后再对齐'
                pair('separate',i,k,reason)
        return p
    def preview(self):
        p=self.plan()
        graph=compile_graph(self.data,p)
        return [query(graph,spec) for spec in self.queries]
    def save(self,out,conclusion='',uncertainty=(),fields=None,incomplete=()):
        p=self.plan()
        if not p['align']:p['alignment_note']='已按原名、缩写和对象范围检查，当前子图没有可确认的跨文同一依据。'
        seq=lambda x:[x] if isinstance(x,str) else list(x)
        p.update(fields=fields or {},conclusion=conclusion,uncertainty=seq(uncertainty),
                 limits=seq(incomplete)+list(dict.fromkeys(self.notes))+['未定位 '+packed(x) for x in self.rejected])
        if self.skipped:
            p['uncertainty'].append('自动抽取跳过可能含转述的段落，需按问题单独核实，如 '+', '.join(self.skipped[:4])+'。已由读者单列的转述见对应边。')
        audit=produce(self.root,p,Path(out),layout=self.layout)
        print(packed({k:v for k,v in audit.items() if k!='sha256'}))
        for q in read(Path(out)/'queries.json'):print(q['question'],q['status'],q['answer'][:460])
        return read(Path(out)/'result.json')

def overview(g,terms,limit):
    """Return actual question, source identities and an evidence shortlist per paper, never conclusions."""
    print(packed(g.case))
    task=g.root/'task.md'
    if task.exists():print(task.read_text('utf-8-sig')[:3000])
    print('INPUT',packed(g.sources),packed(g.data[3]))
    pools={}
    for (s,p),r in g.rows.items():
        for c in sentences(r['text']):
            flags=[]
            if attributed(r):flags.append('context')
            if NEG.search(c.lower()) or re.search(r'\b(?:except|only|worse|however|cannot|future work|limitation|difference|failed)\b|但|未|局限',c,re.I):
                flags.append('limit')
            if re.search(r'\d[\d.]*\s*(?:%|[A-Za-zµ°]{1,8}\b)',c):flags.append('number')
            if re.search(r'[(（][A-Z][A-Z0-9-]{1,10}[)）]',c):flags.append('definition')
            section=r['section']
            relevance=sum(key(t) in key(c) for t in terms)
            score=4*relevance+len(flags)+2*bool(re.search(r'abstract|results|experiment|conclusion|discussion|摘要|结论|结果',section,re.I))
            pools.setdefault(s,[]).append((score,flags,s+'#'+p,section,c))
    for s,pool in pools.items():
        picked=set();byref={}
        ranked=sorted(range(len(pool)),key=lambda i:-pool[i][0])
        def take(i):
            ref=pool[i][2]
            if byref.get(ref,0)<3 and i not in picked:
                picked.add(i);byref[ref]=byref.get(ref,0)+1
        if len(pool)<=limit:picked=set(range(len(pool)))
        else:
            for flag in ('limit','definition','number','context'):
                for i in [j for j in ranked if flag in pool[j][1]][:max(1,limit//7)]:
                    if len(picked)<limit:take(i)
            for i in ranked:
                if len(picked)<limit:take(i)
        print(s,'selected',len(picked),'of',len(pool),'sentences')
        for i in sorted(picked):
            _,flags,ref,section,c=pool[i]
            print(ref,section,' '.join(flags),c[:550]+('…' if len(c)>550 else ''))
    candidates=g.auto().items
    print('AUTO CANDIDATES',len(candidates),'check meaning before accepting')
    for row in candidates[:20]:print(packed(row[:4]+row[5:7]))

if __name__=='__main__':
    import argparse
    ap=argparse.ArgumentParser(description='Inspect the task, available papers, context and possible statements.')
    ap.add_argument('input');ap.add_argument('term',nargs='*');ap.add_argument('--limit',type=int,default=14)
    ap.add_argument('--show',nargs='+',help='Original source#paragraph keys')
    a=ap.parse_args()
    g=Papers(a.input)
    if a.show:
        for ref in a.show:print(ref,g.text(ref))
    else:overview(g,a.term,a.limit)
