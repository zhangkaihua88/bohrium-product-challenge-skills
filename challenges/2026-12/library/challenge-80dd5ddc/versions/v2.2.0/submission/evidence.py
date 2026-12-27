"""Question scope, evidence provenance and strict table lookup. No network or external inference."""
from collections import Counter
from decimal import Decimal, InvalidOperation
import csv
import re
import unicodedata


def normal(s):
    return unicodedata.normalize('NFKC',str(s)).casefold()


def identifiers(text):
    # Bounded IDs. A12 must not match A120; scientific formulae can also match so use as hints.
    return {m.group().replace('-','') for m in re.finditer(
        r'(?<![a-z0-9])[a-z]{1,12}-?\d{1,8}(?:-?[a-z])?(?![a-z0-9])',normal(text))}


def intent(q):
    s=normal(q)
    old=bool(re.search(r'\b(?:historical|old|earlier|previous|obsolete|superseded|legacy|original)\b|历史|旧版|旧值|原先|早期|更正前|修订前',s))
    now=bool(re.search(r'\b(?:current|latest|now|valid|corrected|revised|approved)\b|现行|现在|目前|当前|有效版本|最新版|修订后|更正后',s))
    if old and (now or re.search(r'相较|相比|较旧|变化|相比旧|versus|compared to',s)):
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
        if self.intent=='current':
            possible=[n for n in possible if version(files[rows[n-1]['path']])>=0]
        if not possible:
            return 'no_eligible_text'
        if self.ids and not any(identifiers(rows[n-1]['text']) & self.ids for n in possible):
            return 'check_subject_in_context'
        return 'inspect_conditions_and_counterevidence'



def tables(rows,ids,path):
    """Return (header IDs, header cells, [(record IDs,cells)]) without inventing source lines."""
    md=path.lower().endswith(('.md','.markdown'))
    if not md and not path.lower().endswith(('.csv','.tsv')):
        return []
    lines=[]
    for n in ids:
        x=rows[n-1]
        if not lines or x['loc']!=rows[lines[-1][0][0]-1]['loc']:
            lines.append([[], ''])
        lines[-1][0].append(n)
        lines[-1][1]+=' '*max(0,x['offset']-len(lines[-1][1]))+x['text']
    if not md:
        records=[]
        reader=csv.reader((s+'\n' for _,s in lines),delimiter='\t' if path.lower().endswith('.tsv') else ',',strict=True)
        first=0
        for cells in reader:
            locs=tuple(n for ns,_ in lines[first:reader.line_num] for n in ns)
            first=reader.line_num
            if any(kind({'meta':{},'path':path},rows[n-1])!='text' for n in locs):
                raise ValueError('reference section inside data')
            records.append((locs,[v.strip() for v in cells]))
        return [(*records[0],records[1:])] if records else []
    result=[]
    def cells(line):
        text=line.strip().removeprefix('|')
        if text.endswith('|') and not text.endswith(r'\|'):
            text=text[:-1]
        return [v.strip().replace(r'\|','|') for v in re.split(r'(?<!\\)\|',text)]
    def following(i):
        return i+1<len(lines) and int(rows[lines[i+1][0][0]-1]['loc'][1:])==1+int(rows[lines[i][0][0]-1]['loc'][1:])
    i=0
    fence=''
    while i+1<len(lines):
        line=lines[i][1].lstrip()
        if line.startswith(('~~~','\x60\x60\x60')):
            fence='' if fence==line[:3] else line[:3]
        if not fence and '|' in line and following(i):
            h,bar=cells(line),cells(lines[i+1][1])
            if len(h)==len(bar) and all(re.fullmatch(r':?-{3,}:?',v) for v in bar):
                header=tuple(lines[i][0])
                data=[]
                i+=1
                while following(i) and '|' in lines[i+1][1]:
                    i+=1
                    data.append((tuple(lines[i][0]),cells(lines[i][1])))
                result.append((header,h,data))
        i+=1
    return result


def reply(m):
    """A terse factual response from an exact selection, with no inference or unit conversion."""
    req=m['selection']
    key='，'.join(str(k)+'='+str(v) for k,v in req['where'].items())
    label=key+' 的 '+req['field']
    if m['state']=='supported':
        answer=label+' 为 '+m['value']+'。'
        limits=f"仅限匹配的 {m['matched_rows']} 行，不能据此推定独立重复数。"
    elif m['state']=='conflict':
        answer=label+' 存在冲突（'+'、'.join(m['values'])+('等' if m['more_values'] else '')+'），无法确定唯一值。'
        limits='需复核原始测量、单位或更正记录。'
    else:
        answer='获准资料中无法确认'+label+'。'
        limits='核对条件、权限和缺失数据，补充可读原表。'
    if m['issues'] or not m['evidence']:
        limits+=' 范围 '+str(req['files'])+'。'
    if m['issues']:
        limits+=' '+str(m['issues'][0][1])
    return dict(answer=answer,limits=limits,evidence=m['evidence'])


def same_value(a,b):
    try:
        x,y=Decimal(a),Decimal(b)
        return x.is_finite() and y.is_finite() and x==y
    except (InvalidOperation,ValueError):
        return a==b


def measure(book,request,match_path):
    """Compare exact cells across eligible source versions. Never average conflicts."""
    if not isinstance(request,dict) or set(request)-{'files','field','where','mode','expect'}:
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
    matches,excluded,issues,visited=[],[],[],set()
    def selected(path):
        return any(match_path(path,pat) for pat in patterns)
    observed=set()
    for p,f in sorted(book.by_path.items(),key=lambda kv:kv[1].get("canonical")!=kv[0]):
        if not selected(p):
            continue
        observed.add(p)
        if not p.lower().endswith(('.csv','.tsv','.md','.markdown')) or not f.get('canonical') or f.get('integrity_issue'):
            issues.append([p,'not a verified table'])
            continue
        main=f['canonical']
        if kind(f,{'loc':'','section':''})!='text':
            excluded.append([p,'administrative or reference'])
            continue
        state=version(f)
        if ((mode=='eligible' and state<0) or (mode=='current' and state!=1)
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
        visited.add(main)
        groups=book.lex.tables.get(main,[])
        if not groups:
            issues.append([p,book.lex.table_errors.get(main,'no readable table')])
            continue
        valid=False
        for h,header,records in groups:
            if kind(f,book.row(h[0]))!='text' or not set(where).union([field])<=set(header):
                continue
            valid=True
            if len(header)!=len(set(header)):
                issues.append([p,'duplicate columns'])
                continue
            for ns,cells in records:
                if len(header)!=len(cells):
                    issues.append([p,'malformed row '+book.row(ns[0])['loc']])
                    continue
                d=dict(zip(header,cells))
                if not all(d[k]==str(v).strip() for k,v in where.items()):
                    continue
                val=d[field]
                if normal(val) in ('','null','na','n/a','nan','none','-','—','未测','缺失'):
                    issues.append([p,'missing value '+book.row(ns[0])['loc']])
                    continue
                matches.append((p,h,ns,val))
        if not valid:
            issues.append([p,'missing columns'])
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
    for p,h,n,val in order+additional:
        if len(proof)>=12:
            break
        tag=(p,val)
        if tag in seen:
            continue
        if h not in seen:
            proof.extend(book.cite(i,alias=p) for i in h)
            seen.add(h)
        proof.extend(book.cite(i,alias=p) for i in n)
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
        elif scope=='current' and not available:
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
