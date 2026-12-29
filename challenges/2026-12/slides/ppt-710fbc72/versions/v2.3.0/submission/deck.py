#!/usr/bin/env python3
"""Inspect all files, make a plan, then adapt an editable presentation and render it."""
import argparse, json, sys, subprocess, shutil, platform, traceback, os, tempfile, csv
from pathlib import Path
from copy import deepcopy
from oox import *
from compose import build, lines
from check import inspect, convert, pdfcheck, office, squish, exhibit_pairs, overview

from geometry import types as asset_types,choose_layout
from paginate import adapt, LIMIT, fixed_seconds, constraints, sentences, NUMBER
VERSION='2.3.0'
def write(path,obj):
    path.parent.mkdir(exist_ok=True,parents=True)
    data=json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n'
    tmp=path.with_name('.'+path.name+'.tmp')
    tmp.write_text(data,'utf-8')
    tmp.replace(path)
def read(path):return json.loads(path.read_text('utf-8-sig'))
def fileof(root,name):
    if not isinstance(name,str) or not name:raise ValueError('identify the actual input file')
    p=(root/name).resolve()
    if not p.is_relative_to(root):raise ValueError('input path outside input folder '+name)
    if not p.is_file():raise FileNotFoundError(name)
    return p
def extract(f):
    ext=f.suffix.lower()
    if ext=='.pdf':
        try:
            import fitz
            with fitz.open(f) as d:return [p.get_text(sort=True) for p in d]
        except ImportError:
            if shutil.which('pdftotext'):
                return subprocess.run(['pdftotext','-layout',str(f),'-'],check=True,capture_output=True,timeout=90).stdout.decode('utf8','replace').split('\f')
            raise
    if ext=='.docx':
        with zipfile.ZipFile(f) as z:
            return ['\n'.join(''.join(p.itertext()) for p in parse(z.read('word/document.xml')).findall('.//{*}p'))]
    if ext=='.xlsx':
        import openpyxl
        wb=openpyxl.load_workbook(f,read_only=True,data_only=True)
        result=[ws.title+'\n'+'\n'.join('\t'.join('' if v is None else str(v) for v in row) for row in ws.values) for ws in wb]
        wb.close()
        return result
    if ext in ('.md','.txt','.tex','.json','.csv','.tsv','.yaml','.yml','.jsonl','.html','.xml','.rst'):
        s=f.read_text('utf-8-sig')
        if ext=='.json':s=json.dumps(json.loads(s),ensure_ascii=False,indent=2)
        return [s]
    return []
def choosefile(c,paths,typ):
    keys=['template','template_pptx','template_path','target_template','template_file','template_deck','master','模板','母版'] if typ=='template' else ['starter','starting_deck','draft','source_pptx','starter_pptx','starter_deck','input_deck','original_deck','starting_pptx','起稿','原稿']
    def walk(obj):
        if isinstance(obj,list):
            for v in obj:yield from walk(v)
        if isinstance(obj,dict):
            for key,val in obj.items():
                if key.lower() in keys:yield val
            if str(obj.get('role',obj.get('type',''))).lower() in keys:yield obj
    def resolve(v):
        if isinstance(v,dict):v=next((v[k] for k in ('path','file','filename','relative_path','name') if v.get(k)),None)
        if not isinstance(v,str):return
        v=v.replace('\\','/')
        exact=[p for p in paths if p==v or v.endswith('/'+p)]
        leaf=[p for p in paths if p.rsplit('/',1)[-1]==v.rsplit('/',1)[-1]]
        if len(exact)==1:return exact[0]
        if len(leaf)==1:return leaf[0]
    for meta in [c]+[c.get(k) for k in ('files','input','inputs','materials','artifacts','resources')]:
        hits={name for v in walk(meta) if (name:=resolve(v))}
        if len(hits)==1:return hits.pop()
    pattern=r'template|target|模板|母版|\.potx$' if typ=='template' else r'original|old|start|draft|base|source|初稿|原稿|起始|起稿'
    a=[p for p in paths if re.search(pattern,Path(p).name,re.I)]
    if len(a)==1:return a[0]
def contract(c):
    spec=c.get('output_contract',[])
    if isinstance(spec,dict):
        for k in ('required','required_fields','fields','properties','keys','required_keys','必填字段'):
            if k in spec:spec=spec[k];break
        if isinstance(spec,dict):spec=list(spec)
    if isinstance(spec,str):spec=re.findall(r'[\x60"]([\w.-]+)[\x60"]',spec)
    if not isinstance(spec,list):return []
    return [str(k) for a in spec if (k:=(a.get('name') or a.get('field') or a.get('key')) if isinstance(a,dict) else a)]
def picknum(c,keys,default):
    return next((int(c[k]) for k in keys if str(c.get(k,'')).isdigit()),default)
def inventory(root,work,c,disp):
    docs={}
    decks={}
    files=[]
    errors=[]
    scan=work/'sources'
    scan.mkdir(parents=True,exist_ok=True)
    for i,f in enumerate(sorted(root.rglob('*')),1):
        if not f.is_file() or f.is_symlink():continue
        name=f.relative_to(root).as_posix()
        row={'file':name,'bytes':f.stat().st_size,'sha256':sha(f.read_bytes())}
        files.append(row)
        try:
            if f.suffix.lower() in ('.pptx','.potx'):
                decks[name]=Book(f)
                d=decks[name].summary()
                row['inventory']='sources/%03d.json'%i
                write(work/row['inventory'],d)
                docs[name]=['\n'.join(q['text']+' '+' '.join(str(t) for t in q.get('values',[])) for q in p['objects'])+'\n'+p.get('notes','') for p in d['pages']]
                if disp:
                    print(name,d['size'],'pt;',row['inventory'])
                    for l in d['layouts']:
                        print(' L%d'%l['no'],l['name'],'sample',l['sample_pages'],' '.join('%s#%d'%(s['type'],s['idx']) for s in l['slots']))
                    for p in d['pages'][:24]:
                        print(' P%d L%s'%(p['page'],p['layout']),str([(q['id'],q['kind'],q['text'][:65],q.get('values',[])[:12]) for q in p['objects']])[:500])
                continue
            pages=extract(f)
            if pages:
                docs[name]=pages
                row['pages']=len(pages)
                row['index']='sources/%03d.txt'%i
                (work/row['index']).write_text('\n'.join('=== '+name+' p.'+str(j)+' ===\n'+'\n'.join(str(k)+'\t'+v for k,v in enumerate(s.splitlines(),1)) for j,s in enumerate(pages,1)),'utf-8')
                if not any(s.strip() for s in pages):errors.append(name+' no extractable text, inspect rendered pages')
                if disp:print(name,'=>',row['index'],len(pages),'parts\n',pages[0][:2000 if f.name in ('task.md','case.json') else 480])
            elif disp:print(name,'binary or unsupported; inspect original')
        except Exception as e:errors.append(name+': '+str(e)[:130])
    write(work/'index.json',dict(files=files,issues=errors,office=office(),contract=contract(c)))
    if disp:print('LibreOffice',bool(office()),'issues',errors)
    return files,decks,docs,errors

def makeplan(c,decks):
    template=choosefile(c,decks,'template')
    starter=choosefile(c,decks,'starter')
    if template and starter==template:starter=None
    if not template and len(decks)==2 and starter:template=next(n for n in decks if n!=starter)
    if not template and len(decks)==1 and not starter:template=next(iter(decks))
    if not starter and template and len(decks)==2:starter=next(n for n in decks if n!=template)
    count=picknum(c,['slide_count','exact_slide_count','target_slides','num_slides'],len(decks[starter].slides) if starter else 0)
    target=picknum(c,['duration_seconds','seconds','time_seconds'],60*picknum(c,['duration_minutes','minutes'],0))
    plan=dict(template=template,starter=starter,name='talk',slide_count=count,duration_seconds=target,
              audience=c.get('audience',''),lock_geometry=bool(c.get('lock_geometry')),pages=[],uncertainty=[],fields={})
    old=decks[starter].summary()['pages'] if starter else []
    for i in range(len(old) if old else min(count,150)):
        p=old[i] if i<len(old) else {}
        objects=p.get('objects',[])
        assets=[{'id':q['id']} for q in objects if q['kind'] in ('pic','chart','table','grpSp')]
        candidates=[s for s in objects if s['kind']=='sp' and s['text'] and s['ph'][0] not in FURN]
        def rank(s):
            return (s['ph'][0] in TITLES, bool(re.fullmatch(r'(title|标题|heading)\s*\d*',s['name'],re.I)),
                    not re.search('来源|出处|caption|footnote|source',s['name'],re.I),
                    -(s.get('box') or [0,200])[1])
        head=max(candidates,key=rank) if candidates else None
        title=head['text'] if head else ''
        page=dict(role='cover' if not i else 'figure' if assets else 'body',title=title,body=[s['text'] for s in candidates if s is not head],
                  assets=assets,notes=p.get('notes',''),seconds=(target//count+int(i<target%count)) if count else 0,refs=[])
        if p:page['from']=i+1
        if template and decks[template].layouts:page['layout']=choose_layout(decks[template],page['role'],asset_types(page,decks.get(starter)),page['body'],title,i==len(old)-1)['no']
        plan['pages'].append(page)
    return plan

def exact_quotes(text,lines_to_find):
    """Return full, bounded source clauses. Do not cite substrings of contrary statements."""
    plain=lambda s:re.sub(r'\s+','',s)
    raw=text.splitlines()
    positions=[]
    norm=[]
    for line,s in enumerate(raw,1):
        t=plain(s)
        positions.extend([line]*len(t))
        norm.append(t)
    flat=''.join(norm)
    for needle in dict.fromkeys(s for v in lines_to_find for s in [v,*sentences(v)]):
        needle=plain(needle)
        if not 6<=len(needle)<=200:continue
        i=flat.find(needle)
        while i>=0:
            j=i+len(needle)
            lo,hi=positions[i],positions[j-1]
            if (i==0 or positions[i-1]!=lo or flat[i-1] in '。！？!?：:.') and (
                    j==len(flat) or positions[j]!=hi or needle[-1] in '。！？!?.' or flat[j] in '。！？!?.'):
                phrase='\n'.join(raw[lo-1:hi]).strip()
                if len(phrase)<=260:
                    yield 'L%d'%lo+('-L%d'%hi if lo!=hi else ''),phrase
                break
            i=flat.find(needle,i+1)

def prepare_copy(plan,docs,files,decks):
    """Fidelity first. Provide exact deck provenance without claiming an article verified a draft."""
    name=plan.get('starter')
    if not name or name not in docs or not plan.get('template'):return False
    material=[row['file'] for row in files if row['file'] not in (name,plan['template'],'case.json','task.md')
              and not row['file'].endswith('resources.yaml')]
    pages=plan['pages']
    if not pages or len(pages)!=len(docs[name]) or any(not p.get('title') for p in pages):
        return False
    # Use the draft page as the literal record. Article candidates are leads, never citations by default.
    check=[]
    for i,page in enumerate(pages,1):
        page['refs']=[dict(file=name,page=i,at='slide '+str(i),quote=page['title'])]
        origin=decks[name].summary()['pages'][i-1]
        page['change']='迁移原页内容至目标版式。'
        if page['notes'].strip():
            page['refs'].append(dict(file=name,page=i,at='slide %d, speaker notes'%i,quote=page['notes'][:160],notes_source=True))
        for obj in origin['objects']:
            if obj['kind']=='sp' and obj['text'] and obj['ph'][0] not in FURN and obj['text']!=page['title']:
                page['refs'].append(dict(file=name,page=i,at='slide %d, text #%d'%(i,obj['id']),shape_id=obj['id'],quote=obj['text'][:160]))
            if obj['kind'] not in ('chart','table','pic','grpSp'):continue
            loc='slide %d, %s #%d'%(i,obj['kind'],obj['id'])
            if obj.get('ranges'):loc+=' '+', '.join(obj['ranges'][:4])
            record=dict(file=name,page=i,at=loc,object_id=obj['id'])
            if obj.get('workbook'):record['embedded']=obj['workbook']
            excerpt=' '.join(str(v) for v in obj.get('values',[]) if v) or obj.get('text','')
            if excerpt:record['quote']=excerpt[:180]
            else:record['kind']='visual'
            page['refs'].append(record)
        if not page.get('notes','').strip():
            lead=' '.join(page.get('body',[])[:2]).strip() or page['title']
            if page['role']=='cover':
                chinese=bool(re.search('[\u3400-\u9fff]',page['title']))
                lead=('今天介绍'+page['title'].rstrip('。')+'。' if chinese else 'Today’s topic is '+page['title'].rstrip('.')+'.')
                if i<len(pages) and pages[i].get('title'):
                    lead+=('接下来请看“'+pages[i]['title']+'”。' if chinese else ' Next, consider “'+pages[i]['title']+'”.')
            page['notes']=lead
            page['change']+='原页无讲稿，采用题名和原文生成口头提示，讲述前请按听众改写。'
        for s in re.split(r'\n+|(?<=[。！？!?])\s*|(?<=\.)\s+',page['title']+'\n'+page['notes']+'\n'+'\n'.join(page.get('body',[]))):
            s=s.strip()
            if s and LIMIT.search(s) and s not in plan['uncertainty']:
                plan['uncertainty'].append(s[:220])
        clues=[]
        line=page['title']+' '+' '.join(page.get('body',[]))
        numeric=lambda s:{re.sub(r'\s+','',v).replace('−','-') for v in NUMBER.findall(s)}
        numbers=numeric(line)
        for obj in origin['objects']:
            if obj['kind']=='chart':numbers.update(str(v) for v in obj.get('values',[]) if re.fullmatch(r'[-+−]?\d+(?:\.\d+)?',str(v)))
        for file in material:
            source=docs.get(file,[])
            if not source:continue
            best=(0,None,None)
            tokens=set(re.findall(r'(?=([\u3400-\u9fff]{2}))',line))
            tokens.discard('')
            tokens.update(re.findall(r'[a-zA-Z]{3,}|\d+\.\d+',line.lower()))
            for pos,s in enumerate(source,1):
                match=sum(token.lower() in s.lower() for token in tokens)
                if match>best[0]:best=(match,pos,s)
            if best[1]:
                # Only exact runs count as quotations. Results remain subject to scientific review.
                selected=[page['title'],*lines(page['body'])]
                for paragraph in origin['objects']:
                    if paragraph['kind']=='table':selected.extend(paragraph['text'].splitlines())
                used=set()
                for at,phrase in exact_quotes(best[2],selected):
                    if len(used)>=5 or len(page['refs'])>=12:break
                    if at not in used:
                        page['refs'].append(dict(file=file,page=best[1],at='p.%d %s'%(best[1],at),quote=phrase))
                        used.add(at)
                clues.append(dict(file=file,page=best[1],overlap=best[0],exact_lines=sorted(used),
                                  numbers_to_review=sorted(numbers-numeric(best[2]))[:15]))
        if clues:
            page['search_leads']=sorted(clues,key=lambda a:-a['overlap'])[:4]
    if material:check.append('Cross-check draft and quoted passages against the full original. Add missing evidence before finalizing.')
    if check:plan['draft_checks']=check
    return True

def references(plan,root,docs,decks,case):
    problems=[]
    unknown=[]
    missing=[]
    pages=plan['pages']
    count=len(pages)
    exact=picknum(case,['slide_count','exact_slide_count','target_slides','num_slides'],0)
    if not count:raise ValueError('no pages in plan')
    if any(x and int(x)!=count for x in [plan.get('slide_count'),exact]):problems.append('slide count mismatch')
    if not plan.get('audience') and case.get('audience'):unknown.append('audience missing from plan')
    duration=sum(int(p.get('seconds') or 0) for p in pages)
    budget=picknum(case,['duration_seconds','time_seconds'],60*picknum(case,['duration_minutes','minutes'],0))
    budget=budget or int(plan.get('duration_seconds') or 0)
    if budget and duration>budget:problems.append('seconds exceed budget')
    specified=fixed_seconds(case,count)
    if specified is not None and specified!=[p.get('seconds') for p in pages]:problems.append('per-slide timing mismatch or invalid clock')
    elapsed=0
    for p in pages:
        p['start_seconds']=elapsed
        elapsed+=int(p.get('seconds') or 0)
        p['end_seconds']=elapsed
    if not budget:unknown.append('duration not supplied')
    if budget and duration<.80*budget:plan['pace_note']='Check whether the talk needs all available time.'
    for n,page in enumerate(pages,1):
        page.setdefault('refs',[])
        page.setdefault('notes','')
        page.setdefault('seconds',0)
        if not page.get('refs'):unknown.append('p%d no source'%n)
        if not page.get('notes') or not int(page.get('seconds') or 0)>0:problems.append('p%d missing talk or timing'%n)
        check=[]
        for ref in page.get('refs',[]):
            name=ref.get('file','')
            at=str(ref.get('at','')).strip()
            if not at:unknown.append('p%d missing locator'%n)
            ref['at']=at
            try:fileof(root,name)
            except FileNotFoundError:
                missing.append(name)
                ref['match']='missing'
                continue
            source=docs.get(name,[])
            pos=ref.get('page')
            if pos and source:
                if not 1<=int(pos)<=len(source):
                    problems.append('p%d invalid source page'%n)
                    ref['match']='out_of_range'
                    continue
                source=[source[int(pos)-1]]
            if name in decks and pos and ref.get('notes_source'):
                source=[decks[name].summary()['pages'][int(pos)-1]['notes']]
            cited_id=ref.get('object_id',ref.get('shape_id'))
            if name in decks and pos and cited_id is not None:
                match=next((q for q in decks[name].summary()['pages'][int(pos)-1]['objects'] if q['id']==cited_id),None)
                if not match:
                    problems.append('p%d missing cited object'%n)
                    continue
                source=[match['text']+' '+' '.join(str(v) for v in match.get('values',[]))]
            quote=ref.get('quote')
            if name in docs and not quote and ref.get('kind')!='visual':unknown.append('p%d no exact extract from '%n+name)
            if quote and source:
                loc=re.search(r'\bL(\d+)(?:-L?(\d+))?$',at)
                if loc and len(source)==1:
                    i,j=int(loc[1]),int(loc[2] or loc[1])
                    source=['\n'.join(source[0].splitlines()[i-1:j])]
                hits=[j for j,t in enumerate(source,1) if squish(quote) in squish(t)]
                if not hits:
                    problems.append('p%d quote mismatch: '%n+name)
                    ref['match']='not_found'
                else:
                    ref['match']='found'
                    ref['matched_pages']=[int(pos)] if pos else hits[:10]
            else:ref['match']='visual_or_unchecked'
            check.extend(source)
        text=page['title']+'\n'+'\n'.join(lines(page.get('body','')))+'\n'+page.get('notes','')
        numeric=lambda s:set(re.findall(r'[+-]?\d+(?:[.]\d+)?%?',str(s).replace('−','-')))
        novel=sorted(numeric(text)-numeric('\n'.join(check)))
        if novel:
            page['numbers_to_check']=novel
            if not page.get('calculation'):unknown.append('p%d verify numeric tokens '%n+str(novel[:8]))
    return duration,budget,problems,unknown,missing
def deliver(out,work,result,fields,required):
    pages=result['slides']
    for k,v in fields.items():
        if k not in result:result[k]=v
    aliases={'slide_plan':pages,'page_map':pages,'slide_mapping':pages,'slide_outline':pages,
             'page_evidence':result['sources'],'evidence_map':result['sources'],'evidence':result['sources'],
             'speaker_notes':[p['notes'] for p in pages], 'notes':[p['notes'] for p in pages],
             'changes':result['change_log'],'limitations':result['uncertainty'],
             'render_validation':result['render_check'],'render_report':result['render_check'],
             'pptx_path':result['artifacts'].get('pptx'),'pdf_path':result['artifacts'].get('pdf'),
             'template_mapping':[p['template'] for p in pages],'slide_count':len(pages)}
    for k in required:
        if k not in result and k in aliases:result[k]=aliases[k]
    todo=[k for k in required if k not in result or result[k] is None]
    for k in todo:result[k]=None
    if todo:
        result['unresolved_contract']=todo
        result['status']='partial'
    write(out/'result.json',result)
    print('status',result['status'],'slides',len(pages),'files',result['artifacts'],'unresolved',todo)
    print('issues',result['problems'][:18],result['missing_inputs'][:5],result['unverified'][:8])
    for p in pages[:20]:
        print('p%d [%d-%d s] L%d %s | %s | %d refs'%(p['page'],p['start_seconds'],p['end_seconds'],p['layout'],p['template']['name'],p['title'][:70],len(p['refs'])))
    for pg in pages:
        for b in pg['boxes']:
            if b.get('signed_render'):
                q=b['signed_render'];print('p%d'%pg['page'],'chart',b.get('idx'),q['state'],q.get('drawn',q.get('count')),'bars')
    print('render review',[(r['page'],r['review']) for r in result['render_check'].get('checks',[]) if r['review']][:15])
def run(root,work,out,c,files,decks,docs,errors,recipe,args):
    raw=read(recipe)
    plan=deepcopy(raw)
    name=plan.get('name','talk')
    if not re.fullmatch(r'[\w -]{1,100}',name):raise ValueError('use plain stem for name, no extension')
    template=decks[plan['template']]
    source=decks[plan['starter']] if plan.get('starter') else None
    secs,budget,problems,unverified,missing=references(plan,root,docs,decks,c)
    if source:
        mapped={p.get('from') for p in plan['pages']}|{a.get('from') for p in plan['pages'] for a in p.get('assets',[])}
        mapped.update(q for p in plan['pages'] for q in p.get('source_pages',[]))
        for i in range(1,len(source.slides)+1):
            if i not in mapped and str(i) not in plan.get('omitted',{}):unverified.append('starter p%d not mapped or justified'%i)
    elif c.get('starter') or c.get('starting_deck'):missing.append('starter deck')
    payload,issues=build(template,source,plan,root)
    pptx=out/(name+'.pptx')
    pdf=out/(name+'.pdf')
    stage=work/('candidate-'+sha(payload)[:10]+'.pptx')
    stage.write_bytes(payload)
    problems+=issues+inspect(stage,template,plan)
    comparisons=exhibit_pairs(plan['pages'])
    for item in comparisons:
        for bad in item['differences'][:5]:
            unverified.append('chart p%d vs table p%d, %s %s: %s / %s, check conditions and sign'%(
                item['chart_page'],item['table_page'],item['heading'],bad['label'],bad['chart'],bad['table']))
    for p in plan['pages']:
        if p.get('change'):p['changes'].insert(0,p['change'])
        for source_page in (p.get('source_pages') or [p.get('from')]) if source and p.get('from') else []:
            items=source.summary()['pages'][int(source_page)-1]['objects']
            used={a.get('id') for q in plan['pages'] for a in q.get('assets',[]) if a.get('from',q.get('from'))==source_page}
            skipped=[x['id'] for x in items if x['kind'] in ('table','chart','pic','grpSp') and x['id'] not in used]
            if skipped:
                p['changes'].append('source p%d not transferred '%source_page+str(skipped))
                if not p.get('change'):unverified.append('p%d check omitted drawing IDs '%p['page']+str(skipped))
    filesout={'pptx':pptx.name}
    shutil.copyfile(stage,pptx)
    runmeta=dict(skill_version=VERSION,python=platform.python_version(),lxml='.'.join(map(str,X.LXML_VERSION)),
                 inputs=files,pptx_sha256=sha(payload),plan_sha256=sha(recipe.read_bytes()),
                 template=plan['template'],starter=plan.get('starter'),size_pt=template.size)
    for path in sorted(set(x for p in plan['pages'] for k,x in p['template'].items() if k in ['part','master','theme'])):
        runmeta.setdefault('template_parts',{})[path]=sha(template.files[path])
    write(work/'audit-before-export.json',dict(pages=plan['pages'],version=runmeta))
    audit={'issues':[],'checks':[],'state':'not_attempted'}
    preview=work/'render'
    preview.mkdir(exist_ok=True)
    try:
        if args.no_render:raise RuntimeError('render disabled explicitly')
        # Export the exact binary inspected above. A fresh destination prevents stale previews.
        office_version=convert(pptx,work,preview/pdf.name)
        runmeta['renderer']=office_version
        shutil.copyfile(preview/pdf.name,pdf)
        filesout['pdf']=pdf.name
        runmeta['pdf_sha256']=sha(pdf.read_bytes())
        audit=pdfcheck(pdf,preview,plan)
        audit['state']='rendered'
        try:print('Review sheets in work',overview(pdf,work))
        except Exception as e:print('Open individual pages in render/',str(e)[:90])
        if args.png:
            path=out/'previews'
            path.mkdir(exist_ok=True)
            for i in range(1,audit['pages']+1):shutil.copyfile(preview/('page-%03d.png'%i),path/('page-%03d.png'%i))
            filesout['png']='previews/'
    except Exception as e:
        audit.update(state='export_failed' if 'pdf' not in filesout else 'inspection_failed',issues=[str(e)[:230]])
    problems+=audit['issues']
    pages=plan['pages']
    problems+=['p%d '%v['page']+x for v in pages for x in v['issues']]
    unverified+=errors
    unverified+=plan.get('draft_checks',[])
    for item in audit['checks']:
        for message in item['review']:
            if message.startswith(('possible font','no raster','body rendered','title rendered','low estimated','number detached','possible overlapping','check inherited master','check chart category','small chart labels')):unverified.append('p%d '%item['page']+message)
    result=dict(case_id=c.get('case_id',c.get('id')),status='partial' if problems or unverified or missing else 'ok',
        audience=plan.get('audience'),duration_seconds=secs,budget_seconds=budget,artifacts=filesout,
        slides=pages,sources=[dict(page=p['page'],refs=p['refs']) for p in pages],
        change_log=[dict(page=p['page'],starter=p.get('from'),source_pages=p.get('source_pages',[p.get('from')]),layout=p['layout'],changes=p['changes']) for p in pages],
        omitted=plan.get('omitted',{}),render_check=audit,version=runmeta,uncertainty=plan.get('uncertainty',[]),exhibit_comparisons=comparisons,
        missing_inputs=missing,unverified=unverified,problems=problems)
    if plan.get('pace_note'):result['pace_note']=plan['pace_note']
    write(work/'render-audit.json',audit)
    (work/'notes.md').write_text('\n\n'.join('## %s. %s (%ss)\n\n%s'%(p['page'],p['title'],p['seconds'],p['notes']) for p in pages),'utf-8')
    if not result['case_id']:result['missing_inputs'].append('case_id');result['status']='partial'
    outline=[]
    for p in pages:
        outline.append('## %d  %s  (%s s)  %s'%(p['page'],p['title'],p['seconds'],p['template']['name']))
        outline.extend(lines(p.get('body',[])))
        outline.append('> '+p['notes'].replace('\n','\n> '))
        for r in p['refs']:
            if r.get('file')!=plan.get('starter'):outline.append('- %s %s   %s'%(r['file'],r['at'],r.get('quote','')))
        if p['issues']:outline.extend(p['issues'])
        outline.append('')
    (work/'review.md').write_text('\n'.join(outline+problems+unverified),'utf8')
    if 'pdf' not in filesout and pdf.is_file():
        shutil.move(str(pdf),str(work/('previous-'+sha(pdf.read_bytes())[:16]+'.pdf')))
    if args.recipe:
        write(out/'recipe.json',raw)
        filesout['recipe']='recipe.json'
    deliver(out,work,result,plan.get('fields',{}),contract(c))

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('mode',choices=['start','scan','build'])
    default='/input' if Path('/input/case.json').is_file() else 'input'
    a.add_argument('--input',default=default)
    a.add_argument('--work',default='/app/work' if default=='/input' else 'work')
    a.add_argument('--out',default='/app/output' if default=='/input' else 'output')
    a.add_argument('--plan')
    for flag in ['--png','--recipe','--no-render']:a.add_argument(flag,action='store_true')
    args=a.parse_args()
    root,work,out=[Path(d).resolve() for d in [args.input,args.work,args.out]]
    if any(q.is_relative_to(root) for q in [work,out]) or out==work:raise ValueError('separate input, work and output')
    work.mkdir(parents=True,exist_ok=True)
    if args.mode!='scan':out.mkdir(parents=True,exist_ok=True)
    c={}
    try:
        c=read(root/'case.json')
        if not isinstance(c,dict):raise ValueError('expected one case object')
        for key in ('constraints','requirements','presentation'):
            if isinstance(c.get(key),dict):c={**c[key],**c}
        task=root/'task.md'
        c=constraints(c,task.read_text('utf-8-sig') if task.is_file() else '')
        data=inventory(root,work,c,args.mode=='scan')
        if args.mode=='start':
            print('case',c.get('case_id'),'audience',c.get('audience'),'files',[v['file'] for v in data[0]][:30],'issues',data[3][:4])
            if task.is_file():print(task.read_text('utf-8-sig')[:1800])
        path=Path(args.plan).resolve() if args.plan else work/'plan.json'
        if args.mode in ('start','scan'):
            if not path.is_relative_to(work):raise ValueError('save scan in work')
            if path.exists():
                path=work/'suggested.json'
                print('Existing plan preserved. Use build --plan',path,'to apply the new suggestion.')
            starter=makeplan(c,data[1])
            ready=prepare_copy(starter,data[2],data[0],data[1]) if args.mode=='start' else False
            if ready:ready=adapt(starter,c,data[1])
            write(path,starter)
            print('Review',path.name,'template',starter['template'],'starter',starter['starter'],'pages',len(starter['pages']))
            print('contract',contract(c),'review',starter.get('draft_checks',[]))
            serialized=json.dumps(starter,ensure_ascii=False,separators=(',',':'))
            if ready:print('Slide, source pages, layout, seconds, details in notes',[(i,p['source_pages'],p['layout'],p['seconds'],p['moved_to_notes']) for i,p in enumerate(starter['pages'],1)])
            elif len(serialized)<=5000:print('EDIT THIS PLAN AND BUILD NOW\n'+serialized)
            else:print('Open the plan for editing. See sources/ for full page text.')
            if ready:
                if starter.get('draft_checks'):
                    for j,v in enumerate(starter['pages'][:12],1):
                        if v.get('search_leads'):print('p%d'%j,v['title'][:65],'check source',v['search_leads'][:2])
                if (out/'result.json').exists():print('Existing result preserved. Use build to refresh.')
                else:run(root,work,out,c,*data,path,args)
            elif args.mode=='start':
                checks=starter.get('draft_checks') or ['Identify the actual files, page headings and requested slide count in the proposed plan.']
                print('Complete plan, then build.',checks)
                if not (out/'result.json').exists():
                    notice=dict(status='partial',case_id=c.get('case_id',c.get('id')),slides=[],sources=[],artifacts={},change_log=[],
                        uncertainty=checks,unverified=data[3],render_check={'state':'not_attempted'},
                        missing_inputs=[k for k in ('template','starter') if not starter.get(k)])
                    for k in contract(c):notice.setdefault(k,None)
                    write(out/'result.json',notice)
        else:run(root,work,out,c,*data,path,args)
    except Exception as e:
        traceback.print_exc(limit=3)
        failure=dict(case_id=c.get('case_id') if isinstance(c,dict) else None,status='failed',
                     category='missing_input' if isinstance(e,(FileNotFoundError,KeyError)) else 'execution_failed',
                     error=type(e).__name__+': '+str(e)[:250])
        write(work/'failure.json',failure)
        if args.mode!='scan' and not (out/'result.json').exists():
            if isinstance(c,dict):
                for k in contract(c):failure.setdefault(k,None)
            write(out/'result.json',failure)
        return 2
    return 0
if __name__=='__main__':sys.exit(main())
