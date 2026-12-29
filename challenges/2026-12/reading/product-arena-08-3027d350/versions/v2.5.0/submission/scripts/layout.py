"""Geometry-first reading order. Units are PDF points, top-left of the displayed page."""
from collections import Counter
import re
from statistics import median
from bands import resolve
from references import classify


def union(rects):
    boxes = list(rects)
    return [round(fn(b[i] for b in boxes), 2) for i, fn in enumerate((min, min, max, max))]


def center_in(box, target):
    x, y, right, bottom = box
    return target[0] <= (x + right) / 2 <= target[2] and target[1] <= (y + bottom) / 2 <= target[3]


def running_marks(pages):
    """Exclude only recurrent marginal content, preserving it with coordinates."""
    counts = Counter()
    for page in pages:
        height = page['height']
        seen = set()
        for line in page['lines']:
            if line.get('direction') and (line['bbox'][2]<page['width']*.09 or line['bbox'][0]>page['width']*.91):
                line['role']='margin_note'
                continue
            y0, y1 = line['bbox'][1::2]
            if y1 > height * .088 and y0 < height * .91:
                continue
            text = re.sub(r'\s+', ' ', line['text'].strip())
            if CAPTION.match(text):
                continue
            if len(text) > 140:
                continue
            section = 'header' if y0 < height / 2 else 'footer'
            number = re.fullmatch(r'(?:page\s*)?[-–— ]*\d{1,5}(?:\s*(?:/|of)\s*\d+)?[-–— ]*', text, re.I)
            if number:
                line['role'] = 'page_number'
                continue
            # Numeric page counters may change; keep changing numbered headings in the body.
            signature = re.sub(r'(?:\bpage\s*|\bpp?\.\s*)?\d+[\s/–-]*$', '#', text.casefold())
            signature = re.sub(r'^\d+\s+(?=[|•–—])','# ',signature)
            line['margin_key'] = (section, signature, round((y0+y1)*10/height))
            seen.add(line['margin_key'])
        counts.update(seen)
    for page in pages:
        for line in page['lines']:
            k = line.pop('margin_key', None)
            if k and counts[k] >= max(2, len(pages) * .42):
                line['role'] = k[0]


def fitted_gutter(lines, lo, hi):
    """Estimate a separating interval by repeated endpoints, not a fixed midpoint."""
    if len(lines) < 4 or hi - lo < 128:
        return None
    candidates = [item for item in lines if item['bbox'][2] - item['bbox'][0] >= 18]
    best = None
    width = hi - lo
    for step in range(20, 81):
        x = lo + width * step / 100
        left = [item for item in candidates if item['bbox'][2] < x - 2.5]
        right = [item for item in candidates if item['bbox'][0] > x + 2.5]
        crosses = len(candidates) - len(left) - len(right)
        if min(len(left), len(right)) < 2 or crosses > max(2, len(candidates) * .22):
            continue
        overlap_top = max(min(line['bbox'][1] for line in side) for side in (left, right))
        overlap_bottom = min(max(line['bbox'][3] for line in side) for side in (left, right))
        if overlap_bottom <= overlap_top:
            continue
        lmax = max(item['bbox'][2] for item in left)
        rmin = min(item['bbox'][0] for item in right)
        gap = rmin - lmax
        if gap < 7:
            continue
        balanced = min(len(left), len(right))
        score = balanced - 1.6 * crosses + min(gap, 40) / 15
        if best is None or score > best[0]:
            best = (score, (lmax + rmin) / 2)
    return best[1] if best else None


def local_column_pairs(items,width):
    """When most of the page is single-width, detect a short paired prose band."""
    groups=[]
    for item in items:
        if not groups or item['bbox'][1]-groups[-1][0]['bbox'][1]>3.5:
            groups.append([])
        groups[-1].append(item)
    run=[]
    def finish(sequence):
        if len(sequence)>=3:
            for col in (0,1):
                for row in sequence:
                    row[col]['column']='LR'[col]
                    yield row[col]
        else:
            for row in sequence:
                for item in row:
                    item['column']='single'
                    yield item
    for group in groups:
        pair=len(group)==2 and all(len(x.get('text',''))>=12 and x['bbox'][2]-x['bbox'][0]>.12*width for x in group)
        if pair:
            group.sort(key=lambda x:x['bbox'][0])
            pair=group[1]['bbox'][0]-group[0]['bbox'][2]>9 and group[1]['bbox'][0]-group[0]['bbox'][0]>.26*width
        if run and (not pair or any(abs(a['bbox'][0]-b['bbox'][0])>21 or b['bbox'][1]-a['bbox'][3]>20
                                    for a,b in zip(run[-1],group))):
            yield from finish(run)
            run=[]
        if pair:run.append(group)
        else:yield from finish([group])
    yield from finish(run)


def reading_order(lines, width):
    """A crossing line is a barrier: finish both upper columns before starting below."""
    def ordered(items, lo, hi, column, depth):
        items = sorted(items, key=lambda line: (round(line['bbox'][1], 1), line['bbox'][0]))
        separator = fitted_gutter(items, lo, hi) if depth < 2 else None
        if separator is None:
            if depth==0:
                yield from local_column_pairs(items,width)
                return
            for item in items:
                item['column'] = column or 'single'
                yield item
            return
        lanes = [[], []]
        for item in items:
            x0, _, x1, _ = item['bbox']
            local_overhang = (x0 < separator < x1 and x1-x0 < .52*(hi-lo)
                              and x1-separator<.044*(hi-lo) and separator-x0>.28*(hi-lo)
                              and not item.get('bold') and item.get('role')!='table')
            if x0 < separator < x1 and not local_overhang:
                for k, sub in enumerate(lanes):
                    yield from ordered(sub, lo if not k else separator, separator if not k else hi,
                                       column + ('L' if not k else 'R'), depth + 1)
                lanes = [[], []]
                item['column'] = column + 'span'
                yield item
            else:
                lanes[int(x0 >= separator)].append(item)
        for k, sub in enumerate(lanes):
            yield from ordered(sub, lo if not k else separator, separator if not k else hi,
                               column + ('L' if not k else 'R'), depth + 1)
    return list(ordered(lines, 0, width, '', 0))


def page_tables(page):
    """Ruled-cell anchors with real bounding boxes and explicit row/column spans."""
    tables = []
    for raw in page.get('table_grids', []):
        x_edges = sorted(set(round(x, 1) for box in raw['cells'] for x in (box[0], box[2])))
        y_edges = sorted(set(round(y, 1) for box in raw['cells'] for y in (box[1], box[3])))
        if min(len(x_edges), len(y_edges)) < 3:
            continue
        cells = []
        for box in raw['cells']:
            col, end_col = [x_edges.index(round(v, 1)) for v in (box[0], box[2])]
            row, end_row = [y_edges.index(round(v, 1)) for v in (box[1], box[3])]
            words = [word for word in page['words'] if center_in(word['bbox'], box)]
            words.sort(key=lambda w: (round(w['bbox'][1] / 3), w['bbox'][0]))
            cell = dict(row=row + 1, column=col + 1, rowspan=end_row-row, colspan=end_col-col,
                        bbox=box, text=" ".join(w['text'] for w in words))
            conflicts = []
            for i, w in enumerate(words):
                a,b,c,d = w['bbox']
                for v in words[:i]:
                    e,f,g,h = v['bbox']
                    if (min(c,g)-max(a,e) > .65*min(c-a,g-e) and
                        min(d,h)-max(b,f) > .65*min(d-b,h-f) and w['text'] != v['text']):
                        conflicts.extend([v,w])
            if conflicts:
                cell.update(text=None, raw_words=words, needs_review=True,
                            alternatives=list(dict.fromkeys(x['text'] for x in conflicts)))
                page['warnings'].append(f"Unresolved overlapping readings at grid {len(tables)+1}, r{row+1}c{col+1}: "
                                        + ' | '.join(cell['alternatives']))
            cells.append(cell)
        if sum(bool(c['text']) for c in cells) >= 2:
            matrix = [[None for _ in x_edges[1:]] for _ in y_edges[1:]]
            overlap = False
            for cell in cells:
                row, col = cell['row'], cell['column']
                cell['anchor'] = f"r{row}c{col}"
                for rr in range(row-1, row-1+cell['rowspan']):
                    for cc in range(col-1, col-1+cell['colspan']):
                        if matrix[rr][cc] is not None:
                            overlap = True
                        matrix[rr][cc] = cell['anchor']
            occupied = sum(x is not None for row in matrix for x in row)
            fraction = occupied / ((len(x_edges)-1)*(len(y_edges)-1))
            labels = []
            a,b,c,d = raw['bbox']
            for line in page['lines']:
                match = CAPTION.match(line['text'].strip())
                if not match:
                    continue
                x,y,u,v = line['bbox']
                if min(c,u)>max(a,x):
                    if match[1].casefold().startswith(('tab','表')) and (0<=b-v<90 or 0<=y-d<90):
                        labels.append('table')
                    elif match[1].casefold().startswith(('fig','图')) and 0<=y-d<135:
                        labels.append('figure')
            in_figure = 'figure' in labels and 'table' not in labels
            if overlap or fraction < .79 or sum(bool(c['text']) for c in cells) < .27*len(cells) or in_figure:
                page.setdefault('rejected_grids',[]).append(dict(bbox=raw['bbox'],filled=fraction,
                            reason='near_figure' if in_figure else ('overlap' if overlap else 'sparse'),needs_review=True))
                page['warnings'].append('Possible drawing or incomplete grid. Verify rejected_grids against image.')
                continue
            tables.append(dict(bbox=raw['bbox'], cells=cells, nrows=len(y_edges)-1,
                               ncols=len(x_edges)-1, method='ruled_geometry', grid_anchors=matrix))
    return tables


def aligned_fragments(lines, size):
    """Collect non-ruling table candidates. Keep these separate from confirmed cells."""
    clusters = []
    for line in sorted(lines, key=lambda e: (e['bbox'][1], e['bbox'][0])):
        top = line['bbox'][1]
        if not clusters or top - clusters[-1][0]['bbox'][1] > size * .4:
            clusters.append([])
        clusters[-1].append(line)
    def candidate(group):
        return 2 <= len(group) <= 30 and sum(len(e['text']) for e in group) < 150
    runs = []
    current = []
    for group in clusters:
        if candidate(group):
            group.sort(key=lambda line: line['bbox'][0])
        if current:
            previous = current[-1]
            gap = group[0]['bbox'][1] - previous[0]['bbox'][3]
            def aligned_x(a,b):
                x,_,u,_=a['bbox']
                l,_,r,_=b['bbox']
                return min(abs(x-l),abs(u-r),abs((x+u-l-r)/2))<=size
            aligned = sum(any(aligned_x(a,b) for b in previous) for a in group)
            if not candidate(group) or gap > size * 2 or aligned < 2:
                runs.append(current)
                current = []
        if candidate(group):
            current.append(group)
    if current:
        runs.append(current)
    for run in runs:
        words = [elem for row in run for elem in row]
        if len(run) >= 3 and median(len(e['text']) for e in words) <= 25 and (
                any(len(row) >= 3 for row in run) or
                sum(bool(re.search(r'\d', e['text'])) for e in words) >= len(run)):
            yield dict(method='alignment_candidate', bbox=union(e['bbox'] for e in words),
                       rows=[[e['id'] for e in row] for row in run], needs_review=True)


CAPTION = re.compile(r'^(fig(?:ure)?s?\.?|tables?|图|表|scheme|算法|algorithm)\s*([A-Z]?\d+[A-Z]?|[IVXLCDM]+|[一二三四五六七八九十]+)(?=$|[\s.：:、，,()（）])', re.I)
SECTION = re.compile(r'^(\d+(?:\.\d+){0,5}|[A-Z]|[IVXLCDM]{1,6})[.)、]?\s+([^\d].*)$')
KNOWN = re.compile(r'^(abstract|摘要|introduction|conclusions?|discussion|methods?|results?|materials and methods|acknowledg[e]?ments?|references|bibliography|appendix(?: [A-Z])?|参考文献|引言|结论|方法|结果|讨论)[.:：]?\s*$', re.I)
FORMULA = re.compile(r'(?:[=≈≠∑∫√≤≥±∂∇∞∏→≡≃∝∈⊕∪∩]|[a-zA-Zα-ωΑ-Ω][²³⁰¹⁴⁵⁶⁷⁸⁹₀-₉])')
EQNUM = re.compile(r'[(（](\w{0,2}\d+(?:\.\d+)?[a-z]?)[)）]\s*$')


def tag(line, page, body_size, index):
    text = line['text'].strip()
    size = line['font_size']
    match = CAPTION.match(text)
    if match and re.match(r'\s+(?:shows?|gives?|lists?|summari[sz]es?|presents?|illustrates?|depicts?|reports?|compares?|contains?|provides?|is|was|we|in)\b',text[match.end():],re.I):
        match = None
    if match:
        line['label'] = match[0]
        return 'table_caption' if match[1].lower().startswith(('tab', '表')) else 'figure_caption'
    sec = SECTION.match(text)
    # The article "A" in a large centered title is not an appendix label.
    if (page['page']==1 and index<5 and size>=body_size*1.22 and len(text)>14 and
            line['bbox'][1]<.25*page['height'] and not line.get('direction') and
            abs((line['bbox'][0]+line['bbox'][2])/2-page['width']/2)<.12*page['width'] and
            re.match(r'^[A-Z]\s+',text)):
        return 'title'
    # An indefinite article followed by a sentence is not a lettered appendix.
    if re.match(r'^(?:A|I)\s+[a-z]',text) and not line.get('bold') and text.endswith(('.','?','!')):
        return 'body'
    if line.get('lead_in') and line['font_size']<=body_size*1.1:
        return 'body'
    if KNOWN.match(text) or (sec and not re.match(r'^(?:19|20)\d{2}\b',text) and len(text) < 110 and
            (line.get('bold') or size >= body_size * 1.08 or
             sec[1][0].isdigit() and len(sec[1])<10 and not sec[2][0].islower() and size >= body_size*.96)):
        line['level'] = sec[1].count('.') + 1 if sec else 1
        return 'heading'
    if page['page']==1 and line['bbox'][1]<page['height']*.29 and not line.get('direction') and (
            (index<5 and size>body_size*1.28 and len(text)>4) or
            (len(text)>20 and size>body_size*1.11 and abs((line['bbox'][0]+line['bbox'][2])/2-page['width']/2)<.1*page['width'])):
        return 'title'
    if len(text) < 105 and (size >= body_size * 1.15 or line.get('bold') and len(text) < 55) and not text.endswith(('.', '。')) and (
            any(ch.isalpha() for ch in text) or re.fullmatch(r'\d+(?:\.\d+){0,4}',text)):
        line['level'] = 1
        return 'heading'
    num = EQNUM.search(text)
    if FORMULA.search(text) and (len(text) < 48 or num) or num and (line.get('scripts') or re.search('[α-ωΑ-Ω]', text)):
        if num:
            line['equation_number'] = num[1]
        return 'formula_candidate'
    if line['bbox'][1] > .77 * page['height'] and size < .88 * body_size:
        return 'footnote_candidate'
    return 'body'


def structure(pages, doc_id):
    running_marks(pages)
    sizes = Counter(round(line['font_size']) for page in pages for line in page['lines'] if len(line['text']) > 10)
    size = sizes.most_common(1)[0][0] if sizes else 10
    sections = []
    captions = []
    formulae = []
    tables = []
    margins = []
    reading = []
    candidates = []
    in_references = False
    table_labels = {}
    for page in pages:
        physical = page['page']
        prefix = f"{doc_id}-p{physical:04d}"
        ordered = []
        for number, line in enumerate(page['lines'], 1):
            line['id'] = f"{prefix}-l{number:04d}"
            line['page'] = physical
            if line.get('role') in ('header','footer','page_number','margin_note'):
                margins.append(line['id'])
            else:
                ordered.append(line)
        page['tables'] = []
        active = resolve(page, ordered, page_tables(page), list(aligned_fragments(ordered,size)), CAPTION)
        placeholders = []
        indexed={entry['id']:entry for entry in ordered}
        for i, table in enumerate(active, 1):
            table['id'] = f"{prefix}-t{i}"
            table['page'] = physical
            inside = [line for line in ordered if center_in(line['bbox'], table['bbox'])]
            for line in inside:
                line['role'] = 'table_text'
            table['source_lines'] = [line['id'] for line in inside]
            for cell in table['cells']:
                if not cell.get('source_lines'):
                    cell['source_lines']=[line['id'] for line in inside if center_in(line['bbox'],cell['bbox'])]
                parts=[indexed[k] for k in cell['source_lines'] if k in indexed]
                if cell['text'] and any(x.get('display') for x in parts) and not any(x.get('glyph_review') for x in parts):
                    cell['display']=' '.join(x.get('display',x['text']) for x in parts)
                if any(x.get('glyph_review') for x in parts):
                    cell['needs_review']=True
            placeholders.append(dict(role='table',id=table['id'],bbox=table['bbox']))
            ordered = [line for line in ordered if line not in inside]
            page['tables'].append(table['id'])
            tables.append(table)
        for candidate in aligned_fragments(ordered, size):
            candidate['page'] = physical
            candidates.append(candidate)
        elements = reading_order(ordered+placeholders,page['width'])
        for table in active:
            cap=indexed.get(table.get('caption_candidate'))
            if cap and cap in elements:
                group=[cap]
                if cap.get('source_block') is not None:
                    for line in ordered[ordered.index(cap)+1:]:
                        if (line.get('source_block')!=cap['source_block'] or
                            line['bbox'][1]-group[-1]['bbox'][3]>size or CAPTION.match(line['text'])):
                            break
                        group.append(line)
                table['caption_lines']=[line['id'] for line in group]
                table['caption']=' '.join(line['text'].strip() for line in group)
                above=-1<=table['bbox'][1]-group[-1]['bbox'][3]<36
                below=-1<=cap['bbox'][1]-table['bbox'][3]<15
                if above or below:
                    for line in group:
                        elements.remove(line)
                    at=next(i for i,e in enumerate(elements) if e['id']==table['id'])+int(below)
                    elements[at:at]=group
        flow = [item for item in elements if item.get('role')!='table']
        page['column_order'] = [line['id'] for line in flow]
        notes = [line for line in flow if line['bbox'][1] > .77*page['height'] and
                 line['font_size'] < .88*size and not CAPTION.match(line['text'])]
        marker_blocks={line['source_block'] for line in flow if line.get('source_block') is not None
            and line['bbox'][1]>.64*page['height'] and line['font_size']<=size*.97
            and (re.match(r'^\^\{(?:\d{1,2}|[†‡*∗])\}',line.get('display',''))
                 or re.match(r'^[†‡*∗]\w',line['text']))}
        in_references=classify(flow,in_references)
        notes=[line for line in flow if (line in notes or line.get('source_block') in marker_blocks)
               and not (line.get('is_reference') or line.get('reference_title'))]
        if notes:
            page['note_groups'] = []
            for col in dict.fromkeys(line['column'] for line in notes):
                group = [line for line in notes if line['column']==col]
                preceding = [line for line in flow if line['column']==col and line not in notes
                             and line['bbox'][3] <= group[0]['bbox'][1]]
                page['note_groups'].append(dict(column=col, lines=[line['id'] for line in group],
                            bbox=union(line['bbox'] for line in group),
                            after_in_column=preceding[-1]['id'] if preceding else None,
                            attachment='geometric_only'))
            flow = [line for line in flow if line not in notes] + notes
        page['reading_order'] = [line['id'] for line in flow]
        page['element_order']=[it['id'] for it in elements if it not in notes]+[n['id'] for n in notes]
        abstract_line = next((line for line in flow if line['text'].strip().lower() in ('abstract','摘要')),None)
        for i, line in enumerate(flow):
            if line.pop('is_reference',False):
                line['role']='reference'
                reading.append(line['id'])
                continue
            if line.pop('reference_title',False):
                line.update(role='heading',level=1)
            else:
                line['role'] = tag(line, page, size, i)
            if line in notes and line.get('source_block') in marker_blocks:
                line['role']='footnote_candidate'
            if physical==1 and abstract_line and line['bbox'][3] < abstract_line['bbox'][1] and (
                    line['role'] in ('heading','body') and line['bbox'][1] < .37*page['height']):
                line['role'] = 'front_matter_candidate'
            role, text = line['role'], line['text']
            if role == 'heading':
                prior = flow[i-1] if i else None
                if prior and prior['role']=='heading' and sections and sections[-1]['id']==prior['id'] and (
                        re.fullmatch(r'(\d+(?:\.\d+)*|[A-Z]|[IVXLCDM]+)\.?',prior['text'].strip())
                        and abs(prior['bbox'][1]-line['bbox'][1]) < size*.4 and
                        0 <= line['bbox'][0]-prior['bbox'][2] < size*4):
                    sections[-1].update(text=prior['text']+' '+text, source_lines=[prior['id'],line['id']],
                                        level=1+prior['text'].rstrip('.').count('.'))
                else:
                    sections.append(dict(id=line['id'], page=physical, level=line['level'], text=text))
            elif role.endswith('_caption'):
                captions.append(dict(id=line['id'], page=physical, text=text, label=line['label'], role=role))
            elif role == 'formula_candidate':
                formulae.append({key:line[key] for key in ('id','page','text','bbox','equation_number','scripts') if key in line})
            reading.append(line['id'])
        for table in [t for t in tables if t['page'] == physical]:
            compatible = [line for line in flow if line['id']==table.get('caption_candidate') and 'label' in line]
            if compatible:
                top = max(compatible,key=lambda t:t['bbox'][3])
                table['caption_candidate'] = top['id']
                key = re.sub(r'[\s.]', '', top['label'].casefold())
                previous = table_labels.get(key)
                if previous and previous['page'] + 1 == physical and previous['ncols'] == table['ncols']:
                    table['continuation_candidate'] = previous['id']
                table_labels[key] = table
        if any(line['role']=='table_caption' and not any(line['id']==t.get('caption_candidate')
                for t in active) and re.match(r'^(?:Table|TABLE|表)\s*[A-Z0-9IVX一二三四五六七八九十]+[.:：]',line['text']) for line in flow):
            page['warnings'].append('A table caption has no linked grid. Verify the table visually; inspect aligned fragments.')
        del page['words'],page['table_grids']
    return dict(sections=sections, captions=captions, formulas=formulae, tables=tables,
                unruled_candidates=candidates, margin_ids=margins, reading_order=reading)
