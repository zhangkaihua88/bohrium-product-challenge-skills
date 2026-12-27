"""Recover page roles and locate specific claims on source pages without inventing a citation."""
import re,unicodedata
from collections import Counter
from oox import TITLES,FURN
def norm(s):
    return re.sub(r'[\s\u200b\u00ad]+','',unicodedata.normalize('NFKC',str(s))).casefold().replace('−','-')
def matchtext(s):
    return re.sub(r'[。；，、,.;:：!?！？|“”‘’()\[\]]','',norm(s))
def columns(items,cover):
    """Read by geometry/name, never by document creation order alone."""
    texts=[s for s in items if s['kind']=='sp' and s['text'] and (s['ph'][0] not in FURN or
           (s['ph'][0]=='ftr' and re.search(r'来源|出处|\[\d+\]|DOI|Source',s['text'],re.I)))]
    if not texts:return '',[],{},None
    def rank(s):
        name=s['name'].lower()
        x,y,w,h=s['box'] or [0,180,100,20]
        return (300*(s['ph'][0] in TITLES)+120*bool(re.fullmatch(r'(title|heading|标题|主标题|title text)\s*\d*',name))-
                90*bool(re.search('source|caption|foot|reference|图注|来源|引文|页脚|subtitle|副标题',name))-
                65*bool(re.match(r'^(?:来源|出处|source|\[\d+\]|参考文献)',s['text'],re.I))-
                40*(s['ph'][0]=='subTitle')+min(h,90)/6-y/9+min(w,700)/60)
    head=max(texts,key=rank)
    others=[s for s in texts if s is not head]
    refs=[s for s in others if not cover and (re.search(r'source|reference|footnote|出处|来源|引文',s['name'],re.I)
         or re.match(r'^(?:来源|出处|source:|参考文献|\[\d+\]\s+\w+[,，])',s['text'],re.I))]
    rest=[s for s in others if s not in refs]
    if rest and all(s['box'] for s in rest):rest.sort(key=lambda s:(s['box'][1],s['box'][0]))
    mapping={'title':head['id'],'body':[s['id'] for s in rest],'source':[s['id'] for s in refs]}
    return head['text'],[s['text'] for s in rest],mapping,'\n'.join(s['text'] for s in refs)

def bits(s):
    return set(re.findall(r'[a-zA-Z]{2,}|\d+(?:\.\d+)?%?',s.casefold()))|set(re.findall(r'(?=([\u3400-\u9fff]{2}))',s))
def numbers(s):
    return re.findall(r'(?<![a-zA-Z])[-+−]?\d+(?:[.,]\d+)?(?:%|％)?',str(s))
def atoms(page,objects):
    yield 'title',page['title']
    for s in page.get('body',[]):
        for line in s.splitlines():yield 'body',line
    if page.get('source_line'):
        for v in re.split(r'[，；。]|[.,;]\s+',page['source_line']):
            if v.strip():yield 'citation',v
    used={s.get('id') for s in page['assets']}
    for s in objects:
        if s['id'] not in used:continue
        if s.get('cells'):
            for j,row in enumerate(s['cells'],1):yield 'table row %d'%j,' | '.join(row)
        if s.get('values'):
            for z in s['values']:
                if z and len(str(z))>=2:yield 'chart',str(z)

class Locator:
    def __init__(self,documents,files):
        self.rows=[]
        for name in files:
            for pos,text in enumerate(documents.get(name,[]),1):
                segments=text.splitlines()
                for index,s in enumerate(segments,1):
                    if not s.strip():continue
                    # Preserve physical line numbers. Pair wrapped PDF lines without merging distant passages.
                    for count in (1,2) if name.lower().endswith('.pdf') and index<len(segments) else (1,):
                        line=' '.join(segments[index-1:index-1+count]).strip()
                        self.rows.append((name,pos,index,count,line,norm(line),bits(line),set(numbers(line))))
    def locate(self,page,items):
        selected={}
        unmatched=[]
        for label,s in atoms(page,items):
            token=bits(s)
            text=norm(s).strip('。.,，')
            digits=set(numbers(s))
            if not token and len(text)<3:continue
            result=[]
            for name,pos,i,count,line,nl,words,nums in self.rows:
                shared=len(words&token)
                if not shared and text not in nl:continue
                same=text in nl or (len(text)>=6 and matchtext(s) in matchtext(line))
                fraction=shared/max(1,len(token))
                if len(text)<3 and not same:continue
                if not same and (fraction<.42 or shared<2):continue
                score=4*same+fraction+min(2,shared*.05)-.3*(count-1)+.7*bool(digits and digits<=nums)
                result.append((score,name,pos,i,count,line,same,nums))
            if not result:
                if digits or label.startswith('table'):unmatched.append(label+' '+s[:72])
                continue
            _,name,pos,i,count,line,same,nums=max(result,key=lambda q:q[0])
            if digits and not digits<=nums and label!='citation':unmatched.append(label+' '+s[:72])
            if label.startswith('table') and digits and not same and not digits<=nums:continue
            if len(line)>180:
                keys=sorted(digits or token,key=len,reverse=True)
                where=max(0,next((line.casefold().find(v) for v in keys if v in line.casefold()),0)-38)
                line=line[where:where+160].strip()
            key=(name,pos,i,count)
            r=selected.setdefault(key,dict(file=name,page=pos,at='p.%d L%d'%(pos,i)+('–%d'%(i+count-1) if count>1 else ''),
               quote=line,objects=[],basis='verbatim' if same else 'lexical candidate'))
            if label not in r['objects']:r['objects'].append(label)
        sources=list(selected.values())
        sources.sort(key=lambda s:(s['file'],s['page'],int(s['at'].split('L')[1].split('–')[0])))
        return sources[:12],unmatched[:8]

def talk(page,items,next_title,language):
    src={v['id']:v for v in items}
    zh=language=='zh'
    title=page['title'].strip()
    body=page.get('body') or []
    if page.get('role')=='cover':
        if zh:return '今天介绍'+title.rstrip('。')+'。'+('接下来请看“'+next_title.rstrip('。')+'”。' if next_title else '')
        return 'Today’s topic is '+title.rstrip('.')+'.'+(' We will examine “'+next_title.rstrip('.')+'”.' if next_title else '')
    chunks=[]
    if body:
        lead=body[0].strip()
        chunks.append(lead if re.search('[!?.。！？]$',lead) else lead+('。' if zh else '.'))
    for a in page['assets']:
        s=src.get(a.get('id'),{})
        rows=s.get('cells',[])
        if len(rows)>1 and len(rows[0])>=2 and all(len(x)==len(rows[0]) for x in rows):
            h=rows[0]
            if zh:
                chunks.append('请看表中“'+h[1]+'”这一列，'+'，'.join(r[0]+' 为 '+r[1] for r in rows[1:4])+'。')
            else:chunks.append('In the '+h[1]+' column, '+', '.join(r[0]+' reads '+r[1] for r in rows[1:4])+'.')
        elif s.get('kind')=='chart':chunks.append('请对照图中的组名、刻度和读数。' if zh else 'Compare the groups on the displayed axis scale.')
    for sentence in body[1:]+[page.get('source_line','')]:
        if re.search(r'未能|仅限|不足|不能|无法|不可|尚未|局限|limitations?|cannot|not enough|only',sentence,re.I):
            chunks.append(sentence.strip())
    if not chunks:chunks=[title]
    return (' ' if not zh else '').join(chunks)

def measurement_review(page,starter):
    """Check number, sign, significant displayed digits and unit together against external extracts."""
    refs=[v.get('quote','') for v in page.get('refs',[]) if v.get('match')=='found' and v['file']!=starter]
    if not refs:return []
    def tokens(s):
        return unicodedata.normalize('NFKC',s).replace('−','-').replace('µ','μ')
    corpus=tokens('\n'.join(refs))
    units=r'(?:[pnumkMGTμ]?Pa|[munpkMGTμ]?(?:Hz|J|W|V|A|L|m|s|g|N|mol|F|Ω)|min|h|°C|K|%|ppm)'
    pairs=re.compile(r'(?<![A-Za-z0-9.])([+-]?\d+(?:\.\d+)?)\s*('+units+r'(?:\s*/\s*'+units+r'\d?)?)(?![A-Za-z])')
    as_pair=lambda pair:(pair[0],re.sub(r'\s','',pair[1]))
    evidence={as_pair(z) for z in pairs.findall(corpus)}
    # Pair a unit in the table header with each value, only if both header and row were located.
    for b in page['boxes']:
        if b['role']!='table' or not b.get('cells'):continue
        cells=b['cells']
        for j,header in enumerate(cells[0]):
            unit=re.search(r'\(('+units+r'(?:/'+units+r'\d?)?)\)',tokens(header))
            if unit and tokens(header).replace(' ','') in corpus.replace(' ',''):
                for row in cells[1:]:
                    if len(row)>j and any(matchtext(' | '.join(row)) in matchtext(s) for s in refs):
                        evidence.add((tokens(row[j]).strip(),unit[1]))
    speaker=tokens(page.get('notes',''))
    visible=tokens('\n'.join(b.get('text','') for b in page['boxes']))
    seen={as_pair(z) for z in pairs.findall(visible+'\n'+speaker)}
    return sorted(' '.join(x) for x in seen-evidence)
