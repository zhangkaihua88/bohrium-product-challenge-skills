"""Question scope, evidence provenance and strict table lookup. No network or external inference."""
from collections import Counter
from decimal import Decimal, InvalidOperation
import csv
import re
import unicodedata
from datetime import date


def normal(s):
    return unicodedata.normalize('NFKC',str(s)).casefold()


def identifiers(text):
    # Bounded IDs. A12 must not match A120; scientific formulae can also match so use as hints.
    return {m.group().replace('-','') for m in re.finditer(
        r'(?<![a-z0-9])[a-z]{1,12}-?\d{1,8}(?:-?[a-z])?(?![a-z0-9])',normal(text))}


def question_day(q):
    # Rank by the single stated date only. Do not choose a date in a comparison.
    found=re.findall(r'(?<!\d)(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?(?!\d)',str(q))
    if len(set(found))==1:
        try:
            return date(*map(int,found[0])).isoformat()
        except ValueError:
            pass
    return None


def effective(meta,day):
    """Tri-state selection: missing or contradictory endpoints do not certify validity."""
    if not day:
        return 'unspecified'
    start,end,until=(meta.get(k) for k in ('valid_from','valid_to','valid_until'))
    if not start and not end and not until:
        return 'undated'
    if end and until:
        return 'ambiguous'
    try:
        lo=date.fromisoformat(str(start)) if start else None
        hi=date.fromisoformat(str(end or until)) if end or until else None
        d=date.fromisoformat(day)
    except ValueError:
        return 'ambiguous'
    if lo and hi and (lo>hi or (lo==hi and until)):
        return 'ambiguous'
    if (lo and d<lo) or (hi and (d>hi or (d==hi and until))):
        return 'outside'
    return 'inside' if lo and hi else 'ambiguous'


def ids_in(s):
    # Do not flatten punctuation or match a prefix of another sample.
    return set(re.findall(r'(?<![a-z0-9_-])[a-z]{1,10}-?\d{1,8}(?:-?[a-z])?(?![a-z0-9_-])',normal(s)))


def intent(q):
    s=normal(q)
    old=bool(re.search(r'\b(?:historical|old|earlier|previous|obsolete|superseded|legacy|original)\b|历史|旧版|旧值|原先|早期|更正前|修订前',s))
    now=bool(re.search(r'\b(?:current|latest|now|valid|corrected|revised|approved)\b|现行|现在|目前|当前|有效版本|最新版|修订后|更正后',s))
    if old and now:
        return 'compare'
    if old:
        return 'history'
    return 'current' if now else 'unspecified'


def is_management(q):
    return bool(re.search(r'\b(?:access|manifest|checksum|doi|title|bibliography|authors?|file|alias|metadata|citation|supersedes)\b|权限|路径|文件名|副本|别名|元数据|归档|目录|作者|题名|题目|文献清单|版本关系|版本号|哪一版|哪版|版本沿革|签署人|年份|题录|参考文献|发表|期刊|谁签|哈希|登记表|publication year|version history|version number|what version|published|journal|license',normal(q)))


def version(f):
    md=f.get('meta',{})
    state=normal(md.get('status','')).strip()
    if md.get('superseded_by') or re.search(r'废止|历史|过期|旧版|作废|撤回|obsolete|retired|outdated|superseded|withdrawn|retracted|deprecated|archived',state):
        return -1
    return 1 if state in {'现行','当前','有效','已批准','生效','active','current','approved','valid','latest','corrected','final'} else 0


def kind(f,x):
    role=normal(f.get('meta',{}).get('role','')).strip()
    heading=normal(x.get('section','')).strip('# :.\t')
    if (role in {'bibliography','reference','references','citation','reference_list','书目','参考文献'}
        or re.fullmatch(r'(?:\d+[. ]*)?(?:references|bibliography|参考文献|参考资料)',heading)
        or f['path'].lower().endswith(('.ris','.bib'))):
        return 'bibliography'
    if (' meta ' in x['loc'] or role in {'registry','administrative','manifest','metadata','台账','管理','管理记录','元数据'}):
        return 'administrative'
    return 'text'


class Scope:
    def __init__(self,q):
        self.intent=intent(q)
        self.day=question_day(q)
        self.manage=is_management(q)
        self.ids=identifiers(q)
        self.flags=Counter()

    def rerank(self,file,row,context,score,typ,header_overlap,has_header):
        state=version(file)
        match=identifiers(context) if self.ids else set()
        in_scope=bool(match & self.ids)
        if self.ids:
            if in_scope:
                score += 2.2+min(len(match & self.ids),3)
            elif match:
                score *= .39
                self.flags['other_id']+=1
        if has_header and typ=='text':
            score += min(2.5,.75*header_overlap)
        if typ!='text':
            if not self.manage:
                score *= .14 if typ=='bibliography' else .25
            self.flags[typ]+=1
        elif self.day and effective(file['meta'],self.day) in ('inside','outside'):
            score*=1.35 if effective(file['meta'],self.day)=='inside' else .28
        elif state<0:
            self.flags['historical']+=1
            score *= {'current':.15,'history':1.65,'compare':1.,'unspecified':.63}[self.intent]
        elif state>0:
            score *= {'current':1.5,'history':.53,'compare':1.,'unspecified':1.1}[self.intent]
        if file.get('integrity_issue'):
            score*=.05
            self.flags['digest_mismatch']+=1
        return score

    def summary(self,hits,files,rows,kinds):
        if not hits:
            return 'no_lexical_match'
        text_hits=[n for _,n,_ in hits if kinds[n]=='text']
        if not text_hits:
            return 'metadata_or_references_only'
        possible=[n for n in text_hits if not files[rows[n-1]['path']].get('integrity_issue')]
        if self.intent=='current' and not self.day:
            possible=[n for n in possible if version(files[rows[n-1]['path']])>=0]
        if not possible:
            return 'no_eligible_text'
        if self.ids and not any(identifiers(rows[n-1]['text']) & self.ids for n in possible):
            return 'check_subject_in_context'
        return 'inspect_conditions_and_counterevidence'


def table_header(rows,n):
    x=rows[n-1]
    if not x['path'].lower().endswith(('.csv','.tsv')) or x['offset'] or x['loc']=='L1':
        return None
    return x['section']


def same_value(a,b):
    try:
        x,y=Decimal(a),Decimal(b)
        return x.is_finite() and y.is_finite() and x==y
    except (InvalidOperation,ValueError):
        return a==b


def measure(book,request,match_path):
    """Compare exact cells across eligible source versions. Never average conflicts."""
    if not isinstance(request,dict) or set(request)-{'files','field','where','mode','expect','as_of'}:
        raise ValueError('table lookup needs files, field, where and optional mode/expect')
    paths=request.get('files')
    patterns=[paths] if isinstance(paths,str) else paths
    where=request.get('where')
    field=request.get('field')
    mode=request.get('mode','eligible')
    if not isinstance(patterns,list) or not patterns or not all(isinstance(x,str) and x for x in patterns):
        raise ValueError('table lookup needs relative files or patterns')
    if not isinstance(where,dict) or not where or not isinstance(field,str) or mode not in ('eligible','current','history','all'):
        raise ValueError('specify where, field and an allowed mode')
    day=request.get('as_of')
    if 'as_of' in request and (not isinstance(day,str) or question_day(day)!=day):
        raise ValueError('as_of must be one valid YYYY-MM-DD')
    matches,excluded,issues,visited=[],[],[],set()
    def selected(path):
        return any(match_path(path,pat) for pat in patterns)
    observed=set()
    missing=[]
    for p,f in sorted(book.by_path.items(),key=lambda kv:kv[1].get("canonical")!=kv[0]):
        if not selected(p):
            continue
        observed.add(p)
        if not p.lower().endswith(('.csv','.tsv')) or not f.get('canonical') or f.get('integrity_issue'):
            issues.append([p,'not a verified table'])
            continue
        main=f['canonical']
        if kind(f,{'loc':'','section':''})!='text':
            excluded.append([p,'administrative or reference'])
            continue
        if main!=p and selected(main) and not f['meta']:
            excluded.append([p,'unregistered byte alias'])
            continue
        authority=f if f['meta'] else book.by_path[main]
        state=version(authority)
        window=effective(authority['meta'],day)
        if day:
            if window=='outside':
                excluded.append([p,'outside '+day])
                continue
            if normal(authority['meta'].get('status','')) in ('retracted','withdrawn','撤回'):
                excluded.append([p,'withdrawn'])
                continue
        elif ((mode=='eligible' and state<0) or (mode=='current' and state!=1)
              or (mode=='history' and state!=-1)):
            excluded.append([p,'version outside requested scope'])
            continue
        if main in visited:
            excluded.append([p,'byte alias'])
            continue
        ids=book.lex.by_doc.get(main,[])
        if not ids:
            issues.append([p,'no indexed rows'])
            continue
        if not day or window=='inside':
            visited.add(main)
        delim='\t' if p.lower().endswith('.tsv') else ','
        def cells(n):
            row=book.row(n)
            if row['offset'] or (n<ids[-1] and book.row(n+1)['loc']==row['loc']):
                raise ValueError('long or split row')
            if kind(f,row)!='text':
                raise ValueError('non-data row')
            return [c.strip() for c in next(csv.reader([row['text']],delimiter=delim,strict=True))]
        try:
            header=cells(ids[0])
            if len(header)!=len(set(header)) or not set(where).union([field])<=set(header):
                raise ValueError('missing or duplicate columns')
            for n in ids[1:]:
                values=cells(n)
                if len(values)!=len(header):
                    raise ValueError('malformed row')
                d=dict(zip(header,values))
                if not all(d[k]==str(v).strip() for k,v in where.items()):
                    continue
                if day and window!='inside':
                    issues.append([p,'cannot establish validity on '+day])
                    missing.append((p,ids[0],n,'unverified'))
                    break
                val=d[field]
                if normal(val) in ('','null','na','n/a','nan','none','-','—','未测','缺失'):
                    issues.append([p,'missing value '+book.row(n)['loc']])
                    missing.append((p,ids[0],n,'missing'))
                    continue
                matches.append((p,ids[0],n,val))
        except (ValueError,csv.Error,StopIteration) as e:
            issues.append([p,str(e)])
    for pat in patterns:
        if not any(match_path(p,pat) for p in observed):
            issues.append([pat,'no such input in allowed inventory'])
    values=[]
    for p,h,n,val in matches:
        if not any(same_value(val,v) for v in values):
            values.append(val)
    status=('conflict' if len(values)>1 else 'incomplete' if issues else 'supported' if values else 'no_matching_value')
    if 'expect' in request and (status!='supported' or not same_value(values[0],str(request['expect']))):
        raise ValueError('expected reading unsupported: '+status+' '+str(values[:5]))
    # Keep representative rows; record the exact total to avoid equating citations and sample size.
    proof=[]
    seen=set()
    # Prioritise conflicting values before extra corroborating rows from other files.
    order=[]
    additional=[]
    distinct=set()
    for record in matches:
        if record[-1] in distinct:
            additional.append(record)
        else:
            order.append(record)
            distinct.add(record[-1])
    for p,h,n,val in order+missing+additional:
        if len(proof)>=12:
            break
        tag=(p,val)
        if tag in seen:
            continue
        if h not in seen:
            proof.append(book.cite(h,alias=p))
            seen.add(h)
        proof.append(book.cite(n,alias=p))
        seen.add(tag)
    return {'selection':request,'state':status,'matched_rows':len(matches),'distinct_values':len(values),
            'values':values[:12],'more_values':max(0,len(values)-12),
            'value':values[0] if status=='supported' else None,'evidence':proof,'excluded':excluded,'issues':issues}


def references(obj):
    if isinstance(obj,dict):
        if 'segment' in obj and 'quote' in obj and 'path' in obj:
            yield obj
        for x in obj.values():
            yield from references(x)
    elif isinstance(obj,list):
        for x in obj:
            yield from references(x)


def semantics(book,questions,answers):
    """Conservative hard checks on direct scientific answers, softer flags for human review."""
    if not isinstance(answers,list):
        return []
    report=[]
    for a in answers:
        if not isinstance(a,dict):
            continue
        qid=str(next((a[k] for k in ('qid','question_id','id') if k in a),''))
        q=questions.get(qid,'')
        if not q or not isinstance(a.get('answer'),str):
            continue
        refs=list(references(a))
        claim=normal(a['answer'])
        uncertain=bool(re.search(r'无法|未知|不能|不可|未能|未见|无从|不足|不确定|冲突|矛盾|没有|未提供|未给出|缺少|不支持|未报告|未收录|待核|无依据|未找到|无证据|不详|不一致|无权|缺失|需补|cannot|unable|insufficient|unknown|not (?:reported|available|known|provided|established|determined)|conflict|inconclusive|no evidence',claim))
        declared=normal(a.get('decision',''))
        uncertain=uncertain or declared in ('abstain','insufficient','conflict','unknown','unsupported')
        management=is_management(q)
        scope=intent(q)
        direct=[r for r in refs if kind(book.by_path[r['path']],book.row(r['segment']))=='text']
        available=[r for r in direct if version(book.by_path[r['path']])>=0]
        flags=[]
        if not refs:
            flags.append('no_typed_citation')
        elif not direct:
            flags.append('metadata_or_references_only')
        elif scope=='current' and not available and not question_day(q):
            flags.append('superseded_only')
        ids=identifiers(q)
        if ids and direct and not any(identifiers(r['quote'])&ids for r in direct):
            flags.append('check_subject_or_alias')
        if not uncertain and not management and declared!='administrative':
            if flags and flags[0] in {'metadata_or_references_only','superseded_only'} and (
                    re.search(r'\d',claim) or declared=='supported'):
                raise ValueError('question '+qid+': '+flags[0]+'. Check the current source or state the gap.')
            if declared=='supported' and not refs:
                raise ValueError('supported answer needs typed evidence for '+qid)
        report.append({'id':qid,'scope':scope,'sources':len({r['sha256'] for r in direct}),
                       'mode':'qualified' if uncertain else 'answer','review':flags})
    return report
