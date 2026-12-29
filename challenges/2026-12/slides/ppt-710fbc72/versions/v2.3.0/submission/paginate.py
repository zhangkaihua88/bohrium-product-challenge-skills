"""Reconcile source order, physical evidence slots and the talk clock."""
from collections import Counter
from copy import deepcopy
import math,re
from geometry import choose_layout,types,body_slots,distribute
from oox import BODY,TITLES
from compose import charwidth,fits,lines

LIMIT=re.compile(r'未经|不建议|not measured|未能|不能|仅限|只测|局限|不宜|限制|无法|未覆盖|不能排除|不确定|不代表|尚未|不可|uncertain|cannot|only|limited|not (?:tested|assessed|prove|imply|generaliz)',re.I)
FIG=re.compile(r'(?:图|表|Fig(?:ure)?\.?|Table)\s*[A-Za-z]?\d+(?:[.‐-]\d+)*[A-Za-z]?',re.I)
NUMBER=re.compile(r'[+−-]?\d+(?:\.\d+)?(?:\s*(?:%|℃|[a-zA-Zμµ]+(?:/[a-zA-Z]+)?))?')
def sentences(text):
    return [s.strip() for s in re.split(r'\n+|(?<=[。！？!?])\s*|(?<=\.)\s+',text) if s.strip()]
def unique(items):
    return list(dict.fromkeys(v for v in items if v and v.strip()))
def charlen(s):
    return sum(charwidth(c) for c in s)
def fixed_seconds(case,count):
    fixed=case.get('slide_seconds',case.get('seconds_per_slide',case.get('timings')))
    if fixed is None:return None
    if isinstance(fixed,dict):fixed=[fixed.get(str(i)) for i in range(1,count+1)]
    if isinstance(fixed,int):fixed=[fixed]*count
    if isinstance(fixed,list) and len(fixed)==count:
        vals=[v.get('seconds') if isinstance(v,dict) else v for v in fixed]
        if all(str(v).isdigit() and int(v)>0 for v in vals):return list(map(int,vals))
    return []

def constraints(case,instructions):
    """Prefer declared fields. Infer only explicit, unambiguous targets in the brief."""
    c=dict(case)
    for key,names in [('slide_count',['exact_slide_count','target_slides','target_slide_count','num_slides','total_slides']),
                      ('duration_seconds',['time_seconds','seconds','total_seconds']),('audience',['target_audience','listeners'])]:
        for alias in names:
            if not c.get(key) and c.get(alias):c[key]=c[alias]
    if not c.get('slide_count'):
        nums=set(re.findall(r'(?:含封面共|共计?|目标页数[为：:\s]*|压缩至|合并为|扩展为|exactly)\s*([1-9]\d{0,2})\s*(?:页(?!以|内|左右|至)|slides?\b)',instructions,re.I))
        if len(nums)==1:c['slide_count']=int(nums.pop())
    if not any(c.get(k) for k in ('duration_seconds','duration_minutes','minutes')):
        times={int(a)*(60 if b[0].lower() in ('分','m') else 1) for a,b in re.findall(
            r'(?:总时长[为：:\s]*|限时|共用时|总计|time budget[ :]*|total duration[ :]*)\s*([1-9]\d*)\s*(分钟|秒|minutes?|seconds?)',instructions,re.I)}
        if len(times)==1:c['duration_seconds']=times.pop()
    if not c.get('audience'):
        m=re.search(r'(?:听众|受众|audience)\s*[:：]\s*([^\n，,。；;]{2,60})',instructions,re.I)
        if m:c['audience']=m[1].strip()
    if re.search(r'不得改写|逐字保留|原文锁定|verbatim|word.for.word',instructions,re.I):c['verbatim']=True
    if re.search(r'不得移动|锁定位置|禁止移动|严格保持.*(?:位置|坐标)|lock(?:ed)? geometry|fixed positions?',instructions,re.I):c['lock_geometry']=True
    return c

def timeline(case,count,total,weights):
    fixed=fixed_seconds(case,count)
    if fixed:return fixed
    if total<count:return [int(i<total) for i in range(count)]
    values=[(total-count)*w/sum(weights) for w in weights]
    whole=[1+int(v) for v in values]
    for j in sorted(range(count),key=lambda j:values[j]-int(values[j]),reverse=True)[:total-sum(whole)]:
        whole[j]+=1
    return whole

def assign_groups(pages,count,template,book):
    """Bounded ordered segmentation. Penalize lost graphic capacity and overloaded sections."""
    if count==1:return [pages]
    if count==len(pages):return [[q] for q in pages]
    body=pages[1:]
    groups=count-1
    if groups>len(body):return []
    slots=[Counter(s['type'] for s in layout['slots'] if s['box']) for layout in template.layout_info()]
    caps=[s for s in slots if any(t in s for t in TITLES)] or [Counter()]
    sizes=[charlen(' '.join(q['body']))+65*len(q['assets'])+28 for q in body]
    needs=[types(q,book) for q in body]
    preferred=sum(sizes)/groups
    if len(body)>180:
        return [[pages[0]]]+[body[i*len(body)//groups:(i+1)*len(body)//groups] for i in range(groups)]
    costs={0:(0,[])}
    for j in range(groups):
        new={}
        for begin,(score,spans) in costs.items():
            size=0
            req=Counter()
            max_end=min(len(body)-groups+j+1,begin+max(5,math.ceil(len(body)/groups)+4))
            for end in range(begin+1,max_end+1):
                req.update(needs[end-1])
                size+=sizes[end-1]
                miss=min(max(0,sum(max(0,c-cap[k]) for k,c in req.items())-max(0,cap['obj']+cap['body']-1)) for cap in caps)
                loss=score+(size/preferred-1)**2+4*miss**2
                if end not in new or loss<new[end][0]:new[end]=(loss,spans+[(begin,end)])
        costs=new
    if len(body) not in costs:return []
    return [[pages[0]]]+[body[a:b] for a,b in costs[len(body)][1]]

def expand(pages,count):
    """Split only at real exhibit/paragraph boundaries. Never create a filler slide."""
    staged=deepcopy(pages)
    while len(staged)<count:
        candidates=[]
        for j,p in enumerate(staged[1:],1):
            pieces=sentences('\n'.join(p['body']))
            if len(p['assets'])>=2 or len(pieces)>=2:
                candidates.append((len(p['assets'])*80+len(''.join(pieces)),j,pieces))
        if not candidates:return []
        _,i,pieces=max(candidates)
        first=staged[i]
        last=deepcopy(first)
        if len(first['assets'])>=2:
            first['assets'],last['assets']=first['assets'][:-1],first['assets'][-1:]
        else:
            last['assets']=[]
        if len(pieces)>1:
            left=(len(pieces)+1)//2
            first['body'],last['body']=pieces[:left],pieces[left:]
        elif not last['assets']:return []
        zh=bool(re.search('[\u3400-\u9fff]',first['title']))
        last['title']+=('（续）' if zh else ' (continued)')
        last['notes']=' '.join(last['body']) or last['title']
        last['change']='源页拆分，沿用原文和来源，需检查讲稿衔接。'
        staged.insert(i+1,last)
    return [[v] for v in staged]

def choose_text(items,box,pt,must):
    """Keep whole source sentences; move detail, never truncated fragments, to notes."""
    if not box or not items:return items,[]
    width,height=box[2:]
    def fit(words):
        return fits(words,width*.97,height,pt,False)
    if fit(items):return items,[]
    flat=unique(s for para in items for s in sentences(para))
    def compact(which):
        rows=[]
        for para in items:
            sep='' if re.search('[\u3400-\u9fff]',para) else ' '
            row=sep.join(s for s in sentences(para) if s in which)
            if row:rows.append(row)
        return rows
    pt=max(17,pt-1)
    def priority(i):
        s=flat[i]
        return (8*bool(LIMIT.search(s))+4*bool(NUMBER.search(s))+3*bool(FIG.search(s))+2*(i==0)+2*bool(re.search('表示|定义|表示为|means|defined',s,re.I))+
                12*any(term in s for term in must)-.001*len(s))
    kept=set()
    for i in sorted(range(len(flat)),key=priority,reverse=True):
        test=[v for j,v in enumerate(flat) if j in kept or j==i]
        if fit(compact(test)):kept.add(i)
    if not kept:return items,[]
    return compact([v for j,v in enumerate(flat) if j in kept]),[v for j,v in enumerate(flat) if j not in kept]

def combine(group,template,book,case,last):
    origin=[p['from'] for p in group]
    joined=len(group)>1
    page=deepcopy(group[0])
    page['source_pages']=origin
    assets=[]
    refs=[]
    for p in group:
        assets.extend(dict(a,**{'from':a.get('from',p['from'])}) for a in p['assets'])
        ids={a.get('id') for a in p['assets']}
        refs.extend(r for r in p['refs'] if r.get('object_id') is None or r['object_id'] in ids)
    page.update(assets=assets,refs=refs)
    leads=[dict(q,source_page=p['from']) for p in group for q in p.get('search_leads',[])]
    if leads:page['search_leads']=leads
    if joined:page['role']='figure' if assets else 'body'
    text=[v for p in group for v in p['body'] if v.strip()]
    titles=unique(p['title'] for p in group)
    if joined:
        ids=unique(v for title in titles[1:] for v in FIG.findall(title) if v not in page['title'])
        if case.get('verbatim'):page['title']=' / '.join(titles)
        elif ids:
            first=FIG.match(page['title'])
            sep='、' if re.search('[\u3400-\u9fff]',page['title']) else ', '
            page['title']=((first.group()+sep+sep.join(ids)+'  '+page['title'][first.end():].strip()) if first else
                           (page['title']+' ('+sep.join(ids)+')'))
    layout=choose_layout(template,page['role'],types(page,book),text,page['title'],last)
    page['layout']=layout['no']
    slots=[x for x in layout['slots'] if x['box']]
    available=body_slots(slots)
    page['change']='合并原稿 '+', '.join(map(str,origin))+' 页，保留原生对象与来源。' if joined else page.get('change','迁移原页。')
    archive=[]
    if joined:archive.extend(titles)
    limitation=unique(s for p in group for s in sentences('\n'.join(lines(p['body'])+[p['notes']])) if LIMIT.search(s))
    page['limits']=limitation
    panes=distribute(text,available)
    columns_fit=(len(panes)>1 and not assets and all(fits(lines(v),*s['box'][2:],17,False) for s,v in panes))
    if available and not columns_fit and page['role']!='cover' and not case.get('verbatim') and (joined or case.get('allow_condense')):
        slot=available[0];box=list(slot['box'])
        if assets and not any(x['type'] in ('chart','tbl','pic') for x in slots) and len(available)==1:
            box[2]*=.36
        keep=case.get('keep_visible',[])
        if not isinstance(keep,list):keep=[keep]
        keep=[str(v) for v in keep if v]
        text,moved=choose_text(text,box,max(17,min(22,slot.get('pt') or 21)),keep)
        if moved:
            archive.extend(moved)
            page['change']+='超出正文槽的完整原句移入备注。'
    page['body']=text
    notes=unique(p['notes'] for p in group)
    page['notes']='\n'.join(notes)
    detail=[s for s in unique(archive) if not any(s in v for v in notes)]
    if detail:
        label='补充材料' if re.search('[\u3400-\u9fff]',page['title']) else 'Speaker reference'
        page['notes']+='\n\n'+label+'\n'+'\n'.join(detail)
    page['moved_to_notes']=len(detail)
    return page

def adapt(plan,case,decks):
    if plan.get('starter') not in decks or plan.get('template') not in decks:return False
    book=decks[plan['starter']]
    template=decks[plan['template']]
    count=plan['slide_count']
    pages=plan['pages']
    if count<=0 or count>150 or not pages:return False
    groups=assign_groups(pages,count,template,book) if count<=len(pages) else expand(pages,count)
    if not groups:
        plan.setdefault('draft_checks',[]).append('No safe paragraph boundary for the requested expansion. Supply reviewed page content.')
        return False
    merged=[combine(g,template,book,case,k==len(groups)) for k,g in enumerate(groups,1)]
    seen='\n'.join(v['title']+' '+' '.join(v['body']) for v in merged)
    must=case.get('keep_visible') or []
    for literal in (must if isinstance(must,list) else [must]):
        if isinstance(literal,str) and literal not in seen:
            plan.setdefault('draft_checks',[]).append('Check required visible text '+literal[:100])
    weights=[.5 if v['role']=='cover' else 1+min(2,len(v['notes'])/120)+.5*len(v['assets']) for v in merged]
    seconds=timeline(case,count,plan['duration_seconds'],weights)
    if not plan['duration_seconds'] and all(seconds):plan['duration_seconds']=sum(seconds)
    elapsed=0
    for v,sec in zip(merged,seconds):
        v.update(seconds=sec,start_seconds=elapsed,end_seconds=elapsed+sec)
        elapsed+=sec
    plan['pages']=merged
    return True
