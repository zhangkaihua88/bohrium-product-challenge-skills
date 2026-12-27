"""Proof-carrying edges. Mentions and conditions are checked before cross-paper union."""
from collections import defaultdict
from itertools import combinations
import re
from corpus import flat, packed, digest

CONCEPT = set("method material task metric concept theory technique process software property phenomenon variable".split())
INSTANCE = set("sample model dataset condition result claim conclusion instrument system population researcher author study observation experiment group parameter material_instance model_instance benchmark location quantity intervention object".split())
MODES = dict(direct='explicit', interpretation='author_interpretation', cited='secondary', hypothesis='tentative',
             negated='explicit_negative', uncertain='insufficient', derived='analyst_inference')
VOCAB = set("uses applied_to evaluates evaluated_on targets compared_with outperforms improves reduces increases affects causes measured_on measures measured_by has_value reports supports contradicts derived_from part_of contains instance_of associated_with predicts produces requires tests studies describes defined_as authored_by proposes demonstrates has_property implemented_in includes enables detects observes under_condition limits".split())
WEAK = re.compile(r'\b(?:may|might|could|possibly|speculate[ds]?|hypothesi[sz]e[ds]?|prior stud(?:y|ies)|previous (?:work|studies)|not|never|no (?:significant|evidence|difference)|failed to)\b|可能|推测|未观察|没有证据|前人研究|未测|不显著',re.I)
NEG = re.compile(r'\b(?:not|never|no|without|neither|failed to|non[- ]?significant|absent|lack(?:ed|s)?)\b|并非|未|无|不显著|没有')
COMPARISON = {'outperforms','improves','reduces','increases','causes'}
def demand(b,msg):
    if not b:
        raise ValueError(msg)

def key(text):
    # Case-fold only for proposing review pairs and search, never for joining identifiers.
    return flat(text).casefold()

def pattern(phrase):
    demand(isinstance(phrase,str) and phrase.strip(),'empty text')
    return r'\s+'.join(map(re.escape,phrase.split()))

def mentions(phrase,text):
    f = pattern(phrase)
    if re.match('[a-zA-Z0-9]',phrase[0]):
        f=r'(?<![a-zA-Z0-9_])'+f
        if phrase[0].isdigit():f=r'(?<!\d\.)'+f
    if re.match('[a-zA-Z0-9]',phrase[-1]):
        f+=r'(?![a-zA-Z0-9_])'
        if phrase[-1].isdigit():f+=r'(?![.\-]\d)'
    return re.search(f,text)

def revision(name):
    m=re.search(r'(?:^|[\s_-])(?:v(?:er(?:sion)?)?\.?\s*)?(\d+(?:[.]\d+)*(?:-[a-z\d]+)?)$',name,re.I)
    if m:return m[1].lower()

def verify_assignment(left,right,relation,attrs,text,identifier,note,peers):
    """Prevent binding a real number to another arm merely because both occur in one paragraph."""
    if relation not in {'measures','reports','has_value','has_property','observes','produces'}:return
    value=attrs.get('value',right['label'] if right['type'] in ('result','quantity','observation') else '')
    if not value or not mentions(value,text):return
    if right['type'] in ('result','quantity') and attrs.get('value'):
        demand(mentions(right['label'],value) or mentions(value,right['label']),identifier+' value differs from endpoint')
    parts=re.split(r'[;；。!?！？]|\.\s+(?=[A-Z])|,\s+(?:whereas|while|but)\s+',text,flags=re.I)
    if len(parts)>1 and any(mentions(name,text) for name in left['names']):
        candidates=[p for p in parts if mentions(value,p)]
        demand(any(mentions(t,p) for t in left['names'] for p in candidates) or note,
               identifier+' subject and value occur in different clauses; verify assignment')
    metric=attrs.get('metric')
    if not note and metric and text.count(value)==1 and left['type'] in {'software','model','sample','model_instance','system','material'}:
        previous=text.split(value,1)[0]
        candidates=[(m.start(),n['id']) for n in peers if n['type']==left['type'] and n['source_id']==left['source_id']
                    for term in n['names'] if (m:=mentions(term,previous))]
        if len({k for _,k in candidates})>1:
            last=max(pos for pos,_ in candidates)
            demand(any(k==left['id'] and pos==last for pos,k in candidates),
                   identifier+' another subject precedes this reading; verify the parallel clauses')
    if metric and mentions(metric,text):
        # In a named metric/value list require the exact adjacent quantity when present.
        matches=list(re.finditer(pattern(metric)+r'\s*(?:(?:was|of|is|=|:|为)\s*)?([+\-−]?\d+(?:\.\d+)?)(?![\d.])',text,re.I))
        number=re.match(r'[+\-−]?\d+(?:\.\d+)?',value)
        if matches and number:
            demand(any(m[1]==number[0] for m in matches) or note,identifier+' metric/value mismatch')

def cite(corpus,ref,phrase,term=False):
    if isinstance(ref,(list,tuple)) and len(ref)==2:
        xy=tuple(map(str,ref))
    else:
        xy=tuple(str(ref).split('#',1))
    demand(xy in corpus,'unknown source#paragraph: '+str(ref))
    row=corpus[xy]
    text=row['text']
    if isinstance(phrase,list) and len(phrase)==2:
        a,b=phrase
        demand(isinstance(a,int) and isinstance(b,int) and 0<=a<b<=len(text),'invalid span '+str(ref))
    else:
        demand(isinstance(phrase,str) and phrase.strip(),'missing quotation at '+str(ref))
        match=mentions(phrase.strip(),text) if term else re.search(pattern(phrase),text)
        demand(match,'no literal match at '+str(ref)+': '+phrase[:80])
        a,b=match.span()
    raw=text[a:b]
    demand(0<len(raw.strip()) and len(raw)<=550,'clip long evidence at '+str(ref))
    # Exact trigger positions are retained even if context around a short entity is included.
    left,right=a,b
    if term:
        left=max(0,a-54)
        right=min(len(text),b+68)
        if len(text)<=170:
            left,right=0,len(text)
    if not term:
        demand(len(raw.strip())>=4,'relation evidence too short at '+str(ref))
    ev={'source_id':xy[0],'paragraph_id':xy[1],'quote':text[left:right],'section':row['section'],
        'start':left,'end':right,'page':None,'file':row['locations'][0]['file'],'pointer':row['locations'][0]['pointer']}
    if len(row['locations'])>1:
        ev['parallel_locations']=row['locations'][1:]
    if term:
        ev.update(mention=raw,mention_start=a,mention_end=b)
    ev['id']='ev_'+digest(packed([xy,a,b,raw,term]).encode())[:16]
    return ev

def brief(ev):
    return {k:ev[k] for k in ('source_id','paragraph_id','quote')}

def compile_graph(data,plan):
    case,sources,corpus,warnings,hashes,_=data
    evidence,local,parent,decisions,edges,conflicts,risks = {},{},{},[],{},[],[]
    demand(isinstance(plan.get('topic'),str) and plan['topic'].strip(),'state a scientific topic')
    def remember(ev):
        evidence[ev['id']]=ev
        return ev
    def node(k):
        demand(k in local,'unknown local node '+str(k))
        return local[k]
    def root(k):
        node(k)
        while parent[k]!=k:
            k=parent[k]
        return k
    def mark(k,kind,ref,text):
        demand(isinstance(k,str) and k.strip() and k not in local,'duplicate/invalid node '+str(k))
        demand(kind in CONCEPT|INSTANCE,'unknown type '+str(kind))
        ev=remember(cite(corpus,ref,text,True))
        local[k]=dict(id=k,type=kind,label=ev['mention'],source_id=ev['source_id'],names=[ev['mention']],proof=[ev['id']])
        parent[k]=k
    for args in plan.get('nodes',[]):
        mark(*args)
    for k,ref,text,why in plan.get('aliases',[]):
        n=node(k)
        ev=remember(cite(corpus,ref,text,True))
        demand(ev['source_id']==n['source_id'] and why.strip(),'alias outside local source or without reason: '+k)
        if n['type']=='software' and revision(n['label']) and revision(ev['mention']):
            demand(revision(n['label'])==revision(ev['mention']),'version mismatch on alias '+k)
        demand(ev['mention'] not in n['names'],'duplicate alias '+k)
        n['proof'].append(ev['id'])
        n['names'].append(ev['mention'])
        decisions.append(dict(decision='alias',left=k,right=ev['mention'],reason=why,evidence_ids=[n['proof'][0],ev['id']]))
    separated=set()
    for action,x,y,reason in plan.get('align',[]):
        a,b=node(x),node(y)
        demand(action in ('merge','separate','unresolved') and x!=y and reason.strip(),'invalid alignment '+x+' '+y)
        if action=='merge':
            demand(root(x)==x and root(y)==y,'merge each secondary ID once into the retained master ID')
            demand(a['type']==b['type'] and a['type'] in CONCEPT,'merge only same-type concepts: '+x+' '+y)
            if a['type']=='software':
                demand(revision(a['label'])==revision(b['label']),'different software versions: '+x+' '+y)
            if a['source_id']!=b['source_id']:
                short=lambda n:all(len(t.strip())==1 or (len(t)<=8 and t.isascii() and t.isupper()) for t in n['names'])
                demand(not (short(a) and short(b)), 'ambiguous acronym-only merge '+x+' '+y+'; supply definitions')
            parent[y]=x
        else:
            separated.add((x,y))
        decisions.append(dict(decision=action,left=x,right=y,left_label=a['label'],right_label=b['label'],reason=reason,evidence_ids=a['proof']+b['proof']))
    for x,y in sorted(separated):
        demand(root(x)!=root(y),'alignment collapses a protected pair '+x+' '+y)
    groups=defaultdict(list)
    for n in local.values():
        groups[root(n['id'])].append(n)
    nodes={}
    for k,members in groups.items():
        n=node(k)
        ids=[i for m in members for i in m['proof']]
        names=list(dict.fromkeys(s for m in members for s in m['names']))
        nodes[k]=dict(id=k,type=n['type'],label=n['label'],scope='concept' if n['type'] in CONCEPT else 'local',
                      aliases=[s for s in names if s!=n['label']],source_ids=sorted({m['source_id'] for m in members}),
                      mentions=members,evidence_ids=ids,evidence=[evidence[i] for i in ids],
                      strength='literal_mention',**brief(evidence[n['proof'][0]]))
    pairs={frozenset((root(x),root(y))) for x,y in separated}
    names=defaultdict(set)
    for n in nodes.values():
        for term in [n['label']]+n['aliases']:
            names[key(term)].add(n['id'])
    for term,ids in names.items():
        for x,y in combinations(sorted(ids),2):
            if frozenset((x,y)) not in pairs:
                pairs.add(frozenset((x,y)))
                decisions.append(dict(decision='unresolved',left=x,right=y,reason='同形词 '+term+' 未提供同一依据，保留不同编号待复核',
                                      evidence_ids=nodes[x]['evidence_ids']+nodes[y]['evidence_ids']))
                risks.append('同形词待消歧 '+x+' / '+y)
    custom=plan.get('relations',{})
    demand(isinstance(custom,dict) and all(v and isinstance(v,str) and k not in VOCAB for k,v in custom.items()),'custom predicate needs a new name and definition')
    for row in plan.get('edges',[]):
        eid,x,rel,y,ref,text,mode,attrs,*extra=row
        demand(isinstance(eid,str) and eid.strip() and eid not in edges and eid not in local,'edge id '+str(eid))
        demand(rel in VOCAB or rel in custom,'unknown predicate '+str(rel))
        demand(mode in MODES and isinstance(attrs,dict),'invalid mode or qualifiers for '+eid)
        demand(root(x)!=root(y),'self relation after merge: '+eid)
        opt=extra[0] if extra else {}
        demand(len(extra)<=1 and isinstance(opt,dict) and set(opt)<=set('also link note'.split()),'invalid evidence options '+eid)
        anchors=[remember(cite(corpus,ref,text))]+[remember(cite(corpus,r,t)) for r,t in opt.get('also',[])]
        main=anchors[0]
        s=main['source_id']
        demand(all(i['source_id']==s for i in anchors),'mixed papers on edge '+eid)
        if len(anchors)>1:
            demand(opt.get('link','').strip(),'explain local coreference or additional evidence '+eid)
        for k in (x,y):
            n=node(k)
            demand(n['source_id']==s,'use the original local endpoint at '+eid+': '+k)
            hits=lambda ev:any(mentions(name,ev['quote']) for name in n['names'])
            demand(any(map(hits,anchors)),eid+' missing endpoint '+k+'; add a local alias or evidence')
            if not hits(main):
                demand(len(anchors)>1 and opt.get('link'),eid+' explain indirect reference')
        for attr,value in attrs.items():
            demand(isinstance(value,str) and any(mentions(value,ev['quote']) for ev in anchors),eid+' qualifier not verbatim: '+attr+'='+str(value))
        verify_assignment(node(x),node(y),rel,attrs,main['quote'],eid,opt.get('note'),local.values())
        if mode=='direct':
            original=corpus[s,main['paragraph_id']]['text']
            prefix=re.split(r'[。！？!?;]|\.\s+',original[max(0,main['start']-105):main['start']])[-1]
            if WEAK.search(prefix+main['quote']):
                risks.append(eid+' 直接陈述含推测、转述或否定词，需复核')
                demand(opt.get('note','').strip(),eid+' check negation / attribution or explain with note')
            if rel in COMPARISON:
                demand(attrs.get('condition') and attrs.get('metric'),eid+' missing condition and metric')
        if mode=='negated':
            demand(NEG.search(main['quote'].lower()) or opt.get('note'),eid+' no negative cue; review')
        if mode=='derived':
            demand(opt.get('note'),eid+' explain derivation')
        if rel=='outperforms' and mode=='direct':
            demand(not re.search(r'\b(?:not|similar|comparable|failed|no difference)\b',main['quote'],re.I),eid+' doubtful superiority')
        # Active and passive voice have opposite subject order.
        ma=[m.start() for t in node(x)['names'] if (m:=mentions(t,main['quote']))]
        mb=[m.start() for t in node(y)['names'] if (m:=mentions(t,main['quote']))]
        verbs={'uses':'us','measures':'measur','outperforms':'outperform','reduces':'reduc','increases':'increas','improves':'improv','applied_to':'appli'}
        if ma and mb and rel in verbs:
            left,right=sorted((min(ma),min(mb)))
            middle=main['quote'][left:right]
            passive=re.search(r'\b'+verbs[rel]+r'ed\s+(?:\w+\s+){0,2}(?:by|using|with)\b',middle,re.I)
            if passive and min(ma)<min(mb):
                demand(opt.get('note'),eid+' apparent reversed passive direction')
            active={'uses':'uses?|used','measures':'measures?|measured','outperforms':'outperforms?|outperformed','reduces':'reduces?|reduced','increases':'increases?|increased','improves':'improves?|improved','applied_to':'applied to'}
            if not passive and min(ma)>min(mb) and re.search(r'\b(?:'+active[rel]+r')\b',middle,re.I):
                demand(opt.get('note'),eid+' apparent reversed direction; explain passive or correct')
        edges[eid]=dict(id=eid,source=root(x),target=root(y),relation=rel,local_source=x,local_target=y,
                        attributed_to=attrs.get('attributed_to','unspecified prior source' if mode=='cited' else 'analyst' if mode=='derived' else s),
                        mode=mode,strength=MODES[mode],qualifiers=attrs,note=opt.get('note',''),link=opt.get('link',''),
                        evidence_ids=[ev['id'] for ev in anchors],evidence=anchors,**brief(main))
    for kind,x,y,why in plan.get('conflicts',[]):
        demand(kind in ('conflict','different_scope','unresolved','consistent') and x!=y and x in edges and y in edges and why.strip(),'invalid contrast '+x+' / '+y)
        conflicts.append(dict(decision=kind,left=x,right=y,reason=why,evidence_ids=edges[x]['evidence_ids']+edges[y]['evidence_ids']))
    compared={frozenset((c['left'],c['right'])) for c in conflicts}
    # Numeric discordance is a review trigger, never automatically a contradiction.
    for a,b in combinations(edges.values(),2):
        u,v=a['qualifiers'],b['qualifiers']
        if (a['source'],a['relation'],a['source_id'])!=(b['source'],b['relation'],b['source_id']):
            continue
        if frozenset((a['id'],b['id'])) in compared:
            continue
        if a['relation']=='measures' and u.get('metric') and u.get('metric')==v.get('metric') and u.get('value') and v.get('value'):
            diff=[k for k in ('sample','condition','temperature','time','load','group','dataset') if k in u and k in v and u[k]!=v[k]]
            if diff:
                conflicts.append(dict(decision='different_scope',left=a['id'],right=b['id'],
                                      reason='限定原词不同，分列待判，不直接比较。'+', '.join(k+' '+u[k]+' / '+v[k] for k in diff),
                                      evidence_ids=a['evidence_ids']+b['evidence_ids']))
                continue
        if (u.get('metric') and u.get('metric')==v.get('metric') and u.get('value') and v.get('value') and u['value']!=v['value']) or (
             a['target']==b['target'] and {a['mode'],b['mode']}=={'direct','negated'}):
            risks.append('核对条件、样本和读数 '+a['id']+' / '+b['id'])
            conflicts.append(dict(decision='unresolved',left=a['id'],right=b['id'],reason='候选差异，条件或语义有待回读',evidence_ids=a['evidence_ids']+b['evidence_ids']))
    for d in decisions+conflicts:
        d['evidence']=[evidence[i] for i in d['evidence_ids']]
    coverage=[]
    for s in sources:
        k=s['source_id']
        n=sum(k in r['source_ids'] for r in nodes.values())
        m=sum(k==e['source_id'] for e in edges.values())
        coverage.append(dict(source_id=k,nodes=n,edges=m,cited_paragraphs=len({e['paragraph_id'] for e in evidence.values() if e['source_id']==k}),paragraphs=s['paragraph_count']))
        if not n or not m:
            risks.append(k+' 缺节点或关系，请补充原文证据或交代无法判断的原因')
    if len(coverage)>1 and not any(d['decision']!='alias' and node(d['left'])['source_id']!=node(d['right'])['source_id'] for d in decisions):
        if not plan.get('alignment_note'):
            risks.append('跨篇候选未记录，复核同形词及明确不可合并的对象')
    used={e[k] for e in edges.values() for k in ('source','target')}
    return dict(case_id=case['case_id'],topic=plan['topic'],sources=sources,nodes=list(nodes.values()),edges=list(edges.values()),
                evidence=list(evidence.values()),alignment=decisions,alignment_note=plan.get('alignment_note',''),conflicts=conflicts,
                custom_relations=custom,coverage=coverage,isolated_nodes=sorted(set(nodes)-used),input_sha256=hashes,
                input_warnings=warnings,review=risks,change_log=plan.get('changes',[]),uncertainty=plan.get('uncertainty',[]),
                locator='source_id + paragraph_id, Unicode code points [start,end), JSON text. page=null.')
