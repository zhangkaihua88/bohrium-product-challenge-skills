"""Expand the reader's short assertions by indexing original sentences, never generated text."""
from collections import defaultdict
from itertools import combinations
import re
import corpus
from engine import demand,mentions,CONCEPT,INSTANCE,key

def units(text):
    """Return half-open character offsets. Preserve decimals, common abbreviations and punctuation."""
    start=0
    for m in re.finditer(r'[。！？]|[!?](?=\s|$)|(?<!\bFig)(?<!\bDr)(?<!\bet al)\.(?=\s+[A-Z0-9]|$)',text):
        if text[start:m.end()].strip():yield start,m.end()
        start=m.end()
        while start<len(text) and text[start].isspace():start+=1
    if text[start:].strip():yield start,len(text)

def read_case(root,work,layout=None):
    case,sources,records,issues,hashes,orphans=corpus.inspect(root,layout)
    overview={'case':case,'papers':sources,'issues':issues,'file_names':sorted(hashes)}
    corpus.dump(work/'inventory.json',dict(overview,files_sha256=hashes,unassigned=orphans))
    print(corpus.packed(overview))
    task=root/'task.md'
    if task.exists():print(corpus.load(task))
    bydoc=defaultdict(list)
    for (s,p),r in records.items():
        for i,(a,b) in enumerate(units(r['text']),1):
            txt=corpus.flat(r['text'][a:b])
            line=f"{s}#{p}@{i}\t{r['section']}\t{txt}\n"
            bydoc[s].append(line)
    alltext=''.join(''.join(ls) for ls in bydoc.values())
    corpus.write(work/'lines.txt',alltext)
    corpus.write(work/'paragraphs.jsonl',''.join(corpus.packed(r)+'\n' for r in records.values()))
    if len(alltext)<=16000:
        print(alltext,end='')
    else:
        print('Selected lines ONLY. Read adjacent sentences and all relevant sections from lines.txt before deciding.')
        for s,ls in bydoc.items():
            cue=r'\b(?:measur\w+|using|found|demonstrate\w*|increas\w+|decreas\w+|however|not|propos\w+|compar\w+)\b|\d\s*[%°]|结果|对比|采用|未见'
            score=lambda x:bool(re.search(cue,x,re.I))+bool(re.search(r'\([A-Z]{2,}\)',x))
            keep=set(range(min(len(ls),3)))|set(range(max(len(ls)-2,0),len(ls)))
            for i in sorted(range(len(ls)),key=lambda i:-score(ls[i])):
                if sum(len(ls[j]) for j in keep)>=13000/max(1,len(bydoc)):break
                keep.add(i)
            print(''.join(ls[i] for i in sorted(keep)),end='')

def expand(data,notes):
    """Facts are [source#pid@sentence, entity, relation, entity, optional qualifiers].
    Domain interpretation, aliases outside parentheses and cross-paper identity remain explicit decisions.
    """
    corpus_rows=data[2]
    demand(not any(notes.get(k) for k in ('nodes','edges','align','aliases')),'use facts or the long form, not both')
    out=dict(notes)
    for k in ('nodes','edges','aliases','align'):out[k]=[]
    known=defaultdict(list)
    labels={}
    defs={}
    label_src={}
    def bind(s,k,label,ref,span,term=None):
        # IDs are stable under appending more papers or assertions about the same concepts.
        uid='n'+corpus.digest(corpus.packed([s,k,label,term]).encode())[:11]
        if uid not in labels:
            labels[uid]=(k,label)
            label_src[uid]=s
            out['nodes'].append([uid,k,ref,span])
            known[s,label].append(uid)
        return uid
    def alias(s,k,word,ref,span,why):
        if k not in known[s,word]:
            known[s,word].append(k)
            out['aliases'].append([k,ref,span,why])
            defs[k]=word
    def local(s,raw,ref,text,start,token):
        kind,sep,word=raw.partition(':')
        if not sep or kind not in CONCEPT|INSTANCE:
            word=raw
            kind=''
        hit=mentions(word,text)
        demand(hit,'entity not found at '+ref+': '+word)
        span=[start+hit.start(),start+hit.end()]
        ids=[i for i in known[s,word] if not kind or kind==labels[i][0]]
        if not kind:
            demand(len(ids)==1,'first mention needs type:label, ambiguous terms need full name: '+word)
            return ids[0]
        if kind in {'result','observation','quantity','claim','conclusion'}:
            return bind(s,kind,word,ref,span,token)
        demand(len(ids)<=1,'ambiguous local name '+word+'; use explicit IDs in long form')
        k=ids[0] if ids else bind(s,kind,word,ref,span)
        m=re.match(r'\s*[(（]([A-Z][A-Z0-9-]{1,11})[)）]',text[hit.end():])
        if m and kind in CONCEPT:
            abbr=m[1]
            initials=''.join(w[0] for w in re.findall(r'[A-Za-z0-9]+',word)).upper()
            if initials==abbr:
                a=start+hit.end()+m.start(1)
                alias(s,k,abbr,ref,[a,a+len(abbr)],'局部全称后括注，首字母一致')
        return k
    def locate(ref):
        head,sep,number=ref.rpartition('@')
        if not sep or not number.isdigit():head=ref;number=None
        pair=tuple(head.split('#',1))
        demand(pair in corpus_rows,'unknown anchor '+ref)
        txt=corpus_rows[pair]['text']
        if number:
            ranges=list(units(txt))
            demand(1<=int(number)<=len(ranges),'no sentence '+ref)
            a,b=ranges[int(number)-1]
        else:a,b=0,len(txt)
        return pair[0],head,txt[a:b],a
    def edge(i,x,r,y,ref,a,txt,mode,attrs,opt):
        out['edges'].append([i,x,r,y,ref,[a,a+len(txt)],mode,attrs,opt])
    pending=list(notes.get('aka',[]))
    applications=set()
    for i,row in enumerate(notes['facts'],1):
        demand(isinstance(row,list) and 4<=len(row)<=5,'fact needs [anchor, type:name, predicate, type:name, optional qualifiers]')
        anchor,src,r,dst=row[:4]
        attrs=dict(row[4]) if len(row)>4 else {}
        mode=attrs.pop('mode','direct')
        eid=attrs.pop('id','e'+str(i))
        options={k:attrs.pop(k) for k in ('note',) if k in attrs}
        s,ref,txt,a=locate(anchor)
        if 'quote' in attrs:
            q=attrs.pop('quote')
            demand(txt.count(q)==1,'use a unique exact quote at '+anchor)
            a+=txt.index(q)
            txt=q
        x=local(s,src,ref,txt,a,eid)
        y=local(s,dst,ref,txt,a,eid)
        for item in list(pending):
            alias_ref,term,alt,reason=item
            owner,parent,phrase,offset=locate(alias_ref)
            if not known[owner,term]:continue
            hit=mentions(alt,phrase)
            demand(len(known[owner,term])==1 and hit,'check local alias '+alt)
            alias(owner,known[owner,term][0],alt,parent,[offset+hit.start(),offset+hit.end()],reason)
            pending.remove(item)
        if r=='measures' and labels[y][0] in ('result','quantity','observation'):
            attrs.setdefault('value',labels[y][1])
        edge(eid,x,r,y,ref,a,txt,mode,attrs,options)
        # Explicit, local measurement roles. Do not manufacture an application from a negated claim.
        if r=='measures' and mode=='direct' and labels[x][0] in ('method','technique','instrument') and attrs.get('sample'):
            sample=local(s,'sample:'+attrs['sample'],ref,txt,a,eid)
            context={k:v for k,v in attrs.items() if k not in ('metric','value')}
            role=(x,sample,tuple(sorted(context.items())))
            if sample!=y and role not in applications:
                edge(eid+'_sample',x,'applied_to',sample,ref,a,txt,mode,context,options)
                applications.add(role)
        if r=='applied_to' and mode=='direct':
            applications.add((x,y,tuple(sorted(attrs.items()))))
    demand(not pending,'unresolved alias '+str(pending[:1]))
    joined={}
    def master(x):return joined.get(x,x)
    for phrase,reason in notes.get('same',{}).items():
        hits=[k for k,(kind,w) in labels.items() if key(phrase)==key(w) and kind in CONCEPT]
        demand(len(hits)>=2 and len({labels[h][0] for h in hits})==1,'same needs matching concept labels: '+phrase)
        for y in hits[1:]:
            out['align'].append(['merge',hits[0],y,reason])
            joined[y]=hits[0]
    for action,s,x,t,y,reason in notes.get('pairs',[]):
        demand(len(known[s,x])==len(known[t,y])==1,'check pair '+x+' / '+y)
        l,r=known[s,x][0],known[t,y][0]
        out['align'].append([action,l,r,reason])
        if action=='merge':joined[r]=l
    reviewed={frozenset((master(a),master(b))) for _,a,b,_ in out['align']}
    for a,b in combinations(labels,2):
        pair=frozenset((master(a),master(b)))
        if len(pair)<2 or pair in reviewed:continue
        x,y=labels[a],labels[b]
        why=None
        if x[1]==y[1] and x[0] in INSTANCE and y[0] in INSTANCE:
            why='独立的局部对象或测量记录；同名同值不能证明身份相同。'
        elif a in defs and defs[a]==defs.get(b) and key(x[1])!=key(y[1]):
            why='同一缩写 '+defs[a]+' 的文内展开不同，保留各自定义。'
        if why:
            out['align'].append(['separate',a,b,why])
            reviewed.add(pair)
    out.setdefault('changes',[f"依据原始段落建立 {len(out['edges'])} 条有向边。按各篇定义记录 {len(out['aliases'])} 个别名及 {len(out['align'])} 项对齐判断。"])
    return out
