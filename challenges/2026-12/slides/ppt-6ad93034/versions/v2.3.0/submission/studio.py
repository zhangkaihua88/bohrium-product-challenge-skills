"""Research Slide Studio 2.3.0. Inspect source files and produce editable presentations."""
import sys, argparse, time
sys.dont_write_bytecode=True
from inspectors import *
from writepage import edit
from chartedit import update,readback
from binding import grids,prepare
BASIC=['case_id','status','editable_source','export_artifact','content_map','compliance_checks','exceptions']
def contract(case):
    c=case.get('output_contract',BASIC)
    if isinstance(c,dict):
        c=c.get('required') or c.get('required_fields') or c.get('properties') or c.get('fields') or c
    names=[v if isinstance(v,str) else v.get('name',v.get('field')) for v in c] if isinstance(c,(dict,list)) else []
    return {k:None for k in names+BASIC if k}
def locate(root,name,required=True):
    files=sorted(root.rglob(name))
    if len(files)==1:return files[0]
    if not files and not required:return None
    raise ValueError('expected one '+name+', found '+str(len(files)))
def sources(root,work):
    src,errors,hashes=index(root)
    (work/'sources.txt').write_text('\n'.join(k+'\t'+v.replace('\n',' ') for k,v in src.items()),'utf-8')
    return src,errors,hashes
def distribute(count,total,old,order):
    """Suggest a rehearsal budget. Respect explicit page durations and fixed totals."""
    exact=order.get('slide_seconds') or order.get('seconds_per_slide')
    if isinstance(exact,list) and len(exact)==count and all(type(x) in (float,int) and x>0 for x in exact):
        return exact
    if type(exact) in (int,float) and exact>0:return [exact]*count
    if type(total)!=int or total<count:return [None]*count
    weights=[]
    for i in range(count):
        data=old[i] if i<len(old) else {}
        exhibit=any(x['type'] in ('chart','pic','table') for x in data.get('shapes',[]))
        weights.append(3 if exhibit else 1 if i==0 and count>1 else 2)
    units=total-count
    share=[units*w/sum(weights) for w in weights]
    sec=[1+int(x) for x in share]
    for j in sorted(range(count),key=lambda i:share[i]-int(share[i]),reverse=True)[:total-sum(sec)]:sec[j]+=1
    return sec

def rehearsal(line,seconds):
    # Planning heuristic for a presenter, never a pass/fail criterion.
    glyphs=len(re.findall(r'[\u3400-\u9fff]',line))
    words=len(re.findall(r'[A-Za-z]+|\d+(?:\.\d+)?',line))
    return round(glyphs/4+words/2.2)>seconds

def outline(inv,case,order):
    """Infer shape locations and mechanical constraints only. No scientific answers."""
    old=inv.get('starting-deck',{}).get('slides',[])
    layers=inv.get('target-template',{}).get('layouts',[])
    carriers=[order,case]
    for source in [order,case]:
        carriers.extend(obj for key,obj in source.items() if key in ('constraints','requirements','presentation','task','brief','request') and isinstance(obj,dict))
    def given(*names):
        for obj in carriers:
            for key in names:
                if key in obj and obj[key] is not None:return obj[key]
    mode=str(given('mode','task_mode','operation') or '').lower()
    mode=('adapt' if re.search('adapt|适配|迁移',mode) else
          'edit' if re.search('edit|revise|修改|编辑',mode) else
          'generate' if re.search('generat|create|生成',mode) else 'edit' if old else 'generate')
    count=given('slide_count','target_slide_count','required_slide_count','total_slides','exact_slide_count','num_slides')
    if type(count)!=int or count<=0:count=len(old) or None
    total=given('total_seconds','duration_seconds','time_seconds','time_budget_seconds','talk_seconds')
    minutes=given('duration_minutes','total_minutes','time_minutes','talk_minutes')
    if type(total) not in (int,float):total=60*minutes if type(minutes) in (int,float) else None
    def pages(*names):
        value=given(*names)
        if not isinstance(value,list):return []
        return sorted(set(int(n) for n in value if str(n).isdigit() and 0<int(n)<=len(old)))
    locked=pages('protected_slides','locked_slides','unchanged_slides','preserve_slides')
    editable=[i for i in pages('editable_slides','allowed_slides','edit_slides','target_slides') if i not in locked]
    p={'mode':mode,'count':count,'total_seconds':total,'audience':given('audience','target_audience') or ''}
    if mode=='edit':p.update(editable=editable,protected=locked)
    p.update(pages=[],exceptions=[])
    extras=set(contract(case))-set(BASIC+['time_plan','change_log','uncertainty','version'])
    if extras:p['extra']={k:None for k in sorted(extras)}
    def choose(i):
        if not layers:return None
        def score(l):
            kinds={x['ph'] for x in l['slots']}
            cover=bool(kinds&{'ctrTitle','subTitle'} or re.search(r'opening|cover|封面|标题幻灯片',l['name'],re.I))
            return 3*bool(kinds&{'title','ctrTitle'})+3*bool(kinds&{'obj','body','subTitle'})+4*(cover==(i==1 and count!=1))
        return max(layers,key=score)
    count=count or 1
    need(count<=200,'unusual page count, verify order first')
    table_request=re.search(r'原生表格|可编辑表格|native table',json.dumps(order,ensure_ascii=False),re.I)
    allocation=distribute(count,total,old,order)
    for i in range(1,count+1):
        sec=allocation[i-1]
        item={'seconds':sec,'role':'','claim':'','cite':[]}
        before=old[i-1] if mode!='generate' and i<=len(old) else None
        if before:item['from']=i
        if mode=='edit' and before:
            p['pages'].append(item)
            if i not in editable:continue
            objects=before['shapes']
        else:
            layer=choose(i)
            item['layout']=layer['layout'] if layer else None
            objects=layer['slots'] if layer else []
            p['pages'].append(item)
        title=next((x for x in objects if x['ph'] in ('title','ctrTitle')),None)
        body=next((x for x in objects if x['ph'] in ('body','obj','subTitle','tx') and x['type']=='sp'),None)
        if title:item.update(title_id=int(title['id']),title='')
        if body and table_request and mode=='edit' and len(editable)==1 and not any(x['type']=='table' for x in objects):
            item.update(slot=int(body['id']),table=[],caption='')
        elif body:item.update(body_id=int(body['id']),body=[])
        if mode=='edit' and before:
            charts=[x for x in objects if x['type']=='chart' and x.get('measurements')]
            if len(charts)==1:item.update(slot=int(charts[0]['id']),points={})
        if mode!='generate':item['why']=''
        item['notes']=''
    return p

def scan(root,work,case,order,out=None):
    entries,issues,hashes=sources(root,work)
    inv={'case_id':case.get('case_id'),'output_contract':case.get('output_contract'),'order':order,'input_sha256':hashes,'issues':issues}
    short=[]
    def show(name,value,limit):
        if not isinstance(value,str):value=json.dumps(value,ensure_ascii=False,separators=(',',':'))
        print(name,value[:limit])
        if len(value)>limit:short.append(name)
    show('case.json',case,3000)
    for md in root.rglob('task.md'):show('task.md',md.read_text('utf-8-sig'),2500)
    show('artifacts/slide-workorder.json',order,7500)
    for key in ['target-template','starting-deck']:
        path=locate(root,key+'.pptx',False)
        if not path:continue
        inv[key]=d=Deck(path).info()
        print(key,d['size_pt'],'pt',len(d['slides']),'slides. # = shape ID')
        if key=='target-template' or 'target-template' not in inv:
            show('版式', '\n'.join(str(l['layout'])+' '+l['name']+' '+' '.join(f"#{s['id']} {s['ph']}{s['box']}" for s in l['slots'] if s['ph'] and s['ph'] not in ('dt','ftr','sldNum')) for l in d['layouts']),3900)
        if d['slides']:
            show(key+' 逐页', '\n'.join('P'+str(p['slide'])+' layout '+str(p['layout'])+' '+' '.join(f"#{s['id']} {s['type']} {s['ph']} "+str(s.get('measurements') or s.get('rows') or s.get('series') or s.get('media') or s['text']) for s in p['shapes'])+' notes '+p['notes'] for p in d['slides']),6400)
    dump(work/'inventory.json',inv)
    show('全文与引用地址 (m# 指 material.json)',(work/'sources.txt').read_text('utf-8'),6500)
    if issues:print('Extraction issues',issues[:8])
    if short:print('以下截断，补读对应原件或 work/inventory.json、work/sources.txt',short)
    if any(k.endswith(('.pdf','.png','.jpg','.jpeg','.svg')) for k in hashes):
        print('查阅原件图表', [k for k in hashes if k.endswith(('.pdf','.png','.jpg','.jpeg','.svg'))][:45])
    skeleton=outline(inv,case,order)
    dump(work/'scaffold.json',skeleton)
    if out is not None and not (out/'result.json').exists():
        partial=contract(case)
        partial.update(case_id=case.get('case_id'),status='partial',compliance_checks={'input_files':len(hashes),'starting_slides':len(inv.get('starting-deck',{}).get('slides',[])),'layouts':len(inv.get('target-template',{}).get('layouts',[]))},exceptions=['Scanned inputs only. Plan and editable deliverables pending.']+issues[:5])
        dump(out/'result.json',partial)
    tables=list(grids(root))
    if tables:
        print('可直接引用实际表格。核实所需来源，行序由对象本身决定。')
        show('data 地址',[[key,len(rows)-1,rows[0]] for key,rows,_ in tables[:22]],1300)
        print('用 data 指向一个表地址，省去抄数。原页同步图、内嵌数据和表格。新页可选 view 为 chart 或 table。')
        print('需要比较时加 compare=["比较对象","参照对象"]，多列补第三项完整列名。程序生成差值标题、公式并在 notes 前补读数。只需另写解释、边界、图注和更正原因。')
    print('按页写 JSON 数组。每页给 role、cite。已有标题、页号、槽位和时间自动继承。改页加 why、授权字段和口述 notes，原图注用 caption。30 秒约 70–90 字，口述留出读图时间。')
    print('无表格地址时，原图用 points={"类别":"新值"}，原表用 cells={"对象ID":{"行,列":"新值"}}。新页写 title 与 body 短句或 table 二维数组。')
    show('工单推断', {k:v for k,v in skeleton.items() if k!='pages'},1300)
    show('[页,原页,版式,秒]', [[i+1,s.get('from'),s.get('layout'),s.get('seconds')] for i,s in enumerate(skeleton['pages'])],2250)
    cmd='python -B -X utf8 "'+sys.argv[0]+'" build'
    if any(a.startswith('--') for a in sys.argv[1:]):cmd+=f' --input "{root}" --work "{work}" --output "{out}"'
    print('下一次 shell 直接把数组通过管道送入',cmd,'--stdin')
    print('也可将数组写 work/plan.json 再执行 build。输出包括可编辑稿、真实 PDF 和 result.json。')
def constraints(plan,order):
    checks={'mode':plan['mode'],'audience':plan['audience'],'count':len(plan['pages']),'total_seconds':sum(x['seconds'] for x in plan['pages'])}
    need(plan['mode'] in ('generate','edit','adapt'),'bad mode')
    for k,aliases in [('count',('slide_count','total_slides','required_slide_count','target_slide_count','exact_slide_count')),('total_seconds',('total_seconds','duration_seconds','time_seconds'))]:
        need(plan[k]==checks[k],f'{k}: expected {plan[k]}, got {checks[k]}')
        for name in aliases:
            if type(order.get(name)) in (float,int):need(checks[k]==order[name],name+' conflicts with work order')
    if order.get('mode') in ('generate','edit','adapt'):need(order['mode']==plan['mode'],'mode conflicts with work order')
    if not plan['pages']:raise ValueError('no pages')
    if type(order.get('duration_minutes')) in (int,float):need(order['duration_minutes']*60==checks['total_seconds'],'duration_minutes mismatch')
    need(all(type(s['seconds']) in (float,int) and s['seconds']>0 for s in plan['pages']),'positive seconds required')
    exact=order.get('slide_seconds') or order.get('seconds_per_slide')
    if isinstance(exact,list):need([s['seconds'] for s in plan['pages']]==exact,'work order fixes each slide duration')
    return checks
def make(plan,order,root,work,path):
    mode=plan['mode']
    target=Deck(locate(root,'target-template.pptx'))
    original=Deck(locate(root,'starting-deck.pptx')) if mode!='generate' else None
    deck=original if mode=='edit' else target
    old=original.info()['slides'] if original else []
    before=identity(deck.original)
    scope=set(plan.get('editable',order.get('editable_slides',[])))
    if isinstance(order.get('editable_slides'),list):scope &= set(order['editable_slides'])
    fixed=set(order.get('protected_slides',[]))|set(plan.get('protected',[]))
    if mode=='edit':scope-=fixed
    if mode=='adapt':need(not fixed,'byte-locked pages cannot be re-authored')
    drops=set(plan.get('drop',[]))
    if mode=='edit':need(drops<=scope,'unauthorised deletion')
    indexes=[s.get('from') for s in plan['pages'] if s.get('from') is not None]
    if original:need(set(range(1,len(old)+1))-set(indexes)==drops,'list missing original pages in drop and explain')
    checks={'base_template_sha256':before,'target_template_sha256':identity(target.original),'target_visual_parts_match':identity(target.original)==before}
    changed=[];keep=[];issues=[]
    if not checks['target_visual_parts_match']:issues.append('Starting and target design parts differ: check master/layout policy')
    original_fingerprints={i:{f:digest(original.original[f]) for f in original.reachable(original.pages[i-1])} for i in set(indexes) if original and i in range(1,len(old)+1)}
    for i,s in enumerate(plan['pages'],1):
        origin=s.get('from')
        if origin is not None:need(original and type(origin) is int and 0<origin<=len(old),'bad origin')
        new=mode!='edit' or origin is None
        if new:
            if mode=='edit':need(s.get('why') and plan.get('allow_insert'),'declare allow_insert and why')
            f=deck.add(s['layout'])
        else:
            f=deck.use(origin)
            if origin!=i:need(plan.get('allow_reorder') and origin not in fixed,'reorder needs explicit authorisation')
            if 'layout' in s:need(old[origin-1]['layout']==s['layout'],'cannot silently switch edit layout')
        if mode=='adapt' and origin and 'notes' not in s and old[origin-1]['notes']:s['notes']=old[origin-1]['notes']
        mutations=set(s)&{'title','body','set','cells','replace','boxes','table','chart','points','image','reuse','remove','notes'}
        if not new and mutations:need(origin in scope,f'P{i} write outside permitted slides')
        if not new and not mutations:keep.append(origin)
        if mutations and original and not s.get('why'):issues.append(f'P{i} missing edit reason')
        try:
            need(not (new and 'points' in s),'point corrections require an original chart')
            operations,deltas=(s,[]) if new else update(deck,f,s)
            ids=edit(deck,f,operations,root,work,new,original)
            ids=sorted(set(ids)|{c['shape_id'] for c in deltas})
        except Exception as e:raise ValueError(f'P{i} {e}') from e
        if not new and mutations:
            for spec in [x.get('allowed_shapes',{}).get(str(origin)) for x in (plan,order)]:
                if spec is None:continue
                requested=set(ids)
                if 'notes' in s:requested.add('notes')
                if 'caption' in s or s.get('boxes') or ('box' in s and 'slot' not in s):requested.add('add')
                need(requested<=set(map(str,spec)),f'P{i} shape not authorised')
        changed.append({'page':i,'from':origin,'action':'insert' if origin is None else ('adapt' if new else ('edit' if mutations else 'retain')),'objects':ids,'why':s.get('why',''),'operations':sorted(mutations),'instruction':s.get('instruction','')})
        if deltas:changed[-1]['data_edits']=deltas
    out=deck.finish(path)
    inventory=out.info()['slides']
    checks.update(master_layout_preserved=all(out.data.get(f)==v for f,v in deck.original.items() if frozen(f)),preserved=[])
    for i in keep:
        hashes=original_fingerprints[i]
        bad=[f for f,h in hashes.items() if f not in out.data or digest(out.data[f])!=h]
        need(not bad,f'protected P{i} changed {bad}')
        checks['preserved'].append({'from':i,'parts':len(hashes),'raw_sha256':digest(str(sorted(hashes.items())).encode())})
    for i,s in enumerate(plan['pages'],1):
        change=changed[i-1];origin=change['from'];got=inventory[i-1]
        prior=old[origin-1] if origin else None
        if prior and mode=='edit':
            excluded=set(change['objects'])
            if 'notes' not in s:need(got['notes']==prior['notes'],'unauthorized note change')
            original_xml=parse(deck.original[prior['part']]);actual_xml=out.get(got['part'])
            for x in shapes(original_xml):
                if sid(x) in excluded:continue
                other=next((y for y in shapes(actual_xml) if sid(y)==sid(x)),None)
                need(other is not None and signature(x)==signature(other),f'P{i} unaddressed object changed {sid(x)}')
        def snapshot(p):
            return {'layout':p['layout'],'notes':p['notes'],'shapes':{x['id']:x.get('series') or x.get('rows') or x.get('media') or x['text'] for x in p['shapes']}}
        if change['action']!='retain':
            change.update(before=snapshot(prior) if prior else None,after=snapshot(got))
        if 'table' in s:
            need(any(x.get('rows')==[list(map(str,r)) for r in s['table']] for x in got['shapes']),f'P{i} table readback')
        if s.get('data'):change['data_source']=s['data']
        if s.get('draft_notes'):
            change['draft_notes']=s['draft_notes']
            if s.get('draft_why'):change['draft_why']=s['draft_why']
            print(f'P{i} 讲稿改用勘误依据、当前读数和限制。重复输入的原文字句已归档到 change_log。')
        for key,patch in s.get('cells',{}).items():
            before_rows=next(x['rows'] for x in prior['shapes'] if x['id']==str(key))
            after_rows=next(x['rows'] for x in got['shapes'] if x['id']==str(key))
            for address,val in patch.items():
                row,col=[int(n)-1 for n in address.split(',')]
                need(after_rows[row][col]==str(val),f'P{i} table cell {address} mismatch')
                change.setdefault('table_edits',[]).append(dict(shape_id=str(key),cell=address,before=before_rows[row][col],after=str(val)))
        if 'reuse' in s:
            src=next(x for x in prior['shapes'] if x['id']==str(s['reuse']))
            dst=next(x for x in got['shapes'] if x['type']==src['type'])
            for key in ('workbook','chart','media'):
                if src.get(key):need(original.data[src[key]]==out.data[dst[key]],f'P{i} transferred {key} differs')
            if 'rows' in src:need(src['rows']==dst['rows'],f'P{i} transferred cells differ')
            change['reused']={'from_shape':src['id'],'to_shape':dst['id'],'type':src['type']}
        if 'notes' in s:need(norm(got['notes'])==norm(s['notes']),f'P{i} note readback')
        if change.get('data_edits'):readback(out,got['part'],change['data_edits'])
        elif 'chart' in s:check_chart(out,got,s['chart']['rows'])
        if not got['notes'] and not s.get('script'):issues.append(f'P{i} missing notes/script')
        if not any(x['type'] in ('sp','table','chart') and (x['text'] or x.get('series')) for x in got['shapes']):issues.append(f'P{i} no editable text/data')
        for warning in geometry(got['shapes'],out.size):issues.append(f'P{i} '+warning)
        visible='\n'.join(words(got['shapes']))
        for phrase in s.get('must',[]):
            if norm(phrase) not in norm(visible):issues.append(f'P{i} missing '+phrase)
        for term in plan.get('retired',[])+s.get('retired',[]):
            if norm(term) in norm(visible+got['notes']):issues.append(f'P{i} check stale value '+term)
    for n in sorted(drops):changed.append({'from':n,'action':'delete','why':plan.get('drop_why',{}).get(str(n)),'before':snapshot(old[n-1])})
    dump(work/'readback.json',inventory)
    return inventory,changed,checks,issues

def signature(node):
    return node.tag,node.attrib.items() and sorted(node.attrib.items()) or [],node.text or '',[signature(x) for x in node]
def check_chart(deck,got,rows):
    import openpyxl
    for x in got['shapes']:
        if x.get('type')!='chart' or not x.get('workbook'):continue
        ws=openpyxl.load_workbook(io.BytesIO(deck.data[x['workbook']]),data_only=True).active
        expect=[[str(rows[0][j])]+[str(v[0]) for v in rows[1:]]+[str(v[j]) for v in rows[1:]] for j in range(1,len(rows[0]))]
        if x['series']!=expect:continue
        for i,row in enumerate(rows,1):
            for j,v in enumerate(row,1):
                actual=ws.cell(i,j).value
                need(str(v)==str(actual) if i==1 or j==1 else float(v)==actual,'chart workbook mismatch')
        return
    raise ValueError('chart cache or workbook not found')
def publish(stage,out,work):
    out.mkdir(exist_ok=True,parents=True)
    if (out/'result.json').exists():
        v=work/'history'/str(time.time_ns());v.mkdir(parents=True)
        for name in ('result.json','presentation.pptx','presentation.pdf','audit.json','plan.json'):
            if (out/name).is_file():shutil.copyfile(out/name,v/name)
    for name in ('presentation.pptx','presentation.pdf','audit.json','plan.json','result.json'):
        if (stage/name).exists():shutil.copyfile(stage/name,out/name)
        elif (out/name).is_file() and name=='presentation.pdf':(out/name).unlink()
def build(root,work,out,case,order):
    start=time.monotonic()
    plan=read(work/'plan.json')
    if isinstance(plan,list) or isinstance(plan,dict) and 'pages' in plan and 'mode' not in plan:
        outline_plan=read(work/'scaffold.json')
        if isinstance(plan,dict):
            pages=plan.pop('pages')
            outline_plan.update(plan)
        else:pages=plan
        need(len(pages)==len(outline_plan['pages']),'one record per slide, including locked slides')
        for page,author in zip(outline_plan['pages'],pages):page.update(author)
        plan=outline_plan
    for f in sorted(work.glob('pages-*.json')):plan['pages'].extend(read(f))
    for i,item in enumerate(plan['pages'],1):
        for key in ('body','title','notes','table','caption','why','points'):
            if key in item and not item[key]:item.pop(key)
        if not item.get('claim'):
            if item.get('title'):item['claim']=item['title']
            else:item.pop('claim',None)
        if isinstance(item.get('cite'),(str,dict)):item['cite']=[item['cite']]
    result=contract(case); checks=constraints(plan,order)
    stage=work/('draft-'+str(time.time_ns()));stage.mkdir()
    dump(stage/'plan.json',plan)
    src,issues,hashes=sources(root,work)
    prior=Deck(locate(root,'starting-deck.pptx')).info()['slides'] if plan['mode']=='edit' else []
    prepare(plan,root,src,prior)
    refs=evidence(plan,src,issues)
    pptx=stage/'presentation.pptx';pdf=stage/'presentation.pdf'
    inventory,changes,qa,risks=make(plan,order,root,work,pptx)
    checks.update(qa);issues.extend(risks)
    quantitative_checks={};scope_alerts={}
    for i,s in enumerate(plan['pages'],1):
        evidence_check=quantitative(s,src)
        scope_hits=scope_review(s,src)
        if scope_hits:scope_alerts[str(i)]=scope_hits
        if evidence_check['data_without_literal_match'] or evidence_check['prose_to_review']:
            quantitative_checks[str(i)]=evidence_check
        if evidence_check['data_without_literal_match'] and not evidence_check['derivation']:
            issues.append(f"P{i} data not literal in cited passages, check sign, precision, unit or derivation: "+str(evidence_check['data_without_literal_match'][:15]))
    if quantitative_checks:print('Review source numbers:',str(quantitative_checks)[:1200])
    if scope_alerts:
        checks['scope_review']=scope_alerts
        print('复核引文的确定性。未报告不等于未开展或结论为阴性。请核对并修订这些页的措辞',scope_alerts)
    mapping=[];schedule=[];elapsed=0
    for i,(s,slide,r) in enumerate(zip(plan['pages'],inventory,refs),1):
        if not s.get('claim') or not s.get('role'):issues.append(f'P{i} missing role/claim')
        mapping.append({'page':i,'from':s.get('from'),'layout':slide['layout'],'role':s.get('role'),'claim':s.get('claim'),'sources':r,'speaker_notes':slide['notes'],'script':s.get('script',''),'seconds':s['seconds'],'uncertainty':s.get('uncertainty',''),'derivation':s.get('derivation',''),'caption':s.get('caption',''),'figures':[x['type'] for x in slide['shapes'] if x['type'] in ('pic','table','chart')]})
        if s.get('data'):mapping[-1]['data_source']=s['data']
        if s.get('comparison'):mapping[-1]['comparison']=s['comparison']
        if not mapping[-1]['caption']:
            mapping[-1]['caption']=' '.join(x['text'] for x in slide['shapes'] if x['id']==s.get('caption_id') or x['name'].lower() in ('caption','图注','表注'))
        if mapping[-1]['figures']:
            mapping[-1]['objects']=[{'id':x['id'],'kind':x['type'],'part':x.get('chart') or x.get('media') or slide['part']} for x in slide['shapes'] if x['type'] in ('pic','table','chart')]
        schedule.append({'page':i,'start':elapsed,'seconds':s['seconds'],'end':elapsed+s['seconds']});elapsed+=s['seconds']
        spoken=s.get('script') or slide['notes']
        if spoken and rehearsal(spoken,s['seconds']):
            schedule[-1]['rehearse']='May exceed the allotted time. Keep the comparison and its limit; move calculations to derivation.'
            print(f"P{i} 建议试讲 {s['seconds']} 秒，保留比较与限制，把详细计算留给 derivation。此提示不改变原备注或完成状态。")
    status=plan.get('status','complete')
    result.update(case_id=case['case_id'],status='partial',editable_source='presentation.pptx',export_artifact=None,content_map=mapping,compliance_checks=checks,exceptions=plan.get('exceptions',[])+issues,change_log=changes,time_plan=schedule,uncertainty=plan.get('uncertainty',[]),version={'plan':'plan.json','audit':'audit.json','source_sha256':digest(pptx.read_bytes())})
    for k,v in plan.get('extra',{}).items():
        need(k not in result or result[k] is None and k!='export_artifact','extra cannot overwrite '+k)
        result[k]=v
    for key,value in result.items():
        if key!='export_artifact' and value is None:issues.append('unfilled output_contract: '+key)
    audit={'inputs':hashes,'checks':checks,'number_review':quantitative_checks,'scope_review':scope_alerts,'phase':'native source saved, export pending','source_sha256':result['version']['source_sha256']}
    dump(stage/'audit.json',audit);dump(stage/'result.json',result)
    try:
        report,warnings=render(pptx,pdf,stage,inventory)
        checks['rendered_pages']=report['count'];audit['render']=report;issues.extend(warnings)
        result['export_artifact']='presentation.pdf'
    except Exception as exc:
        issues.append('export or inspection failed: '+str(exc)[:350])
        checks['rendered_pages']=None
        if pdf.exists() and pdf.read_bytes().startswith(b'%PDF'):result['export_artifact']='presentation.pdf'
    audit.update(seconds=round(time.monotonic()-start,2),phase='readback',issues=issues)
    result['status']='partial' if issues or not result['export_artifact'] else status
    result['exceptions']=plan.get('exceptions',[])+issues
    dump(stage/'audit.json',audit);dump(stage/'result.json',result)
    publish(stage,out,work)
    print(result['status'],len(mapping),'slides',elapsed,'s. PDF count',checks['rendered_pages'],'; previews:',stage)
    print('Checks:',issues[:18] or ('review wording in scope_review before delivery' if scope_alerts else 'structure checked; inspect pixels, evidence and work order'))
    print('Output:',out,', preserved original pages:',[x['from'] for x in qa['preserved']])
    for row,ch in zip(mapping,changes):
        print('P',row['page'],row['role'],row['seconds'],'s',ch['action'],'•',row['claim'][:105],'• references',sum(e['matched'] for e in row['sources']),'/',len(row['sources']))
        if row['derivation']:print(row['derivation'][:175])
        if row['caption']:print(row['caption'][:165])
        if row['speaker_notes']:print('Notes',row['speaker_notes'][:200])
        if ch.get('table_edits'):print('Saved table cells:',ch['table_edits'][:5])
    print('Verified files:',[p.name for p in out.iterdir() if p.is_file()],'• case',result['case_id'],'• inherited master/layout',checks['master_layout_preserved'])
    for ch in changes:
        for t in ch.get('data_edits',[]):print(t['series'],t['category'],t['sheet'],t['cell'],t['before'],'->',t['after'],'read back from cache and workbook')
    return result

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['scan','build'])
    parser.add_argument('--stdin',action='store_true',help='accept a UTF-8 page array directly')
    local=Path('input/case.json').is_file()
    for key,default in [('input','input' if local else '/input'),('work','work' if local else '/app/work'),('output','output' if local else '/app/output')]:
        parser.add_argument('--'+key,default=default,type=Path)
    a=parser.parse_args()
    root,work,out=[v.resolve() for v in [a.input,a.work,a.output]]
    need(not work.is_relative_to(root) and not out.is_relative_to(root) and work!=out,'separate input, work, output')
    work.mkdir(exist_ok=True,parents=True)
    case={}
    try:
        case=read(root/'case.json')
        order=read(locate(root,'slide-workorder.json'))
        if a.mode=='scan':scan(root,work,case,order,out)
        else:
            if a.stdin:
                plan=json.loads(sys.stdin.buffer.read().decode('utf-8-sig'))
                dump(work/'plan.json',plan)
            if not (work/'scaffold.json').is_file():scan(root,work,case,order,out)
            build(root,work,out,case,order)
    except Exception as exc:
        error=f'{type(exc).__name__}: {exc}'
        failure=contract(case);failure.update(status='failed',case_id=case.get('case_id'),exceptions=[error])
        dump(work/'failure.json',failure)
        if not (out/'result.json').exists():dump(out/'result.json',failure)
        print(error,'; prior result retained if present. Correct plan/input and retry.',file=sys.stderr)
        return 2
if __name__=='__main__':sys.exit(main())
