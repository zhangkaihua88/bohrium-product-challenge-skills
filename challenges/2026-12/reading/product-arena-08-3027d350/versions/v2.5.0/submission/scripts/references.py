"""Document-local citation resolution from numbered reference sections."""
from collections import defaultdict
from html import escape
import re

TITLE=re.compile(r'^(?:(?:\d+|[IVX]+)[.\s]+)?(?:references(?: and notes)?|bibliography|literature cited|参考文献|参考资料)[.：:]?$',re.I)
APPENDIX=re.compile(r'^(?:appendi(?:x|ces)\b|supplement(?:ary)?\b|附录|补充材料)',re.I)
START=re.compile(r'^\s*(?:[\[［](\d{1,4})[\]］]|(\d{1,4})[.)、]\s+)(?:\s*|$)')
CALL=re.compile(r'[\[［](\s*\d{1,4}(?:\s*[-–—,，;；]\s*\d{1,4})*\s*)[\]］]')


def entry_no(line):
    m=START.match(line['text'])
    if m and m[2] and int(m[2])>=1000:return None
    return int(m[1] or m[2]) if m else None


def classify(flow,inside):
    """Mark bibliography before small type is moved into the footnote queue."""
    last_size=None
    for index,line in enumerate(flow):
        s=line['text'].strip()
        if TITLE.fullmatch(s):
            inside=True
            line['reference_title']=True
            continue
        if not inside:
            continue
        n=entry_no(line)
        if n is None and (APPENDIX.match(s) or
            (re.match(r'^[A-Z]\.\s+[A-Z]',s) and (index==0 or line.get('bold'))) or
            (index==0 and (line.get('bold') or len(s)<68 and not any(entry_no(l) for l in flow))) or
            (last_size and line.get('bold') and line['font_size']>last_size*1.18 and len(s)<78)):
            inside=False
            continue
        line['is_reference']=True
        if n is not None:last_size=line['font_size']
    return inside


def ordered_text(group):
    # Preserve original hyphens, accents, ligatures and punctuation. Coordinates are untouched.
    whole=''
    for l in group:
        part=l['text'].strip()
        if whole and not whole.endswith(('-','‐','‑','/')) and not (
                '\u3400'<=whole[-1]<='\u9fff' and part and '\u3400'<=part[0]<='\u9fff'):
            whole+=' '
        whole+=part
    return whole


def bibliography(doc):
    groups=[]
    ongoing=False
    for page in doc['pages']:
        lookup={l['id']:l for l in page['lines']}
        bands=[]
        for key in page['reading_order']:
            l=lookup[key]
            if not bands or l['role']!='reference' or bands[-1][0]['role']!='reference' or (
                    l['column']!=bands[-1][0]['column'] or abs(l['bbox'][1]-bands[-1][0]['bbox'][1])>1.7):
                bands.append([])
            bands[-1].append(l)
        for line in (item for band in bands for item in sorted(band,key=lambda x:x['bbox'][0])):
            if line['role']!='reference':
                ongoing=False
                continue
            n=entry_no(line)
            numbered=ongoing and groups and entry_no(groups[-1][0]) is not None
            split=not ongoing or n is not None
            if not split and not numbered:
                before=groups[-1][-1]
                split=(before['page']!=line['page'] or line.get('source_block')!=before.get('source_block')
                       or before['bbox'][0]-line['bbox'][0]>line['font_size'])
            if split:groups.append([])
            groups[-1].append(line)
            ongoing=True
    refs=[]
    for group in groups:
        head=group[0]
        regions=[]
        for line in group:
            box=line['bbox']
            if not regions or (regions[-1]['page'],regions[-1]['column'])!=(line['page'],line['column']):
                regions.append(dict(page=line['page'],column=line['column'],bbox=list(box)))
            else:
                regions[-1]['bbox']=[f(a,b) for a,b,f in zip(regions[-1]['bbox'],box,(min,min,max,max))]
        refs.append(dict(id=head['id'],role='reference',number=entry_no(head),text=ordered_text(group),
                 page=head['page'],bbox=regions[0]['bbox'],locations=regions,
                 source_lines=[l['id'] for l in group],cited_from=[]))
    return refs


def expand(raw):
    result=[]
    for item in re.split(r'[,，;；]',raw):
        pieces=re.split(r'[-–—]',item)
        if len(pieces)>2:return []
        low,high=int(pieces[0]),int(pieces[-1])
        if low>high or high-low>60:return []
        result.extend(range(low,high+1))
    return list(dict.fromkeys(result))


def bind(doc):
    refs=doc.get('references',[])
    idx={l['id']:l for pg in doc['pages'] for l in pg['lines']}
    by_number=defaultdict(list)
    for ref in refs:
        if ref['number'] is not None:by_number[ref['number']].append(ref)
    links=[]
    unresolved=[]
    table_cells=[dict(id=t['id'],page=t['page'],role='cell',text=c['text'],anchor=c['anchor'])
                 for t in doc.get('tables',[]) for c in t['cells'] if c.get('text') and
                 re.search(r'[A-Za-z\u3400-\u9fff]',c['text'])]
    for para in [*doc['paragraphs'],*table_cells]:
        if para['role'] not in ('body','footnote_candidate','table_caption','figure_caption','cell'):continue
        for m in CALL.finditer(para.get('text','')):
            page=para['page']
            if para.get('locations'):
                matches=[idx[key]['page'] for key in para['source_lines'] if m[0] in idx[key]['text']]
                if matches:page=matches[0]
            before=para['text'][:m.start()]
            after=para['text'][m.end():]
            if re.search(r'(?:\brange(?:\s+of)?|\bsampled\s+(?:from|in)|\binterval|[\u2208=])\s*$',before,re.I):
                continue
            numbers=expand(m[1])
            if len(numbers)>1 and ((0 in numbers and 0 not in by_number) or
                    re.match(r'^\s*(?:(?:range|interval|bounds?)\b|区间|范围)',after,re.I)):
                continue
            if not numbers:continue
            targets=[]
            for number in numbers:
                options=by_number.get(number,[])
                if len(options)!=1:
                    if by_number:
                        unresolved.append(dict(id=para['id'],page=page,number=number,
                          reason='duplicate' if options else 'no unique matching entry'))
                    continue
                ref=options[0]
                targets.append(dict(number=number,reference_id=ref['id'],reference_page=ref['page']))
                if not ref['cited_from'] or ref['cited_from'][-1]['id']!=para['id']:
                    ref['cited_from'].append(dict(id=para['id'],page=page))
            if targets:
                item=dict(id=para['id'],page=page,marker=m[0],targets=targets)
                if 'anchor' in para:item['cell']=para['anchor']
                links.append(item)
    doc['citations']=links
    doc['unresolved_citations']=unresolved


def linked_text(para,links):
    text=escape(para['text'],quote=False)
    matches=links.get(para['id'])
    if not matches:return text
    def replace(match):
        targets=matches.get(match[0],{})
        if not targets:return match[0]
        def anchor(n):
            r=targets.get(n)
            return f'<a href="#{r}">{n}</a>' if r else str(n)
        return '['+', '.join(anchor(n) for n in expand(match[1]))+']'
    return CALL.sub(replace,text)


def linkmap(doc):
    out=defaultdict(dict)
    for link in doc.get('citations',[]):
        out[link['id']][link['marker']]={t['number']:t['reference_id'] for t in link['targets']}
    return out
