"""Inspect a case, build the editable talk, then verify a real office render."""
import argparse, json, os, platform, re, shutil, sys, tempfile, time
from pathlib import Path
from xml.etree import ElementTree as ET
from papers import canonical, check_page, digest, index, load, local, process, save
from slides import inspect, read_deck, create
from evidence import describe, prep, reading_guide

def keys(contract):
    if isinstance(contract,dict):
        if isinstance(contract.get('properties'),dict): return list(contract['properties'])
        if isinstance(contract.get('fields'),dict): return list(contract['fields'])
        for k in ('required_fields','fields','required'):
            if isinstance(contract.get(k),list): return keys(contract[k])
        return list(contract)
    if isinstance(contract,list):
        return [x if isinstance(x,str) else x.get('name',x.get('field','')) for x in contract if isinstance(x,(str,dict))]
    return []

def bind(obj,values):
    if isinstance(obj,list): return [bind(x,values) for x in obj]
    if isinstance(obj,dict): return {k:bind(v,values) for k,v in obj.items()}
    if isinstance(obj,str) and obj.startswith('$') and obj[1:] in values: return values[obj[1:]]
    return obj

def issue(state,fields,kind,msg):
    state['status']=kind
    state['issues']=[str(msg)[:400]]
    for key in fields: state.setdefault(key,None)
    return state

def guides(work):
    indexed=load(work/'sources.json')['docs']
    guide=describe(indexed)
    reading=reading_guide(indexed)
    (work/'reading.txt').write_text(reading,'utf8')
    (work/'exhibits.txt').write_text(guide,'utf8')
    tables=[]
    for d in indexed.values():
        for k,v in d['exhibits'].items():
            if 'table' in v and not v.get('ambiguous'):
                tables.extend([k+'  '+v['caption']]+[str(i)+'  '+' | '.join(row) for i,row in enumerate(v['table'])])
    (work/'tables.txt').write_text('\n'.join(tables),'utf8')
    return guide,reading

def scan(case,root,work,out,fields):
    if not (out/'result.json').exists():
        save(out/'result.json',issue(dict(case_id=case['case_id']),fields,'partial','Inspecting input, no slides yet'))
    print('case.json (read original if truncated)\n'+json.dumps(case,ensure_ascii=False)[:3500])
    ts=root/'task.md'
    if ts.exists(): print('task.md\n'+ts.read_text('utf-8-sig')[:2500])
    print('Inputs:',[str(x.relative_to(root)) for x in root.rglob('*') if x.is_file()][:75])
    docs,issues,txt=index(root,work)
    print('Indexed',docs,issues[:20])
    guide,reading=guides(work)
    if reading: print('work/reading.txt has navigational pointers. Check against full.txt.')
    print('Exhibits (numbered rows in work/tables.txt):',guide[:2300])
    if len(guide)>2300: print('More exhibits in work/exhibits.txt.')
    for path in root.rglob('*'):
        if path.suffix.lower() not in ('.pptx','.potx'): continue
        try:
            d=inspect(read_deck(local(root,path)))
            save(work/(path.name+'.json'),d)
            print('Template',path.name,d['points'],'pt, fonts',d['theme_fonts'],'existing slides',len(d['existing']))
            print('Fixed master labels:',d['fixed'][:12])
            for j,s in enumerate(d['existing'][:20],1):
                print('Sample',j,Path(s['layout']).stem,'locked:',[n['name'] for n in s['locked']],s['text'][:65])
            for l in d['layouts'][:24]:
                print(l['id'],l['name'],l['type'],[(p['kind'],p['idx'],p['rect'],p['size']) for p in l['slots']])
        except Exception as exc: print('Template problem',str(exc)[:180])
    print('Full numbered text:',work/'full.txt',len(txt),'characters\n',txt[:3500])
    if len(txt)>3500: print('… read remaining lines before choosing evidence.')
    print('Use [title, refs, short text, spoken notes] per slide. Send JSON to build --stdin or save work/plan.json then build.')

def renderer():
    for cmd in ['soffice','libreoffice','C:/Program Files/LibreOffice/program/soffice.com','/Applications/LibreOffice.app/Contents/MacOS/soffice']:
        if shutil.which(cmd): return cmd
    raise RuntimeError('No LibreOffice. Render the actual deck externally, then inspect its PDF.')

def pdfcheck(path,work,pages,size,log):
    texts=[]
    fonts=set()
    previews=work/'render'
    previews.mkdir(exist_ok=True)
    try:
        import fitz
        log['inspector']='PyMuPDF '+str(fitz.VersionBind)
        with fitz.open(path) as doc:
            for n,page in enumerate(doc,1):
                page.get_pixmap(matrix=fitz.Matrix(1.25,1.25)).save(str(previews/f'p{n:02}.png'))
                texts.append(page.get_text())
                if n>len(pages): continue
                p=pages[n-1]
                sx,sy=page.rect.width/size[0],page.rect.height/size[1]
                spans=[s for b in page.get_text('dict',flags=0)['blocks'] for line in b.get('lines',[]) for s in line.get('spans',[]) if s['text'].strip()]
                fonts.update(s['font'] for s in spans)
                for obj in p['objects']:
                    x,y,w,h=obj['rect_pt']
                    box=fitz.Rect(x*sx-4,y*sy-5,(x+w)*sx+4,(y+h)*sy+5)
                    if obj['role']=='Figure':
                        if not any(box.intersects(fitz.Rect(r['bbox'])) for r in page.get_image_info()):
                            p['issues'].append('Inspect missing picture')
                        continue
                    if obj['role']=='Chart':
                        from columns import inspect_render
                        report=p['rendered_chart']=inspect_render(page,box,obj['chart_data'])
                        if report['check']!='ok':
                            p['issues'].append('Verify PDF bar heights, clipping, tick labels and direction: '+str(report))
                    inside=canonical(page.get_text(clip=box))
                    if any(canonical(v) not in inside for v in obj['text']):
                        p['issues'].append('Check PDF placement / line breaks: '+obj['role'])
                    if obj['role']=='Title':
                        spans_=[s for s in spans if box.contains(fitz.Point(s['origin']))]
                        if len({round(s['origin'][1]/4) for s in spans_})>1: p['issues'].append('Multiline title, inspect')
                if any('\ufffd' in s['text'] or '□' in s['text'] for s in spans):
                    p['issues'].append('Missing glyph in PDF')
    except ImportError:
        log['inspector']='Poppler text and raster'
        texts=process(['pdftotext','-layout','-enc','UTF-8',path,'-']).rstrip('\f\n').split('\f')
        process(['pdftoppm','-png','-scale-to','1200',path,previews/'p'],90)
        if shutil.which('pdffonts'):
            fonts={s.split()[0] for s in process(['pdffonts',path]).splitlines()[2:] if s.strip()}
    log['pdf_pages']=len(texts)
    log['rendered_fonts']=sorted(fonts)
    if len(texts)!=len(pages): raise ValueError('Rendered page count differs')
    for n,(txt,p) in enumerate(zip(texts,pages),1):
        t=canonical(txt)
        missing=[line[:40] for o in p['objects'] for line in o['text'] if canonical(line) not in t]
        if missing: p['issues'].append('PDF text mismatch: '+str(missing[:3]))
        if not t: p['issues'].append('PDF page has no readable text')
        p['issues']=list(dict.fromkeys(p['issues']))
    print('Inspect PNGs in',previews)
    log['all_visible_strings_found']=not any(any('PDF text mismatch' in x for x in p['issues']) for p in pages)

def preview(pptx,pdf,work,pages,size,log):
    exe=renderer()
    with tempfile.TemporaryDirectory(dir=work) as d:
        target=Path(d)
        args=[exe,'-env:UserInstallation='+(target/'profile').as_uri(),'--headless']
        log['renderer']=process(args+['--version'],20).strip()
        process(args+['--convert-to','pdf:impress_pdf_Export','--outdir',target,pptx],100)
        src=target/(pptx.stem+'.pdf')
        if not src.is_file() or not src.read_bytes().startswith(b'%PDF-'):
            raise RuntimeError('Office did not export a PDF')
        shutil.copyfile(src,pdf)
    log['pdf_sha256']=digest(pdf)
    pdfcheck(pdf,work,pages,size,log)

def get_template(case,plan,root):
    name=plan.get('template',case.get('template'))
    if not isinstance(name,str):
        options=[p for p in root.rglob('*') if p.suffix.lower() in ('.pptx','.potx')]
        if len(options)!=1: raise FileNotFoundError('Select template in plan.json')
        name=options[0]
    return local(root,name)

def artifact(out,name,ext):
    if Path(name).name!=name or not name.lower().endswith(ext): raise ValueError('Choose simple output filename ending in '+ext)
    path=out/name
    if path.is_symlink(): raise ValueError('No symlinks')
    return path

def build(case,root,work,out,fields,plan,start):
    cached=load(work/'sources.json')
    docs=cached['docs']
    issues=cached['issues']
    for d in docs.values():
        if digest(local(root,d['file']))!=d['sha256']: raise ValueError('Source changed. Run scan again.')
    if not docs: raise FileNotFoundError('No usable text source. Supply verified transcription and identify the original.')
    plan=prep(plan,case,docs)
    template=get_template(case,plan,root)
    data=read_deck(template)
    info=inspect(data)
    slides=plan['slides']
    if not slides: raise ValueError('No pages')
    requirements={k:plan.get(k,case.get(k)) for k in ['audience','slide_count','max_slides','duration_seconds','max_seconds']}
    if not requirements['audience']: issues.append('Audience unspecified')
    total=sum(p['seconds'] for p in slides)
    for key,actual in [('slide_count',len(slides)),('duration_seconds',total),('max_slides',len(slides)),('max_seconds',total)]:
        bound=requirements.get(key)
        if bound is None: continue
        if not isinstance(bound,(int,float)): issues.append('Set numeric plan.'+key)
        elif (actual>bound if key.startswith('max') else actual!=bound):
            raise ValueError(f'{key} expected {bound}, got {actual}')
    pages=[]
    elapsed=0
    for i,s in enumerate(slides,1):
        warnings=[]
        if not isinstance(s['seconds'],int) or s['seconds']<1: raise ValueError('Positive integer seconds required')
        if not s['notes'].strip(): raise ValueError('Missing speaker notes')
        refs=check_page(s,docs,warnings)
        if s['pace_estimate']>s['seconds']*1.3+2:
            warnings.append(f"Shorten notes or rebalance. Estimated {s['pace_estimate']} s including reading, allotted {s['seconds']} s")
        if s.get('figure',{}).get('crop'):
            f=s['figure']
            for d in docs.values():
                if d['file']!=f['file']: continue
                for e in d.get('exhibits',{}).values():
                    if not e.get('crop') or e['page']!=f['page']: continue
                    x,y,u,v=e['crop']
                    a,b,c,h=f['crop']
                    if min(u,c)<=max(a,x) or min(v,h)<=max(b,y): continue
                    cited=any(e['start']<=int(ref['ref'].split(':')[1].split('-')[-1]) and int(ref['ref'].split(':')[1].split('-')[0])<=e['end'] for ref in refs if ref['file']==d['file'])
                    if not cited: warnings.append('Crop overlaps a different or uncited figure: '+e['label'])
        source=[x['file']+' '+x['location']+' ('+x['ref']+')' for x in refs]
        if s.get('cite'): source.insert(0,s['cite'])
        page=dict(slide=i,title=s['title'],claim=s.get('claim') or s['title'],role=s.get('role',''),
                  seconds=s['seconds'],start_s=elapsed,estimated_s=s['pace_estimate'],source=source,refs=refs,notes=s['notes'],
                  uncertainty=s.get('uncertainty',[]),issues=warnings)
        if s.get('qa'): page['qa']=s['qa']
        if s.get('figure'):
            f=s['figure']
            page['figure']=dict(f)
            try:
                page['figure']['source_sha256']=digest(local(root,f['file']))
            except FileNotFoundError:
                warnings.append('Figure file missing: '+str(f['file']))
            if f['file'].lower().endswith('.pdf') and not any(x['file']==f['file'] and ('p'+str(f['page'])+' ') in x['location'] for x in refs):
                warnings.append('Figure and cited page differ. Verify caption and panel.')
        if s.get('exhibit'): page['exhibit']=s['exhibit']
        if s.get('table'): page['table']=s['table']
        pages.append(page)
        elapsed+=s['seconds']
    pptx=artifact(out,plan.get('deck_name','talk.pptx'),'.pptx')
    pdf=artifact(out,plan.get('preview_name','talk.pdf'),'.pdf')
    temp=work/'candidate.pptx'
    log=create(data,info,root,plan,pages,temp)
    log.update(template=template.relative_to(root).as_posix(),template_sha256=digest(template),
               requested_font=plan.get('font','layout/theme'),python=platform.python_version(),
               pptx_sha256=digest(temp),version='2.3.0')
    shutil.copyfile(temp,pptx)
    if pdf.exists(): pdf.unlink()
    sources=[{k:v for k,v in d.items() if k not in ('lines','boxes','exhibits')} for d in docs.values()]
    changes=[f"Filled {len(slides)} slide layouts, wrote editable slide objects and notes, retained master/theme.",
             *plan.get('changes',[])]
    for p in pages:
        if 'sample' in p:
            draft=info['existing'][p['sample']-1]
            old=next((o['text'] for o in draft['objects'] if o.get('placeholder',[''])[0] in ('title','ctrTitle')),'')
            if old and old!=p['title']:
                changes.append(f"Slide {p['slide']}: replaced sample heading {old[:76]} → {p['title']}")
        if p.get('exhibit',{}).get('added_row_header'):
            changes.append(f"Slide {p['slide']}: labelled empty row header "+p['exhibit']['added_row_header'])
        if p.get('chart'): changes.append(f"Slide {p['slide']}: native column chart and embedded data from {p['source'][0]}.")
        if p.get('retained_shapes'): changes.append(f"Slide {p['slide']}: retained from sample {p['sample']} — "+', '.join(p['retained_shapes']))
        if p.get('detail'):
            changes.append(f"Slide {p['slide']}: moved {len(p['detail'])} supporting paragraph(s) to Additional context in native notes; verify visibility requirements.")
            print(changes[-1])
    compact=[{k:v for k,v in p.items() if k not in ('objects','refs','template_sha256','table','figure','chart')} for p in pages]
    risks=plan.get('risks',[])
    if isinstance(risks,str): risks=[risks]
    state=dict(case_id=case['case_id'],status='partial',deck=pptx.name,preview=None,evidence='evidence.json',
               sources=sources,changes=changes,uncertainty=risks,issues=issues,render_log=log,
               constraints=requirements,total_seconds=total,page_map=compact)
    default=dict(pptx='$deck',presentation='$deck',editable_pptx='$deck',pdf='$preview',
                 slides='$page_map',slide_map='$page_map',evidence_map='$page_map',slide_evidence='$page_map',
                 slide_evidence_map='$page_map',slide_plan='$page_map',slide_outline='$page_map',
                 speaker_notes=[dict(slide=p['slide'],seconds=p['seconds'],notes=p['notes']) for p in pages],
                 editable_file='$deck',editable_deck='$deck',pptx_path='$deck',pdf_path='$preview',rendered_pdf='$preview',
                 risks='$uncertainty',limitations='$uncertainty',rendering='$render_log',change_log='$changes')
    custom=plan.get('fields',{})
    unset=[f for f in fields if f not in state and f not in default and f not in custom]
    if unset: issues.append('Fill plan.fields: '+', '.join(unset))
    def checkpoint():
        value=dict(state)
        for k in fields:
            if k not in value: value[k]=bind(default.get(k),state)
        value.update(bind(custom,state))
        value.update(case_id=state['case_id'],status=state['status'])
        save(out/'evidence.json',dict(case_id=state['case_id'],sources=sources,pages=pages))
        save(out/'result.json',value)
    checkpoint()
    try:
        preview(pptx,pdf,work,pages,info['points'],log)
    except Exception as exc:
        issues.append('Render / inspection failed: '+str(exc)[:210])
    if pdf.is_file(): state['preview']=pdf.name
    for page,copy in zip(pages,compact):
        page['issues']=list(dict.fromkeys(page['issues']))
        copy['issues']=page['issues']
        if page['issues']: issues.append(f"Slide {page['slide']}: "+' / '.join(page['issues']))
    for x in plan.get('unresolved',[]): issues.append(x)
    log['build_seconds']=round(time.monotonic()-start,2)
    state['status']='partial' if issues else 'complete'
    log['review_scope']='Programmatic text, geometry and package checks. Scientific and visual review remain with presenter.'
    checkpoint()
    old_error=work/'error.json'
    if old_error.exists(): old_error.unlink()
    print(state['status'],pptx.name,state['preview'],len(pages),'slides',total,'s',issues[:16])
    print('Timing (allotted/estimated s):',' '.join(str(p['seconds'])+'/'+str(p['estimated_s']) for p in pages))
    print('Readback:',{k:log.get(k) for k in ['notes','unchanged_template_parts','pdf_pages','all_visible_strings_found','rendered_fonts']})
    print('Fields:',list(load(out/'result.json')))
    if plan.get('automatic'):
        for row,p in zip(slides,pages):
            print(p['slide'],p['title'],'|',row['refs'],'|',str(row['body'])[:165],'|',p['notes'][:265])
        return
    for p in pages[:18]:
        print(p['slide'],p['title'][:60],'|',p['source'][0][:90],'|',p['layout']['name'],','.join(o['role'] for o in p['objects']))

def main():
    start=time.monotonic()
    parser=argparse.ArgumentParser()
    parser.add_argument('command',nargs='?',default='draft',choices=['draft','revise','scan','build'])
    parser.add_argument('--stdin',action='store_true',help='Read plan JSON from stdin and save a reproducible copy in work')
    parser.add_argument('--input',type=Path,default='input' if Path('input/case.json').exists() else '/input')
    local_mode=Path('input/case.json').exists() or not Path('/app').is_dir()
    parser.add_argument('--work',type=Path,default='work' if local_mode else '/app/work')
    parser.add_argument('--out',type=Path,default='output' if local_mode else '/app/output')
    args=parser.parse_args()
    root,work,out=(p.resolve() for p in (args.input,args.work,args.out))
    if work.is_relative_to(root) or out.is_relative_to(root) or out==work:
        raise SystemExit('Keep input, work and output separate')
    for p in [work,out]: p.mkdir(parents=True,exist_ok=True)
    case={}
    fields=[]
    try:
        case=load(root/'case.json')
        fields=keys(case.get('output_contract',{}))
        if 'case_id' not in case or case['case_id'] is None: raise ValueError('Missing case_id')
        if args.command=='scan': scan(case,root,work,out,fields)
        elif args.command=='draft' or (args.command=='build' and not args.stdin and not (work/'plan.json').is_file()):
            from story import story,template
            task=(root/'task.md').read_text('utf-8-sig') if (root/'task.md').is_file() else ''
            print('Task:',task[:1450])
            print('Case:',json.dumps(case,ensure_ascii=False)[:1900])
            path=template(root,case,task)
            info=inspect(read_deck(path))
            save(work/(path.name+'.json'),info)
            docs,issues,txt=index(root,work)
            guide,reading=guides(work)
            print('Source files:',docs,'Template:',path.name,info['points'],'pt',len(info['existing']),'original slides.')
            print(guide[:1500])
            plan=story(case,task,load(work/'sources.json')['docs'],len(info['existing']))
            plan['template']=path.relative_to(root).as_posix()
            save(work/'plan.json',plan)
            build(case,root,work,out,fields,plan,start)
            print('Draft saved. Read work/full.txt and verify the selected evidence. Text length',len(txt))
            if len(txt)<2900: print(txt)
            else: print('Key passages:',reading[:970])
            print('Edit only necessary pages via revise, or edit work/plan.json then build.')
        elif args.command=='revise':
            plan=load(work/'plan.json')
            if isinstance(plan,list):plan={'slides':plan}
            change=json.loads(sys.stdin.buffer.read().decode('utf-8-sig'))
            for k,v in change.items():
                if k.isdigit():
                    j=int(k)-1
                    if not 0<=j<len(plan['slides']):raise ValueError('Bad page index '+k)
                    current=plan['slides'][j]
                    if isinstance(v,list):
                        if len(v)!=3:raise ValueError('Edit array: title, body, spoken notes')
                        v=dict(zip(('title','body','notes'),v))
                    if 'refs' in v:
                        for old in ('rows','focus','table','figure','chart','row_header','cite'):current.pop(old,None)
                    current.update(v)
                else:plan[k]=v
            plan['automatic']=False
            plan.setdefault('changes',[]).append('Reviewed and revised pages '+', '.join(k for k in change if k.isdigit()))
            import copy
            build(case,root,work,out,fields,copy.deepcopy(plan),start)
            save(work/'plan.json',plan)
        else:
            if args.stdin:
                incoming=json.loads(sys.stdin.buffer.read().decode('utf-8-sig'))
                if not isinstance(incoming,(list,dict)): raise ValueError('Expected slides JSON')
                save(work/'plan.json',incoming)
                index(root,work)
                guides(work)
            elif not (work/'sources.json').exists():
                index(root,work)
                guides(work)
            build(case,root,work,out,fields,load(work/'plan.json'),start)
    except Exception as exc:
        kind='missing_input' if isinstance(exc,FileNotFoundError) else 'failed'
        failed=issue(dict(case_id=case.get('case_id')),fields,kind,type(exc).__name__+': '+str(exc))
        print(failed['issues'],file=sys.stderr)
        save(work/'error.json',failed)
        path=out/'result.json'
        if not path.exists() or not load(path).get('deck'): save(path,failed)
        else: print('Previous output remains unchanged. See work/error.json.',file=sys.stderr)
        return 2
    return 0
if __name__=='__main__': raise SystemExit(main())
