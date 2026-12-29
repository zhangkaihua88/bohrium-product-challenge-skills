"""Repair reading flow at column and page boundaries. Preserve every original locator."""
import re
ABSTRACT=re.compile(r'^(?:abstract|summary|摘要|内容摘要)\s*[.:：]?\s*$',re.I)


def fragments(doc):
    """Keep loose table labels adjacent to an incomplete grid rather than in running prose."""
    for page in doc['pages']:
        lookup={l['id']:l for l in page['lines']}
        for table in doc['tables']:
            if table['page']!=page['page']:continue
            caption=lookup.get(table.get('caption_candidate'))
            if not caption:continue
            x,y,u,v=table['bbox']
            a,b,c,d=caption['bbox']
            if not 0<=b-v<50:continue
            # A narrowly cropped grid surrounded by several short lines at the
            # same baselines is evidence of a partial table, not a paragraph.
            left=max(a,x-90)
            right=min(c,u+90)
            loose=[l for l in page['lines'] if l['role'] in ('body','heading','formula_candidate')
                   and y-34<=l['bbox'][1]<b and left-4<=(l['bbox'][0]+l['bbox'][2])/2<=right+4
                   and len(l['text'])<34 and l['font_size']<=caption['font_size']*1.12]
            if len(loose)<6 or sum(y<l['bbox'][1]<v for l in loose)<3:continue
            loose.sort(key=lambda l:(round(l['bbox'][1]/3),l['bbox'][0]))
            table['unplaced_labels']=[dict(id=l['id'],text=l['text'],bbox=l['bbox']) for l in loose]
            table['needs_review']=True
            for line in loose:line['role']='table_fragment'
            page['warnings'].append(f"{table['id']}: check {len(loose)} nearby labels not assigned to cells.")


def continue_text(previous,current):
    a,b=previous['text'].rstrip(),current['text'].lstrip()
    if not a or not b or current.get('lead_in') or re.search(r'[.!?。？！:：;；][\]”")]*$',a):
        return None
    if not (b[0].islower() or re.match(r'^(?:[,，、)\]]|\[\d+\])',b) or a.endswith(('‐','‑','-'))
            or re.search(r'\b\d+-[a-z]+\Z',a) or
            re.search(r'\b(?:a|an|in|with|from|to|and|of|the|when|only|that|is|not|by)$',a,re.I)):
        return None
    if len(a)<12 or len(b)<4:return None
    return a+('' if a.endswith(('-','‐','‑')) or b[0] in ',，、)]' else ' ')+b


def repair(doc):
    """Keep source lines in place. Join only incomplete body sentences across breaks."""
    index={l['id']:l for pg in doc['pages'] for l in pg['lines']}
    output=[]
    last=None
    joins=[]
    interrupted=False
    for item in doc['paragraphs']:
        role=item['role']
        if role!='body':
            if role in ('table','table_caption','figure_caption','footnote_candidate'):
                interrupted=True
            else:
                last=None
            output.append(item)
            continue
        a=index.get(last['source_lines'][-1]) if last else None
        b=index.get(item['source_lines'][0])
        if a and b and a['page']<=b['page']<=a['page']+1:
            changed_page=a['page']!=b['page']
            changed_column=a.get('column')!=b.get('column') and a['bbox'][1]>b['bbox'][1]
            if (changed_page or changed_column or interrupted) and min(a['font_size'],b['font_size'])>=.78*max(a['font_size'],b['font_size']):
                joined=continue_text(last,item)
                if joined is not None:
                    note=dict(from_line=a['id'],to_line=b['id'],pages=[a['page'],b['page']],
                              kind='page' if changed_page else 'column' if changed_column else 'interruption')
                    joins.append(note)
                    last.setdefault('locations',[dict(page=last['page'],bbox=last['bbox'],id=last['id'])])
                    last['locations'].append(dict(page=item['page'],bbox=item['bbox'],id=item['id']))
                    if last['text'].endswith('-') and item['text'][:1].islower():
                        left=re.search(r'[a-z]{2,}-$',last['text'])
                        right=re.match(r'[a-z]{2,}',item['text'])
                        if left and right:
                            word=left[0][:-1]+right[0]
                            if any(re.search(r'\b'+word+r'\b',l['text'],re.I) for l in index.values()):
                                joined=last['text'][:-1]+item['text']
                                doc['joined_hyphens'].append(dict(word=word,second_line=b['id']))
                    last['text']=joined
                    last['source_lines'].extend(item['source_lines'])
                    interrupted=False
                    continue
        output.append(item)
        last=item
        interrupted=False
    doc['paragraphs']=output
    doc['continuations']=joins
    status=False
    parts=[]
    for p in output:
        if p['role']=='heading':
            status=bool(ABSTRACT.match(p['text'].strip()))
        elif status and p['role']=='body':parts.append(p['text'])
    doc['abstract']=' '.join(parts)
