"""Make a source-linked first pass with no network, model, or plan file."""
from __future__ import annotations
from pathlib import Path
from dataclasses import dataclass
from collections import Counter
import math,re

def words(s):
    return {v.lower() for v in re.findall(r'[A-Za-z][A-Za-z0-9-]{3,}|[\u4e00-\u9fff]{2,5}',s)
            if v.lower() not in ('this','that','with','from','have','more','they','than','were','only','paper','their','will','which','both','these','results','study','table','figure','slides')}

def chinese(s):
    return len(re.findall('[一-鿿]',s))>max(4,len(s)*.24)

def choose_material(docs,task):
    def rank(d):
        name=d['file']
        priority=5000*(name in task)+900*(name.endswith('.pdf'))-3000*bool(re.search(r'supplement|appendix|rubric|guideline|readme|instructions|checklist',name,re.I))
        return priority+min(len(d['lines']),2500)+min(50,len(d['exhibits']))*30
    available=[k for k,d in docs.items() if d['lines']]
    if not available: raise FileNotFoundError('No readable source text')
    key=max(available,key=lambda k:rank(docs[k]))
    return key,docs[key]

def constraints(case,task,prior):
    """Extract literal constraints, never infer case facts from the subject tag."""
    pools=[case]+[case[k] for k in ('constraints','requirements','presentation','brief','presentation_constraints','task') if isinstance(case.get(k),dict)]
    def get(*names):
        return next((d[n] for d in pools for n in names if d.get(n) is not None),None)
    def num(*names):
        x=get(*names)
        return round(float(x)) if x is not None and re.fullmatch(r'\d+(\.\d+)?',str(x)) else None
    count=num('slide_count','num_slides','exact_slides','target_slides','slides_required','pages')
    cap=num('max_slides','slide_limit','max_pages')
    sec=num('duration_seconds','time_seconds','talk_seconds','total_seconds')
    mins=num('duration_minutes','talk_minutes','time_minutes')
    if not sec and mins: sec=mins*60
    limit=num('max_seconds','time_limit_seconds')
    for m in re.finditer(r'(?<![\d.])(\d+)\s*[- ]?\s*(slides?\b|页|张幻灯片|min(?:utes?)?\b|seconds?\b|[分秒]钟?)',task,re.I):
        n,unit=int(m[1]),m[2].lower()
        maximum=re.search(r'(?:at most|no more than|up to|limit of|不超过|至多|最多)\s*$',task[max(0,m.start()-18):m.start()],re.I)
        if unit.startswith('slide') or unit in ('页','张幻灯片'):
            if not (count or cap) and maximum:cap=n
            elif not (count or cap): count=n
        elif not (sec or limit):
            t=n*(60 if unit.startswith(('min','分')) else 1)
            if maximum:limit=t
            else:sec=t
    audience=get('audience','target_audience','listeners')
    if not audience:
        m=re.search(r'(?:audience|受众|听众)\s*[：:]\s*([^\n。.;；]{2,90})',task,re.I)
        if m: audience=m[1].strip()
    if count is not None and (count<1 or count>100): raise ValueError('Check slide_count in case')
    size=count or min(cap or 9,prior or max(3,round((sec or limit or 180)/38)))
    return {k:v for k,v in dict(slide_count=count,max_slides=cap,duration_seconds=sec,max_seconds=limit,audience=audience).items() if v is not None},size

def template(root,case,task):
    paths=[p for p in root.rglob('*') if p.suffix.lower() in ('.potx','.pptx') and p.is_file() and not p.is_symlink()]
    if not paths: raise FileNotFoundError('No PPTX or POTX. Provide a verified master.')
    def mention(key):
        for pool in (case,case.get('constraints',{}),case.get('files',{}),case.get('materials',{})):
            if isinstance(pool,dict) and isinstance(pool.get(key),str):return pool[key].replace('\\','/')
        return ''
    for k in ['template','template_path','template_pptx','pptx_template','master_template','starting_deck','source_deck']:
        wanted=mention(k)
        hits=[p for p in paths if wanted and (wanted.endswith('/'+p.name) or wanted==p.name)]
        if len(hits)==1:return hits[0]
    for candidates in ([p for p in paths if p.name in task],[p for p in paths if re.search(r'template|master|模板|母版',p.name,re.I)],paths):
        if len(candidates)==1:return candidates[0]
    raise ValueError('Multiple templates. Set template in work/plan.json.')

@dataclass
class Passage:
    text:str
    ref:str
    index:int
    section:str=''

def collect(key,doc):
    records=doc['lines']
    skip={i for e in doc['exhibits'].values() for i in range(e['start'],e['end']+1)}
    start=next((i for i,(_,_,s) in enumerate(records[:32],1) if s.lower() in ('abstract','摘要')),0)
    preferred=next((i for i,(_,_,s) in enumerate(records[:10],1) if len(s)>=7 and '@' not in s and not re.search(r'^arxiv|^published |^preprint|^proceedings|^under review|^accepted |^submitted |^journal of|^copyright',s,re.I)),1)
    title=records[preferred-1][2].strip('#* ')
    if len(title)>122 or title.endswith(('。','.','?','？')):title=Path(doc['file']).stem
    heading=Passage(title,f'{key}:{preferred}',preferred)
    pending=[]; section=''
    for i,(pg,ln,raw) in enumerate(records,1):
        text=raw.strip('#* ')
        if i<=start or (i==preferred and text==title):continue
        if re.fullmatch(r'(?:\d+\.?\s+)?(?:References|Bibliography|参考文献|Acknowledg[e]?ments)',text,re.I):
            section='end';pending=[];continue
        if re.fullmatch(r'(?:Appendix|附录)\s*.*',text) and len(text)<50:section='appendix'
        if section=='end': continue
        if i in skip or '@' in text or '|' in text or '�' in text or len(text)<2: pending=[];continue
        if len(text)<70 and (raw.startswith('#') or re.match(r'^(?:\d+\.)+\d*\s+[A-Z][a-z]|^(?:Introduction|Methods?|Approach|Discussion|Conclusions?|Results|Limitations?|Summary|背景|方法|结论|讨论)$',text,re.I)):
            section=text;pending=[];continue
        if re.fullmatch(r'[-0-9.() %±+,:]+',text) or re.match(r'^\[\d+\]\s+[A-Z]\.',text):
            pending=[];continue
        if pending and (records[i-2][0]!=pg or i-pending[0][0]>10):pending=[]
        if pending and doc.get('boxes'):
            a,b=doc['boxes'][i-2:i]
            if b[1]<a[1] or b[1]-a[3]>16 or min(a[2],b[2])<=max(a[0],b[0]):pending=[]
        text=re.sub(r'^(?:Question|Method|Results?|Limitations?|Limits|Conclusion|Discussion|Background|方法|局限|结论|背景|结果)[.:：。]\s*','',text,flags=re.I)
        text=re.sub(r'\b(Fig|Eq|Tab|e\.g|i\.e)\.',r'\1~',text)
        for fragment in re.split(r'(?<=[。！？])|(?<=[.!?])\s+(?=[A-Z“])',text):
            if not fragment:continue
            pending.append((i,fragment.replace('~','.')))
            if not re.search(r'[.?!。！？]$',fragment):continue
            begin=pending[0][0]
            line=' '.join(t for _,t in pending)
            pending=[]
            line=re.sub(r'([a-z])-\s+([a-z])',r'\1\2',line)
            line=re.sub(r'(?<=[一-鿿]) (?=[一-鿿])','',line)
            if not 11<=len(line)<=300 or not re.search(r'^[A-Z一-鿿]',line):continue
            if re.search(r'[𝑀-𝟿ΘΩ∑∫]|\b\d+\s*[A-Z][a-z]+\d+\b|\b\d+[A-Z][a-z]+\b',line): continue
            if len(words(line))<2 or re.search(r'https?://|copyright|arXiv|et al\.|^\w{1,2}\.\s+[A-Z]\.',line,re.I):continue
            yield Passage(line,f'{key}:{begin}'+(f'-{i}' if i!=begin else ''),begin,section)
    yield heading

KINDS={
'question':r'\b(?:we ask|ask(?:ed)? whether|our goal|problem|challeng\w*|difficult|limitation of|whether|expensive|bottleneck|require\w*)\b|问题|能否|挑战|是否|难以',
'method':r'\b(?:we (?:introduce|propose|apply|use|test|replay|compare|measure|present|train|run|evaluate|record)\w*|measured|replayed|architecture|method|designed|randomly|implemented|trained|parameterized)\b|本文|采用|使用|方法|设计|测量',
'result':r'\b(?:reduced|increased|decreased|outperform\w*|achieve\w*|faster|improv\w*|lower|higher|worse|find that|results show|resulted|gain\w*|compared to|accuracy)\b|提高|降低|高于|低于|增加|减少|结果|发现|达到|下降',
'limit':r'\b(?:open problems?|not be transferrable|not necessarily|limited to|trade off|tradeoff|limitations?|untested|not (?:tested|evaluated|available|guaranteed)|unavailable|cannot|did not|may not|only one|worse|no (?:data|individual|control)|unclear|unknown|future work|not saved|lack\w*)\b|局限|未知|未测|没有|不能|尚未|无法|仍需|未能',
'closing':r'\b(?:recommend\w*|conclude\w*|suggest\w*|our findings|should|need\w*|in summary|therefore|future (?:work|research)|next step)\b|建议|结论|需要|因此|后续',
'rule':r'\b(?:must|requires? no|is required|threshold|at least|cannot exceed|operating rule|only if)\b|必须|要求|不得|阈值',
'context':r'\b(?:simulation\w*|earlier|in practice|previous|traditional|expected|predict\w*|existing|motivation)\b|以往|已有|模拟|预测|传统'}
def select(pool,kind,topic,exclude=(),near=None,strict=False,maximum=210):
    def score(x):
        t=x.text
        cue=bool(re.search(KINDS[kind],t,re.I))
        if not cue and strict:return -100
        s=8*cue+min(6,1.6*len(words(t)&topic))
        if near is not None:s+=6/(1+abs(x.index-near)/12)
        if kind in ('method','question','context'):s+=2.8/(1+x.index/28)
        if kind in ('limit','closing'):s+=2*bool(re.search('discussion|conclusion|limitation|讨论|结论',x.section,re.I))
        if kind=='closing':
            if re.search(r'\brecommend|we conclude|建议|结论',t,re.I):s+=8
            if re.search(r'\bask\w* whether|^Should|[?？]$',t,re.I):s-=10
        if kind=='limit' and re.search(r'\b(open problems?|not be|overfitting|limited to|trade.off|trade off|is unclear|depends on)\b',t,re.I):s+=4
        if kind=='limit' and re.search(r'\b(only one|unavailable|not (?:tested|saved)|untested|cannot|unknown|no control)\b',t,re.I):s+=4
        if kind=='result' and re.search(r'\b(but|whereas|while|however)\b|但|而',t,re.I):s+=3
        if kind=='method' and re.search(r'\bwe (?:propos|introduc|replay|measur|compar|test)\w*|本文|采用',t,re.I):s+=3
        if re.match(r'^(This |These |It |They |Also |In Fig|As shown|When |First,|For example|We refer)',t):s-=3
        if re.search(r'\[[\d, ]+\]',t):s-=2
        s-=max(0,len(t)-115)/38
        return s
    options=[p for p in pool if p.text not in exclude and len(p.text)<=maximum]
    best=max(options,key=score,default=None)
    return best if best and score(best)>-50 else None

def pick_tables(doc,query,topic):
    requested={m[1] for m in re.finditer(r'(?:\btable|表)\s*(\d+)\b',query,re.I)}
    def rank(pair):
        name,e=pair
        rows=e['table']; n=len(rows)-1
        head=' '.join(rows[0]);text=e['caption']+' '+head
        cue=words(text)
        return (40*(e['label'][1:] in requested)+min(10,4*len(words(e['caption'])&words(query)))+min(6,2*len(cue&topic))
                +4*(2<=n<=5)+2*bool(re.search(r'error|accuracy|result|performance|time|comparison|measure|%|差|时间|结果',text,re.I))
                -3*(len(rows[0])>4)-1*(n>8)-.005*e['start'])
    eligible=[(key,e) for key,e in doc['exhibits'].items() if e.get('table') and not e.get('ambiguous')
              and len(e['table'][0])<=6 and max(map(len,e['table'][0]))<=45
              and all(len(str(cell))<65 for row in e['table'][1:] for cell in row)]
    return sorted(eligible,key=rank,reverse=True)

def rows_to_show(matrix,query):
    if len(matrix)<=6:return list(range(1,len(matrix)))
    order=list(range(1,len(matrix)))
    scores=[(len(words(' '.join(r))&words(query)),i) for i,r in enumerate(matrix[1:],1)]
    deliberate=[i for s,i in sorted(scores,reverse=True) if s]
    if len(order)==6:return order
    return sorted(list(dict.fromkeys([1,order[-1],*deliberate,*reversed(order)]))[:4])

def valued(rows):
    """Return the exceptional row only for comparable, scalar measurements."""
    if len(rows[0])!=3:return None
    def units(h):return re.findall(r'[(（]([^()（）]*)[)）]',h)
    if units(rows[0][1])!=units(rows[0][2]):return None
    signs=[]
    for row in rows[1:]:
        vals=[str(x).strip().replace('−','-') for x in row[1:]]
        if not all(re.fullmatch(r'[+-]?\d+(?:\.\d+)?%?',x) for x in vals):return None
        if vals[0].endswith('%')!=vals[1].endswith('%'):return None
        x,y=[float(n.rstrip('%')) for n in vals]
        signs.append((y>x)-(y<x))
    if min(signs)<0<max(signs):
        counts=Counter(signs)
        return min((i+1 for i,v in enumerate(signs) if v),key=lambda i:(counts[signs[i-1]],-i))
    return None

def clean_label(s):
    s=re.sub(r'^(?:Table|Fig\.?|Figure|表|图)\s*S?\d+[a-z]?[.、:：\s]*','',s.strip(),flags=re.I)
    return re.split(r'(?<=[A-Za-z)])\.\s|[。；;]',s)[0].strip().rstrip('.')

def story(case,task,docs,prior=0):
    key,doc=choose_material(docs,task)
    props,n=constraints(case,task,prior)
    pool=list(collect(key,doc));heading=pool.pop()
    zh=chinese(' '.join(x.text for x in pool[:12]) or heading.text)
    def t(a,b):return b if zh else a
    short=14 if zh else 33
    bodymax=75 if zh else 144
    if heading.text.upper()==heading.text and len(doc['lines'])>heading.index and re.search(r'\b(WITH|FOR|AND|OF|IN|THE)$',heading.text):
        continuation=doc['lines'][heading.index][2]
        if continuation.isupper():heading.text+=' '+continuation;heading.ref=key+':'+str(heading.index)+'-'+str(heading.index+1)
    subject=words(heading.text+' '+task)
    long=len(doc['lines'])>110
    if long and len(doc['lines'])>50 and doc['lines'][1][2].lower().startswith(('for ','with ','applications')):
        heading.text+=' '+doc['lines'][1][2]
        heading.ref=key+':1-2'
    tables=pick_tables(doc,task,subject)
    title=heading.text
    if len(title)>short and ':' in title:title=title.split(':')[0]
    if len(title)>short:
        parts=re.split(r'\s+(?=for |with |using |on |via )',title,1,flags=re.I)
        if 7<=len(parts[0])<=short:title=parts[0]
    if len(title)>short:title=t('The research question','研究问题')
    used=set()
    def find(kind,**kw):
        return select(pool,kind,subject,**kw)
    def taken(*entries):
        return {e.text for e in entries if e}
    def add(title,items,main,spoken,**kw):
        evidence=[e.ref if isinstance(e,Passage) else e for e in items if e]
        if not evidence:evidence=[heading.ref]
        body=[main] if isinstance(main,str) else main
        body=list(dict.fromkeys(a for a in body if a and a!=title))
        # Keep long secondary citations in individually inspectable spans.
        refs=[]
        for ref in dict.fromkeys(evidence):
            hit=re.fullmatch(r'(D\d+):(\d+)-(\d+)',ref)
            if hit and int(hit[3])-int(hit[2])>14:
                refs.extend(f'{hit[1]}:{j}-{min(j+12,int(hit[3]))}' for j in range(int(hit[2]),int(hit[3])+1,13))
            else:refs.append(ref)
        refs=' '.join(refs)
        if not body and not re.search(r'D\d+(?:F|T|DATA)',refs):
            body=[heading.text if heading.text!=title else t('Scope of the comparison','比较范围')]
        if not spoken or len(spoken)<10:spoken=t('Which observations support that interpretation?','哪一组观察能够支持这个解释？')
        slides.append(dict(title=title,refs=refs,body=body,notes=spoken,**kw))
        used.update(taken(*(e for e in items if isinstance(e,Passage))))
    question=find('question',strict=True,maximum=bodymax)
    method=find('method',strict=True,maximum=bodymax,exclude=taken(question))
    context=find('context',strict=True,maximum=bodymax,exclude=taken(question,method))
    decision=find('closing',strict=True,maximum=bodymax,exclude=taken(question,method))
    rule=find('rule',strict=True,maximum=bodymax,exclude=taken(decision))
    limitation=find('limit',strict=True,maximum=bodymax,exclude=taken(rule,decision))
    result=find('result',strict=True,maximum=bodymax,exclude=taken(context,method,decision,rule,limitation))
    if long:
        early=[p for p in pool if p.index<125]
        question=select(early[:8],'question',subject,strict=True,maximum=bodymax) or (early[0] if early else question)
        method=select(early,'method',subject,exclude=taken(question),maximum=bodymax) or method
        context=select(early[:15],'context',subject,exclude=taken(question,method),strict=True,maximum=bodymax)
        if context and context.index>50:context=None
        rule=None
        decision=select([p for p in pool if re.search(r'\bwe (recommend|conclude that)|\bwe suggest that|本文建议',p.text,re.I)],'closing',subject,maximum=bodymax)
        result=select(early[:12],'result',subject,exclude=taken(method,question),strict=True,maximum=bodymax) or method
        if limitation and re.search(r'^(it|the proof|this|these)\b|unknown or',limitation.text,re.I):
            limitation=select(early,'limit',subject,strict=True,maximum=bodymax)
    labelled_limits=[]; method_details=[]
    if not long:
        # Preserve conditions and qualifications across sentences in reports.
        for p in pool:
            raw=doc['lines'][p.index-1][-1]
            if re.match(r'^(?:limits?|limitations?|caveats?|局限|限制)[.:：。]',raw,re.I):
                labelled_limits.append(p)
            if re.match(r'^(?:methods?|protocol|conditions?|方法|实验条件)[.:：。]',raw,re.I) and p!=method and re.search(r'\d',p.text):
                method_details.append(p)
        if not question:question=next((p for p in pool if p.text.endswith(('?','？')) and len(p.text)<=bodymax),None)
        if labelled_limits and not limitation:limitation=labelled_limits[0]
        if question and title==t('The research question','研究问题'):
            focus_title=heading.text.split(' of ')[0]
            if 10<=len(focus_title)<=short:title=focus_title
    slides=[];problems=[]
    if len(docs)>1:problems.append('Check additional materials and add cross-document references before delivery.')
    if re.search(r'(?:中文|in Chinese)',task,re.I) and not zh or re.search(r'(?:英文|in English)',task,re.I) and zh:
        problems.append('Source language differs from requested presentation language. Rewrite prose while preserving evidence.')
    if not props.get('duration_seconds') and not props.get('max_seconds'):problems.append('No duration found. Check task and rehearsal time.')
    if n>=3 or (n==2 and not tables):
        main=question or method or result or heading
        lead=main.text
        if title!=heading.text and len(heading.text)<=bodymax and (not question or title==t('The research question','研究问题')):lead=heading.text
        lead=re.sub(r'^(?:We|The authors) ask(?:ed)? whether (.+?) should (.+)\.$',lambda m:'Should '+m[1]+' '+m[2]+'?',lead)
        oral=[e for e in (context,method if n==3 else question) if e and e.text!=lead]
        if long and (main.text.startswith(('These ','It ','This ')) or len(lead)>102):
            lead=heading.text if len(heading.text)<=105 else title
        if long:
            question_text=re.search(r'(?:^|[.。]\s*)([^.。\n?？]{2,60}(?:\.\d+)?[^.。\n?？]{0,44}[?？])',task)
            if question_text and chinese(question_text[1])==zh and len(question_text[1])<100:
                numbers=re.findall(r'\d+(?:\.\d+)?',question_text[1])
                if all(a in heading.text+main.text for a in numbers):lead=question_text[1].strip()
            if not oral:oral=[q for q in (question,method) if q and q.text!=lead][:1]
        if method_details:oral.extend(method_details[:1])
        if not oral and pool:
            x=find('method',exclude={lead},maximum=bodymax)
            if x:oral.append(x)
        transition=t('What did the authors actually compare?','作者具体比较了哪些条件？')
        if n==3:transition=t('Now look at how the measurements vary across conditions.','现在看不同条件下的测量值。')
        add(title,[heading,main,*oral],lead,' '.join([e.text for e in oral]+[transition]),cover=True)
    exhibit_count=min(len(tables),max(1,n-3),max(0,n-len(slides)-(1 if n>=2 else 0)))
    images=[(k,e) for k,e in doc['exhibits'].items() if e.get('crop') and not e.get('ambiguous')]
    named=[(k,e) for k,e in images if re.search(r'(?:\bfig(?:ure)?\.?|图)\s*'+re.escape(e['label'][1:])+r'(?!\d)',task,re.I)]
    requested_count=sum(bool(re.search(r'(?:\btable|表)\s*'+re.escape(e['label'][1:])+r'(?!\d)',task,re.I)) for _,e in tables)
    if named and n>=4:exhibit_count=min(exhibit_count,max(0,n-2-len(named)),max(requested_count,1))
    # Never substitute a different panel for an explicit request. If row
    # boundaries are visible but columns are ambiguous, retain the original.
    named_tables=[]
    for m in re.finditer(r'(?:\btable|表)\s*(\d+)',task,re.I):
        ident=key+'T'+m[1]
        if ident in [k for k,_ in named_tables]: continue
        source=doc['exhibits'].get(ident)
        if not source:
            problems.append('Missing requested '+ident)
            continue
        if any(ident==k for k,_ in tables):
            named_tables.append((ident,source)); continue
        if not source.get('ambiguous') and source.get('grid_lines') and doc.get('boxes'):
            a,b=source['grid_lines']
            positions=[i for i,(p,l,_) in enumerate(doc['lines']) if p==source['page'] and a<=l<=b]
            if positions:
                rects=[doc['boxes'][i] for i in positions]
                box=[max(0,min(x[j] for x in rects)-2) for j in (0,1)]+[max(x[j] for x in rects)+2 for j in (2,3)]
                named_tables.append((ident,dict(source,source_crop=box,grid_ref=f'{key}:{min(positions)+1}-{max(positions)+1}')))
        problems.append('Verify '+ident+' and transcribe original cells for an editable table.')
    selected=named_tables[:max(0,n-len(slides)-1)] if named_tables else ([] if re.search(r'(?:\btable|表)\s*\d+',task,re.I) else tables[:exhibit_count])
    if not named_tables and len(selected)>1 and len(words(task))>0 and requested_count<2:
        # Prefer coverage of different named experimental settings.
        first=tables[0]
        covered=words(first[1]['caption'])&words(task)
        for pair in tables[1:]:
            if (words(pair[1]['caption'])&words(task))-covered:
                selected[1]=pair;break
    if len(selected)>1:selected.sort(key=lambda x:x[1]['start'])
    extra=max(0,n-len(slides)-len(selected)-1)
    for i in range(extra):
        kind='method' if i==0 else 'result'
        x=(method if i==0 else result) or find(kind,exclude=used,maximum=bodymax)
        if x and x.text in used and i!=0:
            candidates_=[p for p in pool if p.index<=130 or not long]
            x=select(candidates_,kind,subject,exclude=used,maximum=bodymax,near=x.index) or x
        if not x:x=limitation or heading
        y=select([q for q in pool if abs(q.index-x.index)<28],kind,subject,exclude=used|{x.text},maximum=bodymax,near=x.index)
        if not y:y=method or rule or question
        if long and i==0 and tables:
            row_words=words(' '.join(' '.join(r) for r in tables[0][1]['table'][1:]))
            related=[q for q in pool if 0<tables[0][1]['start']-q.index<95 and words(q.text)&row_words
                     and re.search(r'\b(by|uses?|adds?|include\w*|when|requires?|compared|instead|different|defined?)\b',q.text,re.I)
                     and not re.match(r'^(This|These|It|They) ',q.text)]
            y=select(related,'method',subject,near=tables[0][1]['start'],maximum=bodymax) or y
        name=t('How the method works','方法如何起作用') if i==0 else t('What changed','观察到的变化')
        if len(x.text)<=short:name=x.text.rstrip('.。')
        candidates=[(k,e) for k,e in images if (k,e) not in named and abs(e['start']-x.index)<145 and
                    (i>0 or re.search(r'architecture|diagram|block|overview|pipeline|schematic|model|结构|示意',e['caption'],re.I))]
        if named and i>=extra-len(named):
            candidates=[named.pop(0)]
        if candidates and len(x.text)<=bodymax:
            k,e=min(candidates,key=lambda pair:abs(pair[1]['start']-x.index))
            images.remove((k,e))
            anchor=find('method',near=e['start'],maximum=bodymax,exclude={x.text})
            if anchor and abs(anchor.index-e['start'])>36:anchor=None
            label=clean_label(e['caption'])
            visual=label if label and len(label)<bodymax*.8 else x.text
            note=x.text+' '+(anchor.text if anchor else t('Trace the connections shown in this figure.','请沿图中的路径看各部分如何连接。'))
            add(name,[k,x,anchor],visual,note)
        else:
            note=(y.text+' ' if y else '')+t('Which comparison would test this claim?','可以用哪一组对照检验这点？')
            add(name,[x,y],x.text,note)
        used.update(taken(x,y))
    table_lead=None; contrast=None
    for name,e in selected:
        if 'source_crop' in e:
            tag=t('Table ','表 ')+e['label'][1:]
            panel=clean_label(e['caption'])
            if len(panel)>bodymax:panel=tag
            add(tag+t(' · Original evidence',' · 原文证据'),[e['ref'],e['grid_ref']],panel,
                t('Compare the reported quantities column by column. Check their units and the testing conditions before drawing a conclusion.','请逐列比较原文的测量值，确认单位和测试条件是否一致。'),
                figure=dict(file=doc['file'],page=e['page'],crop=e['source_crop'],alt=e['caption']),side=False,cover=False)
            continue
        raw=e['table']
        idx=rows_to_show(raw,task)
        rows=[raw[0]]+[raw[k] for k in idx]
        focus=valued(rows)
        caption=clean_label(e['caption'])
        tag=('Table ' if not zh else '表 ')+e['label'][1:] if e['label']!='DATA' else t('Measurements','测量结果')
        near=find('result',near=e['start'],exclude=taken(decision,rule,method,context),strict=True,maximum=bodymax)
        if near and len(tables)>1 and (abs(near.index-e['start'])>20 or
            (not (words(near.text)&words(e['caption'])) and not re.search(r'\bTable\s+'+e['label'][1:]+r'\b',near.text,re.I))):near=None
        if near and near.text in used:near=None
        chart_title=caption if len(caption)<=short else tag+t(' · Comparison',' · 结果比较')
        message=caption if caption!=chart_title and len(caption)<bodymax*.74 else ''
        opts={}
        # An empty group label is not interchangeable with a measurement.
        # Prefer the largest internally complete group in a long, split table.
        if len(raw)>6 and any(not all(r) for r in raw[1:]):
            complete=[i for i,r in enumerate(raw[1:],1) if all(r)]
            if len(complete)>=2:
                idx=complete[-4:]; rows=[raw[0]]+[raw[i] for i in idx]
        if len(rows)<len(raw):opts['rows']=idx
        if focus:
            opts['focus']=focus
            r=rows[focus]
            units=re.findall(r'[(（]([^()（）]+)[)）]',rows[0][2])
            suffix=(' '+units[0]) if units and len(units[0])<7 and units[0] not in r[2] else ''
            msg=f'{r[0]}    {r[1]}  →  {r[2]}{suffix}'
            if len(msg)<short:chart_title=msg
            message=caption if len(caption)<bodymax*.8 else message
        for row in rows[1:]:
            if any(v=='' for v in row):
                problems.append('Empty cells or grouped headers in '+name+'. Verify the original table.')
                break
        if not message and near and len(near.text)<bodymax*.72:message=near.text
        if not message and len(caption)>bodymax*.74:
            phrase=re.split(r'[,，;；]|\s+(?:when |compared |using |starting |showing |which |with )',caption)[0].strip()
            if 9<len(phrase)<bodymax*.7:message=phrase
        phrases=[]
        if len(rows[0])<=4 and all(rows[0][1:]):
            row=rows[focus or 1]
            detail=', '.join(h+' '+str(v) for h,v in zip(rows[0][1:],row[1:]) if v)
            if len(detail)<110 and row[0]:
                phrases.append(t('Read across the row for ','请横向比较 ')+row[0]+t('. The entries are ','。各列依次为 ')+detail+t('.','。'))
        if len(rows)>2 and not focus and rows[0][1]:
            first,last=rows[1],rows[-1]
            if first[0]==last[0] and len(first)>=3 and rows[0][-1]:
                a,b=rows[-2],rows[-1]
                if rows[0][1] and a[1]!=b[1] and all(r[1] and r[-1] for r in (a,b)):
                    contrast=(e['ref'],rows[0][-1],a[0],rows[0][1],a[1],a[-1],b[1],b[-1])
                phrases=[t('Look at the final column, ','请看最后一列 ')+rows[0][-1]+'. '
                         +a[0]+' ('+rows[0][1]+' '+a[1]+') '+a[-1]+'. '+b[0]+' ('+rows[0][1]+' '+b[1]+') '+b[-1]+'.']
            elif len(rows[0])==3 and rows[0][2] and first[0]!=last[0]:
                phrases.append(t('For ','对照 ')+last[0]+', '+rows[0][1]+' '+last[1]+', '+rows[0][2]+' '+last[2]+'.')
            elif first[0]!=last[0] and (len(rows[0])<4 or not all(str(h).isnumeric() for h in rows[0][1:])):
                phrases.append(t('Compare that with ','请对照 ')+last[0]+t(', where the value for ','，其 ')+rows[0][1]+t(' is ',' 为 ')+last[1]+t('.','。'))
        elif len(rows)==3 and not focus and rows[0][1]:
            last=rows[-1]
            detail=', '.join(h+' '+str(v) for h,v in zip(rows[0][1:],last[1:]) if v)
            if len(detail)<92:phrases.append(t('For ','对照 ')+last[0]+', '+detail+'.')
        if near and near.text!=message and (not long or len(phrases)<2):phrases.append(near.text)
        if re.search(r'\b(mean|average)\b',e['caption'],re.I) and '±' in e['caption']:
            phrases.append(e['caption'].split('. ')[-1])
        if len(rows)>4 and all(str(h).isnumeric() for h in rows[0][1:]):
            labels=[r[0] for r in rows[1:]]
            for a,b in reversed(list(zip(rows[1:-1],rows[2:]))):
                if a[0].split()[-1:]==b[0].split()[-1:] and a[0]!=b[0]:
                    phrases=[t('Compare the same column in the final pair of rows. ','请对照末两行的同一列。')+
                            rows[0][1]+' — '+a[0]+' '+a[1]+', '+b[0]+' '+b[1]+'. '+
                            rows[0][-1]+' — '+a[-1]+', '+b[-1]+'.']
                    break
        if long and len(rows)>2:
            # Only rank a printed accuracy column with fully comparable numbers.
            for j,h in enumerate(rows[0][1:],1):
                values=[str(r[j]) for r in rows[1:]]
                if not re.search(r'\baccuracy\b|准确率',h,re.I) or not all(re.fullmatch(r'\d+(?:\.\d+)?%',v) for v in values):continue
                vals=[float(v[:-1]) for v in values]
                if vals.count(max(vals))!=1:continue
                ix=1+vals.index(max(vals))
                label=rows[ix][0]
                if not label or len(label)>42:continue
                opts['focus']=ix
                best=label+'   '+str(rows[ix][j])
                if len(best)<=short+1:chart_title=best
                detail=t('The highest ','这里最高的 ')+h+t(' in these rows is ',' 是 ')+str(rows[ix][j])+t(' for ','，对应 ')+label+'.'
                other=', '.join(h0+' '+str(v) for k,(h0,v) in enumerate(zip(rows[0],rows[ix])) if k not in (0,j) and h0 and v)
                if len(other)>100:other=''
                phrases=[detail,t('Check the other measurements for the same model. ','再核对同一模型的其他读数。')+other+'.']
                table_lead=(name,e['ref'],detail,other)
                break
        if not phrases:phrases.append(t('Compare the columns under the same conditions. Pay attention to the units and how the authors measured the outcome.','请在同一条件下横向比较各列，注意量纲和作者定义的评价方式。'))
        extra_ref=method if len(tables)==1 else None
        if extra_ref and not near and n<3:phrases.insert(0,extra_ref.text)
        add(chart_title,[name,near,extra_ref],message,' '.join(phrases),cover=False,**opts)
        used.update(taken(near))
    if len(slides)<n:
        end=decision or result or limitation or question or heading
        stop=find('limit',exclude=taken(end,limitation,rule),strict=True,maximum=bodymax)
        heading_text=end.text.rstrip('.。') if len(end.text)<=short+6 else t('What the evidence supports','证据支持的结论')
        main=[end.text] if heading_text!=end.text.rstrip('.。') else []
        directive=re.match(r'^(?:We recommend|The authors recommend) (keeping|using|testing|retaining|avoiding|choosing|leaving|switching|repeating) (.*)\.$',end.text,re.I)
        if directive:
            verb={'using':'Use','choosing':'Choose','leaving':'Leave'}.get(directive[1],directive[1][:-3].capitalize())
            recommendation=verb+' '+directive[2]
            if len(recommendation)<=short+5:
                heading_text=recommendation;main=[]
        if rule and rule!=end:main.append(rule.text)
        if limitation and limitation!=end:main.append(limitation.text)
        if len(main)>2:main=main[:2]
        if long:stop=None
        extra_note=None if long else find('closing',strict=True,exclude=taken(end,rule,limitation,stop,question),maximum=bodymax)
        narrative=[]
        for x in [extra_note,stop,rule,limitation,result]:
            if x and x.text not in main and x!=end and x.text not in narrative:
                narrative.append(x.text)
                if len(narrative)==2:break
        if labelled_limits:
            linked=[x.text for x in labelled_limits if x.text not in main]
            if linked:narrative=list(dict.fromkeys(linked+narrative))[:3]
        if not narrative:narrative.append(t('How far does this evidence extend? Repeat the comparison under other conditions before generalizing.','换一组条件，这个判断还成立吗？推广结论前还需要更多独立比较。'))
        if end==decision and len(narrative)==1:narrative.append(t('That is the boundary of this recommendation.','建议的范围限于这些条件。'))
        if long and contrast and requested_count and not decision:
            citation,metric,label,condition,a,va,b,vb=contrast
            title_text=t('Check the final two settings','比较最后两项配置')
            notes=t('These entries describe the reported experiment. They do not establish how performance changes on other data. Compare the alternatives on an independent set before selecting one.','这里比较的是已报告的实验条件。推及其他数据前，还需要在独立样本上检验。')
            add(title_text,[citation],[label+' · '+metric,condition+' '+a+'    '+va,condition+' '+b+'    '+vb],notes,cover=False)
        elif long and table_lead and requested_count and not decision:
            _,citation,winner,companion=table_lead
            summary=t('This comparison covers only the reported configurations. Check the target workload and hardware before deployment.','这项对照限于报告中的配置。部署前还须在目标设备上实测。')
            add(t('Which option merits a trial?','哪种方案值得试用？'),[citation],[winner,companion] if companion else winner,summary,cover=False)
        else:
            add(heading_text,[end,rule,limitation,stop,result,extra_note,*labelled_limits],main,' '.join(narrative),cover=False)
    if not selected and n>=2 and 'table' in task.lower():problems.append('No unambiguous native table chosen. Check the original caption and cells.')
    if len(pool)<2:problems.append('Insufficient connected narrative. Inspect source before presenting.')
    if long:
        for s in slides:
            # Attribute the source authors' actions rather than claiming them as ours.
            def attribute(s):
                s=re.sub(r'^To provide all of these advantages,\s*','',s,flags=re.I)
                s=re.sub(r'^we\b','The authors',s,flags=re.I)
                return re.sub(r'\bour\b','their',re.sub(r'\bwe\b','the authors',s))
            s['body']=list(map(attribute,s['body']))
            s['notes']=attribute(s['notes'])
    for m in re.finditer(r'(table|figure|fig\.?|表|图)\s*(\d+)',task,re.I):
        marker=key+('T' if m[1].lower() in ('table','表') else 'F')+m[2]
        if not any(marker in s['refs'].split() or s.get('figure',{}).get('alt')==doc['exhibits'].get(marker,{}).get('caption','!') for s in slides):problems.append('Check requested exhibit '+marker+' against source.')
    if len({s['title'] for s in slides})!=len(slides):problems.append('Distinguish repeated headings in the speaking draft.')
    return dict(**props,slides=slides,risks=[p.text for p in labelled_limits] if labelled_limits else [limitation.text] if limitation else [t('The available text does not establish generalization beyond the reported settings.','现有材料不足以判断报告条件之外的表现。')],
                changes=['Drafted from source passages. Confirm scope and wording before presentation.'],
                unresolved=list(dict.fromkeys(problems)),automatic=True)
