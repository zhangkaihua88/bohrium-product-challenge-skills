"""Local evidence joins and second-pass editorial checks. No network or model calls."""
import re
from collections import defaultdict
from decimal import Decimal
from unicodedata import normalize

# A reference identifier can link an abstract, an earlier edition and its notice.
DOI = re.compile(r'\b10\.\d{4,9}/[-a-z0-9._;()/:+]+',re.I)
YEAR = re.compile(r"\b([A-Z][a-zA-Z'’-]+)\s*(?:et al\.?,?\s*)?[, (]\s*((?:19|20)\d\d[a-z]?)\b")
END = re.compile(r'^(?:#+\s*)?(?:\d+\.?\s*)?(?:references|bibliography|参考文献)[：:]?$',re.I)
IDENT = re.compile(r'^(?:\[(\d{1,4})\]|【(\d{1,4})】|(\d{1,4})[.)])\s*')
STATE = re.compile(r'errat|corrig|supersed|correct(?:ion|ed)|retract|withdraw|preprint|勘误|更正|撤稿|预印',re.I)


def dois(text):
    for token in DOI.findall(text):
        token=token.casefold().rstrip('.,;:')
        while token.endswith(')') and token.count(')')>token.count('('):
            token=token[:-1]
        yield token


def pointer_group(area):
    area=area.partition(' char')[0]
    if '#' not in area:
        return ''
    parent=area.rsplit('/',1)[0]
    return parent if parent != '#' else ''


def join_sources(docs, cite, expand):
    """Keep collisions, unresolved links and version neighbors visible, never pick a winner."""
    candidates=defaultdict(list)
    records=defaultdict(list)
    items={}
    groups=defaultdict(list)
    links=[]
    for doc,meta in docs.items():
        rows=meta['lines']
        heads=[i for i,t in enumerate(rows,1) if END.fullmatch(t[2])]
        heading=heads[-1] if heads else None
        current=None
        for i,(area,line,text) in enumerate(rows,1):
            k=f'{doc}.{i}'
            parent=pointer_group(area)
            gid=(doc,parent) if parent else (doc,i)
            groups[gid].append(k)
            items[k]=(text,gid)
            keys=list(dois(text))
            for doi in keys:
                records[doi].append(k)
            ref=IDENT.match(text)
            is_ref=bool(ref and (heading and i>heading or
                               not heading and (keys or YEAR.search(text))))
            if is_ref:
                current=dict(entry=k,doi=list(keys),span=[k],area=area)
                n=int(next(v for v in ref.groups() if v))
                candidates[doc,n].append(current)
            elif (current and heading and len(current['span'])<5 and
                  ('#' not in area or area==current['area'])):
                current['doi'].extend(keys)
                current['span'].append(k)
            if heading and i>heading:
                continue
            for m in cite.finditer(text):
                if not (m.start()==0 and is_ref):
                    for n in expand(m[1]):
                        links.append((doc,n,k))
    # A separate pass handles plain author–year citations, including ambiguous years.
    authors=defaultdict(list)
    for k,(text,gid) in items.items():
        for a,y in YEAR.findall(text):
            if a.lower() not in {'fig','table','year','figure','from','since','during','before','after'}:
                authors[a.casefold(),y].append(k)
    out=[]
    for doc,n,k in dict.fromkeys(links):
        refs=candidates[doc,n]
        if not refs:
            refs=[v for (d,j),vs in candidates.items() if j==n and d!=doc for v in vs]
        ids=list(dict.fromkeys(v for r in refs for v in r['doi']))
        sources=[]
        for doi in ids:
            for r in records[doi]:
                if (r.split('.')[0]==doc and
                   (not items[r][1][1] or isinstance(items[r][1][1],int) or
                    any(r in ref['span'] or items[ref['entry']][1]==items[r][1] for ref in refs))):
                    continue
                gid=items[r][1]
                sources.extend(groups[gid])
        out.append(dict(call=k,number=n,entries=[r['entry'] for r in refs],identifiers=ids,
                        related=list(dict.fromkeys(sources))))
    lines=[]
    for row in out:
        ids=' '.join(row['identifiers']) or '—'
        src=' '.join(row['related'][:24]) or '—'
        ent=' '.join(row['entries']) or '—'
        lines.append(f"{row['call']} [{row['number']}] → {ent} | {ids} → {src}")
    for (name,y),seq in authors.items():
        if len(set(seq))>1:
            lines.append(f'{name} {y} (check identity): '+' '.join(dict.fromkeys(seq)))
    status=[k for k,(t,_) in items.items() if STATE.search(t)]
    if status:
        lines.append('Edition/notice candidates: '+' '.join(status[:32]))
    return out,lines


def norm(s):
    return normalize('NFKC',s).replace('−','-').casefold()


# Quantities retain their dimension. Exact ratios are kept separately from rounded percentages.
DIG=r'[+-]?(?:\d{1,10}(?:\.\d{1,10})?|\.\d{1,10})'
MEASURE=re.compile(r'(?<![a-z0-9_.])(?:'
    rf'(?P<p>p(?:\s*value)?)\s*(?P<cmp>[=<>≤≥])\s*(?P<prob>{DIG})|'
    r'(?P<num>\d{1,9})\s*/\s*(?P<den>\d{1,9})(?![/\d])|'
    rf'(?P<value>{DIG})\s*(?P<unit>%|percentage\s+points?|个百分点|mg|kg|mm|nm|g|ml|km|mpa|kpa|mv|°c|℃)(?![a-z])'
    r')',re.I)
LABEL=re.compile(
    r'\b(group|arm|subgroup|cohort|route|site|device|method|station|phase|region|unit|model|cluster|batch|zone|line|lab|sample|stratum|sector|treatment|channel|dataset)\s*[-:#]?\s+([a-z]\d*|\d+|[a-z]{2,16})\b'
    r'|(?<![a-z0-9])([a-z]\d*|\d+|[甲乙丙丁])\s*(组|站|区|臂|批|类|号线)'
    r'|\b(day|week|month|year|hour)\s+(\d{1,4})\b'
    r'|第\s*(\d+)\s*(天|日|周|月|年|小时)',re.I)
OVERALL=re.compile(r'\b(?:overall|pooled|aggregated?|combined|entire|across all|all (?:sites|groups|samples|subjects|arms|devices|cores|observations))\b|全体|全样本|总体|合计|合并|全部')
SKIP={'was','is','were','for','or','in','by','and','to','has','size','only','of','at','on','level','specific','with','included','data','design','from','values','sample','used','sizes','results','wasn','unknown','names','adjusted','not','had','effect','total'}
ACTIONS={
    'adjust':r'\b(?:adjust(?:ment|ed|ing|s)?|control(?:led|ling)? for|covariate adjustment)\b|校正|调整',
    'randomize':r'\brandomi[sz](?:ed|ation|e)\b|随机分配|随机化',
    'blind':r'\bblind(?:ed|ing)?\b|盲法',
    'impute':r'\bimput(?:ed|ation|e)\b|插补',
    'register':r'\b(?:pre-?)?register(?:ed)?\b|预注册|已注册',
    'collect':r'\b(?:measure(?:d)?|collected|recorded)\b|测量|测定|采集',
}
UNKNOWN=re.compile(r'not (?:clearly )?(?:reported|described|specified|documented|stated|provided|given|mentioned|disclosed)|'
                   r'(?:unreported|unclear|uncertain|unknown|unspecified|unavailable|not known|whether|cannot (?:tell|determine|verify)|no (?:details|information|report))|'
                   r'未(?:说明|给出|报告|披露|交代|描述|提及)|不(?:明确|清楚)|无法(?:确认|判断|核验)|是否|待核|未知')
PROPOSAL=re.compile(r'\b(?:should|would|might|could|may|if|pending|need to|consider|recommend|request|verify|suggest)\b|建议|需要|须|若|如有|应补|可考虑|请|追证|核实后')
DID=re.compile(r'\b(?:we|they|authors?|team)\s+(?:did not\s+)?(?:also\s+|further\s+)?(?:adjust|control|randomi|imput|register|blind|measur|collect|record)'
               r'|\b(?:was|were|been|did not|had not|performed|conducted|used|completed|applied)\b|已(?:经)?(?:对|采用|做|实施|进行|完成|调整|校正)|未(?:实施|做|进行|调整|校正|随机|测定|测量)|没有(?:进行|调整|校正)')
NEG=re.compile(r"\b(?:never|not|without|no|didn't|weren't|wasn't)\b|未|没有|并无|不曾")
CONTRAST=re.compile(r'\b(?:more|less|higher|lower|greater|fewer|better|worse|outperformed|associated with|correlated with|increased risk|reduced risk)\b|高于|低于|优于|劣于|呈正相关|呈负相关')
NOCOMP=re.compile(r'not (?:compared|assessed|determined|tested)|cannot|no evidence|not establish|unresolved|无法|不能|尚未|不支持|并未|未见|未比较')
EDIT=re.compile(r'(?i)(?:^|_)(?:revision|revised_text|replace(?:ment)?(?:_text)?|rewrite|repair|fix|edit|correction|suggestion|amendment|proposed_text|recommended_change|修改建议|建议修改|修改|修订|替换句|改写)$')


def quantities(text):
    for m in MEASURE.finditer(norm(text)):
        if m['prob']:
            yield ('p'+m['cmp'],Decimal(m['prob']))
        elif m['num']:
            yield ('ratio',(int(m['num']),int(m['den'])))
        else:
            unit=m['unit']
            yield ('pp' if unit.startswith(('percentage','百分')) else unit,Decimal(m['value']))


def compatible(want,seen):
    if want==seen:
        return True
    if want[0]=='%' and seen[0]=='ratio':
        a,b=seen[1]
        if b and a<=b:
            tol=Decimal('0.5').scaleb(min(0,want[1].as_tuple().exponent))
            return abs(want[1]-Decimal(100*a)/b)<=tol
    return False


def labels(t):
    result=set()
    for m in LABEL.finditer(norm(t)):
        parts=[v for v in m.groups() if v is not None]
        if not any(s in SKIP for s in parts):
            result.add(tuple(parts))
    return result


def clauses(t):
    # Delimit substitutions separately from surrounding editorial instructions.
    return [s.strip(' .') for s in re.split(r'[\n“”"。；;！？]|(?<!\d)\.\s+|(?<=\d)\.\s+(?=[A-Z])',t) if s.strip()]


def edits(obj,path='$'):
    if isinstance(obj,list):
        for i,x in enumerate(obj):
            yield from edits(x,f'{path}[{i}]')
    if isinstance(obj,dict):
        for k,v in obj.items():
            if EDIT.search(k) and isinstance(v,str) and v.strip():
                yield path,path+'.'+k,v
            elif isinstance(v,(dict,list)):
                yield from edits(v,path+'.'+k)


def support_claims(obj,path='$'):
    """Only explicit positive entailment labels are checked; a pending item needs no proof of support."""
    if isinstance(obj,list):
        for i,x in enumerate(obj):
            yield from support_claims(x,f'{path}[{i}]')
    if isinstance(obj,dict):
        for k,v in obj.items():
            if (k in {'support','verdict','judgement','support_level','citation_support','支持程度','支持度','判定'}
                and isinstance(v,str) and norm(v).strip() in
                {'fully_supported','supported','fully supported','完整支持','完全支持','支持'}):
                yield path,path+'.'+k
            elif isinstance(v,(dict,list)):
                yield from support_claims(v,path+'.'+k)


def related(rows):
    """Use only cited evidence; pair adjacent fields of the same cited JSON object."""
    groups=defaultdict(list)
    for doc,area,n,text in rows:
        g=pointer_group(area)
        if g:
            groups[doc,g].append(text)
        else:
            yield from clauses(text)
    for texts in groups.values():
        yield ' '.join(texts)


def review(result,trail):
    flags=[]
    conflict=defaultdict(dict)
    def mark(path,kind,hint):
        if not any(r['field']==path and r['code']==kind for r in flags):
            flags.append(dict(field=path,code=kind,check=hint))
    for item,path in support_claims(result):
        group=[a for a in trail if a['field'].startswith(item+'.')]
        proof=[a for a in group if a['role']=='evidence']
        if not proof and any(a['role']=='claim' for a in group):
            mark(path,'self_support','只有待审句。补真实来源的原文，缺原文时把支持度留待复核。')
        if proof and all(re.search(r'\b(?:title[- ]only|retracted|withdrawn|retraction notice)\b|仅有?题名|已撤稿',norm(' '.join(r[3] for r in a['rows']))) for a in proof):
            mark(path,'source_state','依据仅见题名或撤回记录，核对声称的是历史状态还是当前研究事实。')
    for item,path,rewrite in edits(result):
        anchors=[a for a in trail if a['field'].startswith(item+'.') and a['field']!=path]
        if not anchors:
            continue
        rows=[r for a in anchors if a['role']=='evidence' for r in a['rows']]
        evidence=list(related(rows))
        measured=[(labels(t),q,OVERALL.search(norm(t)) is not None) for t in evidence for q in quantities(t)]
        src=[norm(s) for s in evidence]
        # Opposed instructions are linked only through a shared original row with that number.
        for m in MEASURE.finditer(norm(rewrite)):
            if not m['prob']:
                continue
            left=m.string[max(0,m.start()-35):m.start()]
            left=re.split('[，。；;,]',left)[-1]
            verb=None
            if re.search(r'不要保留|不保留|删除|删去|移除|do not (?:keep|retain)|\b(?:remove|omit|drop|delete)\b',left):
                verb='omit'
            elif re.search(r'保留|照录|\b(?:keep|retain|preserve)\b',left):
                verb='keep'
            if verb:
                for d,area,n,s in rows:
                    if any(Decimal(v)==Decimal(m['prob']) for v in re.findall(r'(?<![0-9.])'+DIG,norm(s))):
                        conflict[d,area,n,m['cmp'],Decimal(m['prob'])][verb]=path
        for sentence in clauses(rewrite):
            text=norm(sentence)
            if PROPOSAL.search(text) or UNKNOWN.search(text):
                continue
            scopes=labels(text)
            for key in quantities(text):
                if key[0].startswith('p'):
                    continue
                fits=[(tags,pooled) for tags,q,pooled in measured if compatible(key,q)]
                if not fits:
                    if measured and not re.search(r'[×÷]|相差|差值|换算|difference|computed|calculated',text):
                        mark(path,'quantity','核单位、分母和推导。替换句含当前证据未绑定的数值，补相应表行或删去。')
                    continue
                if scopes and not any(scopes<=tags for tags,_ in fits) and any(tags or pooled for tags,pooled in fits):
                    mark(path,'scope','同数值的绑定行属于总体或另一条件。保留总体口径，或绑定实际组别、时点和对应分母。')
                if OVERALL.search(text) and all(tags and not pooled for tags,pooled in fits):
                    mark(path,'scope','所引数字只有分组记录。整体结果需要另给证据。')
            if CONTRAST.search(text) and not NOCOMP.search(text):
                if not any(CONTRAST.search(s) and not NOCOMP.search(s) for s in src):
                    if not (re.search(r'\b(?:baseline|reference|benchmark|threshold)\b|基准|历史|阈值',text)
                            and not re.search('associated|correlated|相关',text) and not scopes):
                        mark(path,'comparison','比较或关联缺同口径对照。绑定分组结果与比较项，否则只报告总体和不可推断处。')
            if DID.search(text):
                for action,rx in ACTIONS.items():
                    if not re.search(rx,text):
                        continue
                    matches=[s for s in src if re.search(rx,s) and not UNKNOWN.search(s)
                             and not PROPOSAL.search(s)]
                    if not any(bool(NEG.search(s))==bool(NEG.search(text)) for s in matches):
                        mark(path,'method','行动及肯否缺直接依据（'+action+'）。写“材料未说明”，另列追证动作，勿宣称做过或没做。')
    for key,d in conflict.items():
        if len(d)>1:
            mark(d['omit'],'conflict','与 '+d['keep']+' 对同一报告值的保留/删除意见冲突。区分原报告值与无法复算的限制。')
    return flags
