"""Generate one searchable local HTML from an actual PoreLex output directory."""
import json,argparse
from pathlib import Path
page="""<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'">
<title>孔结构与气体吸附 · 中英术语库</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f6f6f2;color:#172e37;font:15px/1.65 'Segoe UI','Microsoft YaHei',sans-serif}button,input{font:inherit;color:inherit}button{cursor:pointer}header{border-bottom:1px solid #becfc8;background:#14353a;color:white}header>div,main{max-width:1220px;margin:auto;padding:22px 4%}header>div{display:flex;justify-content:space-between;align-items:center;gap:12px}
small,.id{font:12px/1.6 Consolas,monospace;letter-spacing:.07em;color:#486368}header small{font-size:13px;color:#ade3cc}header b{font-size:19px}#counts{font-size:14px;color:#c8ebe2}main{display:grid;grid-template-columns:minmax(246px,28%) 1fr;gap:4%;padding-top:32px}
aside{min-width:0}input{width:100%;background:white;padding:11px 12px;border:1px solid #8aa09f;border-radius:6px}nav{display:flex;gap:5px;margin:13px 0}button{border:none;background:transparent;border-radius:5px;padding:6px 10px}nav button{font-size:13px}nav button[aria-pressed=true]{background:#20594e;color:white}
#list button{display:block;width:100%;padding:13px 14px;text-align:left;border-bottom:1px solid #dae1dc;border-radius:0}#list button[aria-current=true]{background:#dcefe6;box-shadow:inset 3px 0 #177657}#list button:hover{background:#e6eeea}#list span{display:block;font-size:14px;color:#486368;line-height:1.3}#list small{float:right}article{min-width:0;overflow-wrap:anywhere}h1{font-size:32px;letter-spacing:-.03em;margin:8px 0 0}h2{font:26px Georgia,serif;color:#166556;margin:0 0 16px}h3{font-size:16px;margin:23px 0 6px}p{margin:4px 0 12px}#copy{float:right;border:1px solid #246959;color:#195447;font-size:13px;background:white}
.mark{display:inline-block;border-radius:3px;background:#dbefe3;color:#125745;font-size:12px;padding:2px 8px;margin-right:6px}.wait{background:#fbebcf;color:#8a551c}.boundary{border-left:3px solid #c38c3e;background:#fff9e9;padding:12px 18px;margin:16px 0 12px}
.card{border:1px solid #d9e0dd;background:white;border-radius:7px;margin:9px 0;padding:13px 17px}.card .id{letter-spacing:0}blockquote{margin:8px 0 4px;font:17px/1.6 Georgia,'Microsoft YaHei',serif}details{margin-top:9px;color:#465d63;font-size:13px}summary{cursor:pointer}#list b{font-size:16px}footer{color:#617472;padding:24px 0;font-size:13px}
@media(max-width:730px){header>div{display:block;padding:14px 5%}header b{font-size:17px}main{display:block;padding:18px 5%}#list{max-height:178px;overflow:auto;border:1px solid #d9e0dd}#list button{padding:9px 13px}article{padding-top:24px}h1{font-size:26px}h2{font-size:21px}.id{font-size:11px}#copy{margin-top:4px}}
</style>
<header><div><div><small>PORELEX　/　中英术语库</small><br><b>多孔材料的气体吸附与孔结构表征</b></div><div id="counts"></div></div></header>
<main><aside><input type="search" id="query" placeholder="查词、英文搭配、简称或旧号" aria-label="检索术语">
<nav aria-label="收录状态"><button data-mode="all">全部</button><button data-mode="collected">已收录</button><button data-mode="pending">待补证</button></nav>
<div id="list"></div></aside><article aria-live="polite" id="detail"></article></main>
<script type="application/json" id="data">PAYLOAD</script>
<script>
const $=s=>document.querySelector(s), d=JSON.parse($('#data').textContent), items=[...d.terms.terms,...d.pending.terms];
const esc=s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const all=Object.entries(d.terms.merged_ids||{}), old=t=>all.filter(([i,k])=>k===t.term_id).map(a=>a[0]);
const waiting=t=>t.status==='pending', label={term_usage:'用法',definition:'定义',bilingual_mapping:'双语对应'};
$('#counts').textContent=d.terms.library_version+'　 /　收录 '+d.terms.terms.length+'　待补证 '+d.pending.terms.length;
let chosen=items.find(t=>t.zh==='孔容')||items[0], mode='all';
function paint(){
 document.querySelectorAll('nav button').forEach(b=>b.setAttribute('aria-pressed',b.dataset.mode===mode));
 const q=$('#query').value.toLowerCase().trim(), rows=items.filter(t=>(mode==='all'||mode===t.status)&&[t.zh,t.en,t.term_id,...t.aliases,t.example?.zh||'',t.example?.en||'',...(t.abbreviations||[]).map(a=>a.code),...old(t)].some(w=>String(w).toLowerCase().includes(q)));
 if(!rows.includes(chosen))chosen=rows[0];
 const list=$('#list');list.replaceChildren();
 rows.forEach(t=>{let b=document.createElement('button');b.setAttribute('aria-current',chosen===t);b.innerHTML='<small>'+esc(t.term_id.length<12?t.term_id:'PL')+'</small><b>'+esc(t.zh)+'</b><span>'+esc(t.en)+'</span>';b.onclick=()=>{chosen=t;paint()};list.append(b)});
 let t=chosen, main=$('#detail');if(!t){main.innerHTML='<h3>没有匹配的词条</h3><p>试试中文简称，或切换到“全部”。</p>';return}
 const evidence=t.evidence_ids.map(id=>d.evidence.evidence.find(e=>e.evidence_id===id)).filter(Boolean), aliases=t.aliases.concat(old(t));
 const edits=d.changes.changes.filter(c=>c.term_id===t.term_id||c.merged_into===t.term_id);
 const status=waiting(t)?'<span class="mark wait">待补证</span>':'<span class="mark">已收录</span>';
 const short=(t.abbreviations||[]).find(a=>a.ambiguous&&a.code.toLowerCase()===q);
 let html=(waiting(t)||short?'':'<button id="copy">复制中英文</button>')+status+'<span class="id">'+esc(t.term_id)+'　 /　'+esc(t.scope||t.subfield)+'</span><h1>'+esc(t.zh)+'</h1><h2>'+esc(t.en)+'</h2>';
 if(short)html+='<div class="boundary"><b>缩写有多义，请先核对原文</b><br>'+short.readings.map(r=>esc(r.expansion)+' · '+esc(d.evidence.evidence.find(e=>e.evidence_id===r.evidence_id)?.locator)).join('<br>')+'</div>';
 if(aliases.length)html+='<p>别名与旧编号　'+esc(aliases.join('　·　'))+'</p>';
 html+=waiting(t)?'<div class="boundary">'+esc(t.status_reason)+'</div>':'<p>'+esc(t.definition)+'</p><div class="boundary"><b>使用边界</b>　'+esc(t.usage_boundary)+'</div>';
 if(!waiting(t)&&t.example){
  html+='<section class="card"><span class="mark">编者搭配</span><b>'+esc(t.example.zh)+'</b><br>'+esc(t.example.en)+'</section>';
  if(t.sense_note)html+='<p>'+esc(t.sense_note)+'</p>';
  html+='<h3>对照两种语言</h3>';
  for(const pair of t.usage_pairs||[]){
   const z=evidence.find(e=>e.evidence_id===pair.zh_evidence), en=evidence.find(e=>e.evidence_id===pair.en_evidence);
   if(z&&en)html+='<section class="card"><small>'+esc(z.source_id)+' · '+esc(z.locator)+(z===en?'':' / '+esc(en.locator))+'</small><blockquote>'+esc(z.quote)+'</blockquote>'+(z===en?'':'<blockquote>'+esc(en.quote)+'</blockquote>')+'</section>';
  }
 }
 if(edits.length)html+='<details><summary>查看修订依据（'+edits.length+'）</summary>'+edits.map(c=>'<p>'+esc(c.before?[c.before.term_id,c.before.zh,c.before.en,c.before.definition].join(' · '):'本轮新增')+'<br>'+esc(c.reason)+'</p>').join('')+'</details>';
 html+='<h3>原文证据　<span class="id">'+evidence.length+' 条　/　'+t.evidence_work_count+' 个文献标识</span></h3>';
 for(const e of evidence){
   const s=d.sources.sources.find(x=>x.source_id===e.source_id);
   html+='<section class="card"><span class="mark">'+esc(label[e.support_type])+'</span><span class="id">'+esc(e.excerpt_id)+'　'+esc(e.locator)+'</span><blockquote>'+esc(e.quote)+'</blockquote><details><summary>文献与核对说明</summary><p>'+esc(s.citation)+'</p><p>'+esc(s.url)+'</p><p>'+esc(s.license||'原作者保有文献权利')+'</p>'+esc(s.reading_scope)+'<p>'+esc(e.concept_note)+'</p></details></section>';
 }
 main.innerHTML=html+'<footer>仅核对所列摘录。收录由整理者判断，尚未经第三方审定。</footer>';
 let b=$('#copy');if(b)b.onclick=async()=>{try{await navigator.clipboard.writeText(t.zh+'（'+t.en+'）');b.textContent='已复制'}catch(e){b.textContent='请手动选择词条'}};
}
document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>{mode=b.dataset.mode;paint()});
$('#query').oninput=paint;paint();
</script></html>"""
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case',type=Path)
    parser.add_argument('out',type=Path)
    args=parser.parse_args()
    data={k:json.loads((args.case/(k+'.json')).read_bytes()) for k in ['terms','pending','evidence','changes','sources']}
    payload=json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    with args.out.open('x',encoding='utf8') as f:f.write(page.replace('PAYLOAD',payload))

