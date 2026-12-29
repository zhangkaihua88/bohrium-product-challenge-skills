"""Connect original text and rectangles to the supplied key, without requiring template IDs."""
from extract import inspect_svg, tag, texts, require
from draw import contains, hits, symbol


def canonical(value,plan):
    key=plan.get('stage_aliases',{}).get(value,value)
    choices=set(plan.get('assets',{})) | set(plan.get('native',{}).get('stages',{}))
    display=plan.get('terms',{}).get(key,key)
    if key not in plan.get('assets',{}) and display in plan.get('assets',{}):
        return display
    if key in choices or display not in choices and choices:
        return key
    return display


def locate(root,item,plan):
    """Only consider unambiguous rectangular stages. Skip all protected subtrees."""
    known=set(plan.get('assets',{})) | set(plan['native']['stages'])
    if not known:
        return {}
    info=inspect_svg(root)
    if set(info['flags']) & {'nontrivial transform','non-pixel coordinates','text in definitions'}:
        return {}
    nodes=list(root.iter())
    slots=[]
    frames=[]
    excluded=set()
    protect=set(item.get('protect',[]))
    for n in nodes:
        if (n.get('id') in protect or n.get('data-protect') in ('1','true') or
                n.get('data-series') or n.get('data-legend-for')):
            excluded.update(n.iter())
    for box in info['boxes']:
        el=nodes[box['element']]
        if el in excluded:
            continue
        if el.get('data-slot')=='icon' or 'placeholder' in el.get('class','').split():
            slots.append((el,box))
        elif tag(el)=='rect':
            frames.append((el,box))
    positions={e:i for i,e in enumerate(texts(root))}
    owners={}
    for el,b in frames:
        x,y,w,h=b['box']
        # A rectangular border around several separate cards is not itself a stage.
        inside=[q for e,q in frames if e is not el and contains(b['box'],q['box']) and
                any(q['box'][0]<=t['at'][0]<=q['box'][0]+q['box'][2] and
                    q['box'][1]<=t['at'][1]<=q['box'][1]+q['box'][3] for t in info['text'])]
        if len(inside)>1:
            continue
        marks=[t for t in info['text'] if nodes[t['element']] not in excluded and
               x<=t['at'][0]<=x+w and y<=t['at'][1]<=y+h]
        if not marks:
            continue
        roles={canonical(v,plan) for v in [b['stage'],el.get('id'),*(t['value'] for t in marks)] if v}
        matches=roles & known
        if not matches:
            continue
        require(len(matches)==1,'multiple stage identities inside '+str(b['id'])+'; check annotation or mapping')
        key=next(iter(matches))
        marks.sort(key=lambda t:(canonical(t['value'],plan)!=key,t['at'][1]))
        owners[el]=dict(stage=key,text=[positions[nodes[t['element']]] for t in marks],
                        labels=marks,frame=b,slots=[])
    index={}
    for frame,s in owners.items():
        for t in s['text']:
            require(t not in index,'overlapping stages share a label; inspect the original frames')
            index[t]=frame
    for el,b in slots:
        linked=[e for e,s in owners.items() if contains(s['frame']['box'],b['box'])]
        if not linked:
            if owners and plan.get('assets'):
                require(not any(hits(b['box'],s['frame']['box']) for s in owners.values()),
                        'icon straddles a frame boundary: '+str(b['id']))
            continue
        require(len(linked)==1,'ambiguous assignment of '+str(b['id']))
        declared=el.get('data-for')
        require(not declared or declared==linked[0].get('id'),'slot target conflicts with its position')
        owners[linked[0]]['slots'].append(el)
    for el,row in owners.items():
        box=row['frame']['box']
        row['blocked']=[b['box'] for b in info['boxes'] if nodes[b['element']] is not el
                        and hits(box,b['box']) and not contains(b['box'],box)]
    return owners


def insert(folder,root,frame,info,row,theme,plan,css):
    """Use a reserved area in a plain box. Never move a measurement or invent an icon."""
    if row.get('asset') or not info or row['stage'] not in plan.get('assets',{}):
        return
    require(not info['slots'],'unresolved existing icon slot for '+row['stage'])
    b=info['frame']
    x,y,w,h=b['box']
    sx,sy=b['axes']
    ox,oy=b['offset']
    # Keep the full slot inside the visible frame, away from labels and protected notes.
    pad=max(5.,theme['width']+3)
    top=min(t['at'][1] for t in info['labels'])-theme['size']
    bottom=max(t['at'][1] for t in info['labels'])+theme['size']*.35
    above=[x+pad,y+pad,w-2*pad,top-y-2*pad]
    below=[x+pad,bottom+pad,w-2*pad,y+h-bottom-2*pad]
    requested=theme['icon_size']
    fixed='icon_size' in plan['native']['specified']
    candidates=[]
    for side,area in [('above',above),('below',below)]:
        a,c,u,v=area
        d=min(requested,u,v)
        if d<min(16,requested) or (fixed and d<requested-.001):
            continue
        slot=[a+(u-d)/2,c+(v-d)/2,d,d]
        if any(hits(q,slot) for q in info['blocked']):
            continue
        candidates.append((side,slot))
    require(candidates,'no vacant icon area in '+row['node_id']+'; retain the original or use --flow if rearrangement is allowed')
    side,(px,py,d,_)=max(candidates,key=lambda q:q[1][2])
    local=[(px-ox)/sx,(py-oy)/sy,d/sx,d/sy]
    src=plan['assets'][row['stage']]
    parent=next(p for p in root.iter() if frame in list(p))
    occupied={n.get('id') for n in root.iter() if n.get('id')}
    sid=row['node_id']+'-art'
    while sid in occupied:
        sid+='-1'
    sha=symbol(parent,folder,src,sid,local,axes=(sx,sy),isolate=css)
    icon=parent[-1]
    parent.remove(icon)
    if frame.get('transform'):
        icon.set('transform',frame.get('transform')+' '+icon.get('transform'))
    parent.insert(list(parent).index(frame)+1,icon)
    placement=dict(asset_id=sid,asset=src,asset_box=local,sha256=sha,placement=side)
    row.update(placement,placements=[placement])
    row['object_ids'].append(sid)
