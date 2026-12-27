"""Optional final contract check. Does not answer questions or infer missing evidence."""
from vault import require,dump,read,hashfile
import sys
from pathlib import Path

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


def finish(case,result,target,*,coverage=(),missing=()):
    """Validate contract and optional no-evidence rules before first write."""
    require(result['case_id']==case['case_id'],'wrong case ID')
    contract = case['output_contract']
    require(not (set(fields(contract))-set(result)), 'missing contract fields')
    validate(result,contract)
    for key,idkey,expected in coverage:
        seen = [r[idkey] for r in result[key]]
        require(len(set(seen))==len(seen)==len(expected) and set(seen)==set(expected),key+' ID mismatch')
    for key,idkey,rowid,expected in missing:
        rows = [r for r in result[key] if r[idkey]==rowid]
        require(len(rows)==1 and all(k in rows[0] and rows[0][k]==v for k,v in expected.items()),
                  'review missing-evidence representation for '+str(rowid))
    dump(target,result)
    require(read(target)==result,'result readback mismatch')
    return hashfile(Path(target))


if __name__=='__main__':
    if len(sys.argv)!=4:
        sys.exit('handoff.py CASE.json CANDIDATE.json NEW_RESULT.json')
    print(finish(read(sys.argv[1]),read(sys.argv[2]),sys.argv[3]))
