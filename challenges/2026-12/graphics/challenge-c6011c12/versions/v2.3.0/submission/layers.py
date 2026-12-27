"""Resolve frames, text and approved slots exported on independent SVG layers."""
from extract import tag, label, num, require, view
from placements import affine

CONTAINERS={'rect','ellipse','circle'}
EXCLUDE={'defs','symbol','pattern','marker','mask','clipPath','metadata','title','desc','style'}


def stage_key(raw,plan):
    """Explicit role keys take precedence over optional display-name aliases."""
    raw=plan.get('stage_aliases',{}).get(raw,raw)
    known=set(plan.get('assets',{})) | set(plan['native']['stages'])
    display=plan.get('terms',{}).get(raw,raw)
    if raw in known:
        return raw
    return display if display in known or not known else raw


def point(matrix,x,y):
    a,b,c,d,tx,ty=matrix
    return a*x+c*y+tx,b*x+d*y+ty


def local(matrix,pos):
    a,b,c,d,tx,ty=matrix
    det=a*d-b*c
    require(abs(det)>1e-12,'degenerate layer transform')
    x,y=pos[0]-tx,pos[1]-ty
    return (x*d-y*c)/det,(y*a-x*b)/det


def inside(frame,xy):
    el,m,box=frame
    x,y,w,h=box
    a,b=local(m,xy)
    if tag(el)=='rect':
        return x-.01<=a<=x+w+.01 and y-.01<=b<=y+h+.01
    return ((a-x-w/2)/(w/2))**2+((b-y-h/2)/(h/2))**2<=1.00001


def associate(root,plan,item,identity,slot_box):
    """Assign detached elements before styling. Preserve object order and parent hierarchy."""
    approved=plan.get('assets',{})
    known=set(approved)|set(plan['native']['stages'])
    explicit=item.get('slots',{})
    bindings=item.get('bind',{})
    protected=set(item.get('protect',[]))
    if not known and not explicit:
        return {},[]
    frames=[]
    txt=[]
    slots=[]
    size=view(root)
    def walk(el,chain):
        key=el.get('id')
        k=tag(el)
        if k in EXCLUDE or el.get('data-protect') in ('true','1') or key in protected:
            return
        if el is not root and (k=='svg' or el.get('data-series') or el.get('data-legend-for') or
           (k=='g' and (el.get('data-stage') or key in bindings or key in known))):
            return
        chain=(*chain,el)
        if k in CONTAINERS or k=='text':
            marker=el.get('data-slot')=='icon' or 'placeholder' in el.get('class','').split() or key in explicit
            try:
                m=affine(chain)
                if k=='text':
                    xy=point(m,num(el.get('x',0))+num(el.get('dx',0)),num(el.get('y',0))+num(el.get('dy',0)))
                    txt.append((el,xy,stage_key(label(el),plan)))
                else:
                    x,y,w,h=box=slot_box(el)
                    area=abs(m[0]*m[3]-m[1]*m[2])*w*h
                    if marker:
                        require(w>0 and h>0,'slot dimensions must be positive')
                        corners=[point(m,a,b) for a in (x,x+w) for b in (y,y+h)]
                        slots.append((el,corners))
                    elif 0<area<.80*size[2]*size[3] and el.get('data-role')!='background':
                        frames.append((el,m,box))
            except (ValueError,TypeError):
                if marker:
                    raise ValueError('cannot resolve detached slot geometry for '+str(key))
            return
        for child in list(el):
            walk(child,chain)
    walk(root,())
    if not frames and not slots:
        return {},[]
    if not slots and not approved:
        # Preserve the ordinary ungrouped frame workflow, including roles that share defaults.
        return {},[]
    links={}
    rows=[]
    owners=[]
    for frame in frames:
        el,m,box=frame
        key=el.get('id')
        given=bindings.get(key,'')
        raw=given[6:] if given.startswith('stage:') else el.get('data-stage') or key
        assigned=stage_key(raw,plan) if raw else ''
        entries=[(node,xy,role) for node,xy,role in txt if inside(frame,xy)]
        names={role for _,_,role in entries if role in known}
        if assigned not in known and not names:
            continue
        if len(names)>1 or (assigned in known and names and names!={assigned}):
            raise ValueError('conflicting layer identities in '+str(key)+'; bind the frame after checking source labels')
        role=assigned if assigned in known else next(iter(names))
        info=dict(stage=role,kind='stage',node_id=identity(el),index=len(rows)+1,
                  object_ids=[],text_ids=[],labels=[],original=[],asset=None,
                  caption_ids=[identity(t) for t,_,k in entries if k==role])
        rows.append(info)
        owners.append((frame,info))
        links[el]=info
        for node,_,_ in entries:
            require(node not in links,'ambiguous frame for text '+str(node.get('id')))
            links[node]=info
    bound=set()
    for icon,corners in slots:
        key=icon.get('id')
        target=explicit.get(key) or icon.get('data-for')
        candidates=[(f,r) for f,r in owners if (not target or r['node_id']==target)
                    and all(inside(f,p) for p in corners)]
        if not approved:
            continue
        require(len(candidates)==1,f'no unique frame around detached icon {key}; confirm names, positions or slots')
        frame,record=candidates[0]
        require(record['stage'] in approved,'missing approved asset for '+record['stage'])
        links[icon]=record
        if key in explicit:
            bound.add(key)
    require(bound==set(explicit),'unresolved explicit slot IDs: '+str(set(explicit)-bound))
    return links,rows
