"""Native article and source-indexed paragraphs, with table geometry kept in place."""
from html import escape
import re


def visible(line):
    return line.get('display',line['text']).strip()


def table_markdown(table):
    """Render inferred values with explicit ambiguity and real merged cells."""
    matrix=table['grid_anchors']
    lookup={c['anchor']:c for c in table['cells']}
    merged=any(c['rowspan']>1 or c['colspan']>1 for c in table['cells'])
    out=['<!-- '+table['id']+' -->']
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
            val=escape(value,quote=False).replace('\n','<br>')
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
    if table.get('needs_review'):
        out.append('\n> ? = unassigned or uncertain. See original PDF and cell coordinates.')
    return '\n'.join(out)


def mergeable(prior,item):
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
    related={e['id']:e for e in doc['captions']+doc['footnotes']+[f for f in doc['formulas'] if f.get('label_id')]}
    absorbed={k for e in related.values() for k in e.get('source_lines',[])[1:]}
    paragraphs=[]
    for page in doc['pages']:
        items={x['id']:x for x in page['lines']}
        groups=[]
        for key in page['element_order']:
            if key in absorbed or items.get(key,{}).get('role')=='figure_label':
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
                if text and not text.endswith(('-','‐','‑')) and not (
                      '\u3400'<=text[-1]<='\u9fff' and content and '\u3400'<=content[0]<='\u9fff'):
                    text+=' '
                text+=content
            box=[fn(line['bbox'][i] for line in group) for i,fn in enumerate((min,min,max,max))]
            paragraphs.append(dict(id=group[0]['id'],role=group[0]['role'],page=page['page'],
                                   bbox=box,text=text,source_lines=[line['id'] for line in group]))
    return paragraphs


def article(doc):
    if not doc.get('pages'):return ''
    tables={t['id']:t for t in doc['tables']}
    levels={s['id']:s['level'] for s in doc['sections']}
    lines=[f"# {escape(doc['file'])}"]
    page=None
    for para in doc['paragraphs']:
        role=para['role']
        key=para['id']
        if para['page']!=page:
            page=para['page']
            lines.append(f"## p. {page}")
        if role=='table':
            lines.append(table_markdown(tables[key]))
            continue
        text=escape(para['text'],quote=False)
        if role in ('title','heading'):
            text='#'*min(6,2+levels.get(key,1))+' '+text
        elif role in ('table_caption','figure_caption'):
            text='**'+text+'**'
        elif role=='footnote_candidate':
            text='> '+text
        elif role=='formula_candidate':
            text='    '+text
        if para.get('preview'):
            image='![p. '+str(page)+' · '+key+']('+para['preview']+')'
            if role=='figure_caption':
                text=image+'\n\n'+text
            elif role=='formula_candidate':
                text=image+'\n\n> Equation ('+str(para.get('equation_number','?'))+') · verify against the image.'
        lines.append('<!-- '+key+' -->\n'+text)
    return '\n\n'.join(lines)
