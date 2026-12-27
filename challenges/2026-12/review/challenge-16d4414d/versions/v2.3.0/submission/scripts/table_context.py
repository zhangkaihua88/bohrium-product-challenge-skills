"""Collect support for cited table rows, without deciding what the observations imply."""
import csv
import json
import re
from source import norm, resolve

TITLE = re.compile(r'^(?:#{1,6}\s*)?(?:表|Table)\s*(?:S?\d+|[一二三四五六七八九十]+)(?=\s|[.：:、]|$)', re.I)
CORRECTION = re.compile(r'勘误|更正|订正|修订说明|\b(?:corrigend(?:um|a)|errat(?:a|um)|correction|amended table)\b', re.I)
VALUE = re.compile(r'^[<>≤≥±~]?\s*[+−-]?(?:\d+(?:[.,]\d+)?|\.\d+)(?:\s|%|$|±|\*)')
RANK = {'严重':0,'critical':0,'高':1,'重大':1,'high':1,'major':1,'中':2,'medium':2,
        'moderate':2,'低':3,'low':3,'minor':3}
POSITION = re.compile(r'(?:findings|issues)\s*[\[./#:]|(?:问题|第|发现)\s*[一二三四五六七八九十0-9]', re.I)


def blocks(book):
    """Only the same file, page or JSON field, with a textual heading and numeric body."""
    rows=book['rows']
    def cells(i):
        d,unit,n,c,text,_=rows[i]
        if c!=1 or len(text)>=900:
            return ()
        name=book['documents'][d]['file'].lower()
        sep=',' if name.endswith('.csv') else '\t' if '\t' in text else '|'
        if sep not in text or (sep=='|' and '\\|' in text):
            return ()
        if sep=='|':
            text=text.strip().strip('|')
        try:
            parts=[s.strip() for s in next(csv.reader([text],delimiter=sep,strict=True))]
        except (csv.Error,StopIteration):
            return ()
        return parts if 2<=len(parts)<=40 else ()
    def follows(i):
        return 0<i<len(rows) and rows[i][:2]==rows[i-1][:2] and rows[i][2]==rows[i-1][2]+1
    i=0
    while i<len(rows):
        header=cells(i)
        if not header or not all(header) or any(VALUE.match(s) for s in header):
            i+=1
            continue
        j=i+1
        if all(re.fullmatch(':?-{2,}:?',s) for s in header):
            i+=1
            continue
        if follows(j) and len(cells(j))==len(header) and all(re.fullmatch(':?-{2,}:?',s) for s in cells(j)):
            j+=1
        start=j
        while follows(j):
            parts=cells(j)
            if len(parts)!=len(header) or not any(VALUE.match(s) for s in parts):
                break
            j+=1
        if j>start:
            title=follows(i) and TITLE.match(rows[i-1][4].strip()) and len(rows[i-1][4])<180
            yield (i if title else i+1, i+1, start+1, j)
            i=j
        else:
            i+=1



BOUNDS = [
    ('≤', r'不(?:得|应|能)?(?:超过|高于|大于)|至多|\b(?:at most|no more than|not greater than)\b|<=|≤'),
    ('≥', r'不(?:得|应|能)?(?:低于|小于|少于)|至少|\b(?:at least|no less than|not smaller than)\b|>=|≥'),
    ('<', r'严格小于|严格低于|(?<![不未非无])(?<!不应)(?<!不得)(?<!不能)(?:低于|小于|少于)|\bstrictly less than\b|(?<![<>=])<(?![=])'),
    ('>', r'严格大于|严格高于|(?<![不未非无])(?<!不应)(?<!不得)(?<!不能)(?:高于|大于|超过)|\bstrictly greater than\b|(?<![<>=])>(?![=])')
]
COMPARATORS=[(op,re.compile(r'(?:'+words+r')\s*([+−-]?(?:\d+(?:\.\d+)?|\.\d+)%?)(?!\d|[.,]\d|[eE][+−-]?\d)',re.I)) for op,words in BOUNDS]


def bound_lines(rows):
    """Flag local comparisons, not scientific verdicts or assumed measurement units."""
    for i,row in enumerate(rows,1):
        hits=[]
        for op,pattern in COMPARATORS:
            for m in pattern.finditer(row[4]):
                rule='上限' if op in ('<','≤') else '下限'
                hits.append((m.start(),f'{m[0]} → x {op} {m[1]}（{rule}）'))
        if hits:
            yield f'比较线索 @{i}  '+'，'.join(item[1] for item in sorted(hits)[:4])+'。按原件核对对象、单位和边界。'

def leads(book):
    rows=book['rows']
    yield from bound_lines(rows)
    for a,h,b,e in blocks(book):
        yield f'表题/列名 @{a}-{h}，数据 @{b}-{e}  {rows[h-1][4].strip()[:100]}'
    for i,row in enumerate(rows):
        if CORRECTION.search(row[4]):
            ref=f'@{i+1}'
            surrounding=row[4].strip()
            if len(surrounding)<=55 and i+1<len(rows) and rows[i+1][:2]==row[:2] and rows[i+1][2]==row[2]+1:
                ref+=f'-{i+2}'
                surrounding+=' '+rows[i+1][4].strip()
            yield f'更正线索 {ref}  {surrounding[:145]}  核对版本、适用单元和下游结论。'



SECTION=r'(?:摘要|引言|方法|结果|讨论|结论|abstract|introduction|methods?|results?|discussion|conclusions?)'
LABEL=re.compile(r'^\s*(?:#{1,6}\s+)?('+SECTION+r')[\s.：:]+(.{5,180}[。.!?！？])\s*$',re.I)
EDIT=re.compile(r'(摘要|引言|方法|结果|讨论|结论)\s*(?:改为|改成|修订为|修改为)|'
                r'\b(?:revise|replace|rewrite)\s+(?:the\s+)?('+SECTION+r')\s+(?:with|as|to|by)\b',re.I)
NEXT=re.compile(r'^\s*(?:#{1,6}\s+|'+SECTION+r'[\s.：:]|附录|参考文献|appendix|references|表\s*\d|table\s+[\dS])',re.I)


def named_passages(record,book):
    # A replacement may name several locations. Recover only unique, labelled
    # single-line passages of the same document, never one from an attachment.
    revision=record.get('revision')
    if not isinstance(revision,str):
        return []
    names={(m[1] or m[2]).lower() for m in EDIT.finditer(revision)}
    docs=[d['file'] for d in book['documents'] if str(record.get('location','')).startswith(d['file']+' ')]
    if not names or len(docs)!=1:
        return []
    rows=book['rows']
    existing=[str(v) for k,v in record.items() if k=='location' or k.endswith('_location')]
    existing.extend(str(x['location']) for x in record['evidence'])
    selected=[]
    for name in sorted(names):
        relevant=[i for i,r in enumerate(rows) if book['documents'][r[0]]['file']==docs[0]
                  and re.match(r'^\s*(?:#{1,6}\s+)?'+re.escape(name)+r'(?:[\s.：:]|$)',r[4],re.I)]
        if len(relevant)!=1:
            continue
        i=relevant[0]
        if not LABEL.match(rows[i][4]) or rows[i][3]!=1:
            continue
        if i+1<len(rows) and rows[i+1][0]==rows[i][0] and not NEXT.match(rows[i+1][4]):
            continue
        excerpt=resolve(book,'@'+str(i+1))
        key,num=excerpt['location'].rsplit(' L',1)
        anchors=[re.fullmatch(re.escape(key)+r' L(\d+)(?:-(\d+))?',loc) for loc in existing]
        if num.isdigit() and not any(x and int(x[1])<=int(num)<=int(x[2] or x[1]) for x in anchors):
            selected.append(excerpt)
    return selected


def assemble(report,book):
    """Optional for ordinary, unordered findings with standard evidence arrays."""
    changes=[]
    position=POSITION.search(json.dumps(report,ensure_ascii=False))
    rows=book['rows']
    tables=[]
    for a,h,b,e in blocks(book):
        d,u=rows[h-1][:2]
        prefix=' '.join(filter(None,[book['documents'][d]['file'],u]))
        tables.append((prefix,a,h,rows[b-1][2],rows[e-1][2]))

    def anchor(item):
        return re.fullmatch(r'(.+) L(\d+)(?:-(\d+))?',item['location'])

    def supply(items):
        if not items or not all(isinstance(x,dict) and set(x)=={'quote','location'} and
                isinstance(x['quote'],str) and isinstance(x['location'],str) for x in items):
            return []
        refs=[]
        for item in items:
            m=anchor(item)
            if m:
                refs.append((m[1],int(m[2]),int(m[3] or m[2]),norm(item['quote'])))
        additions=[]
        for key,a,h,first,last in tables:
            hits=[(x,y,q) for src,x,y,q in refs if src==key]
            if not any(x<=last and y>=first for x,y,_ in hits):
                continue
            missing=[]
            for n in range(a,h+1):
                line,txt=rows[n-1][2],norm(rows[n-1][4])
                if not any(x<=line<=y and txt in q for x,y,q in hits):
                    missing.append(n)
            if missing:
                additions.append(resolve(book,f'@{missing[0]}-{missing[-1]}'))
        return additions

    def visit(node,path):
        if isinstance(node,list):
            for i,v in enumerate(node):
                visit(v,f'{path}[{i}]')
        elif isinstance(node,dict):
            for k,v in node.items():
                here=path+'.'+k
                if k in ('issues','findings') and isinstance(v,list) and all(isinstance(f,dict) for f in v):
                    ranked=[RANK.get(str(f.get('severity','')).strip().lower()) for f in v]
                    if None not in ranked and ranked!=sorted(ranked):
                        if position:
                            print('保留按位置引用的条目顺序，请同步调整严重度顺序与交叉引用。')
                        else:
                            v.sort(key=lambda f:RANK[str(f['severity']).strip().lower()])
                            changes.append({'ordered':here})
                    for i,f in enumerate(v):
                        citations=f.get('evidence')
                        if not isinstance(citations,list) or not citations:
                            continue
                        if all(isinstance(x,dict) and x.get('location')==f.get('location') and
                               x.get('quote')==f.get('quote') for x in citations):
                            continue
                        extra=supply(citations)
                        originals=named_passages(f,book) if all(isinstance(x,dict) and set(x)=={'quote','location'} for x in citations) else []
                        if extra or originals:
                            citations[:0]=extra+originals
                            changes.append({'entry':f'{here}[{i}]','headers':[s['location'] for s in extra],
                                            'passages':[s['location'] for s in originals]})
                visit(v,here)
    visit(report,'$')
    return changes
