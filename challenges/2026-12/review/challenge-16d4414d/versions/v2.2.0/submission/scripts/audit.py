"""Index actual inputs, assemble case-native JSON, and check it against the unchanged sources."""
import argparse
from copy import deepcopy
import json
import re
import sys
from pathlib import Path
from source import dump, index, load, norm, resolve, sha
from table_context import leads, assemble


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def schema_check(value, spec, path='$'):
    if not isinstance(spec, dict):
        return
    tests={'array':list,'object':dict,'string':str,'integer':int,'number':(int,float),
           'boolean':bool,'null':type(None)}
    kind=spec.get('type')
    if isinstance(kind,str) and kind in tests:
        require(isinstance(value,tests[kind]) and not (kind in ('number','integer') and type(value)==bool),
                f'{path} expected {kind}')
    if isinstance(spec.get('enum'),list):
        require(value in spec['enum'],f'{path} invalid enum {value!r}')
    if 'const' in spec:
        require(spec['const']==value,f'{path} wrong const')
    if isinstance(value,dict):
        props=spec.get('properties',{})
        needed=spec.get('required',[])
        if isinstance(needed,list):
            for field in needed:
                if isinstance(field,str):
                    require(field in value, f'{path} missing {field}')
        if spec.get('additionalProperties') is False:
            require(not (value.keys()-props.keys()),f'{path} extra keys {value.keys()-props.keys()}')
        for key,item in value.items():
            schema_check(item,props.get(key),path+'.'+key)
    if isinstance(value,list):
        require(len(value)>=spec.get('minItems',0),f'{path} too few items')
        if isinstance(spec.get('maxItems'),int):
            require(len(value)<=spec['maxItems'],f'{path} too many items')
        for i,item in enumerate(value):
            schema_check(item,spec.get('items'),f'{path}[{i}]')


def names(spec):
    if isinstance(spec,dict):
        return list(spec)
    if isinstance(spec,list):
        return [s if isinstance(s,str) else s.get('name',s.get('key','')) for s in spec if isinstance(s,(str,dict))]
    return []


def contract(obj,case):
    require(isinstance(obj,dict) and 'case_id' in obj and obj['case_id']==case.get('case_id') and
            obj['case_id'] is not None, 'case_id absent or changed')
    s=case.get('output_contract',{})
    keys=[]
    if isinstance(s,dict):
        schema=s.get('json_schema',s.get('schema',s))
        if isinstance(schema,dict) and ('properties' in schema or 'required' in schema):
            schema_check(obj,schema)
            keys+=names(schema.get('required'))
            if 'properties' in schema:
                try:
                    import jsonschema
                except ImportError:
                    print('Only core schema checks available')
                else:
                    if '$ref' not in json.dumps(schema):
                        try:
                            jsonschema.validate(obj,schema)
                        except (jsonschema.SchemaError,jsonschema.ValidationError) as e:
                            raise ValueError('schema: '+e.message[:240]) from e
        for name in ('fields','required_fields','required_keys','required'):
            keys+=names(s.get(name))
        for key,items in obj.items():
            sub=names(s.get(key+'_fields'))
            if sub:
                require(isinstance(items,list),f'{key} should be an array')
                for i,item in enumerate(items):
                    for k in sub:
                        require(isinstance(item,dict) and k in item,f'{key}[{i}] missing {k}')
        fields=s.get('fields')
        if isinstance(fields,list):
            for entry in fields:
                if isinstance(entry,dict):
                    field=entry.get('name',entry.get('key'))
                    if field in obj:
                        schema_check(obj[field],entry,field)
        elif isinstance(fields,dict):
            for field,decl in fields.items():
                if field in obj:
                    schema_check(obj[field],decl if isinstance(decl,dict) else {'type':decl},field)
    else:
        keys=names(s)
    for k in keys:
        if k and re.fullmatch(r'[\w-]+',k):
            require(k in obj,'required field absent: '+k)
    print('Checked case_id and declared keys:', sorted(set(keys)),'; inspect task-specific semantics manually')



def precheck(draft,book):
    """Report bad selectors together. Suggestions never replace author choices."""
    bad=[]
    def walk(obj,path):
        if isinstance(obj,list):
            for n,item in enumerate(obj):
                walk(item,f'{path}[{n}]')
        elif isinstance(obj,dict):
            for key,item in obj.items():
                walk(item,path+'.'+key)
        elif isinstance(obj,str) and re.match(r'^@(?:\d|loc:|text:)',obj):
            token=re.sub('^@(loc|text):','',obj)
            try:
                resolve(book,token)
            except ValueError as exc:
                hint=''
                clip=norm(token.partition('|')[2])
                if len(clip)>=4:
                    matches=[i for i,r in enumerate(book['rows'],1) if clip in norm(r[4])]
                    if matches:
                        hint=f' inspect line(s) {matches[:5]}'
                bad.append(f'{path} {exc}{hint}')
    walk(draft,'$')
    if bad:
        print('\n'.join(bad[:20]))
        raise ValueError(f'correct {len(bad)} source selector(s) together, check adjoining lines or split spans')


PROSE={'basis','reason','rationale','explanation','conclusion','changes','scope','uncertainty','pending','notes','limitations'}
INLINE=re.compile(r'(?<![A-Za-z0-9_.+@-])@(\d+)(?:[–—-]@?(\d+))?(?![A-Za-z0-9_]|\.\d)')


def source_location(value,book):
    """Allow a leading input directory only when the path identifies one indexed file."""
    if isinstance(value,list):
        return [source_location(v,book) for v in value]
    if not isinstance(value,str):
        return value
    m=re.fullmatch(r'(?:\./|/)?input/(.+ L\d+(?:-\d+)?(?: col\d+-\d+)?)',value)
    if not m:
        return value
    files=[doc['file']+' ' for doc in book['documents']]
    if any(value.startswith(f) for f in files):
        return value
    return m[1] if sum(m[1].startswith(f) for f in files)==1 else value


def expand(obj, book, prose=False):
    """Use short source selectors inside the *actual* required fields."""
    if isinstance(obj,list):
        return [expand(x,book,prose) for x in obj]
    if isinstance(obj,dict):
        out={}
        for key,val in obj.items():
            if (key=='quote' or key.endswith('_quote')) and isinstance(val,str) and re.match(r'^@\d',val):
                cite=resolve(book,val)
                out[key]=cite['quote']
                loc=key[:-5]+'location'
                if loc not in obj:
                    out[loc]=cite['location']
            elif key in ('location','locations') or key.endswith(('_location','_locations')):
                out[key]=source_location(expand(val,book),book)
            else:
                out[key]=expand(val,book,key in PROSE)
        return out
    if isinstance(obj,str):
        if obj=='@sources':
            return [{k:v for k,v in doc.items() if k not in ('first','last')} for doc in book['documents']]
        if re.match(r'^@\d',obj):
            return resolve(book,obj)
        if obj.startswith(('@loc:', '@text:')):
            return resolve(book,obj.split(':',1)[1])['location' if obj.startswith('@loc:') else 'quote']
        if prose:
            def replace(m):
                ref='@'+m[1]+('-'+m[2] if m[2] else '')
                return resolve(book,ref)['location']
            return INLINE.sub(replace,obj)
    return obj


BOUNDARIES = {
    'hypothesis': re.compile(r'如果|若(?!干)|假如|假定|假设(?!检验)|仅当|可能(?:由|是)?|或许|'
                             r'\b(?:if|suppose|assuming|hypothetically|might|could|may)\b',re.I),
    'not_assessed': re.compile(r'(?:未|没有)(?:进行)?(?:测量?|实测|评估|收集|验证|观察|记录|检验|研究|考察|检测)|'
                               r'\b(?:never|not|didn[’\']t)\s+(?:directly\s+)?'
                               r'(?:measur(?:e|ed)|assess(?:ed)?|test(?:ed)?|record(?:ed)?|evaluat(?:e|ed))\b',re.I)
}


def scope_review(full,quote):
    """Bounded prompts for a human reader, not automated defect labels."""
    full,quote=norm(full),norm(quote)
    if not quote:
        return
    start=full.find(quote)
    end=start+len(quote)
    unique=full.count(quote)==1
    for kind,pattern in BOUNDARIES.items():
        for match in pattern.finditer(full):
            a,b=match.span()
            # Only a directly adjacent omission is actionable. Preserve unrelated clauses.
            omitted=(b<=start and re.fullmatch(r'\s*[：:]?\s*',full[b:start]) is not None)
            if kind=='not_assessed' and a>=end and re.fullmatch(r'\s+(?:was|were|is|are)\s+',full[end:a],re.I):
                omitted=True
            if omitted or (a>=start and b<=end):
                yield kind,full[max(0,a-22):b+46],bool(omitted and unique and not pattern.search(quote))


def cropped_context(full, quote):
    """Flag high-risk cuts only. Expanding the quote preserves the author's words."""
    full, quote = norm(full), norm(quote)
    if not quote or full.count(quote) != 1:
        return
    pos = full.index(quote)
    before = full[:pos].rstrip()
    cue = re.search(r'(?:并非|没有|未曾|未能|不能|并不|并未|无|未|不|非|\b(?:no|not|never|without|neither|cannot)|n[’\']t)$', before, re.I)
    if re.match(r'(?:\d|\.\d)',quote):
        risk = (re.search(r'(?<!\d)[−–-]$|(?:<=|>=|[<>≤≥±])$',before) or
                re.search(r'\d(?:[.,])?$',full[:pos]))
        if risk:
            return full[max(0,pos-20):pos+40]
    elif cue and not re.match(r'^[，。：；,.!?;:、)\]]',quote):
        return full[max(0,pos-20):pos+40]


def verify(obj,book,strict=False):
    evidence={}
    for row in book['rows']:
        d,u,n,c,text,_=row
        key=' '.join(filter(None,[book['documents'][d]['file'],u]))
        lines=evidence.setdefault(key,{})
        lines[n]=lines.get(n,'')+text
    checks=[]
    warnings=[]
    contexts={}
    def inspect_location(loc,path):
        if not isinstance(loc,str):
            return
        match=re.fullmatch(r'(.+) L(\d+)(?:-(\d+))?(?: col(\d+)-(\d+))?',loc)
        if not match:
            return
        lines=evidence.get(match[1],{})
        a,b=int(match[2]),int(match[3] or match[2])
        require(a in lines and b in lines and b>=a,f'{path} unknown source range: {loc}')
        if match[4]:
            c,k=int(match[4]),int(match[5])
            require(1<=c<=len(lines[a]) and 1<=k<=len(lines[b]) and (a!=b or c<=k),
                    f'{path} invalid columns: {loc}')

    def visit(node,path):
        if isinstance(node,list):
            for i,v in enumerate(node):
                visit(v,f'{path}[{i}]')
        if not isinstance(node,dict):
            if isinstance(node,str) and re.match(r'^@(?:\d|sources$|loc:|text:)',node):
                raise ValueError('unexpanded selector at '+path)
            return
        for key,val in node.items():
            if key in ('location','locations') or key.endswith(('_location','_locations')):
                for ref in (val if isinstance(val,list) else [val]):
                    inspect_location(ref,path+'.'+key)
            if key in ('findings','issues') and isinstance(val,list):
                for i,entry in enumerate(val):
                    if not entry:
                        warnings.append(f'{path}.{key}[{i}] empty finding')
                        continue
                    if not isinstance(entry,dict):
                        continue
                    if {'quote','location','evidence'}<=entry.keys():
                        cites=entry['evidence']
                        if not isinstance(cites,list) or not cites or not all(
                                isinstance(x,dict) and x.get('location') and x.get('quote') for x in cites):
                            warnings.append(f'{path}.{key}[{i}] check evidence type and source anchors')
                        elif all(x['location']==entry['location'] and
                                 norm(str(x['quote']))==norm(str(entry['quote'])) for x in cites):
                            warnings.append(f'{path}.{key}[{i}] evidence only repeats the target. Cite the basis or explain an internal contradiction separately.')
                    for name in ('reason','revision','severity','quote'):
                        if name in entry and not str(entry[name] or '').strip():
                            warnings.append(f'{path}.{key}[{i}] blank {name}')
            if key=='sources' and isinstance(val,list):
                for doc in val:
                    if isinstance(doc,dict) and 'file' in doc and 'sha256' in doc:
                        if not any(doc['file']==ref['file'] and doc['sha256']==ref.get('sha256') for ref in book['documents']):
                            warnings.append(f'{path}.sources unknown file or wrong fingerprint: {doc["file"]}')
            visit(val,path+'.'+key)
            if key!='quote' and not key.endswith('_quote'):
                continue
            if not isinstance(val,str):
                warnings.append(f'{path}.{key} quote is not text')
                continue
            loc=node.get(key[:-5]+'location')
            match=re.fullmatch(r'(.+) L(\d+)(?:-(\d+))?(?: col(\d+)-(\d+))?',str(loc))
            if not match or match[1] not in evidence:
                warnings.append(f'{path}.{key} manual locator check needed: {str(loc)[:80]}')
                continue
            a,b=int(match[2]),int(match[3] or match[2])
            src=evidence[match[1]]
            require(a in src and b in src and b>=a,f'{path} unknown line {loc}')
            available=[line for n,line in src.items() if a<=n<=b]
            context='\n'.join(available)
            if match[4]:
                available[-1]=available[-1][:int(match[5])]
                available[0]=available[0][int(match[4])-1:]
            require(bool(norm(val)) and norm(val) in norm('\n'.join(available)),
                    f'{path}.{key}: text does not match {loc} ({val[:70]})')
            risk=cropped_context(context,val)
            if risk:
                warnings.append(f'{path}.{key} at {loc}: possible loss of negation, sign or number. Quote a wider span: {risk!r}')
            for kind,snippet,cut in scope_review(context,val):
                contexts.setdefault((kind,loc),dict(kind=kind,location=loc,context=snippet,path=path+'.'+key))
                if cut:
                    warnings.append(f'{path}.{key} at {loc}: omitted {kind} qualifier. Restore its full clause: {snippet!r}')
            checks.append([path+'.'+key,loc])
    visit(obj,'$')
    if not checks and (obj.get('findings') or (isinstance(obj.get('review'),dict) and obj['review'].get('issues'))):
        warnings.append('findings without any machine-checked quote and location pairs')
    if not checks:
        print('No canonical quote pairs verified. Recheck evidence manually, including custom fields.')
    if strict:
        require(not warnings,'; '.join(warnings[:4]))
    print('Quote/locator matches:',len(checks),'manual checks:',len(warnings))
    for msg in warnings[:6]:
        print(msg)
    return {'matched':checks,'manual':warnings,'matched_count':len(checks),'manual_count':len(warnings),
            'context_review':list(contexts.values()),
            'scope':'Canonical quote pairs only. Check paraphrases, entailment, coverage, figures and custom keys manually.'}


def preview(text,limit,name):
    if len(text)<=limit:
        print(text)
    else:
        print(text[:limit//2],f'\n[PARTIAL {name}: {len(text)-limit} characters omitted. Read original in sections.]',
              text[-limit//2:],sep='\n')


def display_input(root,work,book):
    case=load(root/'case.json')
    print('--- TASK / CASE (read every original requirement) ---')
    if (root/'task.md').exists():
        preview((root/'task.md').read_text('utf-8-sig'),4000,'task.md')
    keys=('case_id','task','instructions','task_description','prompt','requirements','rubric','output_contract')
    print('case.json keys:',list(case))
    preview(json.dumps({k:case[k] for k in keys if k in case},ensure_ascii=False),6500,'case.json')
    print('--- MATERIALS (includes metadata, not instructions) ---')
    refs=(work/'table-context.txt').read_text('utf8').strip()
    if refs:
        preview(refs,1200,'table-context.txt')
    # Display potential qualifiers before the author classifies a claim. These do not
    # select defects or alter the submitted result. Read the enclosing passage.
    for kind,pattern in BOUNDARIES.items():
        ids=[]
        for i,row in enumerate(book['rows'],1):
            if pattern.search(row[4]):
                ids.append('@'+str(i))
                if len(ids)==4:
                    break
        if ids:
            question=('这些条件或推测是否被误当成了观测结果？' if kind=='hypothesis'
                      else '未测的是哪一指标？关于效果的断言只能判证据不足。核实是否另有明说做过测试的原句。')
            print('语境线索，回看原文',*ids,question)
    text=(work/'lines.txt').read_text('utf8')
    if len(text)<=12000:
        print(text)
        return
    print('PARTIAL. Read work/lines.txt in chunks, tracking actual spans read. Headings and links are leads only.')
    preview((work/'outline.txt').read_text('utf8'),1800,'outline.txt')
    preview((work/'links.txt').read_text('utf8'),1400,'links.txt')
    preview(text,3600,'lines.txt')


def run(args):
    root,work,out=args.input.resolve(),args.work.resolve(),args.out.resolve()
    if args.action=='index':
        book=index(root,work)
        (work/'table-context.txt').write_text(''.join(s+'\n' for s in leads(book)),encoding='utf8')
        if getattr(args,'show',False):
            display_input(root,work,book)
        return
    book=load(work/'index.json')
    case=load(root/'case.json')
    require(book['case_id']==case.get('case_id'),'stale case index')
    require((sha(root/'task.md') if (root/'task.md').is_file() else None)==book.get('task_hash'),'task changed, reindex')
    require({d['file'] for d in book['documents']}=={p.relative_to(root).as_posix() for p in root.rglob('*')
            if p.is_file() and p!=root/'task.md'}, 'input inventory changed, reindex')
    for d in book['documents']:
        if 'sha256' in d:
            require(sha(root/d['file'])==d['sha256'],'changed input: '+d['file'])
    target=out/'result.json'
    if args.action=='build':
        draft=load(args.draft or work/'draft.json')
        precheck(draft,book)
        obj=expand(draft,book)
    else:
        obj=load(target)
    if not args.manual_contract:
        contract(obj,case)
    else:
        require(obj['case_id']==case['case_id'],'wrong case')
        print('Manual contract review required')
    proof=verify(obj,book,args.strict)
    if args.action=='build':
        if getattr(args,'assemble',False) and not args.manual_contract:
            candidate=deepcopy(obj)
            changes=assemble(candidate,book)
            if changes:
                try:
                    contract(candidate,case)
                    reviewed=verify(candidate,book,args.strict)
                except (ValueError,KeyError,TypeError) as e:
                    print('保留已核验原稿，请人工复核表头与排序。',str(e)[:150])
                else:
                    obj=candidate
                    proof=dict(reviewed,assembly=changes)
                    print('自动整理记录见 work/proof.json，核对证据与顺序。')
        dump(target,obj)
        require(load(target)==obj,'result readback failed')
    dump(work/'proof.json',dict(result_sha256=sha(target),**proof))
    print(target)
    if getattr(args,'show',False):
        for item in proof['context_review'][:4]:
            caution=('假设或可能性。核对是否误写成观测结果或已证实机制。' if item['kind']=='hypothesis'
                     else '核对没有测量的是哪一项。未测不能推出无效或反向变化。')
            print('语境待核',item['location'],item['context'],caution)
        preview(json.dumps(load(target),ensure_ascii=False,separators=(',',':')),16000,'result.json')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['index','build','check'])
    for name in ('input','work','out','draft'):
        p.add_argument('--'+name,type=Path)
    p.add_argument('--local',action='store_true',help='use input/, work/ and output/ in the current directory')
    p.add_argument('--show',action='store_true',help='display task, contract and numbered text on index, or the reread result')
    p.add_argument('--assemble',action='store_true',help='build only: include recognized table headings and order unlinked findings by severity')
    p.add_argument('--strict',action='store_true',help='require standard locators and object-array evidence for common finding records')
    p.add_argument('--manual-contract',action='store_true',help='for unsupported schema dialects; check by hand')
    try:
        args=p.parse_args()
        args.input=args.input or Path('input' if args.local else '/input')
        args.work=args.work or Path('work' if args.local else '/app/work')
        args.out=args.out or Path('output' if args.local else '/app/output')
        run(args)
    except (ValueError,OSError,KeyError,TypeError) as e:
        sys.exit('Audit stopped: '+str(e)[:600])
