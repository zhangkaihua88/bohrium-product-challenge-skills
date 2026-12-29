"""Bind a rectangular, author-selected source to native PowerPoint data by label."""
import csv, json, re
from decimal import Decimal, localcontext
from oox import need
from chartedit import num
from inspectors import canonical_address, norm

def matrix(raw):
    if isinstance(raw,dict) and raw.get('rows') and raw.get('headers'):
        raw=[raw['headers'],*raw['rows']]
    if isinstance(raw,list) and len(raw)>=1 and all(isinstance(r,dict) for r in raw):
        keys=list(raw[0])
        if any(set(r)!=set(keys) for r in raw):return
        raw=[keys]+[[r[k] for k in keys] for r in raw]
    if not isinstance(raw,list) or len(raw)<2 or not all(isinstance(r,list) for r in raw):return
    if len(raw[0])<2 or any(len(r)!=len(raw[0]) or any(isinstance(v,(dict,list)) or v is None for v in r) for r in raw):return
    return [[str(v).strip() for v in r] for r in raw]

def grids(root):
    """Discover structure, never choose the authority on behalf of the speaker."""
    def visit(prefix,value):
        rows=matrix(value)
        if rows:
            if isinstance(value,dict):
                refs=[prefix+'/headers']+[prefix+'/rows/'+str(j) for j in range(len(rows)-1)]
            elif isinstance(value[0],dict):
                refs=[None]+[prefix+'/'+str(j) for j in range(len(rows)-1)]
            else:refs=[prefix+'/'+str(j) for j in range(len(rows))]
            yield prefix,rows,refs
            return
        if isinstance(value,(dict,list)):
            children=value.items() if isinstance(value,dict) else enumerate(value)
            for key,x in children:
                yield from visit(prefix+'/'+str(key).replace('~','~0').replace('/','~1'),x)
    for p in sorted(root.rglob('*')):
        if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(root):continue
        if p.name in ('case.json','slide-workorder.json'):continue
        n=p.relative_to(root).as_posix()
        try:
            if p.suffix.lower()=='.json':
                yield from visit(canonical_address(n+'#'),json.loads(p.read_text('utf-8-sig'),parse_float=str))
            if p.suffix.lower() in ('.csv','.tsv'):
                refs=[];lines=[]
                with p.open(encoding='utf-8-sig',newline='') as f:
                    reader=csv.reader(f,delimiter=',' if n.lower().endswith('.csv') else '\t')
                    previous=0
                    for row in reader:
                        if reader.line_num!=previous+1:lines=[];break
                        previous=reader.line_num
                        if row:
                            lines.append(row)
                            refs.append(n+'#L'+str(previous))
                rows=matrix(lines)
                if rows:yield n,rows,refs
        except (ValueError,OSError,csv.Error):continue

def spoken_comparison(p,entries,unit,facts,a,b,cn):
    """Keep repeated, manually typed measurements out of a live comparison cue."""
    note=p.get('notes')
    if not note or p.get('verbatim') or p.get('script'):return
    bound=p.get('uncertainty')
    pattern=r'(?<![0-9.])[-+−]?\d+(?:\.\d+)?\s*'+re.escape(unit.strip())+r'(?![a-zA-Z])'
    def readings(text):return re.findall(pattern,text) if unit else []
    if len(readings(note))>=2 and isinstance(bound,str) and bound.strip() and not readings(bound):
        # A short source correction is useful to the speaker. Keep it in its author's words.
        context=''
        for ref in p.get('cite',[]):
            key=canonical_address(ref if isinstance(ref,str) else ref['at'])
            value=entries.get(key,'')
            if isinstance(ref,dict) and ref.get('quote'):value=ref['quote'] if ref['quote'] in value else ''
            sentence=re.split(r'(?<=[。！？])|(?<=[.!?])\s+',value.strip())[0]
            if len(sentence)<=90 and not readings(sentence) and re.search('修订|复核|更正|校准|修正|勘误|漏计|corrected|supersede|revised',sentence,re.I):
                if cn==bool(re.search(r'[\u3400-\u9fff]',sentence)):context=sentence;break
        reason=p.get('why','')
        if not context and len(reason)<=70 and not readings(reason):context=reason
        if context:
            join='' if cn else ' '
            if context[-1] not in '.?!。！？':context+='。' if cn else '.'
            p['draft_notes']=note
            p['notes']=join.join([context,facts.strip(),bound.strip()])
            if readings(reason):
                p['draft_why']=reason
                p['why']=context
            return
    if not all(norm(str(v)) in norm(note) for v in (a,b)):
        p['notes']=facts+note

def comparison(p,rows,entries):
    request=p['compare']
    need(isinstance(request,list) and len(request) in (2,3),'compare = [subject, reference, optional column]')
    first,second=map(str,request[:2]);names=rows[0]
    need(len(names)==2 or len(request)==3,'select one measurement column, including units')
    metric=request[2] if len(request)==3 else names[1]
    need(metric in names[1:],'unknown comparison column '+str(metric))
    j=names.index(metric)
    raw={row[0]:row[j] for row in rows[1:]}
    need(first in raw and second in raw and first!=second,'compare needs two different source row labels')
    a,b=[num(raw[k].replace('−','-')) for k in (first,second)]
    with localcontext() as ctx:
        ctx.prec=max(30,max(a.adjusted(),b.adjusted())-min(a.as_tuple().exponent,b.as_tuple().exponent)+3)
        diff=a-b
    m=re.search(r'\s*[\[(（]([^()（）\[\]]+)[\])）]\s*$',metric)
    unit=' '+m[1] if m else ''
    measure=metric[:m.start()].strip() if m else metric
    cn=bool(re.search(r'[\u3400-\u9fff]',metric+first+second))
    delta_unit=(' 个百分点' if cn else ' percentage points') if unit.strip()=='%' else unit
    gap=format(abs(diff),'f')+delta_unit
    if cn:
        terms=('长','短') if re.search('时长|用时|时间|耗时',measure) else ('高','低')
        rel=(terms[0] if diff>0 else terms[1])+' '+gap if diff else '相同'
        title=f'{first}的{measure}比{second}{rel}' if diff else f'{first}和{second}的{measure}相同'
        facts=f'{second}的{measure}是 {b}{unit}，{first}是 {a}{unit}'
        facts+=('，相差 '+gap if diff else '')+'。'
    else:
        rel='higher' if diff>0 else 'lower'
        title=f'{measure} was {gap} {rel} for {first} than for {second}' if diff else f'{measure} was equal for {first} and {second}'
        facts=f'{measure} was {b}{unit} for {second} and {a}{unit} for {first}'
        facts+=(', a difference of '+gap if diff else '')+'. '
    if not p.get('title'):p['title']=title
    spoken_comparison(p,entries,unit,facts,a,b,cn)
    subtrahend=f'({b}{unit})' if b<0 else f'{b}{unit}'
    p['derivation']=f'{first} − {second} = {a}{unit} − {subtrahend} = {diff:f}{delta_unit}'
    p['comparison']={'column':metric,'subject':first,'reference':second,'difference':format(diff,'f'),'unit':delta_unit.strip()}

def patches(p,rows,objects):
    """No positional join. Preserve unrelated objects, duplicate values and order."""
    names=rows[0]
    source={r[0]:dict(zip(names[1:],r[1:])) for r in rows[1:]}
    view=p.get('view','sync')
    need(view in ('chart','table','sync'),'select view chart or table')
    selected=[o for o in objects if o['type'] in ('chart','table') and view in ('sync',o['type'])]
    need(selected and len({o['type'] for o in selected})==len(selected),'data expects one chart and/or one table. For more use points or cells with their shape IDs.')
    for obj in selected:
        if obj['type']=='chart':
            binding={}
            for ser in obj.get('measurements',[]):
                k=ser['series']
                need(k in names[1:],'chart measurement or unit absent in source: '+k)
                labels=[label for label,value in ser['values']]
                need(len(labels)==len(set(labels)) and set(labels)==set(source),'chart categories differ from source')
                binding[k]={label:source[label][k] for label in labels}
            need(binding,'no native chart data')
            p['slot']=obj['id'];p['points']=binding
        else:
            old=obj['rows'];headers=old[0]
            need(headers[0]==names[0] and len(set(headers))==len(headers),'table key or headers differ from source')
            labels=[r[0] for r in old[1:]]
            need(len(labels)==len(set(labels)) and set(labels)==set(source),'table categories differ from source')
            patch={}
            for col,k in enumerate(headers[1:],2):
                need(k in names[1:],'table measurement or unit absent in source: '+k)
                for idx,r in enumerate(old[1:],2):
                    new=source[r[0]][k]
                    if r[col-1]!=new:patch[f'{idx},{col}']=new
            if patch:p['cells']={obj['id']:patch}

def prepare(plan,root,entries,original):
    catalog={key:(rows,refs) for key,rows,refs in grids(root)} if any(s.get('data') for s in plan['pages']) else {}
    for page,p in enumerate(plan['pages'],1):
        prior=original[p['from']-1]['shapes'] if original and p.get('from') and plan['mode']=='edit' else []
        if p.get('data'):
            address=canonical_address(p['data'])
            need(address in catalog,f'P{page} unknown data table {address}. Choose a published address from scan.')
            rows,row_refs=catalog[address]
            for keys in [rows[0],[r[0] for r in rows[1:]]]:
                need(all(keys) and len(set(keys))==len(keys),'ambiguous or empty row or column key in '+address)
            need(not any(p.get(k) for k in ['chart','points','cells','table','reuse','image']),'use data alone instead of repeating affected charts, tables or values')
            if prior:patches(p,rows,prior)
            elif p.get('view','table')=='table':p['table']=rows
            else:
                need(p['view']=='chart','choose chart or table for a new slide')
                formats=[-num(v).as_tuple().exponent for r in rows[1:] for v in r[1:]]
                places=max(0,max(formats))
                need(places<=12,'specify an explicit chart format for extreme precision')
                p['chart']={'rows':rows,'source':address.replace('m#/','material.json#/',1),'format':'0'+('.'+'0'*places if places else '')}
            if p.get('compare'):comparison(p,rows,entries)
            cite=p.setdefault('cite',[])
            # Preserve the true row labels and original order in the source map.
            for j,(key,row) in enumerate(zip(row_refs,rows)):
                if not key:continue
                if '#' in address:
                    entries[key]=' | '.join(k+' = '+v for k,v in zip(rows[0],row)) if row_refs[0] is None else ' | '.join(row)
                if not any(canonical_address(x if isinstance(x,str) else x['at'])==key for x in cite):cite.append(key)
            if '#' in address:entries[address]='\n'.join(' | '.join(r) for r in rows)
        elif p.get('compare'):raise ValueError('compare requires data')
        if prior and p.get('caption') and not any(k in p for k in ('table','image','reuse','rebuild_chart')) and not ('chart' in p and not any(x['type']=='chart' for x in prior)):
            ident=p.get('caption_id')
            candidates=[x for x in prior if x['type']=='sp' and (x['id']==str(ident) if ident is not None else x['name'].lower() in ('caption','图注','表注') or re.match(r'^(?:fig(?:ure)?\.?|table|[图表])\s*\d',x['text'],re.I))]
            need(len(candidates)==1,f'P{page} choose the caption_id of the existing text box')
            target=candidates[0]['id']
            values=p.setdefault('set',{})
            need(target not in values or values[target]==p['caption'],'conflicting caption text')
            values[target]=p.pop('caption');p['caption_id']=target
        if not p.get('claim'):
            p['claim']=p.get('title') or next((x['text'] for x in prior if x['ph'] in ('title','ctrTitle')),'')
