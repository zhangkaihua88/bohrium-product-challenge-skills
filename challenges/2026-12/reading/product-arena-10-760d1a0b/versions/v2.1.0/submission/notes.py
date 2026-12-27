"""Minimal reading notes. A row is an observed relation or a set of measurements for ONE object."""
import re
from itertools import combinations
from collections import defaultdict
from engine import demand, mentions, key, CONCEPT, INSTANCE, revision
from corpus import digest,packed,flat

def long_name(term):
    """Remove an explicit, matching parenthesized initialism only for identity comparison."""
    m=re.fullmatch(r'([A-Za-z]+(?:[ -][A-Za-z]+)+)\s*[(（]([A-Z]{2,10})[)）]',term)
    if m and ''.join(w[0].upper() for w in re.findall('[A-Za-z]+',m[1]))==m[2]:return m[1],m[2]
    return term,None

def annotate(data,plan):
    if 'rows' not in plan:return plan
    demand(not plan.get('edges') and not plan.get('nodes'),'choose rows or explicit node IDs')
    doc=data[2]
    p=dict(plan,nodes=[],edges=[],align=[],aliases=[])
    names=defaultdict(list)
    local={}
    def node(s,ref,entity,tag=None):
        kind,sep,label=entity.partition(':')
        if not sep or kind not in CONCEPT|INSTANCE:
            candidates=names[s,entity]
            demand(len(candidates)==1,'use type:original phrase at first occurrence: '+entity)
            return candidates[0]
        typed=label
        if kind in {'method','task','concept','technique','process'} and re.fullmatch(r'[a-z]+(?:[ -][a-z]+)+',label):
            # Ordinary multi-word phrases only. Require an explicit same-concept
            # instruction and the single observed sentence-initial surface.
            raw=doc[tuple(ref.split('#',1))]['text']
            cap=label[0].upper()+label[1:]
            if label in plan.get('same',{}) and not mentions(label,raw) and raw.lstrip().startswith(cap) and raw.count(cap)==1 and mentions(cap,raw):
                label=cap
                p.setdefault('case_adjustments',[]).append(ref+' · '+typed+' → '+cap+' (句首原词)')
        candidates=[k for k in names[s,label] if local[k][0]==kind]
        if not tag and candidates:
            demand(len(candidates)==1,'ambiguous entity '+entity)
            return candidates[0]
        code='n'+digest(packed([s,kind,label,tag]).encode())[:9]
        if code not in local:
            local[code]=(kind,label,s)
            names[s,label].append(code)
            p['nodes'].append([code,kind,ref,label])
        if typed!=label and code not in names[s,typed]:names[s,typed].append(code)
        return code
    def get(s,t):
        if '#' in s:
            loc=tuple(s.split('#',1))
            demand(loc in doc and mentions(t,doc[loc]['text']),'pair does not match original '+s+' '+t)
            s=loc[0]
        domain=names[s,t]
        demand(len(domain)==1,'unknown or ambiguous phrase '+s+' '+t)
        return domain[0]
    declared=list(plan.get('aka',[]))
    for j,r in enumerate(plan['rows'],1):
        demand(isinstance(r,list) and 3<=len(r)<=5,'expected [anchor,subject,measurements,scope] or [anchor,subject,predicate,object,scope]')
        ref,left,action,*args=r
        loc=tuple(ref.split('#',1))
        demand(loc in doc,'missing original paragraph '+ref)
        s=loc[0]
        raw=doc[loc]['text']
        opts=dict(args.pop()) if args and isinstance(args[-1],dict) else {}
        mode=opts.pop('mode','direct')
        note=opts.pop('note','')
        given=opts.pop('quote',None)
        eid=opts.pop('id','e'+str(j))
        x=node(s,ref,left)
        def relation(k,pred,y,attrs):
            # Return the shortest sentence containing the terms and scope unless
            # the reader selects another exact fragment to preserve attribution.
            fields=[local[x][1],local[y][1],*attrs.values()]
            if given is None:
                spans=[z.strip() for z in re.split(r'(?<=[。！？])|(?<=[.!?])\s+(?=[A-Z])',raw) if z.strip()]
                suited=[z for z in spans if all(mentions(w,z) for w in fields)]
                demand(len(suited)<=1,'multiple matching sentences, give quote at '+ref)
                quote=suited[0] if suited else raw
            else:quote=given
            p['edges'].append([k,x,pred,y,ref,quote,mode,attrs,{'note':note}])
        if isinstance(action,dict):
            demand(not args and action and not {'metric','value'}.intersection(opts),'use one metric:value map per object')
            for i,(metric,value) in enumerate(action.items(),1):
                demand(isinstance(value,str),'keep numeric units in strings')
                k=eid+'_'+str(i)
                if metric in ('test_status','status','tested','measurement_status','evaluation_status') and re.fullmatch(
                        r'not (?:tested|evaluated|measured|assessed)|未测试|未评估|未测量',value,re.I):
                    demand(mentions(value,raw) and len(action)==1 and 'dataset' not in opts,'isolate the original negative statement')
                    mode='negated'
                    y=node(s,ref,'claim:'+value,k)
                    relation(k,'reports',y,opts)
                    continue
                y=node(s,ref,'result:'+value,k)
                relation(k,'has_value',y,{**opts,'metric':metric,'value':value})
            if mode=='direct' and 'dataset' in opts:
                d=node(s,ref,'dataset:'+opts['dataset'])
                if x!=d:relation(eid+'_set','evaluated_on',d,opts)
        else:
            demand(len(args)==1,'a predicate requires exactly one object')
            y=node(s,ref,args[0],eid if args[0].startswith(('result:','quantity:','claim:')) else None)
            relation(eid,action,y,opts)
        for item in declared[:]:
            anchor,base,alias,why=item
            owner=anchor.split('#',1)[0]
            if names[owner,base]:
                k=get(owner,base)
                p['aliases'].append([k,anchor,alias,why])
                names[owner,alias].append(k)
                declared.remove(item)
    demand(not declared,'alias requires exact local name: '+str(declared[:1]))
    joins={}
    anchors={row[0]:row[2] for row in p['nodes']}
    for k,(typ,label,s) in local.items():
        if typ not in {'method','task','concept','technique','process'}:continue
        base,short=long_name(label)
        if short and not names[s,short]:
            p['aliases'].append([k,anchors[k],short,'本篇全称后括注首字母缩写，保留局部含义'])
            names[s,short].append(k)
    for phrase,reason in plan.get('same',{}).items():
        def identity(t,kind):
            return key(long_name(t)[0] if kind in {'method','task','concept','technique','process'} else t)
        hits=[k for k,(typ,label,s) in local.items() if typ in CONCEPT and identity(label,typ)==identity(phrase,typ)]
        demand(len(hits)>=2,'shared concept missing a second definition: '+phrase)
        if key(reason) in {key(phrase),key(long_name(phrase)[0])}:
            reason='两篇以相同全称指代同一类 '+local[hits[0]][0]+'，仅对齐称谓，保留各自语境。'
        for k in hits[1:]:
            if joins.get(k)==hits[0]:continue
            p['align'].append(['merge',hits[0],k,reason])
            joins[k]=hits[0]
    for action,s,left,t,right,why in plan.get('pairs',[]):
        x,y=get(s,left),get(t,right)
        if action=='merge' and joins.get(x,x)==joins.get(y,y):continue
        p['align'].append([action,x,y,why])
        if action=='merge':joins[y]=x
    def ident(n):return joins.get(n,n)
    seen={frozenset((ident(x),ident(y))) for _,x,y,_ in p['align']}
    for x,y in combinations(local,2):
        pair=frozenset((ident(x),ident(y)))
        if len(pair)<2 or pair in seen:continue
        a,l,s=local[x]; b,r,t=local[y]
        why=''
        if key(l)==key(r) and a in INSTANCE and b in INSTANCE:
            why='实例或读数仅在本次记录有效，名字或数值相同本身不能证明对象相同。'
        if a==b=='software' and revision(l)!=revision(r):
            family=lambda v:re.sub(r'[\s_-]+v?(?:\d+\.?)+$','',key(v))
            if family(l)==family(r):why='版本标记不同，分开保留。'
        if why:
            seen.add(pair)
            p['align'].append(['separate',x,y,why])
    p.setdefault('changes',[f"按 {len(plan['rows'])} 项原文记录编制有向图，逐篇核对 {len(p['align'])} 项对齐判断。"])
    if p.get('case_adjustments'):p['changes']=p['changes']+p['case_adjustments']
    return p
