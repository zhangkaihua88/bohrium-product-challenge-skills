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


def unit_text(s):
    return unicodedata.normalize('NFKC',str(s)).strip().replace('µ','μ')


def dimension(s):
    # Positive linear scale factors only. Preserve case (m, M) and unknown strings.
    s=unit_text(s)
    base=s.replace('/mL','/L') if s.endswith('/mL') else s
    for prefix,power in (('',0),('p',-12),('n',-9),('μ',-6),('u',-6),('m',-3),('k',3),('M',6),('G',9)):
        if not base.startswith(prefix):
            continue
        root=base[len(prefix):]
        if root=='M':
            root='mol/L'
        if root in ('mol/L','g/L','mol','Pa','Hz','m/s','s','V','A','m','L','g','Ω','W','F','J','N'):
            return root,power+3*(base!=s)
    return None


def convert(value,unit,target):
    unit,target=unit_text(unit),unit_text(target)
    if unit==target:
        return value
    a,b=dimension(unit),dimension(target)
    if not a or not b or a[0]!=b[0]:
        raise ValueError('missing, incompatible or unrecognized unit')
    if not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,3})?',value):
        raise ValueError('not a scalar measurement')
    d=Decimal(value).as_tuple()
    return format(Decimal((d.sign,d.digits,d.exponent+a[1]-b[1])),'f')


def qualified(s):
    return (bool(re.match(r'^(?:[<>≤≥~≈]|below\b|above\b|未检出|低于|高于)',normal(s)))
            or normal(s).replace('.','') in ('nd','bdl','blq','bql','bloq','nq','not detected','not quantified','未定量'))


def unit_key(fields,field):
    return next((c for c in fields if normal(c) in (normal(field)+'_unit',normal(field)+'单位')),
                next((c for c in fields if normal(c) in ('unit','units','单位')),None))


def reading_hint(header,row,extension):
    if extension not in ('.csv','.tsv') or not header or len(row)>500:
        return ''
    try:
        key,values=csv.reader([header,row],delimiter='\t' if extension=='.tsv' else ',',strict=True)
        if len(key)!=len(values):
            return ''
        d={k.strip():v.strip() for k,v in zip(key,values)}
        numeric=[k for k,s in d.items() if re.fullmatch(r'[+-]?(?:\d+\.?\d*|\.\d+)',s) or qualified(s)]
        if len(numeric)!=1:
            return ''
        field=numeric[0]
        unit=d.get(unit_key(d,field),'')
        if qualified(d[field]):
            return ' [限值或限定符，不能作精确值]'
        mapped=dimension(unit)
        target='μmol/L' if mapped and mapped[0]=='mol/L' else mapped[0] if mapped else ''
        if mapped and unit_text(unit)!=target:
            return ' [换算 '+field+' = '+convert(d[field],unit,target)+' '+target+']'
    except (csv.Error,ValueError):
        pass
    return ''


def measure(book,request,match_path):
    """Compare exact cells across eligible source versions. Never average conflicts."""
    if not isinstance(request,dict) or set(request)-{'files','field','where','mode','expect','as_of','to_unit'}:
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
    target=request.get('to_unit')
    units=set()
    bounds=[]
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
                col=unit_key(header,field)
                unit=unit_text(d[col]) if col else ''
                if qualified(val):
                    bounds.append([p,book.row(n)['loc'],val,unit])
                    missing.append((p,ids[0],n,val))
                    continue
                if col and not unit:
                    issues.append([p,'blank unit '+book.row(n)['loc']])
                    missing.append((p,ids[0],n,'unit missing'))
                    continue
                if target is None:
                    target=unit
                units.add(unit)
                try:
                    reading=convert(val,unit,target)
                except ValueError as ex:
                    issues.append([p,book.row(n)['loc']+' '+str(ex)])
                    missing.append((p,ids[0],n,val))
                    continue
                matches.append((p,ids[0],n,reading))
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
    if bounds and status!='conflict':
        status='qualified' if not values and not issues else 'incomplete'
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
    context={}
    if target and values:
        context['unit']=unit_text(target)
        if len(units)>1 or unit_text(target) not in units:
            context['reported_units']=sorted(units)
    if bounds:
        context['qualified_observations']=bounds[:8]
    return {**context,'selection':request,'state':status,'matched_rows':len(matches),'distinct_values':len(values),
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


def asserts_pair(text):
    """Identify positive co-batch assertions, preserving uncertainty and conditional prose."""
    for clause in re.split(r'[。！？；;\n]|(?<!\d)\.(?:\s|$)',normal(text)):
        for match in re.finditer(r'同一?批(?:次)?|批次相同|same[- ](?:lot|batch)',clause):
            lead=clause[:match.start()]
            # A future report explicitly contingent on documentary verification, never a present result.
            if (re.search(r'批号|条码|联结|证据|配对|凭证|记录',lead[-48:])
                    and re.search(r'(?:补齐|补查|查明|核实|核验|取得|提供)[^，,。；]{0,36}后[，, ]*(?:才能|才可|方可)(?:报告|判定|确认|认定)(?:已证实的|为)?$',lead)
                    and re.fullmatch(r'(?:参比|空白|对照)?(?:差值|关系|配对|结论|结果)?',clause[match.end():].strip())):
                continue
            before=re.split('[，,]',lead)[-1][-32:]
            after=clause[match.end():match.end()+24]
            if re.search(r'不能|未|无从|无证据|无法|缺|不确定|不证明|不等|不是|不代表|非|是否|待|若|假设|如果|暂按|需|没有|不足|未能|\b(?:not|no|if|unknown|cannot|whether)\b',before):
                continue
            if re.match(r'[^,，。；]{0,8}(?:未|不能|不明|无法|待|没有|证据不足|不确定|需核|无据|缺证|unknown|unconfirmed|not proved)',after):
                continue
            return True
    return False


def linked_control(book,refs):
    # Require a direct linkage or a shared explicit batch key across the actual cited rows.
    table={}
    control=r'空白|对照|参比|参考样|\b(?:blank|control|reference|ref)\b'
    for r in refs:
        if kind(book.by_path[r['path']],book.row(r['segment']))!='text':
            continue
        raw=r['quote']
        if asserts_pair(raw) and re.search(control,normal(raw)):
            return True
        if r['path'].lower().endswith(('.csv','.tsv')):
            table.setdefault(r['path'],{})[r['locator']]=raw
    found=[set(),set()]
    for path,lines in table.items():
        sep='\t' if path.lower().endswith('.tsv') else ','
        try:
            rows=[next(csv.reader([s],delimiter=sep,strict=True)) for s in lines.values()]
        except (csv.Error,StopIteration):
            continue
        fields={'batch','batch_id','batch_no','lot','lot_id','lot_no','批号','批次','批次号'}
        header=next((row for row in rows if any(normal(v).strip() in fields for v in row)),[])
        for pos,name in enumerate(header):
            if normal(name).strip() not in fields:
                continue
            for row in rows:
                if row==header or len(row)!=len(header):
                    continue
                tag=row[pos].strip()
                if normal(tag) not in {'','na','n/a','unknown','未记录','未知','-'}:
                    other=' '.join(row[:pos]+row[pos+1:])
                    found[bool(re.search(control,normal(other)))].add(tag)
    return bool(found[0] & found[1])


def consistency(book,qid,item,refs):
    """Limit hard stops to an unsupported link or a checkable difference contradiction."""
    parts=[item.get(k) for k in ('answer','limits','limitations','uncertainty','summary')]
    body='\n'.join(x if isinstance(x,str) else str(x) for x in parts if x)
    errors=[]
    if re.search(r'空白|对照|参比|参考样|\b(?:blank|reference|control)\b',normal(body)):
        if asserts_pair(body) and not linked_control(book,refs):
            errors.append('未见可回查的共同批号或明确配对证据。正文与限制都应区分同表参考值和未证实的同批关系。')
    text=unit_text(body).replace('−','-')
    number=r'[+-]?\d+(?:\.\d+)?'
    unit=r'[a-zA-ZμΩ%]+(?:/[a-zA-Zμ]+)?'
    equations=re.findall(r'(?<![\d.\-])('+number+r')\s*-\s*('+number+r')\s*=\s*('+number+r')\s*('+unit+r')',text)
    values=set()
    for x,y,z,u in equations:
        if Decimal(x)-Decimal(y)!=Decimal(z):
            errors.append('减法等式不成立，请回查原值与换算。')
        values.add((Decimal(z),u))
    if len(values)==1:
        expected,u=values.pop()
        pattern=r'(?:差值|净差|净增量|difference)\s*(?:为|等于|是|=|is)\s*[^0-9,.，。；;\n<>=]{0,24}?('+number+r')\s*('+unit+r')(?![\w/]|[ ]*[-+=])'
        for v,w in re.findall(pattern,text,re.I):
            try:
                if Decimal(convert(v,w,u))!=expected:
                    errors.append('正文和限制中差值与算式结果矛盾，请区分原值、参比读数和计算值。')
                    break
            except (ValueError,InvalidOperation):
                pass
    if errors:
        raise ValueError(str(qid)+' '+' '.join(errors))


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
        refs=list(references(a))
        if isinstance(a.get('answer'),str):
            consistency(book,qid,a,refs)
        if not q or not isinstance(a.get('answer'),str):
            continue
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
