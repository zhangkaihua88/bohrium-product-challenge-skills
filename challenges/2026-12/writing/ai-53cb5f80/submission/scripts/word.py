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

def locate(cfg,ps,hs,notes,issues):
    """Propose bindings with provenance. Never assign an ID by the count of highlights."""
    case=str(cfg['case_id'])
    pattern=re.compile(r'(?<![A-Za-z0-9])'+re.escape(case)+r'[-‐‑–—－]\d+(?![0-9])')
    def ids(s):return {re.sub('[-‐‑–—－]([0-9]+)$',r'-\1',m) for m in pattern.findall(s)}
    def same_row(place):return place.rsplit('C',1)[0]
    index={}
    for h,mark in hs.items():
        index.setdefault(mark['p'],[]).append(h)
    for h,m in hs.items():
        p=ps[m['p']]
        hits=set().union(*(ids(notes.get(n,'')) for n in m['notes']))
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
            found=[]
            for h in seq:
                if len(found)<len(members) and members[len(found)].strip('，,、.。 ') in hs[h]['text']:
                    found.append(h)
            if members and len(found)==len(members):matches.append(found)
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

def render(pack):
    print('case_id',pack['case_id'],'sha256',pack['source']['docx_sha256'])
    for pid,p in pack['ps'].items():
        line=p['text']
        marks=[(k,v) for k,v in pack['hs'].items() if v['p']==pid]
        for h,m in reversed(marks):
            info='/'.join([h,*m['ids'],*m['notes']])
            line=line[:m['start']]+'⟦'+info+' '+m['text']+'⟧'+line[m['end']:]
        print(pid,p['place'],p['style'],','.join(p['notes']),line)
    for n,txt in pack['notes'].items():print(n,txt)
    for g,seq in pack['groups'].items():print('GROUP',g,*seq)
    items=inventory(pack)
    print('按编号合并得到',len(items),'项。candidate_groups 只补充组内范围，仍须处理其他全部受托候选。')
    for ident,seq in items.items():
        print(ident,' '.join(seq),' '.join(dict.fromkeys(pack['hs'][h]['p'] for h in seq)))
    print('另核无编号或有冲突的高亮',*[h for h,v in pack['hs'].items() if len(v['ids'])!=1])
    if pack['roster']:print('输入明列候选',*pack['roster'])
    print('段内序数不要称为连续段首，勿漏同组外候选。图例须核实后排除。')
    for msg in pack['issues']:print('CHECK',msg)
