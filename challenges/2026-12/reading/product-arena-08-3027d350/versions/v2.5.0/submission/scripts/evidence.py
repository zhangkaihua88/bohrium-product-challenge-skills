"""Bind captions, notes and equation numbers to local page evidence. No scientific guessing."""
import re
from layout import union


def join(lines):
    value=''
    for line in lines:
        part=line['text'].strip()
        if value and not value.endswith(('-','‐','‑')) and not (
               '\u3400'<=value[-1]<='\u9fff' and part and '\u3400'<=part[0]<='\u9fff'):
            value+=' '
        value+=part
    return value


def record(group,role):
    first=group[0]
    return dict(id=first['id'],page=first['page'],role=role,text=join(group),
                bbox=union(x['bbox'] for x in group),source_lines=[x['id'] for x in group])


def caption_group(line,lines):
    block=line.get('source_block')
    group=[line]
    for other in lines[lines.index(line)+1:]:
        prev=group[-1]
        a,b,c,d=prev['bbox']
        x,y,u,v=other['bbox']
        if block is not None and other.get('source_block')!=block:
            break
        if other['role'] in ('figure_caption','table_caption','table_text','page_number','footnote_candidate'):
            break
        if abs(line['font_size']-other['font_size'])>1.3 or y-b<-.4*line['font_size'] or y-d>line['font_size']*.8:
            break
        if block is None and (re.search(r'[.。!?]$',prev['text']) or abs(x-group[0]['bbox'][0])>12):
            break
        if min(c,u)<max(a,x)-24:
            break
        group.append(other)
    return group


def region(page,cap):
    """Conservative candidate figure area above the caption. Leave unlocated figures empty."""
    x,y,u,_=cap['bbox']
    w=page['width']
    vectors=page.get('vectors',[])
    left,right=max(0,x-15),min(w,u+15)
    if right-left<w*.49 and abs((left+right)/2-w/2)<w*.09:
        left,right=.12*w,.88*w
    barrier=max((l['bbox'][3] for l in page['lines'] if
             l['bbox'][3]<=y and l['bbox'][2]>left and l['bbox'][0]<right and
             len(l['text'])>36 and l['role'] not in ('table_text','figure_label')),default=0)
    boxes=[b for b in page['image_boxes'] if b[1]>=barrier-4 and b[3]<=y+4
           and min(right,b[2])-max(left,b[0])>8 and b[3]-b[1]>15]
    paths=[b for b in vectors if b[1]>=barrier and b[3]<=y+2 and b[0]>=left-10 and b[2]<=right+10]
    if len(paths)>=4 and any(b[3]-b[1]>4 for b in paths):
        boxes.extend(paths)
    if not boxes or y-max(b[3] for b in boxes)>70:
        return None,[]
    a,b,c,d=union(boxes)
    if (c-a)*(d-b)<400 or d-b<13:
        return None,[]
    labels=[l for l in page['lines'] if l['role'] in ('body','heading','formula_candidate','front_matter_candidate','footnote_candidate')
            and len(l['text'])<=35 and a-34<(l['bbox'][0]+l['bbox'][2])/2<c+34
            and max(barrier,b-23)<l['bbox'][1]<y
            and (l['bbox'][3]<y-1 or l['font_size']<.82*cap.get('size',10) and l['bbox'][3]<y+1.8)]
    a,b,c,d=union(boxes+[l['bbox'] for l in labels])
    return [max(0,a-3),max(0,b-3),min(w,c+3),min(y,d+3)],labels


def note_marker(line):
    marker=re.match(r'^\^\{(\d{1,2}|[†‡*∗])\}',line.get('display',''))
    if not marker:
        marker=re.match(r'^(\d{1,2}|[†‡*∗])(?=\D)',line['text'])
    return marker[1] if marker else None


def footnotes(page):
    byid={l['id']:l for l in page['lines']}
    flow=[byid[k] for k in page['reading_order']]
    groups=[]
    for line in flow:
        if line['role']!='footnote_candidate':
            continue
        if (not groups or note_marker(line) or groups[-1][-1]['column']!=line['column'] or
                line['bbox'][1]-groups[-1][-1]['bbox'][3]>1.6*line['font_size']):
            groups.append([])
        groups[-1].append(line)
    for group in groups:
        entry=record(group,'footnote_candidate')
        marker=note_marker(group[0])
        matches=[]
        if marker:
            for l in flow:
                if l['role']=='footnote_candidate':continue
                if any(s['kind']=='sup' and s['text'].strip()==marker for s in l.get('scripts',[])):
                    matches.append(l['id'])
        entry.update(marker=marker,reference_candidates=matches,column=group[0]['column'])
        yield entry


def equations(page):
    """A detached right-side number is not part of the next paragraph."""
    lines=page['lines']
    for label in lines:
        number=re.fullmatch(r'[(（]([A-Za-z]?\d+(?:\.\d+)?[a-z]?)[)）]',label['text'].strip())
        if not number or label['role'] not in ('body','heading','formula_candidate'):
            continue
        x,y,_,v=label['bbox']
        near=[]
        for line in lines:
            if line is label or line['role'] not in ('body','formula_candidate','heading'):
                continue
            a,b,c,d=line['bbox']
            if c>x+1 or abs(b+d-y-v)>max(13,label['font_size']*1.6):
                continue
            if line.get('column') in ('L','R') and label.get('column') in ('L','R') and line['column']!=label['column']:
                continue
            near.append(line)
        if not any(re.search(r'[=≈≠∑∫√≤≥∇∝]',x['text']) for x in near):
            continue
        near.sort(key=lambda x:(x['bbox'][0],x['bbox'][1]))
        group=near+[label]
        entry=record(group,'formula_candidate')
        entry.update(equation_number=number[1],label_id=label['id'],needs_review=True,
                     fragments=[dict(id=l['id'],text=l['text'],bbox=l['bbox']) for l in near])
        for l in group:l['role']='formula_candidate'
        yield entry


def enrich(doc):
    figures,notes,numbered,labels=[],[],[],set()
    caps={c['id']:c for c in doc['captions']}
    for page in doc['pages']:
        lines=page['lines']
        if page['page']==1:
            candidates=[l for l in lines if l['role']=='title']
            if candidates:
                main=max(candidates,key=lambda l:l['font_size'])
                for l in candidates:
                    if l['font_size']<main['font_size']*.88 or abs(l['bbox'][1]-main['bbox'][1])>3*main['font_size']:
                        l['role']='front_matter_candidate'
        for line in lines:
            caption=caps.get(line['id'])
            if not caption:continue
            continued=next((l for l in lines if l.get('source_block') is not None
                and l['source_block']==line.get('source_block') and l['bbox'][1]<line['bbox'][1]-2
                and l['role']=='body' and len(l['text'])>20),None)
            if continued and line['text'].lower().startswith(('fig.','table ')) and line['font_size']>=continued['font_size']-.3:
                line['role']='body'
                del caps[line['id']]
                continue
            group=caption_group(line,lines)
            caption.update(record(group,line['role']))
            if line['role']=='figure_caption':
                box,graphic=region(page,caption)
                caption.update(caption=caption['text'],caption_bbox=caption['bbox'],figure_bbox=box,
                               graphic_labels=[x['id'] for x in graphic])
                for item in graphic:
                    item['role']='figure_label'
                    labels.add(item['id'])
                figures.append(caption)
            for other in group[1:]:
                other['role']='caption_continuation'
        notes.extend(footnotes(page))
        numbered.extend(equations(page))
        page.pop('vectors',None)
    used={s for eq in numbered for s in eq['source_lines']}
    doc['formulas']=numbered+[f for f in doc['formulas'] if f['id'] not in used|labels]
    doc['sections']=[s for s in doc['sections'] if s['id'] not in used|labels]
    doc['figures']=figures
    doc['footnotes']=notes
    doc['captions']=list(caps.values())


def crops(doc,path,output,fitz):
    if not fitz:return
    targets=[(f,'figure_bbox') for f in doc['figures'] if f.get('figure_bbox')]
    targets.extend((f,'bbox') for f in doc['formulas'] if f.get('label_id'))
    if not targets:return
    with fitz.open(str(path)) as src:
        for item,key in targets[:60]:
            page=src[item['page']-1]
            if page.rotation:continue
            clip=fitz.Rect(item[key])+(-2,-2,2,2)
            name='regions/'+item['id']+'.png'
            target=output/name
            if output not in target.resolve().parents:
                raise ValueError('Region destination outside output.')
            target.parent.mkdir(exist_ok=True)
            page.get_pixmap(clip=clip,dpi=150,alpha=False).save(str(target))
            item['preview']=name
