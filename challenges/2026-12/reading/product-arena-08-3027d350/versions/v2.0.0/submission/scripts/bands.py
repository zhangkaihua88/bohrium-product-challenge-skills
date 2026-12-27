"""Recover table rows from horizontal separators or stable text columns.

No model guesses. A slot is supported by original line coordinates or is explicitly absent.
"""
from collections import Counter, defaultdict
from statistics import median
import re


def mid(x):
    a,b,c,d=x['bbox']
    return (a+c)/2,(b+d)/2


def around(items):
    return [fn(x['bbox'][i] for x in items) for i,fn in enumerate((min,min,max,max))]


def overlap(a,b):
    area=lambda r:max(0,r[2]-r[0])*max(0,r[3]-r[1])
    inter=[f(a[i],b[i]) for i,f in enumerate((max,max,min,min))]
    return area(inter)/max(.1,min(area(a),area(b)))


def group_rows(lines):
    rows=[]
    for item in sorted(lines,key=lambda x:mid(x)[1]):
        if not rows or mid(item)[1]-mid(rows[-1][0])[1] > .58*max(item['font_size'],rows[-1][0]['font_size']):
            rows.append([])
        rows[-1].append(item)
    for row in rows:
        row.sort(key=lambda x:x['bbox'][0])
    return rows


def distinct_row(row):
    merged=[]
    for it in row:
        left=it['bbox'][0]
        if merged and left<merged[-1]['bbox'][2]-.3:
            # Stacked signs, exponents, etc. Keep the shared slot explicit.
            merged[-1]={'bbox':around([merged[-1],it]),'parts':merged[-1]['parts']+[it]}
        else:
            merged.append({'bbox':it['bbox'],'parts':[it]})
    return merged


def estimate(rows):
    """Find recurrent x anchors; allow ragged lines, missing entries and aligned labels."""
    hist=Counter(len(r) for r in rows if 2<=len(r)<=32)
    if not hist:
        return
    cols=max(hist,key=lambda n:(min(3,hist[n])*n**.5,hist[n]))
    full=[r for r in rows if len(r)==cols]
    if len(full)<2:
        return
    anchors=[]
    for column in zip(*full):
        centers=[mid(it)[0] for it in column]
        anchors.append(median(centers))
        if min(max(abs(v-median(vals)) for v in vals) for vals in
             (centers,[it['bbox'][0] for it in column],[it['bbox'][2] for it in column]))>26:
            return
    # A wide first column may contain long left-aligned names.
    centers=[(x+y)/2 for x,y in zip(anchors,anchors[1:])]
    if not centers or min(y-x for x,y in zip(anchors,anchors[1:]))<9:
        return
    return anchors,centers


def build(lines,box,caption,rules,kind):
    rows=[distinct_row(row) for row in group_rows(lines)]
    if len(rows)<3 or len(rows)>140:
        return
    fit=estimate(rows)
    if not fit:
        return
    anchors,edges=fit
    # A vertically centered stub can fall *between* two header baselines.
    # Collapse that singleton only when the partial rules show two-level headers.
    stub=None
    if len(rows)>3 and len(rows[1])==1 and len(rows[0])>=2 and len(rows[2])==len(anchors)-1:
        one=rows[1][0]
        under=mid(rows[0][0])[1]
        over=mid(rows[2][0])[1]
        if (mid(one)[0]<edges[0] and all(mid(v)[0]>edges[0] for v in rows[0]+rows[2])
                and any(under<y<over and a>edges[0] for a,b,y in rules)):
            stub=rows.pop(1)[0]
            rows[0].insert(0,stub)
    width=box[2]-box[0]
    # Reject adjacent prose columns, inline equations and long captions.
    if not caption and (kind=='text_alignment' or len(rows)<4):
        return
    if sum(len(row)>=2 for row in rows)<len(rows)*.65:
        return
    if sum(bool(re.search(r'\d',it['text'])) for it in lines)<max(2,len(rows)//2):
        return
    if median(len(it['text']) for it in lines)>27:
        return
    if any(it['bbox'][2]-it['bbox'][0]>.86*width and len(it['text'])>40 for it in lines):
        return
    nc=len(anchors)
    grid=[[None]*nc for row in rows]
    cells=[]
    ambiguous=[]
    for ri,row in enumerate(rows,1):
        placements=defaultdict(list)
        for j,item in enumerate(row):
            x=mid(item)[0]
            col=j if len(row)==nc else sum(x>edge for edge in edges)
            placements[col].extend(item['parts'])
        for ci,parts in placements.items():
            parts.sort(key=lambda it:(round(mid(it)[1]/4),it['bbox'][0]))
            bbox=around(parts)
            anchor=f'r{ri}c{ci+1}'
            vals=[it['text'] for it in parts]
            cell=dict(anchor=anchor,row=ri,column=ci+1,colspan=1,rowspan=1,
                      bbox=bbox,text=' '.join(vals),source_lines=[it['id'] for it in parts])
            if ri==1 and ci==0 and stub is not None:
                cell['rowspan']=2
                grid[1][0]=anchor
            if len(parts)>1:
                indistinct=any(overlap(a['bbox'],b['bbox'])>.7 and a['text']!=b['text']
                    and abs(mid(a)[1]-mid(b)[1])<1.6 for k,a in enumerate(parts) for b in parts[:k])
                if indistinct:
                    cell.update(text=None,alternatives=list(dict.fromkeys(vals)))
                cell['needs_review']=True
                ambiguous.append(anchor)
            if any(x.get('glyph_review') for x in parts):
                cell['needs_review']=True
                ambiguous.append(anchor)
            cells.append(cell)
            grid[ri-1][ci]=anchor
    # A partial rule below a label is stronger evidence of a span than whitespace.
    for cell in cells:
        left,top,right,bottom=cell['bbox']
        center=(left+right)/2
        row=grid[cell['row']-1]
        home=cell['column']-1
        for a,b,y in rules:
            if not (bottom-1<=y<=bottom+7 and a<=center<=b and b-a<width*.85):
                continue
            cols=[i for i,x in enumerate(anchors) if a-3<=x<=b+3]
            if len(cols)<2 or home not in cols or any(row[i] and i!=home for i in cols):
                continue
            cell['column']=cols[0]+1
            cell['anchor']=f"r{cell['row']}c{cell['column']}"
            cell['colspan']=len(cols)
            for i in cols:
                row[i]=cell['anchor']
            break
    # Numerical readings exactly centered below a proven grouped header often
    # span the two subcolumns. Mark the inference for review, never duplicate it.
    parent_spans=[c for c in cells if c['row']==1 and c['colspan']==2]
    for parent in parent_spans:
        ci=parent['column']-1
        gap=anchors[ci+1]-anchors[ci]
        target=(anchors[ci]+anchors[ci+1])/2
        for cell in cells:
            row=grid[cell['row']-1]
            if cell['row']<=2 or cell['column']-1 not in (ci,ci+1) or cell['colspan']!=1:
                continue
            if None not in row[ci:ci+2] or abs(mid(cell)[0]-target)>.15*gap:
                continue
            label=f"r{cell['row']}c{ci+1}"
            cell.update(anchor=label,column=ci+1,colspan=2,needs_review=True)
            row[ci:ci+2]=[label,label]
            ambiguous.append(label)
    gaps=[f'r{i+1}c{j+1}' for i,row in enumerate(grid) for j,item in enumerate(row) if item is None]
    if len(gaps)>.45*len(rows)*nc:
        return
    t=dict(bbox=box,cells=cells,nrows=len(rows),ncols=nc,method=kind,grid_anchors=grid,
           inferred=True,needs_review=bool(gaps or ambiguous))
    if gaps:t['unassigned']=gaps
    if ambiguous:t['check_cells']=sorted(set(ambiguous))
    if caption:t.update(caption_candidate=caption['id'],caption=caption['text'])
    return t


def resolve(page,source,grids,aligned,pattern):
    """Prefer complete ruled geometry. Split coalesced typographic grids into real rows."""
    rules=page.pop('rules',[])
    by_id={x['id']:x for x in source}
    labels=[x for x in source if pattern.match(x['text'].strip()) and
            x['text'].lower().startswith(('tab','表'))]
    def caption(box):
        a,b,c,d=box
        choices=[]
        for line in labels:
            x,y,u,v=line['bbox']
            if min(c,u)-max(a,x)<.15*min(c-a,u-x):
                continue
            offset=min(abs(b-v),abs(d-y))
            if offset<110 and not b<mid(line)[1]<d:
                choices.append((offset,line))
        return min(choices,key=lambda p:p[0])[1] if choices else None
    bands=[]
    for x,u,y in rules:
        if u-x<65:
            continue
        found=next((r for r in bands if abs(r[0]-x)<2 and abs(r[1]-u)<2),None)
        if found:
            found[2].append(y)
        else:
            bands.append([x,u,[y]])
    # Thin stacks of boxes in network / flow diagrams can look like very tall
    # grids. Do not promote them when the sole nearby owner is a figure.
    kept=[]
    for grid in grids:
        x,y,u,v=grid['bbox']
        cap=caption(grid['bbox'])
        if cap:
            grid['caption_candidate']=cap['id']
        elif (v-y>4*(u-x) and u-x<.15*page['width'] and any(
             line['text'].casefold().startswith(('fig','图')) and pattern.match(line['text'])
             and line['bbox'][1]>v and min(u,line['bbox'][2])>max(x,line['bbox'][0]) for line in source)):
            page.setdefault('rejected_grids',[]).append(dict(bbox=grid['bbox'],reason='diagram_stack',needs_review=True))
            page['warnings'].append('Check narrow box stack near figure. Retained as source text.')
            continue
        kept.append(grid)
    grids=kept
    proposals=[]
    for x,u,levels in bands:
        if len(levels)<2:
            continue
        levels=sorted(levels)
        runs=[[levels[0]]]
        for y in levels[1:]:
            last=runs[-1][-1]
            if any(last<mid(line)[1]<y and x<=mid(line)[0]<=u for line in labels):
                runs.append([])
            runs[-1].append(y)
        for ys in runs:
            if len(ys)<2 or ys[-1]-ys[0]<22:
                continue
            box=[x-1,ys[0]-1,u+1,ys[-1]+1]
            selected=[line for line in source if x-1<=mid(line)[0]<=u+1 and ys[0]<mid(line)[1]<ys[-1]]
            if selected:
                proposals.append((selected,box,'horizontal_rules'))
    for item in aligned:
        box=item['bbox']
        selected=[by_id[k] for row in item['rows'] for k in row]
        ids={line['id'] for line in selected}
        if any(ids.intersection(line['id'] for line in other[0]) for other in proposals):
            continue
        if len(item['rows'][0])>=2 and caption(box):
            proposals.append((selected,box,'text_alignment'))
    for lines,box,kind in proposals:
        near=caption(box)
        # Vector diagrams often contain aligned labels and parallel edges. Let the
        # figure own these labels when there is no competing table caption.
        if not near and any(line['text'].lower().startswith(('fig','图')) and
                pattern.match(line['text']) and 0<=line['bbox'][1]-box[3]<152 and
                min(line['bbox'][2],box[2])>max(line['bbox'][0],box[0]) for line in source):
            continue
        if kind=='text_alignment' and any(
             overlap(t['bbox'],box)>.05 or (near and t.get('caption_candidate')==near['id']) for t in grids):
            continue
        hit=[t for t in grids if overlap(box,t['bbox'])>.65]
        table=build(lines,box,near,rules,kind)
        if not table:
            continue
        if hit and (kind=='text_alignment' or any(t['nrows']>=table['nrows'] and t['ncols']>=table['ncols']
                                or any(c.get('needs_review') for c in t['cells']) for t in hit)):
            continue
        if hit and not near:
            continue
        grids=[t for t in grids if t not in hit]+[table]
    for t in grids:
        cap=caption(t['bbox'])
        if cap:
            t.update(caption_candidate=cap['id'],caption=cap['text'])
        if t.get('needs_review'):
            page['warnings'].append(f"Check inferred grid {t['bbox']}: {len(t.get('unassigned',[]))} unassigned slots, "
                                    + f"{len(t.get('check_cells',[]))} ambiguous cells.")
    return sorted(grids,key=lambda t:(t['bbox'][1],t['bbox'][0]))
