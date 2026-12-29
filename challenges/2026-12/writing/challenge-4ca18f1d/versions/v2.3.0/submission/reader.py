"""Generate the searchable, self-contained reader. No network or local HTTP server."""
from pathlib import Path
import argparse,json,sys
sys.dont_write_bytecode=True
from scripts.concepts import draft_rules

PAGE=r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>孔结构与气体吸附 · 中英术语库</title>
<style>
:root{--ink:#153b3f;--muted:#526d71;--line:#d6e1de;--accent:#0c695c;--mint:#dff3eb;--gold:#93561d;--cream:#fff4da}
*{box-sizing:border-box}body{margin:0;color:var(--ink);background:#f6f7f4;font:15px/1.7 "Segoe UI","Microsoft YaHei",sans-serif}header{background:#123a40;color:white}
header>div,main{width:min(1240px,93%);margin:auto}header>div{min-height:90px;display:flex;align-items:center;justify-content:space-between;gap:12px}
header b{display:block;font-size:20px}small,.id,.kicker{font:12px/1.7 Consolas,monospace;color:var(--muted);letter-spacing:.04em}header small{color:#91debf;letter-spacing:.12em}#count{color:#d1f2e4;font-size:14px}
main{display:grid;grid-template-columns:minmax(274px,30%) 1fr;gap:4%;padding:32px 0 50px}aside,article{min-width:0;overflow-wrap:anywhere}
button,input,textarea{font:inherit;color:inherit}button{cursor:pointer;background:none;border:none;padding:7px 12px;border-radius:5px}button:hover{background:#edf3f2}button:focus-visible,input:focus-visible,textarea:focus-visible{outline:3px solid #269c85;outline-offset:1px}
nav{display:flex;gap:6px;margin:0 0 13px}nav button{flex:1;border:1px solid #c5d4cf;background:white}nav button[aria-pressed=true]{background:var(--accent);color:white;border-color:var(--accent)}
input,textarea{width:100%;background:white;padding:10px 12px;border:1px solid #98aeaa;border-radius:6px}
fieldset{border:none;padding:5px 0;margin:7px 0}fieldset button{font-size:13px;padding:4px 12px}fieldset button[aria-pressed=true]{background:#dae7e4;color:#175550;font-weight:600}
#list button{display:block;width:100%;text-align:left;padding:12px 14px;border-radius:0;border-bottom:1px solid var(--line)}
#list button[aria-current=true]{background:var(--mint);box-shadow:inset 3px 0 var(--accent)}#list span{display:block;font-size:14px;color:var(--muted);line-height:1.4}
#list b{font-size:16px}#list small{float:right}
h1{font-size:34px;margin:9px 0 0;letter-spacing:-.03em;line-height:1.4}h2{font:26px/1.3 Georgia,serif;color:var(--accent);margin:0 0 12px}
h3{font-size:17px;margin:24px 0 7px}p{margin:5px 0 12px}.lead{font-size:16px}.mark{display:inline-block;padding:2px 8px;border-radius:4px;background:var(--mint);color:#105f51;font-size:12px;margin-right:7px}
.wait{background:var(--cream);color:var(--gold)}.limit,.card{border:1px solid var(--line);background:white;border-radius:7px;margin:9px 0;padding:13px 17px}
.limit{border:none;border-left:3px solid #d09c58;background:#fff8e8;margin:13px 0}
#copy{float:right;border:1px solid var(--accent);color:#185749;font-size:13px;background:white}
.card .id{letter-spacing:0}blockquote{margin:7px 0 0;font:17px/1.55 Georgia,"Microsoft YaHei",serif}
details{margin-top:8px;font-size:14px;color:#445f66}summary{cursor:pointer}a{color:var(--accent);text-decoration:underline;text-underline-offset:3px}
.hint,footer{color:var(--muted);font-size:13px}footer{padding:22px 0}textarea{min-height:145px;resize:vertical}
#findings button{border:1px solid var(--line);text-align:left;background:white;width:100%;margin:5px 0;padding:11px 13px}
#findings button[aria-current=true],.focus{box-shadow:inset 3px 0 #d09c58;border-color:#d09c58}#findings strong{display:block;color:#814b14}#findings span{display:block;font-size:14px}#findings{max-height:55vh;overflow:auto}#flags{font-size:14px;color:var(--muted)}
@media(max-width:760px){header>div{display:block;padding:14px 0}header b{font-size:17px}main{display:block;padding:18px 0;width:91%}
#list,#findings{max-height:188px;overflow:auto;border:1px solid var(--line)}#list button{padding:8px 12px}article{padding-top:22px}h1{font-size:27px}h2{font-size:22px}.id{font-size:11px}#copy{margin-top:2px}textarea{min-height:108px}}
@media print{header,aside,#copy{display:none}main{display:block}}
</style>
</head>
<body>
<header><div><div><small>PORELEX　/　中英术语库</small><b>多孔材料的气体吸附与孔结构表征</b></div><div id="count"></div></div></header>
<main><aside>
<nav aria-label="编辑工具"><button id="searchTab">查词与出处</button><button id="draftTab">检查稿件</button></nav>
<section id="search">
<input type="search" id="query" placeholder="查中英文、别名或旧编号" aria-label="检索术语">
<fieldset aria-label="收录状态"><button data-mode="all">全部</button><button data-mode="collected">已收录</button><button data-mode="pending">待补证</button></fieldset>
<div id="list"></div></section>
<section id="draft" hidden>
<textarea id="text" aria-label="待检查的稿件" spellcheck="false" autocomplete="off" placeholder="粘贴稿件，逐行检查术语和单位"></textarea>
<p class="hint">只在本页处理，不上传或自动改写。可检查部分双语错配、单位、孔宽分级与待补证词。</p>
<p id="flags" aria-live="polite"></p><div id="findings"></div>
</section>
</aside><article id="detail" aria-live="polite"></article></main>
<script type="application/json" id="data">PAYLOAD</script>
<script>
const $=sel=>document.querySelector(sel), d=JSON.parse($('#data').textContent), items=[...d.terms,...d.pending];
const esc=s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const norm=s=>String(s||'').toLowerCase().normalize('NFKC').trim().replace(/[\s‐‑–-]+/g,' ');
const old=t=>Object.entries(d.merged).filter(([i,k])=>k===t.term_id).map(p=>p[0]);
const waiting=t=>t.status==='pending', label={term_usage:'用法',definition:'定义',bilingual_mapping:'双语对应'};
const words=t=>[t.zh,t.en,t.term_id,...t.aliases,...old(t),...(t.abbreviations||[]).map(a=>a.code)];
const mistakes=t=>waiting(t)?[]:t.corrected_forms||[];
const evidenceById=new Map(d.evidence.map(x=>[x.evidence_id,x]));
const ruleSet=d.rules.map(r=>({...r,rx:new RegExp(r.pattern,'gi')}));
$('#count').textContent='版本 '+d.version+'　/　收录 '+d.terms.length+'　待补证 '+d.pending.length;
let chosen=items.find(t=>mistakes(t).length)||items[0],mode='all',writing=false,active=null;
function render(t,hit){
 let main=$('#detail');
 if(!t){main.innerHTML=writing?'<h3>稿件核对</h3><p>粘贴文字后，可从左侧提示回到对应词条和原句。没有提示仍须人工复核。</p>':'<h3>没有匹配的词条</h3><p>请核对拼写或切换到“全部”。</p>';return}
 const specific=new Set(hit?.evidence_ids||[]), ev=t.evidence_ids.map(k=>evidenceById.get(k)).filter(Boolean);
 ev.sort((a,b)=>Number(specific.has(b.evidence_id))-Number(specific.has(a.evidence_id)));
 const edits=d.edits.filter(c=>c.term_id===t.term_id||c.merged_into===t.term_id);
 const status=waiting(t)?'<span class="mark wait">待补证</span>':'<span class="mark">已收录</span>';
 const ab=(t.abbreviations||[]).filter(a=>a.ambiguous);
 let html=(waiting(t)?'':'<button id="copy">复制中英文</button>')+status+'<span class="id">'+esc(t.term_id)+'　/　'+esc(t.scope||t.subfield)+'</span><h1>'+esc(t.zh)+'</h1><h2>'+esc(t.en)+'</h2>';
 if(hit)html+='<div class="limit"><b>第 '+hit.line+' 行 · '+esc(hit.text)+'</b><br>'+esc(hit.action)+'</div>';
 if(!waiting(t))html+='<p class="lead">'+esc(t.definition)+'</p>';
 if(t.aliases.length||old(t).length)html+='<p class="hint">别名与旧编号　'+esc([...t.aliases,...old(t)].join('　·　'))+'</p>';
 for(let c of mistakes(t))html+='<p><span class="mark wait">旧译已修订</span>'+esc(c.from_version)+' 的 '+esc(c.zh)+' / '+esc(c.en)+' 不用于此义。</p>';
 for(let a of ab)html+='<p><span class="mark wait">同形缩写</span>'+esc(a.code)+'　'+esc([...new Set(a.readings.map(r=>r.expansion))].join(' / '))+'</p>';
 html+='<div class="limit"><b>'+(waiting(t)?'补证要求':'使用边界')+'</b>　'+esc(waiting(t)?t.status_reason:t.usage_boundary)+'</div>';
 if(t.sense_note)html+='<p>'+esc(t.sense_note)+'</p>';
 if(edits.length)html+='<details><summary>修订前的用词和修改依据（'+edits.length+'）</summary>'+edits.map(c=>'<p>'+esc(c.before?[c.before.term_id,c.before.zh,c.before.en,c.before.definition].join(' · '):'本轮新增')+'<br>'+esc(c.reason)+'</p>').join('')+'</details>';
 const past=d.checks.filter(c=>c.resolved_id===t.term_id);
 if(past.length)html+='<details><summary>旧稿证据与原登记位置</summary>'+past.map(c=>'<p>'+esc(c.term_id)+'　'+esc(c.reason)+'</p>'+(c.original_evidence||[]).filter(x=>x&&x.quote).map(x=>'<div>'+esc(x.source_id)+' · '+esc(x.locator)+'<br>'+esc(x.quote)+'</div>').join('')).join('')+'</details>';
 if(ev.length)html+='<h3>原文证据　<span class="id">'+ev.length+' 条　/　'+t.evidence_work_count+' 个文献标识</span></h3>';
 for(const e of ev){
   const s=d.sources.find(x=>x.source_id===e.source_id);
   const ref=/^https?:\/\//i.test(s.url)?'<a href="'+esc(s.url)+'" target="_blank" rel="noopener noreferrer">原出处 ↗</a>':esc(s.url);
   html+='<section class="card '+(specific.has(e.evidence_id)?'focus':'')+'"><span class="mark">'+esc(label[e.support_type])+'</span><span class="id">'+esc(e.excerpt_id)+'　'+esc(e.locator)+'</span><blockquote>'+esc(e.quote)+'</blockquote><details><summary>文献与核对说明</summary><p>'+esc(s.citation)+'</p><p>'+ref+'　'+esc(s.reading_scope)+'</p><p>'+esc(s.license||'原权利人保留权利')+'</p><p>'+esc(e.concept_note)+'</p><small>'+esc(e.evidence_id)+'</small></details></section>';
 }
 main.innerHTML=html+'<footer>仅核对所列摘录。收录由整理者判断，尚未经第三方审定。点击原出处会联网。</footer>';
 let b=$('#copy');if(b)b.onclick=async()=>{try{await navigator.clipboard.writeText(t.zh+'（'+t.en+'）');b.textContent='已复制'}catch(e){b.textContent='请手动选择词条'}};
}
function search(){
 document.querySelectorAll('fieldset button').forEach(b=>b.setAttribute('aria-pressed',b.dataset.mode===mode));
 const q=norm($('#query').value);
 const rows=items.filter(t=>(mode==='all'||mode===t.status)&&(words(t).some(w=>norm(w).includes(q))||mistakes(t).some(m=>norm(m.en)===q)));
 const exact=rows.find(t=>words(t).some(w=>norm(w)===q));
 if(!rows.includes(chosen))chosen=exact||rows[0];
 const list=$('#list');list.replaceChildren();
 rows.forEach(t=>{let b=document.createElement('button');b.setAttribute('aria-current',chosen===t);
 const err=mistakes(t).some(c=>norm(c.en)===q);
 b.innerHTML='<small>'+esc(err?'旧译':waiting(t)?'待补证':t.term_id.length<=12?t.term_id:'')+'</small><b>'+esc(t.zh)+'</b><span>'+esc(t.en)+'</span>';b.onclick=()=>{chosen=t;search()};list.append(b)});
 render(chosen);
}
function scan(){
 const rows=[];const list=$('#findings');list.replaceChildren();
 $('#text').value.split(/\r?\n/).forEach((line,i)=>{
   for(let r of ruleSet)for(let m of line.matchAll(r.rx))rows.push({...r,line:i+1,column:Array.from(line.slice(0,m.index)).length+1,text:m[0]});
 });
 rows.sort((a,b)=>a.line-b.line||a.column-b.column);
 $('#flags').textContent=rows.length?rows.length+' 处需核对，点击查看原句。':$('#text').value?'未触发本表规则，仍需人工复核。':'';
 function pick(n){
   active=n;Array.from(list.children).forEach((b,i)=>b.setAttribute('aria-current',n===i));
   const r=rows[n];render(r?items.find(t=>t.term_id===r.term_id):null,r);
 }
 rows.forEach((r,n)=>{const b=document.createElement('button');b.innerHTML='<small>第 '+r.line+' 行　第 '+r.column+' 列</small><strong>'+esc(r.text)+'</strong><span>'+esc(r.action)+'</span>';b.onclick=()=>pick(n);list.append(b)});
 pick(0);
}
function show(on){writing=on;$('#search').hidden=on;$('#draft').hidden=!on;$('#draftTab').setAttribute('aria-pressed',on);$('#searchTab').setAttribute('aria-pressed',!on);on?scan():search()}
document.querySelectorAll('fieldset button').forEach(b=>b.onclick=()=>{mode=b.dataset.mode;chosen=null;search()});
$('#query').oninput=()=>{chosen=null;search()};$('#text').oninput=scan;
$('#draftTab').onclick=()=>show(true);$('#searchTab').onclick=()=>show(false);show(false);
</script>
</body></html>
"""

def render(case):
    def read(key):return json.loads((case/(key+'.json')).read_bytes())
    table=read('terms');pending=read('pending')['terms'];changes=read('changes')
    ev=read('evidence')['evidence']
    sources=[{k:s.get(k) for k in ('source_id','citation','url','reading_scope','license')} for s in read('sources')['sources']]
    edits=[{k:c.get(k) for k in ('term_id','before','reason','merged_into')} for c in changes['changes']]
    data=dict(terms=table['terms'],pending=pending,version=table['library_version'],merged=table.get('merged_ids',{}),
              evidence=ev,sources=sources,edits=edits,checks=changes.get('old_evidence_checks',[]),rules=draft_rules(table['terms']+pending,ev))
    return PAGE.replace('PAYLOAD',json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c'))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case',type=Path)
    parser.add_argument('out',type=Path)
    args=parser.parse_args()
    with args.out.open('xb') as f:f.write(render(args.case).encode('utf8'))
