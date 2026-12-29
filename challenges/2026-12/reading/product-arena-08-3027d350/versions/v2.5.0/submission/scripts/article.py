"""Native article and source-indexed paragraphs, with table geometry kept in place."""
from html import escape
import re
from references import linked_text, linkmap


def visible(line):
    return line.get('display',line['text']).strip()


def table_markdown(table,links):
    """Render inferred values with explicit ambiguity and real merged cells."""
    matrix=table['grid_anchors']
    lookup={c['anchor']:c for c in table['cells']}
    merged=any(c['rowspan']>1 or c['colspan']>1 for c in table['cells'])
    out=['<a id="'+table['id']+'"></a>\n']
    if merged:
        out.append('<table>')
    for i,row in enumerate(matrix,1):
        vals=[]
        for j,key in enumerate(row,1):
            cell=lookup.get(key)
            if not cell:
                value='—?'
            elif cell['text'] is None:
                value='[? '+' / '.join(cell.get('alternatives',[]))+']'
            else:
                value=cell.get('display',cell['text'])
                if cell.get('needs_review'):
                    value+=' [?]'
            val=linked_text(dict(id=table['id'],text=value),links).replace('\n','<br>')
            if merged:
                if cell and (i!=cell['row'] or j!=cell['column']):
                    continue
                attrs=''.join(f' {attr}="{cell[attr]}"' for attr in ('rowspan','colspan') if cell and cell[attr]>1)
                vals.append(f'<td{attrs}>{val}</td>')
            else:
                vals.append(val.replace('|','&#124;'))
        if merged:
            out.append('<tr>'+''.join(vals)+'</tr>')
        else:
            out.append('| '+' | '.join(vals)+' |')
            if i==1:
                out.append('| '+' | '.join('---' for v in vals)+' |')
    if merged:
        out.append('</table>')
    if table.get('unplaced_labels'):
        out.append('\n> Incomplete grid. Nearby text in visual order, not assigned to a particular cell.')
        out.append('> '+' · '.join(escape(item['text']) for item in table['unplaced_labels']))
    if table.get('needs_review'):
        out.append('\n> ? = unassigned or uncertain. See original PDF and cell coordinates.')
    return '\n'.join(out)


def mergeable(prior,item):
    if item.get('lead_in'):
        return False
    if prior.get('column')!=item.get('column'):
        return False
    x,y,u,v=prior['bbox']
    a,b,c,d=item['bbox']
    size=max(prior['font_size'],item['font_size'],1)
    same_block=prior.get('source_block') is not None and prior.get('source_block')==item.get('source_block')
    if abs(b-y)<.4*size and 0<=a-u<3*size and prior['role']==item['role']=='heading':
        return True
    if prior['role']!=item['role'] or prior['role'] not in ('body','reference','footnote_candidate','front_matter_candidate'):
        return False
    if not .42*size<b-y<1.85*size or abs(item['font_size']-prior['font_size'])>.16*size:
        return False
    if item['role']=='reference' and re.match(r'^\s*(?:\[\d+\]|\d+\.)',item['text']):
        return False
    return (same_block and abs(a-x)<4*size) or (abs(a-x)<size*.8 and not re.search(r'[.!?。！？:：]\s*$',prior['text']))


def compose(doc):
    tables={t['id']:t for t in doc['tables']}
    caption_tail={key for t in tables.values() for key in t.get('caption_lines',[])[1:]}
    related={e['id']:e for e in doc['captions']+doc['footnotes']+doc['references']+[f for f in doc['formulas'] if f.get('label_id')]}
    absorbed={k for e in related.values() for k in e.get('source_lines',[])[1:]}
    paragraphs=[]
    words=set(word.lower() for p in doc['pages'] for l in p['lines']
              for word in re.findall(r'[A-Za-z]{4,}',l['text']))
    doc['joined_hyphens']=[]
    for page in doc['pages']:
        items={x['id']:x for x in page['lines']}
        groups=[]
        for key in page['element_order']:
            if key in absorbed or items.get(key,{}).get('role') in ('figure_label','table_fragment'):
                continue
            if key in tables:
                groups.append({'table':key})
            elif key in related:
                groups.append({'element':key})
            elif groups and isinstance(groups[-1],list) and (key in caption_tail or mergeable(groups[-1][-1],items[key])):
                groups[-1].append(items[key])
            else:
                groups.append([items[key]])
        for group in groups:
            if isinstance(group,dict):
                if 'element' in group:
                    element=related[group['element']]
                    paragraphs.append({k:element[k] for k in ('id','role','page','bbox','text','source_lines',
                                      'preview','equation_number','marker') if k in element})
                    continue
                paragraphs.append({'role':'table','page':page['page'],'id':group['table']})
                continue
            text=''
            for line in group:
                content=visible(line)
                if line['role']=='body' and text.endswith('-') and content and content[0].islower():
                    left=re.search(r'([a-z]{2,})-$',text)
                    right=re.match(r'[a-z]{2,}',content)
                    if left and right and left[1]+right[0] in words:
                        doc['joined_hyphens'].append(dict(word=left[1]+right[0],second_line=line['id']))
                        text=text[:-1]
                        text+=content
                        continue
                if text and not text.endswith(('-','‐','‑')) and not (
                      '\u3400'<=text[-1]<='\u9fff' and content and '\u3400'<=content[0]<='\u9fff'):
                    text+=' '
                text+=content
            box=[fn(line['bbox'][i] for line in group) for i,fn in enumerate((min,min,max,max))]
            paragraphs.append(dict(id=group[0]['id'],role=group[0]['role'],page=page['page'],
                                   bbox=box,text=text,source_lines=[line['id'] for line in group]))
            if group[0].get('lead_in'):
                paragraphs[-1]['lead_in']=group[0]['lead_in']
    return paragraphs


def article(doc):
    if not doc.get('pages'):return ''
    tables={t['id']:t for t in doc['tables']}
    levels={s['id']:s['level'] for s in doc['sections']}
    title=' '.join(p['text'] for p in doc['paragraphs'] if p['role']=='title')
    lines=[f"# {escape(title or doc['file'])}"]
    author_lines=set()
    if doc.get('authors'):
        names=[]
        for author in doc['authors']:
            author_lines.update(author['source_lines'])
            markers=author.get('markers',[])
            line='**'+escape(author['name'] if markers else author['raw_name'])+'**'
            if markers:line+='<sup>'+','.join(markers)+'</sup>'
            if author.get('affiliation'):
                line+=' · '+escape(author['affiliation'])
            names.append(line)
        lines.append('  \n'.join(names))
    refs={r['id']:r for r in doc['references']}
    links=linkmap(doc)
    anchors={t['reference_id'] for c in doc['citations'] for t in c['targets']}|set(links)
    if len(doc['pages'])>1:
        lines.append('**'+escape(doc['file'])+'** · '+' · '.join(
            f'<a href="#{doc["id"]}-page-{p["page"]}">p.{p["page"]}</a>' for p in doc['pages']
            if any(x['page']==p['page'] for x in doc['paragraphs'])))
    page=None
    for para in doc['paragraphs']:
        role=para['role']
        key=para['id']
        if para['page']!=page:
            page=para['page']
            lines.append(f'<a id="{doc["id"]}-page-{page}"></a>\n\n## p. {page}')
        if role=='table':
            lines.append(table_markdown(tables[key],links))
            continue
        text=linked_text(para,links)
        if para.get('lead_in') and text.startswith(escape(para['lead_in'],quote=False)):
            lead=escape(para['lead_in'],quote=False)
            text='**'+lead+'** '+text[len(lead):].lstrip()
        if role=='title' and title:
            continue
        if role=='front_matter_candidate' and all(l in author_lines for l in para.get('source_lines',[])):
            continue
        if role in ('title','heading'):
            text='#'*min(6,2+levels.get(key,1))+' '+text
        elif role in ('table_caption','figure_caption'):
            text='**'+text+'**'
        elif role=='footnote_candidate':
            marker=para.get('marker')
            if marker and text.startswith(marker):
                text='**'+escape(marker)+'** '+text[len(marker):].lstrip()
            text='> '+text
        elif role=='reference':
            destinations=refs[key]['cited_from']
            if destinations:
                first_by_page={}
                for hit in destinations:first_by_page.setdefault(hit['page'],hit['id'])
                text+='  \n<small>↩ '+' · '.join(f'<a href="#{v}">p.{p}</a>' for p,v in first_by_page.items())+'</small>'
        elif role=='formula_candidate':
            text='    '+text
        if para.get('preview'):
            image='![p. '+str(page)+' · '+key+']('+para['preview']+')'
            if role=='figure_caption':
                text=image+'\n\n'+text
            elif role=='formula_candidate':
                text=image+'\n\n> PDF fragments · '+escape(para['text'],quote=False)
        if role in ('body','reference','heading','figure_caption','table_caption','footnote_candidate'):
            text=text.translate(str.maketrans({'ﬁ':'fi','ﬂ':'fl','ﬀ':'ff','ﬃ':'ffi','ﬄ':'ffl'}))
        if key in anchors or role=='reference':
            text=f'<a id="{key}"></a>\n\n'+text
        if para.get('locations'):
            pages=list(dict.fromkeys(str(loc['page']) for loc in para['locations']))
            if len(pages)>1:
                text+='  \n<small>pp. '+', '.join(pages)+'</small>'
        lines.append(text)
    return '\n\n'.join(lines)
