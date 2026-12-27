"""Self-contained graph reader with keyboard-accessible, paper-scoped evidence links."""
import html
from collections import defaultdict
from io import BytesIO
from pathlib import Path

def esc(x):return html.escape(str(x),quote=True)
def anchor(kind,value):return kind+'-'+str(value).encode().hex()
def link(kind,x,title=None):
    return '<a href="#'+anchor(kind,x)+'">'+esc(title or x)+'</a>'

def reader(g,queries,result):
    n={a['id']:a for a in g['nodes']}
    adjacency=defaultdict(list)
    for e in g['edges']:
        for k in ('source','target'):adjacency[e[k]].append(e['id'])
    def pills(kind,keys):return ' '.join(link(kind,k) for k in keys)
    def node(k):return link('n',k,n[k]['label'])
    def refs(ids):return ' '.join(link('p',k,lookup[k]['source_id']+'#'+lookup[k]['paragraph_id']) for k in ids)
    lookup={x['id']:x for x in g['evidence']}
    parts=['''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>论文证据图谱</title><style>
body{max-width:1080px;margin:auto;padding:0 4vw 5em;font:16px/1.65 system-ui,sans-serif;background:#f6f5f0;color:#202d38}
nav{position:sticky;top:0;background:#12354a;padding:10px 14px;z-index:1}nav a{color:white;margin-right:1.5em}
a{color:#006561;text-decoration-thickness:1px;text-underline-offset:3px}section,article{scroll-margin-top:82px}
article{border-left:4px solid #277876;padding:12px 18px;margin:8px 0;background:white;overflow-wrap:anywhere}
article:target{background:#fff2c5;outline:2px solid #ce921d} article.caution{border-color:#b3541e}
b{font-weight:650}small{color:#526375}h1,h2{line-height:1.3}h2{margin-top:2em}blockquote{margin:.4em 0;white-space:pre-wrap}
em{font-style:normal;color:#803616;background:#fff0cf;padding:1px 6px}
</style><nav><a href="#answer">交接</a><a href="#questions">查询</a><a href="#edges">有向边</a><a href="#nodes">节点</a><a href="#proof">原句</a></nav>''']
    parts.append('<section id="answer"><h1>'+esc(g['topic'])+'</h1>')
    for s in g['sources']:
        parts.append('<p><b>'+esc(s['source_id'])+'</b> · '+esc(s.get('title',''))+' '+esc(s.get('doi',''))+'</p>')
    if result.get('decision'):parts.append('<article>'+esc(result['decision'])+'</article>')
    parts += ['<p>'+esc(x)+'</p>' for x in g['uncertainty']+g['input_warnings']+g['review']]
    parts.append('</section><section id="questions"><h2>从问题追到证据</h2>')
    for i,q in enumerate(queries,1):
        parts.append(f'<article id="q{i}"><b>{i} · {esc(q["question"])}</b><blockquote>'+esc(q['answer'])+'</blockquote>'+
                     '<small>命中边 </small>'+pills('e',q['subgraph']['edge_ids'])+' <small> 节点 </small>'+
                     ' · '.join(node(k) for k in q['subgraph']['node_ids'])+
                     ('<br>排除 '+pills('e',[e['edge_id'] for e in q['excluded']]) if q['excluded'] else '')+
                     ''.join('<br><small>'+esc(x)+'</small>' for x in q['uncertainty'])+'</article>')
    parts.append('</section><section id="edges"><h2>有向关系</h2>')
    for e in g['edges']:
        attrs=' · '.join(esc(k)+' = '+esc(v) for k,v in e['qualifiers'].items())
        cls='caution' if e['mode']!='direct' else ''
        parts.append(f'<article class="{cls}" id="{anchor("e",e["id"])}"><small>{esc(e["id"])}</small>　'+
                     node(e['source'])+' → <b>'+esc(e['relation'])+'</b> → '+node(e['target'])+'　<em>'+esc(e['mode'])+'</em>'+
                     ('<br>'+attrs if attrs else '')+'<br>原句 '+refs(e['evidence_ids'])+
                     (' · '+esc(e['note']) if e['note'] else '')+'</article>')
    parts.append('</section><section id="nodes"><h2>按节点追问</h2>')
    for k,v in n.items():
        parts.append('<article id="'+anchor('n',k)+'"><b>'+esc(v['label'])+'</b> · '+esc(v['type'])+
                     ' · '+esc(', '.join(v['aliases']))+'<br>出处 '+refs(v['evidence_ids'])+
                     '<br>相邻边 '+pills('e',adjacency[k])+'</article>')
    parts.append('<h2>合并与分歧</h2>')
    for v in g['alignment']+g['conflicts']:
        parts.append('<p><b>'+esc(v['decision'])+'</b> · '+esc(v['reason'])+' '+refs(v['evidence_ids'])+'</p>')
    parts.append('</section><section id="proof"><h2>原文短引</h2>')
    for k,e in lookup.items():
        text=esc(e['quote'])
        if 'mention' in e:
            j=e['mention_start']-e['start']
            text=esc(e['quote'][:j])+'<mark>'+esc(e['mention'])+'</mark>'+esc(e['quote'][j+len(e['mention']):])
        parts.append('<article id="'+anchor('p',k)+'"><b>'+esc(e['source_id']+'#'+e['paragraph_id'])+'</b> · '+esc(e['section'])+
                     '<blockquote>'+text+'</blockquote><small>'+esc(e['file']+' '+e['pointer'])+
                     f" [{e['start']}, {e['end']})</small></article>")
    return '\n'.join(parts)+'</section></html>\n'

def overview(g):
    """Optional static preview of the first 24 edges. Full navigation is in read.html."""
    try:
        from PIL import Image,ImageDraw,ImageFont
        candidates=['C:/Windows/Fonts/msyh.ttc','/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
                   '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf','/System/Library/Fonts/PingFang.ttc']
        path=next((p for p in candidates if Path(p).is_file()),None)
        if not path or not g['edges']:return None
        source=g['edges'][:24]
        fonts={n:ImageFont.truetype(path,n) for n in [16,17,19,22,30]}
        size=(1450,182+84*len(source))
        im=Image.new('RGB',size,'#F6F8F6')
        d=ImageDraw.Draw(im)
        def line(x,y,msg,width,pt=19,c='#173543'):
            text=' '.join(str(msg).split())
            if d.textlength(text,font=fonts[pt])>width:
                while text and d.textlength(text+'...',font=fonts[pt])>width:text=text[:-1]
                text+='...'
            d.text((x,y),text,font=fonts[pt],fill=c,anchor='lm')
        d.rectangle((0,0,1450,85),fill='#133748')
        line(38,43,'Evidence graph   /   '+g['case_id'].__str__(),960,30,'white')
        line(1030,43,f"{len(g['nodes'])} nodes   |   {len(g['edges'])} edges",395,22,'#BEE7D6')
        for x,t in [(38,'PAPER / PARAGRAPH'),(282,'SUBJECT'),(575,'RELATION'),(831,'OBJECT'),(1140,'EVIDENCE MODE')]:
            line(x,111,t,230,16,'#526C75')
        names={v['id']:v['label'] for v in g['nodes']}
        for i,r in enumerate(source):
            y=135+i*84
            color='#097165' if r['mode']=='direct' else '#AD4E25'
            d.rectangle((20,y,1430,y+78),fill='#FFFFFF')
            d.rectangle((20,y,26,y+78),fill=color)
            line(38,y+24,r['source_id']+' # '+r['paragraph_id'],218,19,color)
            line(38,y+55,r['id'],210,16,'#617A84')
            line(282,y+24,names[r['source']],265)
            line(575,y+20,r['relation'],223,17,color)
            d.line([(575,y+39),(794,y+39)],fill=color,width=2)
            d.polygon([(798,y+39),(786,y+33),(786,y+45)],fill=color)
            line(831,y+24,names[r['target']],285)
            line(1140,y+24,r['mode'].upper(),250,17,color)
            line(282,y+59,'    /    '.join(k+' = '+v for k,v in r['qualifiers'].items()),1110,16,'#56717C')
        line(38,size[1]-22,f"Showing {len(source)} of {len(g['edges'])} edges.  Open read.html to follow a query to a source passage.",1380,16)
        stream=BytesIO(); im.save(stream,'PNG')
        return stream.getvalue()
    except (ImportError,OSError,ValueError,UnicodeError):
        return None
