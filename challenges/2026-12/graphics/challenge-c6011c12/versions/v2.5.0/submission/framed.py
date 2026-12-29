"""Associate node labels by actual shape, never by XML order or the old color."""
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


def inside(shape,point):
    x,y,w,h=shape['box']
    u,v=point
    if not (x<=u<=x+w and y<=v<=y+h):
        return False
    if shape['kind'] in ('circle','ellipse'):
        return (2*(u-x)/w-1)**2+(2*(v-y)/h-1)**2 <= 1.000001
    if shape['kind']=='polygon':
        pts=shape['vertices']
        return sum(1 for (a,b),(c,d) in zip(pts,pts[1:]+pts[:1]) if
                   (b>v)!=(d>v) and u<a+(v-b)*(c-a)/(d-b))%2==1
    return True


def fits(shape,slot,pad=0):
    x,y,w,h=slot
    return all(inside(shape,(u,v)) for u in (x-pad,x+w+pad) for v in (y-pad,y+h+pad))


def legend_group(n):
    return tag(n)=='g' and (n.get('data-role')=='legend' or n.get('id')=='legend' or
                           {'legend','legend-item'} & set(n.get('class','').split()) or n.get('data-legend-for'))


def locate(root,item,plan):
    """Only consider identifiable stages. Skip protected subtrees and legend keys."""
    known=set(plan.get('assets',{})) | set(plan['native']['stages'])
    if not known and not plan['native']['series']:
        known.update(plan.get('terms',{}).values())
    plain=not known and not plan['native']['series'] and set(plan['native']['specified']) & {'fill','stroke'}
    if not known and not plain:
        return {}
    info=inspect_svg(root)
    if set(info['flags']) & {'nontrivial transform','non-pixel coordinates','text in definitions'}:
        return {}
    nodes=list(root.iter())
    slots=[]
    frames=[]
    excluded=set()
    guarded={}
    protect=set(item.get('protect',[]))
    for n in nodes:
        if n.get('id') in protect or n.get('data-protect') in ('1','true'):
            for c in n.iter():
                guarded[c]=n.get('id') or c.get('id') or 'protected layer'
        if (n.get('id') in protect or n.get('data-protect') in ('1','true') or
                n.get('data-series') or n.get('data-legend-for') or legend_group(n)):
            excluded.update(n.iter())
    for box in info['boxes']:
        el=nodes[box['element']]
        if el in excluded:
            continue
        if el.get('data-slot')=='icon' or 'placeholder' in el.get('class','').split():
            slots.append((el,box))
        elif tag(el) in ('rect','circle','ellipse','polygon'):
            frames.append((el,box))
    positions={e:i for i,e in enumerate(texts(root))}
    owners={}
    for el,b in frames:
        x,y,w,h=b['box']
        # A rectangular border around several separate cards is not itself a stage.
        nested=[q for e,q in frames if e is not el and contains(b['box'],q['box']) and
                any(q['box'][0]<=t['at'][0]<=q['box'][0]+q['box'][2] and
                    q['box'][1]<=t['at'][1]<=q['box'][1]+q['box'][3] for t in info['text'])]
        if len(nested)>1:
            continue
        marks=[t for t in info['text'] if nodes[t['element']] not in excluded and inside(b,t['at'])]
        if not marks:
            continue
        roles={canonical(v,plan) for v in [b['stage'],el.get('id'),*(t['value'] for t in marks)] if v}
        matches=roles & known
        if plain and not matches:
            names=[t['value'] for t in marks if t['value'] and t['value'][0].isalpha()]
            if len(names)==1:
                matches={b['stage'] if b['stage'] not in ('','node','stage','box') else names[0]}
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
        linked=[e for e,s in owners.items() if fits(s['frame'],b['box'])]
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
        x,y,w,h=box
        for other in info['boxes']:
            guard=guarded.get(nodes[other['element']])
            if guard and hits(box,other['box']):
                a,c,u,v=other['box']
                row.setdefault('protected_overlap',[]).append(dict(id=guard,
                    width=min(a+u,x+w)-max(x,a),height=min(c+v,y+h)-max(y,c)))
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
        for ratio in (.5,.625,.375,.75,.25,1,0):
            slot=[a+(u-d)/2,c+(v-d)*ratio,d,d]
            if fits(b,slot,2.) and not any(hits(q,slot) for q in info['blocked']):
                candidates.append((side,slot))
                break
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
