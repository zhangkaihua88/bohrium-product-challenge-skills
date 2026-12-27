"""Read WordprocessingML in story order. P = paragraph, H = marked span, N = native note."""
import re
from zipfile import ZipFile
from xml.etree import ElementTree as ET
W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
STRICT=b'http://purl.oclc.org/ooxml/wordprocessingml/main'
def xml(z,name):
    if z.getinfo(name).file_size>32*1024**2: raise ValueError('XML part over 32 MiB')
    data=z.read(name)
    if b'<!DOCTYPE' in data.upper(): raise ValueError('DTD unsupported')
    return ET.fromstring(data.replace(STRICT,W[1:-1].encode()))
def val(n,key='val'):
    return n.get(W+key,'') if n is not None else ''
def runs(z):
    """Resolve explicit highlight plus color inherited from character/paragraph styles."""
    styles={}
    if 'word/styles.xml' in z.namelist():
        for s in xml(z,'word/styles.xml').iter(W+'style'):
            styles[val(s,'styleId')]=(val(s.find(W+'basedOn')),s.find(W+'rPr'),val(s.find(W+'name')))
    def color(r,sid):
        pr=r.find(W+'rPr')
        queue=[pr]
        for name in [val(r.find(W+'rPr/'+W+'rStyle')),sid]:
            seen=set()
            while name and name in styles and name not in seen:
                seen.add(name)
                name,props,_=styles[name]
                queue.append(props)
        for props in queue:
            if props is None:continue
            h=val(props.find(W+'highlight')).lower()
            if h:return h=='yellow'
            if val(props.find(W+'shd'),'fill').lower() in ('ffff00','ffff99'):return True
        return False
    return styles,color

def read_doc(path):
    ps,hs,notes,issues={},{},{},[]
    active=set()
    with ZipFile(path) as z:
        body=xml(z,'word/document.xml').find(W+'body')
        if body is None:raise ValueError('Word body missing')
        styles,color=runs(z)
        if 'word/comments.xml' in z.namelist():
            for c in xml(z,'word/comments.xml').iter(W+'comment'):
                notes['N'+val(c,'id')]='\n'.join(''.join(t.text or '' for t in p.iter(W+'t')) for p in c.iter(W+'p'))
        changes=[t for t in ['ins','del','moveFrom','moveTo','txbxContent','altChunk'] if body.find('.//'+W+t) is not None]
        if changes:issues.append('需核版本或附加内容，正文按可见插入、略删除及文本框抽取。标记 '+','.join(changes))
        section=''
        table_index=0
        def paragraph(p,place):
            nonlocal section
            pid='P'+str(len(ps)+1)
            sid=val(p.find(W+'pPr/'+W+'pStyle'))
            label=styles.get(sid,('','',''))[2] or sid
            blocks=[]
            ranges=[]
            refs=set()
            offset=0
            def visit(e,marked=False):
                nonlocal offset
                if e.tag in (W+'del',W+'moveFrom',W+'txbxContent',W+'pPr',W+'rPr'):return
                if e.tag==W+'commentRangeStart':
                    active.add('N'+val(e,'id'))
                elif e.tag==W+'commentRangeEnd':
                    active.discard('N'+val(e,'id'))
                elif e.tag==W+'commentReference':
                    refs.add('N'+val(e,'id'))
                elif e.tag in (W+'t',W+'tab',W+'br',W+'cr',W+'noBreakHyphen'):
                    text={W+'tab':'\t',W+'br':'\n',W+'cr':'\n',W+'noBreakHyphen':'‑'}.get(e.tag,e.text or '')
                    if not text:return
                    blocks.append(text)
                    end=offset+len(text)
                    for nid in sorted(active):ranges.append((nid,offset,end))
                    if marked:
                        ids=sorted(active)
                        if spans and spans[-1][1]==offset and spans[-1][2]==ids:spans[-1][1]=end
                        else:spans.append([offset,end,ids])
                    offset=end
                else:
                    if e.tag==W+'r':marked=color(e,sid)
                    for child in e:visit(child,marked)
            spans=[]
            visit(p)
            text=''.join(blocks)
            if re.match(r'(?i)heading|标题|title',label) and not place:section=text
            note_ranges={}
            for nid,a,b in ranges:
                rec=note_ranges.setdefault(nid,[a,b])
                rec[1]=b
            pnotes=sorted(set(note_ranges)|refs)
            ps[pid]=dict(text=text,place=place or '正文',section=section,style=label,notes=pnotes,ranges=note_ranges)
            for a,b,ids in spans:
                if text[a:b].strip():
                    hs['H'+str(len(hs)+1)]=dict(p=pid,start=a,end=b,text=text[a:b],notes=ids)
        def walk(node,place=''):
            nonlocal table_index
            for child in node:
                if child.tag==W+'p':paragraph(child,place)
                elif child.tag==W+'tbl':
                    table_index+=1
                    name=(place+'/' if place else '')+'T'+str(table_index)
                    for i,row in enumerate(child.findall(W+'tr'),1):
                        for j,cell in enumerate(row.findall(W+'tc'),1):
                            walk(cell,f'{name}R{i}C{j}')
                elif child.tag in (W+'sdt',W+'sdtContent',W+'customXml',W+'ins',W+'moveTo'):walk(child,place)
        walk(body)
        if active:issues.append('未闭合批注 '+','.join(sorted(active)))
        refs={n for p in ps.values() for n in p['notes']}
        if refs-set(notes):issues.append('缺批注正文 '+','.join(sorted(refs-set(notes))))
        if set(notes)-refs:issues.append('未锚定批注 '+','.join(sorted(set(notes)-refs)))
    return ps,hs,notes,issues

def catalogue(ps,case):
    """Only accept a declared column of IDs. Keep the original row as evidence."""
    tables={}
    for pid,p in ps.items():
        m=re.fullmatch(r'(.+)R([0-9]+)C([0-9]+)',p['place'])
        if m:
            table,row,col=m.groups()
            tables.setdefault(table,{}).setdefault(row,{}).setdefault(col,[]).append(pid)
    result={}
    for rows in tables.values():
        heading={}
        for row in rows.values():
            texts={c:''.join(ps[i]['text'] for i in seq).strip() for c,seq in row.items()}
            cols=[c for c,t in texts.items() if re.fullmatch(r'候选(?:项)?(?:编号|号|ID)|candidate_id',t,re.I)]
            if len(cols)==1:
                heading={'id':cols[0]}
                for c,t in texts.items():
                    if t in ('高亮原文','高亮文本','候选原文','标黄原文'):heading['quote']=c
                continue
            if not heading:continue
            ident=texts.get(heading['id'],'').strip('【】[] ')
            if not re.fullmatch(re.escape(case)+r'-[0-9]+',ident):continue
            ref=[i for seq in row.values() for i in seq if ps[i]['text'].strip()]
            quote=texts.get(heading.get('quote'),'')
            result.setdefault(ident,[]).append(dict(refs=ref,quote=quote,source=row.get(heading.get('quote'),[])))
    return result

def locate(cfg,ps,hs,notes,issues,guide=None):
    """Propose bindings with provenance. Never assign an ID by the count of highlights."""
    case=str(cfg['case_id'])
    pattern=re.compile(r'(?<![A-Za-z0-9])'+re.escape(case)+r'[-‐‑–—－]\d+(?![0-9])')
    def ids(s):return {re.sub('[-‐‑–—－]([0-9]+)$',r'-\1',m) for m in pattern.findall(s)}
    def same_row(place):return place.rsplit('C',1)[0]
    def note_ids(s):
        found=ids(s)
        if len(found)>1:
            # An explicit header names its own candidate. Subsequent cross-references
            # cannot supply the ID of that range. Leave joint headers unresolved.
            lead=re.match(r'^\s*(?:候选(?:项)?(?:编号|号|ID)?|编号)\s*[:：]?\s*[【\[]?('+
                          pattern.pattern+r')[】\]]?\s*[。；;，,：:\n]\s*(.*)',s,re.S|re.I)
            if lead and re.match(r'(?:与|另见|参[见考照]|请?对照|请?比较|回看|见|不同于)',lead[2]):
                return ids(lead[1])
        return found
    index={}
    for h,mark in hs.items():
        index.setdefault(mark['p'],[]).append(h)
    for h,m in hs.items():
        p=ps[m['p']]
        hits=set().union(*(note_ids(notes.get(n,'')) for n in m['notes']))
        if not hits:
            text=p['text']
            near=text[max(0,m['start']-24):m['start']]
            adj=re.search('('+re.escape(case)+r'[-‐‑–—－]\d+)[\s】\]）)〉》:：.、]*$',near)
            hits=ids(adj.group(1)) if adj else ids(m['text'])
        if not hits and len(index[m['p']])==1:
            hits=ids(p['text'])|set().union(*(ids(notes.get(n,'')) for n in p['notes']))
        if not hits and p['place']!='正文':
            hits=ids(' '.join(v['text'] for v in ps.values() if same_row(v['place'])==same_row(p['place'])))
        m['ids']=sorted(hits)
    # Table values are exact, unique references, never a fuzzy nearest-neighbour match.
    inferred={}
    columns={pid for entries in (guide or {}).values() for row in entries for pid in row['source']}
    for ident,entries in (guide or {}).items():
        for row in entries:
            for mark in hs.values():
                if (mark['p'] in row['source'] and not mark['notes'] and mark['text']==row['quote']
                        and mark['ids']==[ident]):
                    mark['table_copy']=ident
                    mark['ids']=[]
    for ident,entries in (guide or {}).items():
        if len(entries)!=1 or not entries[0]['quote']:continue
        row=entries[0]
        hits=[h for h,m in hs.items() if m['p'] not in columns and m['text']==row['quote']]
        if len(hits)==1:inferred.setdefault(hits[0],[]).append(ident)
    for h,proposals in inferred.items():
        m=hs[h]
        if len(proposals)==1 and not m['ids']:m['ids']=proposals
        if len(proposals)>1 or set(m['ids'])!=set(proposals):
            issues.append('/'.join(proposals)+' 清单原文有多解或与标记编号不一致，核对清单')
            continue
    groups={}
    for g in cfg.get('candidate_groups',[]):
        ident=g['id']
        members=g['members']
        anchor=g.get('paragraph_anchor','')
        matches=[]
        for pid,seq in index.items():
            # Candidate labels may be inserted inside the anchor.
            clean=re.sub(r'[【\[(（]?\s*'+re.escape(ident)+r'\s*[】\])）]?','',ps[pid]['text'])
            if anchor and anchor not in clean and anchor not in ps[pid]['text']:continue
            # A native note can split a single painted ordinal across several
            # spans. Match its text in the paragraph, then require continuous
            # coverage by the highlights, keeping every component's provenance.
            found=[]
            text=ps[pid]['text']
            pos=0
            for member in members:
                word=member.strip('，,、.。 ')
                if not word:break
                i=text.find(word,pos)
                while i>=0:
                    j=i+len(word)
                    stop=i+len(member.strip()) if text.startswith(member.strip(),i) else j
                    pieces=[h for h in seq if hs[h]['start']<stop and hs[h]['end']>i]
                    covered=sum(max(0,min(j,hs[h]['end'])-max(i,hs[h]['start'])) for h in pieces)
                    if covered==len(word):
                        found.extend(h for h in pieces if h not in found)
                        pos=j
                        break
                    i=text.find(word,i+1)
                if i<0:break
            else:
                if found:matches.append(found)
        if len(matches)==1 and ident not in groups:
            groups[ident]=matches[0]
            for h in matches[0]:hs[h]['ids']=sorted(set(hs[h]['ids'])|{ident})
        else:
            groups[ident]=[]
            issues.append('组成员需人工定位 '+ident+'，匹配段数 '+str(len(matches)))
    return groups

def inventory(pack):
    ids={}
    for h,m in pack['hs'].items():
        if len(m['ids'])==1:ids.setdefault(m['ids'][0],[]).append(h)
    return ids

def note_context(ps,hs,notes):
    """Expose native range ownership outside the yellow text. Proximity is not a lock."""
    by_p={}
    for h,m in hs.items():by_p.setdefault(m['p'],[]).append((h,m))
    index={}
    for pid,p in ps.items():
        for n,(a,b) in p['ranges'].items():
            if n not in notes or a==b:continue
            marks=by_p.get(pid,[])
            if any(n in m['notes'] for _,m in marks):continue
            target=dict(p=pid,start=a,end=b,text=p['text'][a:b])
            index.setdefault(n,[]).append(target)
            # Keep captions and speaker labels distinct from the assertion they
            # introduce. Never bridge a full stop, a line break or another word.
            for h,m in marks:
                if m['start']<b:continue
                gap=p['text'][b:m['start']]
                if re.fullmatch(r'[ \t　：:“「『（(]*',gap):
                    target['before']=h
                    m.setdefault('preceding_notes',[]).append(n)
                break
    return index

def render(pack):
    print('case_id',pack['case_id'],'sha256',pack['source']['docx_sha256'])
    for pid,p in pack['ps'].items():
        line=p['text']
        marks=[(k,v) for k,v in pack['hs'].items() if v['p']==pid]
        for h,m in reversed(marks):
            info='/'.join([h,*m['ids'],*m['notes']])
            if m.get('table_copy'):info+='/清单引文待核'+m['table_copy']
            line=line[:m['start']]+'⟦'+info+' '+m['text']+'⟧'+line[m['end']:]
        print(pid,p['place'],p['style'],','.join(p['notes']),line)
    for n,txt in pack['notes'].items():
        places=[]
        for t in pack.get('note_context',{}).get(n,[]):
            s=t['text']
            if len(s)>58:s=s[:28]+'…'+s[-22:]
            places.append(f"{t['p']}[{t['start']}:{t['end']}]「{s}」"+
                          (' 紧接 '+t['before'] if 'before' in t else ''))
        print(n,*places,txt)
    for g,seq in pack['groups'].items():print('GROUP',g,*seq)
    items=inventory(pack)
    print('按编号合并得到',len(items),'项。candidate_groups 只补充组内范围，仍须处理其他全部受托候选。')
    for ident,seq in items.items():
        guide=pack.get('guide',{}).get(ident,[])
        refs=[r for entry in guide for r in entry['refs']]
        print(ident,' '.join(seq),' '.join(dict.fromkeys(pack['hs'][h]['p'] for h in seq)),
              ('清单 '+' '.join(refs)) if refs else '')
    print('另核无编号或有冲突的高亮',*[h for h,v in pack['hs'].items() if len(v['ids'])!=1])
    if pack['roster']:print('输入明列候选',*pack['roster'])
    if pack.get('guide'):print('表列编号（须对照委托范围）',*pack['guide'])
    if pack['locked_ids']:print('明示锁定',*pack['locked_ids'])
    print('段内序数不要称为连续段首，勿漏同组外候选。图例须核实后排除。')
    for msg in pack['issues']:print('CHECK',msg)
