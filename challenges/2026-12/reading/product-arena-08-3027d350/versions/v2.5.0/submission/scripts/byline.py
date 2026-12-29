"""Recover supported name/institution pairings from the first page only."""
from collections import defaultdict
import re
from statistics import median

ORG=re.compile(r'\b(?:univ(?:ersit\w*)?|labs?|laborator(?:y|ies)|institut\w*|inc|research|centre|center|college|school|department|academy|group|corp|ltd|faculty|polytechnic|corporation)\b|大学|研究院|研究所|实验室|学院',re.I)
LIMIT=re.compile(r'^(?:(?:1[. ]+)?(?:introduction|引言)\b|(?:abstract|summary|摘要|内容摘要)(?:\s*[.:：—–-]|\s*$))',re.I)
SUPER='⁰¹²³⁴⁵⁶⁷⁸⁹'
MAPPING=str.maketrans(SUPER,'0123456789')
NUMBERS=r'\d{1,2}(?:\s*[,，]\s*\d{1,2})*'
TRAIL=re.compile(r'[\*∗†‡§※#\s,，;、]+$')
HEADER=re.compile(r'^\s*('+NUMBERS+r')\s*[.):]?\s*(.+)')
MULTI=re.compile(r'(?<=[a-zA-Z.一-龥*∗†‡])\s*('+NUMBERS+r')(?=\D|$)')
CONTACT=re.compile(r'(?:[.;]\s+|\s+)(?:corre(?:spond(?:ence|ing))?|contact|email|e-mail|author contributions?|equal contributions?)\b',re.I)


def center(line):
    a,_,c,_=line['bbox']
    return (a+c)/2


def tokens(label):
    return list(dict.fromkeys(re.findall(r'\d{1,2}',label)))


def name_only(text):
    t=TRAIL.sub('',text.strip())
    if re.fullmatch(r'[一-龥]{2,5}',t):return True
    parts=t.split()
    return (3<len(t)<58 and 2<=len(parts)<=6 and parts[0][0].isupper()
            and parts[-1][0].isupper() and not ORG.search(t) and not re.search(r'[:@0-9,\[\];{}]',t))


URL=re.compile(r'(?:https?://|ftp://|www\.)\S+|\b[\w.-]+\.(?:com|edu|org|net|io|edu\.cn)\b(?:/\S*)?',re.I)
RESOURCE=re.compile(r'^(?:see\s+)?(?:(?:raw|the|our|source|additional|supplementary|supplemental|training)\s+)*'
                    r'(?:code|scripts?|data|datasets?|project(?:\s+page)?|software|models?|materials?|'
                    r'implementation|repository|resources?|artifacts?|documentation|results?)'
                    r'(?:\s+(?:are|is|can|available|download|access|at|hosted|released|provided|and|on|for|from|repository|by)\b|[:：]|$)',re.I)


def organization_text(text):
    # A URL slug or email domain is never evidence of a research institution.
    if RESOURCE.match(text.strip()):return ''
    before=CONTACT.split(text)[0]
    before=URL.split(before)[0].rstrip(' ,;:、，；：（([')
    before=re.sub(r'(?:[;,]|\.\s)\s*(?:web(?:site)?|https?|homepage)\s*$', '', before,flags=re.I)
    if '@' in before or RESOURCE.match(before.strip()) or re.match(r'^(?:we|the authors|these|this|all|corresponding)\b',before,re.I):
        return ''
    return before.strip(' ,;')


def organization_parts(line,known):
    """Find a marker inside a run from its own glyph size, position and preceding delimiter."""
    raw=line['text'].translate(MAPPING)
    if not HEADER.match(raw):return []
    spans=line.get('segments',[])
    chunks=[]
    start=None
    for i,s in enumerate(spans):
        key=s['text'].strip().translate(MAPPING)
        if not re.fullmatch(NUMBERS,key) or any(k not in known for k in tokens(key)):continue
        if i+1>=len(spans):continue
        after=spans[i+1]
        # Some PDFs report a whitespace origin for the entire superscript run.
        elevated=(s['baseline']<after['baseline']-.1*after['size'] or
                  s['bbox'][1]<after['bbox'][1]-.08*after['size'])
        if not (elevated and s['size']<.9*after['size']):continue
        if i and not (spans[i-1]['text'].rstrip().endswith((',', ';', '、', '，', '；', '|', '·'))
                      or s['bbox'][0]-spans[i-1]['bbox'][2]>.7*after['size']):continue
        if start is not None:chunks.append(spans[start:i])
        start=i
    if start is not None:chunks.append(spans[start:])
    if len(chunks)>1 and chunks[0][0] is spans[0]:
        parts=[]
        for run in chunks:
            box=[fn(t['bbox'][i] for t in run) for i,fn in enumerate((min,min,max,max))]
            org=organization_text(''.join(s['text'] for s in run[1:]).rstrip(' ,;，；|·'))
            parts.append((tokens(run[0]['text'].translate(MAPPING)),org,box,True))
        return parts
    items=[]
    for part in re.split(r'[;；|]\s*(?=\d{1,2}[A-Z ])',raw):
        m=HEADER.match(part)
        if not m:continue
        org=organization_text(m[2])
        if any(candidate[1] in known and ORG.search(org[candidate.end():]) for candidate in
               re.finditer(r'[,，]\s*(\d{1,2})\s*(?=[A-Z一-龥])',org)):
            # With no baseline or delimiter proof, a number in an address can
            # look like a new institution. Leave both slots for inspection.
            continue
        items.append((tokens(m[1]),org,line['bbox'],False))
    return items


def organization_notes(page,band,names):
    mapping=defaultdict(list)
    front={l['id'] for l in band}
    known={key for a in names for key in a['markers']}
    last_y=max((a['bbox'][1] for a in names),default=0)
    for line in page['lines']:
        if line['id'] not in front and not (line['bbox'][1]>.67*page['height'] and
                (line.get('scripts') or line.get('role')=='footnote_candidate' or
                 line['bbox'][1]>.78*page['height'] and re.match(r'^\d{1,2}\s+[A-Z]',line['text']))):
            continue
        parts=organization_parts(line,known)
        # A pair of short division labels may lack an institutional noun.
        # Require verified distinct superscripts paired with the byline and
        # a repeated organization stem with a technical initialism.
        labels=[org.split() for _,org,_,_ in parts]
        division=(line['id'] in front and line['bbox'][1]>last_y and len(parts)>1
                  and all(split for _,_,_,split in parts)
                  and len({k for keys,_,_,_ in parts for k in keys})>1
                  and all(2<=len(words)<=5 for words in labels)
                  and len({words[0].casefold() for words in labels})==1
                  and any(word.isupper() and len(word)>1 for words in labels for word in words[1:]))
        for keys,org,box,split in parts:
            if not org or not (ORG.search(org[:72]) or division):continue
            for key in keys:
                if key in known:
                    mapping[key].append(dict(text=org,id=line['id'],bbox=box,marker=key,
                            basis='raised label within line' if split else 'numbered institution line'))
    return mapping


def names_from_line(line):
    raw=line['text'].translate(MAPPING).strip()
    if '@' in raw or ORG.search(raw) or ':' in raw:return
    seen=defaultdict(int)
    def emit(suffix,marks):
        name=TRAIL.sub('',re.sub(r'^\s*(?:and\s+|[,，;、&]\s*)+','',suffix.strip(),flags=re.I))
        if not name_only(name):return
        # Align repeated literal names in physical span order, never deduplicate names.
        boxes=[r['bbox'] for r in line.get('segments',[]) if r['text'].strip()==name]
        i=seen[name]
        seen[name]+=1
        precise=i<len(boxes) and len(boxes)==raw.count(name)
        yield dict(id=line['id'],bbox=boxes[i] if precise else line['bbox'],
                   bbox_basis='text span' if precise else 'source line',
                   name=name,raw_name=name+marks,font_size=line['font_size'],markers=tokens(marks))
    last=0
    for m in MULTI.finditer(raw):
        part=raw[last:m.start()]
        marks=m[1]
        yield from emit(part,marks)
        last=m.end()
    tail=raw[last:].strip()
    if not tail:return
    for piece in re.split(r'\s+and\s+|\s*[,，;、&]\s*|\s{3,}',tail):
        piece=piece.strip()
        label=TRAIL.search(piece)
        yield from emit(piece,label[0] if label else '')


def attach_single_markers(band,names):
    """A detached marker must have exactly one adjacent name on the same line."""
    for line in band:
        tag=line['text'].strip().translate(MAPPING)
        if not re.fullmatch(NUMBERS,tag):continue
        x,y,u,v=line['bbox']
        candidates=[a for a in names if not a['markers'] and
              -.8<=x-a['bbox'][2]<=.65*a['font_size'] and abs(y-a['bbox'][1])<a['font_size']*.75
              and line['font_size']<.93*a['font_size'] and v<a['bbox'][3]-.1*a['font_size']]
        if len(candidates)==1:
            owner=candidates[0]
            owner['markers']=tokens(tag)
            owner['marker_id']=line['id']
            owner['raw_name']+=tag


def contributors(doc):
    if not doc['pages'] or doc['pages'][0]['page']!=1:return []
    page=doc['pages'][0]
    title=[l for l in page['lines'] if l['role']=='title']
    if not title:return []
    end=max(l['bbox'][3] for l in title)
    limit=min((l['bbox'][1] for l in page['lines'] if l['bbox'][1]>end and LIMIT.match(l['text'].strip())),default=None)
    if limit is None:return []
    band=[l for l in page['lines'] if end-1<=l['bbox'][1]<limit-2 and not l.get('direction') and
          l['role'] not in ('table_text','page_number','header','footer','figure_label')]
    # Recognize repeated organization labels directly below different bold names,
    # including team names that contain no institutional noun.
    seen=defaultdict(set)
    for line in band:
        if line.get('bold') or '@' in line['text']:continue
        for prior in band:
            if (prior.get('bold') and name_only(prior['text']) and
                abs(center(prior)-center(line))<=18 and -2<=line['bbox'][1]-prior['bbox'][3]<=6):
                seen[line['text']].add(prior['id'])
    def org_line(l):
        return bool(ORG.search(l['text'])) or (not l.get('bold') and len(seen.get(l['text'],()))>=2)
    names=[item for line in band if not org_line(line) for item in names_from_line(line)]
    if not names:return []
    first=min(x['bbox'][1] for x in names)
    size=median(x['font_size'] for x in names if abs(x['bbox'][1]-first)<5)
    names=sorted([x for x in names if abs(x['font_size']-size)<=1.4],key=lambda x:x['bbox'][1])
    attach_single_markers(band,names)
    numbered=organization_notes(page,band,names)
    levels=[]
    for name in names:
        if not levels or name['bbox'][1]-levels[-1][0]['bbox'][1]>size*.5:levels.append([])
        levels[-1].append(name)
    groups=[]
    for i,row in enumerate(levels):
        row.sort(key=center)
        next_row=levels[i+1][0]['bbox'][1] if i+1<len(levels) else limit
        orgs=[l for l in band if org_line(l) and '@' not in l['text']
              and min(k['bbox'][3] for k in row)-2<=l['bbox'][1]<next_row-1
              and not HEADER.match(l['text'].translate(MAPPING))]
        # Advance a compact stack of names to a common institution, but never
        # cross a preceding institutional row, contact line or unrelated stanza.
        if groups:
            prior=groups[-1]
            bottom=max(k['bbox'][3] for k in prior['names'])
            top=min(k['bbox'][1] for k in row)
            barrier=any(bottom<=l['bbox'][1]<top-1 and ('@' in l['text'] or org_line(l)) for l in band)
            merge=(not prior['orgs'] and not barrier and top-bottom<=size*.85 and
                   len(orgs)<=1 and not any(a['markers'] for a in prior['names']+row))
            if merge:
                prior['names'].extend(row)
                prior['orgs']=orgs
                prior['multiline']=True
                continue
        groups.append(dict(names=list(row),orgs=orgs,multiline=False))
    output=[]
    for group in groups:
        row,orgs=group['names'],group['orgs']
        shared=(len(orgs)==1 and len(row)>1 and abs(center(orgs[0])-page['width']/2)<page['width']*.06
                and not numbered and not any(x['markers'] for x in row))
        for author in row:
            relevant=[]
            missing=[]
            marks=author['markers']
            if marks:
                for key in marks:
                    options=numbered.get(key,[])
                    if len(options)==1:relevant.append(options[0])
                    else:missing.append(key)
            elif not numbered:
                for org in orgs:
                    if shared or (not group['multiline'] and abs(center(org)-center(author))<max(size*2.5,16)
                        and min(row,key=lambda k:abs(center(k)-center(org))) is author):
                        relevant.append(org)
            relevant=list({x['id']+x['text']:x for x in relevant}.values())
            basis=('not assigned' if not relevant else 'numeric marker' if marks else
                   'shared centered institution' if shared else 'aligned below')
            source=[author['id']]+([author['marker_id']] if 'marker_id' in author else [])+[r['id'] for r in relevant]
            info=dict(name=author['name'],raw_name=author['raw_name'],page=1,bbox=author['bbox'],
                  bbox_basis=author['bbox_basis'],source_lines=source,markers=marks,
                  affiliation=' · '.join(x['text'] for x in relevant) or None,basis=basis)
            if marks and relevant:info['affiliation_evidence']=relevant
            if missing:
                info['unresolved_markers']=missing
                page['warnings'].append(f"Author line {author['id']} has missing or ambiguous institution markers {missing}.")
            output.append(info)
    if output:
        affected={x['id'] for x in band}
        for item in band:item['role']='front_matter_candidate'
        doc['sections']=[s for s in doc['sections'] if s['id'] not in affected]
    return output
