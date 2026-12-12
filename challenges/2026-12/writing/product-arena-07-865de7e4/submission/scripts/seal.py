"""Check a runtime result against the live contract, built source and evidence."""
import argparse
import csv
import json
import os
from pathlib import Path
import re
import sys
import tempfile
sys.dont_write_bytecode=True
from texproof import project,sha,read,invoke,unremark

def strict(file):
    def no_duplicates(pairs):
        d={}
        for k,v in pairs:
            if k in d:raise ValueError('duplicate key '+k)
            d[k]=v
        return d
    def invalid(v):raise ValueError('nonfinite: '+v)
    return json.loads(file.read_text(encoding='utf-8-sig'),object_pairs_hook=no_duplicates,parse_constant=invalid)

def keys(desc):
    if isinstance(desc,str):return [desc]
    if isinstance(desc,list):
        names=[]
        for item in desc:
            if isinstance(item,dict) and item.get('required') is False:continue
            names.extend(keys(item) if isinstance(item,str) else [next((item[k] for k in ('name','field','key','field_name','path') if isinstance(item,dict) and isinstance(item.get(k),str)),None)])
        return names
    if isinstance(desc,dict):return list(desc)
    return []

def contract(schema,result,errors,notes,path='$'):
    if isinstance(schema,list):schema={'required_fields':schema}
    if not isinstance(schema,dict):
        notes.append(path+' read natural-language contract manually')
        return
    if isinstance(schema.get('schema'),dict):
        contract(schema['schema'],result,errors,notes,path)
    kind=schema.get('type')
    opts={'string':str,'object':dict,'array':list,'integer':int,'number':(int,float),'null':type(None),'boolean':bool}
    if isinstance(kind,str) and kind in opts and (not isinstance(result,opts[kind]) or (kind in ('integer','number') and type(result)==bool)):
        errors.append(path+' expected '+kind)
        return
    if 'enum' in schema and result not in schema['enum']:errors.append(path+' enum')
    if 'const' in schema and result!=schema['const']:errors.append(path+' const')
    if isinstance(result,list):
        if len(result)<schema.get('minItems',0):errors.append(path+' too few items')
        if 'items' in schema:
            for i,v in enumerate(result):contract(schema['items'],v,errors,notes,path+f'[{i}]')
    if not isinstance(result,dict):return
    names=[]
    for k in ['required','required_fields','fields','required_keys','output_fields']:
        if k not in schema:continue
        names+=keys(schema[k])
        if isinstance(schema[k],list):
            for d in schema[k]:
                if not isinstance(d,dict):continue
                field=next((d[j] for j in ('name','field','key','field_name','path') if isinstance(d.get(j),str)),None)
                if field in result:
                    contract({j:v for j,v in d.items() if j!='required' or isinstance(v,list)},result[field],errors,notes,path+'.'+field)
    props=schema.get('properties',{})
    if 'properties' in schema and 'required' not in schema and path=='$':names+=list(props)
    if path=='$' and not names and 'schema' not in schema:
        names=[k for k in schema if k not in ['title','type','description','properties','additionalProperties','format','example','notes','instructions','$schema','$defs','optional_fields','required','fields','required_fields','required_keys','output_fields']]
    for k in names:
        if not isinstance(k,str):notes.append('unrecognized descriptor, check manually');continue
        if k in result:continue
        v=result
        for field in k.removeprefix('$.').split('.'):
            if not isinstance(v,dict) or field not in v:
                errors.append(path+' missing '+k)
                break
            v=v[field]
    for k,v in result.items():
        if k in props:contract(props[k],v,errors,notes,path+'.'+k)
        elif schema.get('additionalProperties') is False:errors.append(path+' unexpected '+k)
    if path=='$' and ('properties' in schema or '$schema' in schema):
        try:import jsonschema
        except ImportError:notes.append('jsonschema unavailable; partial schema checks')
        else:
            if '$ref' in json.dumps(schema) and re.search(r'"\$ref"\s*:\s*"(?!#)',json.dumps(schema)):
                notes.append('external schema references not resolved')
            else:
                standard=schema
                if '$schema' not in schema and isinstance(schema.get('required'),list):
                    literal=[k for k in schema['required'] if isinstance(k,str) and ('.' not in k or k in props or k in result)]
                    if literal!=schema['required']:
                        notes.append('nonstandard required descriptors checked separately')
                        standard=dict(schema,required=literal)
                try:jsonschema.validate(result,standard)
                except Exception as exc:errors.append(str(exc)[:380])
    if path=='$' and not names and not props:notes.append('confirm contract manually')

def inside(root,name):
    p=(root/name).resolve()
    if root.resolve() not in p.parents or not p.is_file():raise ValueError('missing or outside '+str(name))
    return p

def normalize(t):
    return re.sub(r'\s+','',t).replace('−','-')

def ordered(values,line):
    """Compare untransformed displayed cells in order, respecting signs and decimals."""
    pos=0
    line=line.replace('−','-')
    for v in values:
        if not v:return False
        m=re.search(r'(?<![\w.+-])'+re.escape(v)+r'(?![\w.]|,\d)',line[pos:])
        if not m:return False
        pos+=m.end()
    return True

def tables(spec,inputs,src,pages,errors):
    results=[]
    if not isinstance(spec,list) or not spec:raise ValueError('empty table specification')
    for rule in spec:
        path=inside(inputs,rule['source'])
        tex=unremark(read(inside(src,rule['tex'])))
        cols=rule['columns']
        if not isinstance(cols,list) or len(cols)<2:raise ValueError('give a row key and one or more columns')
        rows=csv.DictReader(read(path).splitlines(),delimiter='\t' if path.suffix.lower()=='.tsv' else ',')
        count=0
        for row in rows:
            count+=1
            cells=[row[k].strip() for k in cols]
            hits=[i for i,t in enumerate(tex.splitlines(),1) if '&' in t and ordered(cells,t)]
            vis=[j for j,page in enumerate(pages,1) for line in page.splitlines() if ordered(cells,line)]
            if len(hits)!=1 or len(vis)!=1:errors.append(f'{path.name} row {rows.line_num}: expected one exact ordered row in TeX and PDF')
            results.append(dict(source=rule['source'],line=rows.line_num,values=cells,tex_lines=hits,pages=vis))
        if not count:errors.append('no rows in '+path.name)
    return results

def declared(data,out,src,main,pdf,errors):
    """Only bind explicit product paths; prose and input evidence may name other files."""
    for k,v in data.items():
        if k in ('files','artifacts','deliverables','outputs') and isinstance(v,(list,dict)):
            for f in (v.values() if isinstance(v,dict) else v):
                path=f.get('path',f.get('file','')) if isinstance(f,dict) else f
                if isinstance(path,str) and re.search(r'\.\w{1,8}$',path) and '\n' not in path:
                    inside(out,path)
        if not isinstance(v,str) or '\n' in v:continue
        if k in ('manuscript','paper','main_tex','tex_path','source_file') and v.lower().endswith('.tex'):
            if inside(out,v)!= (src/main).resolve():errors.append(k+' is not the built manuscript')
        if k in ('pdf','pdf_path','preview_pdf','output_pdf') and v.lower().endswith('.pdf'):
            if inside(out,v)!=pdf.resolve():errors.append(k+' is not the verified PDF')

def verify_pins(pins,inputs,src,pages,errors):
    if not isinstance(pins,list) or not pins:raise ValueError('supply a nonempty array of pins')
    checks=[]
    for i,x in enumerate(pins,1):
        p=inside(inputs,x['source'])
        text=read(p) if p.suffix.lower()!='.pdf' else invoke(['pdftotext','-layout',p.name,'-'],p.parent,25)[1]
        quote=x['quote']
        if not quote or quote not in text:
            errors.append(f'pin {i} source quote missing')
            continue
        target=inside(src,x['tex'])
        rendered=unremark(read(target))
        if not x['anchor'] or x['anchor'] not in rendered:
            errors.append(f'pin {i} target fragment missing')
            continue
        hit={'id':i,'source_sha256':sha(p),'source_line':1+text[:text.index(quote)].count('\n'),
             'tex_line':1+rendered[:rendered.index(x['anchor'])].count('\n')}
        if text.count(quote)>1:hit['ambiguous_source']=True
        if x.get('verbatim'):
            for token in x['verbatim']:
                if not token or token not in quote or token not in x['anchor'] or (x.get('pdf') and token not in x['pdf']):
                    errors.append(f'pin {i}: {token!r} not preserved across specified fragments')
        if p.suffix.lower()=='.pdf':hit['source_page']=1+text[:text.index(quote)].count('\f')
        if x.get('pdf'):
            hit['pages']=[j for j,t in enumerate(pages,1) if normalize(x['pdf']) in normalize(t)]
            if not hit['pages']:errors.append(f'pin {i} rendered fragment missing')
        checks.append(hit)
    return checks

def check(args):
    data=strict(args.draft)
    case=strict(args.case)
    errors,notes=[],[]
    report={'errors':errors,'notes':notes,'pins':[]}
    if not isinstance(data,dict):raise ValueError('expected result object')
    if 'case_id' not in case or case['case_id'] is None or data.get('case_id')!=case['case_id']:errors.append('case_id mismatch')
    if args.attach_build:
        if not args.build:raise ValueError('attach-build requires --build')
        log=strict(args.build/'build.json')
        if args.attach_build not in data or not isinstance(data[args.attach_build],dict):
            raise ValueError('select an existing object field for build metadata')
        block=data[args.attach_build]
        block.update(engine=log['engine'],versions=log['versions'],converged=log['converged'],
                     commands=[s['argv'] for s in log['steps']],exit_codes=[s['code'] for s in log['steps']],
                     warnings=log.get('final_tex',[])+log.get('backend_notes',[]),
                     pdf_sha256=log.get('pdf',{}).get('sha256'))
    contract(case.get('output_contract'),data,errors,notes)
    pages=[]
    if args.build:
        log=strict(args.build/'build.json')
        if log['status']!='compiled' or not log.get('converged'):errors.append('build status '+log['status'])
        if not args.src or not args.pdf:errors.append('supply --src and --pdf with --build')
        else:
            expected=log['sources']
            declared(data,(args.save or args.draft).parent,args.src,log['main'],args.pdf,errors)
            found={k:sha(p) for k,p in project(args.src,Path(log['main']).stem,any(n.endswith('.bbl') for n in expected)).items()}
            if found!=expected:errors.append('source tree changed after build')
            if not args.pdf.is_file() or sha(args.pdf)!=log.get('pdf',{}).get('sha256'):errors.append('PDF missing or stale')
            else:
                rc,text=invoke(['pdftotext','-layout','-enc','UTF-8',args.pdf.name,'-'],args.pdf.parent,20)
                if rc:notes.append('PDF text unavailable, inspect rendered pages')
                else:pages=text.split('\f')
    else:notes.append('contract only; no build confirmed')
    if args.pins:
        if not args.src:raise ValueError('pins require --src')
        report['pins']=verify_pins(strict(args.pins),args.case.parent,args.src,pages,errors)
    else:notes.append('no literal evidence checks requested')
    if args.tables:
        if not args.src or not pages:raise ValueError('tables need --src and readable built PDF')
        report['tables']=tables(strict(args.tables),args.case.parent,args.src,pages,errors)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if errors:return 1
    if args.save:
        if args.partial:
            if args.save.exists():raise ValueError('partial checkpoint cannot overwrite previous output')
            if str(data.get('status','')).lower() not in ('partial','incomplete','部分完成','未完成'):
                raise ValueError('partial checkpoint needs an explicit partial status')
        elif not args.build:raise ValueError('save requires checked build or --partial')
        dest=args.save
        dest.parent.mkdir(exist_ok=True,parents=True)
        with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as tmp:
            tmp.write((json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode())
        os.replace(tmp.name,dest)
    return 0

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('case',type=Path)
    p.add_argument('draft',type=Path)
    p.add_argument('--partial',action='store_true',help='first incomplete checkpoint, refuses overwrite')
    p.add_argument('--attach-build',metavar='KEY',help='fill existing, flexible object from final build.json')
    for k in ('build','src','pdf','pins','tables','save'):p.add_argument('--'+k,type=Path)
    try:sys.exit(check(p.parse_args()))
    except (ValueError,TypeError,OSError,KeyError,AttributeError) as e:sys.exit('check failed: '+str(e))
