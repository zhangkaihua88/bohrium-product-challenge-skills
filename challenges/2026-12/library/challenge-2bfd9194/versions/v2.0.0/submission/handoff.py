"""Final contract projection and evidence check; no automatic semantic answer generation."""
import json
import sys
from pathlib import Path
from library import audit
from vault import read, require, hashfile, inside
from indexer import citation


def fields(contract):
    """Recognize common formats. A prose contract must be read by a person/Agent."""
    if isinstance(contract,list):
        names = []
        for x in contract:
            n = x if isinstance(x,str) else (x.get('name') or x.get('field') or x.get('key')) if isinstance(x,dict) else None
            if isinstance(n,str) and n:
                names.append(n)
        return list(dict.fromkeys(names))
    if not isinstance(contract,dict):
        return []
    keys = []
    for k in ('properties','fields','required_fields','required','output_fields','required_keys'):
        v = contract.get(k)
        if isinstance(v,(list,dict)):
            keys.extend(fields(v) if isinstance(v,list) else list(v))
    return list(dict.fromkeys(keys)) if keys else list(contract)


def validate(v, schema, path='$'):
    if not isinstance(schema,dict):
        return
    types = schema.get('type')
    if types:
        ok = {'object':type(v)==dict,'array':type(v)==list,'number':type(v) in [float,int],
              'integer':type(v)==int,'string':type(v)==str,'boolean':type(v)==bool,'null':v is None}
        require(any(ok.get(t,True) for t in (types if isinstance(types,list) else [types])),path+' wrong type')
    if isinstance(schema.get('enum'),list):
        require(v in schema['enum'],path+' invalid value')
    if isinstance(v,dict):
        props = schema.get('properties',{})
        req = schema.get('required',[])
        if isinstance(req,list):
            for k in fields(req):
                require(k in v,path+' missing '+k)
        if isinstance(props,dict):
            if schema.get('additionalProperties') is False:
                require(v.keys()<=props.keys(),path+' unexpected keys '+repr(v.keys()-props.keys()))
            for k in v.keys() & props.keys():
                validate(v[k],props[k],path+'.'+k)
    if isinstance(v,list):
        require(len(v)>=schema.get('minItems',0),path+' too few rows')
        for i,x in enumerate(v):
            validate(x,schema.get('items'),f'{path}[{i}]')


def project(value, context):
    if isinstance(value,dict):
        if set(value)=={'$use'}:
            parts = value['$use']
            require(isinstance(parts,list) and parts and parts[0] in context, 'bad binding '+repr(parts))
            obj = context
            for k in parts:
                obj = obj[k]
            return obj
        return {k:project(v,context) for k,v in value.items()}
    if isinstance(value,list):
        return [project(v,context) for v in value]
    return value


def make(case,store,spec,output):
    report = audit(store)
    require('case_id' in case and 'output_contract' in case,'case_id and output_contract required')
    manifest = read(store/'manifest.json')
    require(manifest['case_id']==case['case_id'],'case mix-up')
    index = read(store/'index.json')
    citations = [citation(index,c) for c in spec.get('evidence',[])]
    terms = read(store/'searches.json')
    context = dict(manifest=manifest,inventory=manifest['entries'],report=report,searches=terms,
                   records=index['records'],catalog=read(store/'catalog.json'),tree=read(store/'tree.json'),
                   evidence=citations,summary=read(store/'summary.json'),relations=read(store/'relations.json'),
                   events=[json.loads(s) for s in (store/'events.jsonl').read_text('utf8').splitlines()])
    answer = project(spec['result'],context)
    require(isinstance(answer,dict),'result must be an object')
    require(answer.setdefault('case_id',case['case_id'])==case['case_id'],'wrong case_id')
    contract = case['output_contract']
    required = spec.get('keys',fields(contract))
    if isinstance(contract,dict) and isinstance(contract.get('required'),list):
        require(set(fields(contract['required']))<=answer.keys(),'missing required output fields')
    require(isinstance(required,list) and required and all(isinstance(k,str) for k in required),
            'supply explicit keys for a prose or nonstandard contract')
    missing = set(required)-answer.keys()
    require(not missing, 'missing original output fields '+str(sorted(missing)))
    validate(answer,contract)
    for check in spec.get('coverage',[]):
        expected = check['expected']
        rows = terms if check['field']=='$searches' else answer[check['field']]
        actual = [r[check['id']] for r in rows]
        require(len(actual)==len(set(actual)) and set(actual)==set(expected) and len(expected)==len(actual),
                f"ID mismatch {check['field']}: actual={actual}; expected={expected}")
    for path in spec.get('artifacts',[]):
        p = inside(output.parent,path)
        require(p.is_file() and p.stat().st_size,'missing artifact '+path)
    require(not output.resolve().is_relative_to(store.resolve()),'write result outside the sealed store')
    if answer.get('status') in ['complete','completed','success','ok']:
        require(not context['summary']['issues'],'unresolved inventory issues; specify a truthful partial status')
    payload = json.dumps(answer,ensure_ascii=False,allow_nan=False,indent=2)+'\n'
    require(json.loads(payload)==answer,'serialization failed')
    with output.open('x',encoding='utf8',newline='\n') as f:
        f.write(payload)
    require(read(output)==answer,'saved answer differs')
    return dict(case_id=case['case_id'],verified_fields=required,keys=list(answer),checked_quotes=len(citations),
                verified_searches=report['searches_replayed'],sha256=hashfile(output),
                scope='structural checks only; independently review meaning, completeness, permissions and uncertainty')


def main(args):
    cmd,*a = args
    if cmd=='inspect':
        c = read(a[0])
        out = dict(case_id=c.get('case_id'),available=list(c),output_contract=c.get('output_contract'),
                   suggested_keys=fields(c.get('output_contract')))
    elif cmd=='cite':
        store = Path(a[0])
        audit(store)
        out = [citation(read(store/'index.json'),c) for c in read(a[1])]
    elif cmd=='make':
        out = make(read(a[0]),Path(a[1]),read(a[2]),Path(a[3]))
    else:
        sys.exit('inspect CASE | cite STORE LIST.json | make CASE STORE BINDINGS.json NEW_RESULT.json')
    print(json.dumps(out,ensure_ascii=False,indent=2))


if __name__=='__main__':
    try:
        main(sys.argv[1:])
    except (ValueError,KeyError,IndexError,OSError,TypeError) as exc:
        sys.exit(f'FAILED {type(exc).__name__}: {exc}. Inspect the original contract and evidence.')
