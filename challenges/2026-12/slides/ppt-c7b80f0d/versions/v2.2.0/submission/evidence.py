"""Index source rows and caption-linked exhibits. Never infer numbers from a plot."""
import csv, math, re
from pathlib import Path

CAPTION=re.compile(r'^\s*(Table|Tab\.?|Figure|Fig\.?|表|图)\s*(S?\d+[a-z]?)(?:[.、:：\s]|$)',re.I)
def caption(text):
    m=CAPTION.match(text)
    if not m: return None
    if re.match(r'\((?:left|middle|right|top|bottom|[a-f])\)\s+[A-Za-z]',text[m.end():].strip(),re.I): return None
    if re.match(r'(shows?|compares?|lists?|presents?|summari[sz]es?|provides?|illustrates?|reports?|depicts?|describes?)\b',text[m.end():].strip(),re.I): return None
    return ('T' if m[1].lower().startswith('t') or m[1]=='表' else 'F')+m[2].upper()

def page_rows(page):
    # Reconstruct baselines *inside* PDF text blocks. Sorting all words by y
    # across the page joins measurements from unrelated columns.
    for b,block in enumerate(page.get_text('dict',flags=0)['blocks']):
        rows=[]
        for line in block.get('lines',[]):
            text=''.join(s['text'] for s in line['spans']).strip()
            if not text: continue
            x,y,u,v=line['bbox']
            if abs(line['dir'][1])>.1: continue
            if rows and abs(rows[-1][0]-v)<1.5:
                rows[-1][1].append((x,y,u,v,text))
            else: rows.append((v,[(x,y,u,v,text)]))
        for _,row in rows:
            row.sort()
            rect=[round(z,2) for z in (row[0][0],min(i[1] for i in row),max(i[2] for i in row),max(i[3] for i in row))]
            yield ' '.join(i[4] for i in row),rect,b,row

def pdf_grid(rows):
    if not rows: return
    n=len(rows[0])
    if not 2<=n<=9: return
    head=[x[4] for x in rows[0]]
    centres=[(x[0]+x[2])/2 for x in rows[0]]
    pos=1
    if pos<len(rows) and not any(re.search(r'\d',v[4]) for v in rows[pos]) and len(rows[pos])>=2:
        seen=set()
        for x,y,u,v,text in rows[pos]:
            col=min(range(n),key=lambda i:abs((x+u)/2-centres[i]))
            if col in seen: return
            seen.add(col)
            head[col]+=' '+text
        pos+=1
    cells=[head]+[[c[4] for c in row] for row in rows[pos:]]
    if len(cells)>1 and all(len(r)==n for r in cells) and any(re.search(r'\d',v) for v in cells[1]):
        return cells

def table_cells(cells):
    """Recognise a blank upper left corner or an explicit middle subheader."""
    n=len(cells[0])
    if n>1 and len(cells)>1 and all(len(r)==n+1 for r in cells[1:]):
        a,b=cells[:2]
        if all(abs((u[0]+u[2]-v[0]-v[2])/2)<12 for u,v in zip(a,b[1:])):
            return [['']+[x[4] for x in a]]+[[x[4] for x in r] for r in cells[1:]]
    if n==2 and len(cells)>=4:
        split=next((i for i,r in enumerate(cells) if len(r)>n),None)
        if split and split>1 and len(cells[split])==4 and all(len(r)==4 for r in cells[split:]):
            extra=cells[split-1]
            if len(extra)==2 and all(len(r)==2 for r in cells[:split]) and all('#' in c[4] for c in extra):
                if all(abs((x[0]+x[2]-v[0]-v[2])/2)<10 for x,v in zip(extra,cells[split][1:3])):
                    # Blank entries in the earlier section are intentionally missing.
                    head=[cells[0][0][4],extra[0][4],extra[1][4],cells[0][1][4]]
                    return [head]+[[r[0][4],'','',r[1][4]] for r in cells[1:split-1]]+[[c[4] for c in r] for r in cells[split:]]
    return pdf_grid(cells)

def match_tables(rows,items):
    """Solve adjacent caption ownership before offering any automatic insert."""
    choices={}
    for i,item in enumerate(items):
        if not item['label'].startswith('T'): continue
        first,last=item['first']-1,item['last']-1
        left,_,right,_=rows[first][1]
        for direction in (-1,1):
            near=first if direction<0 else last
            j=near+direction
            indices=[]
            while 0<=j<len(rows):
                text,r,_,cells=rows[j]
                prev=rows[near][1]
                distance=(prev[1]-r[3]) if direction<0 else (r[1]-prev[3])
                if not -2<=distance<=19 or len(cells)<2 or caption(text): break
                if min(right,r[2])<=max(left,r[0]): break
                indices.append(j)
                near=j
                j+=direction
            if len(indices)<2: continue
            start,end=min(indices),max(indices)
            if direction>0 and end+2<len(rows):
                # A paragraph followed by further aligned cells within the
                # band can indicate a wrapped or merged cell.
                gap,following=rows[end+1:end+3]
                if (gap[2]==following[2] and following[1][1]-rows[end][1][3]<18
                        and len(following[3])>1 and min(right,following[1][2])>max(left,following[1][0])
                        and not caption(gap[0])): continue
            choices.setdefault(i,set()).add((start,end))
    # Remove every unambiguous match before resolving the next one. A grid
    # between two captions with no independent anchor remains cite-only.
    while choices:
        unique={}
        for i,options in choices.items():
            if len(options)==1: unique.setdefault(next(iter(options)),[]).append(i)
        resolved=[(bounds,candidates[0]) for bounds,candidates in unique.items() if len(candidates)==1]
        if not resolved: break
        for (a,b),idx in resolved:
            item=items[idx]
            selected=table_cells([r[3] for r in rows[a:b+1]])
            item['position']='below' if item['first']>b+1 else 'above'
            item['grid_lines']=[a+1,b+1]
            if selected:
                item.update(table=selected,first=min(item['first'],a+1),last=max(item['last'],b+1))
            else: item['review']='irregular cells'
            del choices[idx]
        for options in choices.values(): options.difference_update(x[0] for x in resolved)
    for i in choices: items[i]['review']='uncertain table ownership'

def vector_figure(page,rect,clusters):
    """Only a single isolated vector drawing with its internal labels."""
    x,y,u,v=rect
    group=[r for r in clusters if -1<=y-r.y1<=16 and r.width>45 and r.height>42
            and min(u,r.x1)-max(x,r.x0)>.6*min(u-x,r.width)]
    if len(group)!=1: return
    g=group[0]
    if g.width>page.rect.width*.75 or g.height>page.rect.height*.42: return
    if abs(g.x0+g.x1-x-u)>.3*(u-x): return
    # Require space around the whole drawing. Captions are outside the crop.
    left,right=min(g.x0,x),max(g.x1,u)
    labels=[w for w in page.get_text('words') if w[3]<y and w[1]>g.y0-12 and w[2]>left and w[0]<right]
    if len(labels)<2 or len(labels)>50: return
    a=max(0,min(g.x0,*[w[0] for w in labels])-3)
    b=max(0,min(g.y0,*[w[1] for w in labels])-3)
    c=min(page.rect.width,max(g.x1,*[w[2] for w in labels])+3)
    d=min(y-.3,max(g.y1,*[w[3] for w in labels])+1)
    if c-a<60 or d-b<45: return
    for other in clusters:
        if other==g: continue
        if min(d,other.y1)>max(b,other.y0) and min(c,other.x1)>max(a,other.x0): return
    return [round(t,2) for t in (a,b,c,d)]

def pdf_pages(pdf):
    pages=[]; meta=[]; items=[]
    for pn,p in enumerate(pdf,1):
        rows=list(page_rows(p))
        image_groups=None
        here=[]
        images=[im['bbox'] for im in p.get_image_info() if im['width']>75 and im['height']>55]
        pages.append('\n'.join(r[0] for r in rows))
        meta.append([r[1] for r in rows])
        for j,(text,rect,b,_) in enumerate(rows):
            key=caption(text)
            if not key: continue
            x,y,u,v=rect
            k=j
            while k+1<len(rows) and rows[k+1][2]==b and len(rows[k+1][3])==1 and k<j+4:
                k+=1
            title=' '.join(r[0] for r in rows[j:k+1])
            item=dict(label=key,page=pn,first=j+1,last=k+1,caption=title[:170])
            if key[0]=='F':
                hits=[a for a in images if 0<=y-a[3]<=30 and min(u,a[2])-max(x,a[0])>.4*min(u-x,a[2]-a[0])]
                if len(hits)==1:
                    image=hits[0]
                    group=[i for i in images if i!=image and min(i[3],image[3])-max(i[1],image[1])>20 and min(u,i[2])-max(x,i[0])>10]
                    if not group:
                        item['crop']=[max(0,image[0]),max(0,image[1]),min(p.rect.width,image[2]),min(p.rect.height,image[3])]
                elif not hits and hasattr(p,'cluster_drawings'):
                    if image_groups is None:
                        try: image_groups=p.cluster_drawings()
                        except Exception: image_groups=[]
                    crop=vector_figure(p,rect,image_groups)
                    if crop: item.update(crop=crop,vector=True)
            here.append(item)
        match_tables(rows,here)
        items.extend(here)
    return pages,meta,items

def text_exhibits(rec):
    rows=rec['lines']
    if rec['file'].lower().endswith(('.csv','.tsv')):
        delimiter=',' if rec['file'].lower().endswith('.csv') else '\t'
        cells=list(csv.reader([r[2] for r in rows],delimiter=delimiter))
        if len(cells)>1 and len(cells[0])>=2 and all(len(c)==len(cells[0]) for c in cells):
            yield dict(label='DATA',caption=Path(rec['file']).name,start=1,end=len(rows),table=cells,page=1)
        return
    for i,(page,line,text) in enumerate(rows):
        name=caption(text.lstrip('#* '))
        if not name: continue
        item=dict(label=name,caption=text[:140],start=i+1,end=i+1,page=page)
        if name.startswith('T'):
            matrix=[]
            for j in range(i+1,len(rows)):
                cell=rows[j][2]
                if rows[j][0]!=page or '|' not in cell: break
                row=[v.strip() for v in cell.strip('|').split('|')]
                if all(re.fullmatch(':?-+:?',v) for v in row): continue
                matrix.append(row)
                item['end']=j+1
            if len(matrix)>=2 and all(len(r)==len(matrix[0]) for r in matrix):
                item['table']=matrix
        yield item

def atlas(key,rec,meta,items):
    if meta:
        pos={}
        boxes=[]
        for n,(pn,ln,txt) in enumerate(rec['lines'],1):
            pos[pn,ln]=n
            boxes.append(meta[pn-1][ln-1])
        rec['boxes']=boxes
        for x in items:
            x['start']=pos.get((x['page'],x['first']))
            x['end']=pos.get((x['page'],x['last']))
    else: items=list(text_exhibits(rec))
    found={}
    for x in items:
        if not x.get('start') or not x.get('end'): continue
        name=key+x['label']
        if name in found:
            # Identical labels must not silently pick a different panel.
            if ('table' in x or 'crop' in x) and not ('table' in found[name] or 'crop' in found[name]):
                pass
            else:
                if 'table' in x or 'crop' in x: found[name]['ambiguous']=True
                continue
        x['ref']=key+':'+str(x['start'])+'-'+str(x['end'])
        found[name]=x
    return found

def describe(docs):
    lines=[]
    for key,doc in docs.items():
        for name,e in doc.get('exhibits',{}).items():
            mode='cite only'
            if not e.get('ambiguous'):
                if 'crop' in e: mode='image'
                elif 'table' in e: mode=f"table {len(e['table'])}x{len(e['table'][0])}"
            explanation=e.get('review','')
            if e.get('position'): explanation+=' caption '+e['position']
            if e.get('vector'): explanation+=' vector crop, check boundaries'
            lines.append(f"{name} {mode} {e['ref']} p{e['page']} {e['caption'][:95]} {explanation}".rstrip())
        if doc.get('pages',0)>1:
            spans={}
            for i,(p,_,_) in enumerate(doc['lines'],1):
                spans.setdefault(p,[i,i])[1]=i
            lines.append(key+' '+', '.join(f'p{p}={a}-{b}' for p,(a,b) in list(spans.items())[:45]))
    return '\n'.join(lines)

def reading_guide(docs):
    """Navigation prompts only. Preserve accurate record numbers and nearby context."""
    anchors=[
        ('Problem and method',r'\b(we (propose|present|introduce|study|investigate)|method(s|ology)?\b|experiment(al)? setup|our approach)\b|研究问题|方法|研究对象|实验设置'),
        ('Comparisons',r'\b(compared (to|with)|baseline|average(d)? over|speedup|confidence interval|relative to)\b|对照|相比|平均|置信区间'),
        ('Exceptions and limits',r'\b(slower|worse|limitations?|no (change|benefit)|not (significant|transfer\w*|tested)|unable to|untested|future work|cannot)\b|局限|未能|不能|无法|例外|未测|不足|未检验')]
    lines=[]
    for key,doc in docs.items():
        records=doc['lines']
        if len(records)<24: continue
        lines.append(key+' '+doc['file'])
        for heading,pattern in anchors:
            hits=[]
            for i,(pg,_,text) in enumerate(records):
                if re.search(pattern,text,re.I) and (not hits or hits[-1]+2<i):
                    hits.append(i)
            if not hits: continue
            lines.append(heading)
            # Spread pointers across the main text and late supplements.
            positions=sorted({round(i*(len(hits)-1)/min(5,max(1,len(hits)-1))) for i in range(min(6,len(hits)))})
            for j in positions:
                i=hits[j]
                pg,_,text=records[i]
                end=i
                while end+1<len(records) and end<i+3 and records[end+1][0]==pg:
                    if end>i and records[end][2][-1:] in '.!?。！？': break
                    if 'boxes' in doc:
                        a,b=doc['boxes'][end:end+2]
                        if b[1]<a[1] or b[1]-a[3]>17 or min(a[2],b[2])<=max(a[0],b[0]): break
                    end+=1
                line=' '.join(r[2] for r in records[i:end+1])
                lines.append(f'{key}:{i+1}-{end+1} p{pg} '+line[:360]+('…' if len(line)>360 else ''))
    return '\n'.join(lines)

def source_anchor(doc,a,b):
    if 'boxes' not in doc: return {}
    positions={}
    for (page,_,_),rect in zip(doc['lines'][a-1:b],doc['boxes'][a-1:b]):
        r=positions.setdefault(page,rect.copy())
        r[:]=[min(r[0],rect[0]),min(r[1],rect[1]),max(r[2],rect[2]),max(r[3],rect[3])]
    return {'pdf_rects_pt':positions}

def prep(plan,case,docs):
    plan={'slides':plan} if isinstance(plan,list) else plan
    ex={name:(d,x) for d in docs.values() for name,x in d.get('exhibits',{}).items()}
    slides=plan['slides']
    for idx,s in enumerate(slides):
        if isinstance(s,list):
            if len(s) not in (4,5): raise ValueError('Expected [title, refs, body, notes, optional overrides]')
            slides[idx]=s=dict(title=s[0],refs=s[1],body=s[2],notes=s[3],**(s[4] if len(s)==5 else {}))
        refs=s.get('refs',[])
        if isinstance(refs,str): refs=re.split(r'[\s,，]+',refs.strip())
        if len(docs)==1:
            key=next(iter(docs))
            refs=[key+':'+r if re.fullmatch(r'\d+(-\d+)?',r) else key+r if re.fullmatch(r'(?:T|F)S?\d+[A-Z]?|DATA',r) else r for r in refs]
        used=[]; labels=[]
        for r in refs:
            if r in ex:
                d,e=ex[r]
                if e.get('ambiguous'): raise ValueError('Ambiguous caption: '+r)
                if 'table' not in e and 'crop' not in e:
                    raise ValueError('No verified auto-exhibit '+r+'; use '+e['ref']+' and supply verified rows or crop')
                if s.get('figure') or s.get('table'):
                    raise ValueError('One exhibit per slide; cite other evidence with line ranges.')
                if 'table' in e:
                    matrix=e['table']
                    selected=s.get('rows')
                    if selected is not None:
                        if (not isinstance(selected,list) or not selected or any(type(i)!=int or i<1 or i>=len(matrix) for i in selected)
                                or sorted(set(selected))!=selected):
                            raise ValueError('rows must be unique ascending source row indices, starting at 1')
                        s['table']=[matrix[0]]+[matrix[j] for j in selected]
                    else: s['table']=matrix
                else:
                    s['figure']=dict(file=d['file'],page=e['page'],crop=e['crop'],alt=e['caption'])
                s['exhibit']=dict(id=r,caption=e['caption'],ref=e['ref'])
                if 'table' in e:
                    row_ids=s.get('rows',list(range(1,len(e['table']))))
                    s['exhibit'].update(source_rows=row_ids,total_rows=len(e['table'])-1)
                    if 'position' in e: s['exhibit']['caption_position']=e['position']
                    if s.get('row_header'):
                        if str(s['table'][0][0]).strip(): raise ValueError('Only fill a blank row header')
                        s['table']=[[s['row_header'],*s['table'][0][1:]],*s['table'][1:]]
                        s['exhibit']['added_row_header']=s['row_header']
                used.append(e['ref'])
                # Include a contiguous, explicitly labelled method/conditions paragraph
                # in text reports. Do not join columns of an unrelated PDF panel.
                before=e['start']-1
                if before>=1 and not d.get('boxes') and 'table' in e:
                    pg,_,line=d['lines'][before-1]
                    if pg==e['page'] and re.match(r'^(?:#+\s*)?(?:methods?|conditions?|protocol|方法|实验条件|测量条件)[.。:：\s]',line,re.I):
                        context=e['ref'].split(':')[0]+':'+str(before)
                        if not any(re.fullmatch(r'D\d+:\d+(?:-\d+)?',a) and a.split(':')[0]==context.split(':')[0]
                                and int(a.split(':')[1].split('-')[0])<=before<=int(a.split(':')[1].split('-')[-1]) for a in refs):
                            used.append(context)
                            s['exhibit']['context_ref']=context
            else: used.append(r)
        s['refs']=list(dict.fromkeys(used))
        if not s.get('cite'):
            credits={}
            for ref in s['refs']:
                m=re.fullmatch(r'(D\d+):(\d+)(?:-(\d+))?',ref)
                if not m or m[1] not in docs: continue
                d=docs[m[1]]
                start,end=int(m[2]),int(m[3] or m[2])
                if not 1<=start<=end<=len(d['lines']): continue
                a,b=d['lines'][start-1],d['lines'][end-1]
                source=plan.get('paper') if len(docs)==1 else None
                name=source or Path(d['file']).stem[:27]
                prefix,lo,hi=('p.',a[0],b[0]) if d['file'].lower().endswith('.pdf') else ('L',a[1],b[1])
                credits.setdefault((name,prefix),[]).append((lo,hi))
            for (name,prefix),numbers in credits.items():
                spans=[]
                for lo,hi in sorted(numbers):
                    if spans and lo<=spans[-1][1]+1: spans[-1][1]=max(hi,spans[-1][1])
                    else: spans.append([lo,hi])
                labels.append(name+' '+', '.join(prefix+str(lo)+('–'+str(hi) if hi!=lo else '') for lo,hi in spans))
            if s.get('exhibit'):
                marker=s['exhibit']['id']
                _,e=ex[marker]
                key=e['label']
                if key!='DATA':
                    cn=bool(re.search(r'[\u4e00-\u9fff]',s['title']))
                    kind=({'T':'表 ','F':'图 '} if cn else {'T':'Table ','F':'Figure '})[key[0]]
                    labels.append(kind+key[1:])
                if 'table' in e and s.get('rows') and len(s['rows'])<len(e['table'])-1:
                    labels.append('节选' if re.search(r'[\u4e00-\u9fff]',s['title']) else 'selected rows')
            s['cite']='   '.join(dict.fromkeys(labels))
            s['auto_cite']=True
        s.setdefault('role','opening' if idx==0 else 'interpretation' if idx==len(slides)-1 else 'evidence' if s.get('table') or s.get('figure') else 'argument')
    constraints=case.get('constraints',{})
    if not isinstance(constraints,dict): constraints={}
    for k in ['audience','duration_seconds','max_seconds','slide_count','max_slides']:
        if k in case and case[k] is not None: plan[k]=case[k]
        elif k in constraints and k not in plan: plan[k]=constraints[k]
    if 'duration_seconds' not in plan and ('duration_minutes' in case or 'duration_minutes' in constraints):
        plan['duration_seconds']=round(float(case.get('duration_minutes',constraints.get('duration_minutes')))*60)
    for p in slides:
        text=p['notes']
        reading=min(26,4+2*(len(p['table'])-1)) if 'table' in p else 7 if 'figure' in p else 2
        spoken=len(re.findall(r'[\u4e00-\u9fff]',text))/3.4+len(re.findall(r'[A-Za-z0-9]+',text))/2
        p['pace_estimate']=round(spoken+reading,1)
    missing=[p for p in slides if 'seconds' not in p]
    if missing:
        weights=[p['pace_estimate'] for p in missing]
        budget=plan.get('duration_seconds') or plan.get('max_seconds')
        target=int(budget)-sum(p.get('seconds',0) for p in slides) if budget else round(sum(weights))
        if target<len(weights): raise ValueError('Insufficient time for remaining pages')
        shares=[(target-len(weights))*n/sum(weights) for n in weights]
        alloc=[math.floor(n)+1 for n in shares]
        for i in sorted(range(len(alloc)),key=lambda i:shares[i]%1,reverse=True)[:target-sum(alloc)]: alloc[i]+=1
        for p,t in zip(missing,alloc): p['seconds']=t
    return plan
