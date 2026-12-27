"""Contextual review v2.1.0. Python >=3.9 standard library. No model calls or network."""
import sys
sys.dont_write_bytecode=True
import argparse
import hashlib
import json
import os
import platform
import re
import tempfile
from pathlib import Path
from zipfile import BadZipFile
from xml.etree.ElementTree import ParseError
from word import read_doc, locate, render, inventory, catalogue, note_context

VERSION='2.1.0'
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def unique(items):
    obj={}
    for k,v in items:
        if k in obj:raise ValueError('重复 JSON 键 '+k)
        obj[k]=v
    return obj
def load(f):
    return json.loads(f.read_text(encoding='utf-8-sig'),object_pairs_hook=unique)
def load_draft(f):
    """Recover a trailing separator only where the JSON parser reports it. Do not alter string data."""
    s=f.read_text(encoding='utf-8-sig')
    for fixed in range(9):
        try:return json.loads(s,object_pairs_hook=unique),fixed
        except json.JSONDecodeError as exc:
            i=exc.pos
            if i<len(s) and s[i] in ']}':i=len(s[:i].rstrip())-1
            if (fixed==8 or i<1 or not re.match(r',\s*[\]}]',s[i:])
                    or s[:i].rstrip().endswith((',','[','{',':'))):raise
            s=s[:i]+s[i+1:]
def require(ok,reason):
    if not ok:raise ValueError(reason)
def save(path,obj,compact=True):
    path.parent.mkdir(parents=True,exist_ok=True)
    raw=(json.dumps(obj,ensure_ascii=False,indent=None if compact else 2,separators=(',',':'),allow_nan=False)+'\n').encode()
    fd,tmp=tempfile.mkstemp(dir=str(path.parent))
    try:
        with os.fdopen(fd,'wb') as stream:stream.write(raw)
        require(load(Path(tmp))==obj,'回读失败')
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def resolve_doc(path,rel,alternate,expected):
    if alternate:return alternate,'调用方指定'
    if rel and (path.parent/rel).is_file():return path.parent/rel,'清单路径'
    files=[f for d in (path.parent,path.parent/'materials') if d.is_dir() and not d.is_symlink()
           for f in d.iterdir() if f.is_file() and not f.is_symlink()
           and f.suffix.lower()=='.docx' and not f.name.startswith('~$')]
    if expected:files=[f for f in files if sha(f)==expected]
    if len(files)==1 and (not rel or expected):
        return files[0],'同版摘要定位' if expected else '该案目录及 materials 中的唯一 Word，须核实'
    if not rel:
        raise ValueError('未指定 Word 路径且可用原稿数量为 '+str(len(files))+'，请核实后用 --docx 指定')
    raise ValueError('缺少原稿 '+str(rel)+'，不能核实候选编号、语境或作者范围')

def prepare(path,alternate=None):
    cfg=load(path)
    case=cfg['case_id']
    require(isinstance(case,str) and case.strip(),'缺案例编号')
    obj=cfg.get('material',cfg.get('docx',{}))
    if isinstance(obj,str):obj={'path':obj}
    rel=obj.get('path') or obj.get('filename')
    expected=obj.get('sha256','').lower()
    f,method=resolve_doc(path,rel,alternate,expected)
    require(f.is_file(),'缺少原稿 '+str(rel or f.name)+'，不能核实候选编号、语境或作者范围')
    digest=sha(f)
    require(not expected or digest==expected,'Word SHA-256 不符，需核实材料版本。实际 '+digest)
    source=dict(version=VERSION,python=platform.python_version(),input_sha256=sha(path),
                document=f.name,docx_sha256=digest,selection=method,hash_check='一致' if expected else '未提供对照值')
    ps,hs,notes,issues=read_doc(f)
    require(any(p['text'].strip() for p in ps.values()),'无可读 Word 正文')
    for k in ['common_task','common_output']:
        if cfg.get(k):
            ref=path.parent/cfg[k]
            if ref.is_file():source[k+'_sha256']=sha(ref)
            else:issues.append('缺少 '+k+'，核对是否已由调用方直接给出')
    guide=catalogue(ps,case)
    groups=locate(cfg,ps,hs,notes,issues,guide)
    roster={}
    for row in cfg.get('candidates',[]) or []:
        if isinstance(row,str):row={'id':row}
        ident=row.get('id',row.get('candidate_id'))
        require(ident and ident not in roster,'清单缺编号或重复')
        roster[ident]=row
    locked=list(cfg.get('locked_ids',[]))
    lock=re.compile(r'(?:^|[，；。])\s*(?:整项|整条候选|本候选)(?:逐字)?锁定[。；，]?\s*$')
    for ident,entries in guide.items():
        # An explicit whole-item lock only. "术语锁定" or "不得丢失数据" is not a full lock.
        if len(entries)==1 and any(lock.search(ps[r]['text'])
                                   for r in entries[0]['refs'] if ps[r]['text']!=entries[0]['quote']):
            if ident not in locked:locked.append(ident)
    for m in hs.values():
        if len(m['ids'])==1 and any(lock.search(notes.get(n,'')) for n in m['notes']):
            if m['ids'][0] not in locked:locked.append(m['ids'][0])
    context=note_context(ps,hs,notes)
    return dict(case_id=case,source=source,ps=ps,hs=hs,notes=notes,issues=issues,groups=groups,note_context=context,
                roster=roster,locked_ids=locked,guide=guide,config=cfg)

def failed(path,exc):
    try:x=load(path)
    except Exception:x={}
    x=x if isinstance(x,dict) else {}
    return dict(case_id=x.get('case_id'),result=[],evidence={'version':VERSION,'input_sha256':sha(path) if path.is_file() else None,
        'declared_material':x.get('material',{}),'observed_groups':[g.get('id') for g in x.get('candidate_groups',[]) if isinstance(g,dict)] if isinstance(x.get('candidate_groups'),list) else []},
        status='无法判断',uncertainties=[str(exc),'未据题名、组成员或题面描述代填原稿判决。'])

def tokens(value):
    if isinstance(value,list): return value
    require(isinstance(value,str),'引用索引应为空串或用空格分隔')
    return [k for k in re.split(r'[\s,，、]+',value) if k]
def cite(pack,k,marks):
    if k in pack['notes']:
        item={'ref':k,'location':'原生批注','quote':pack['notes'][k]}
        targets=pack.get('note_context',{}).get(k)
        if targets:
            item['targets']=targets
            # Readers should be able to find the right occurrence even when
            # two caption strings are identical and the comment IDs run backwards.
            if len(targets)==1 and len(targets[0]['text'])<=32:
                t=targets[0]
                s=t['text']
                full=pack['ps'][t['p']]['text']
                occurrence=full[:t['start']].count(s)+1
                which=f'第{occurrence}处' if full.count(s)>1 else ''
                item['location']=f"原生批注 · {t['p']} 内{which}“{s}”"
        return item
    require(k in pack['ps'],'不存在的证据索引 '+str(k))
    p=pack['ps'][k]
    text=p['text']
    require(text.strip(),'不可引用空段 '+k)
    here=[x for x in marks if x['p']==k]
    a,b=0,len(text)
    if len(text)>340 and here:
        # Keep the rest of the sentence, especially any trailing limitation.
        # Include an adjacent caption in the excerpt even across a quotation.
        left=min(x['start'] for x in here)
        right=max(x['end'] for x in here)
        ends=[0]+[m.end() for m in re.finditer(r'[。！？!?\n][”’」』）)]*',text)]+[len(text)]
        a=max(x for x in ends if x<=left)
        b=min(x for x in ends if x>=right)
        if a and b-a<120:
            prev=max(x for x in ends if x<a)
            if a-prev<=100:a=prev
        if b<len(text) and b-a<120:
            nxt=min(x for x in ends if x>b)
            if nxt-b<=120:b=nxt
    return dict(ref=k,location=p['place'],section=p['section'],start=a,quote=text[a:b])

# Scope reminders that cite a paragraph and give two counts must point
# to the literal source. Only align a complete pair with identical units
# and a unique frame, never infer a value or correct a scientific claim.
NUMBER=r'(?:\d+(?:\.\d+)?|[零〇一二三四五六七八九十百千万亿两]+)'
PAIR=(r'(?P<a>'+NUMBER+r')\s*(?P<unit>[a-zA-Z%％]+|[\u4e00-\u9fff]{1,3}?)'
      r'(?P<link>\s*(?:之中|当中|中|里|内|到|至|降至|升至|增至|减至|→)(?:有|仅|只)?\s*)'
      r'(?P<b>'+NUMBER+r')\s*(?P=unit)')
COUNT_REF=re.compile(r'(?<![A-Za-z0-9_-])(?P<ref>P[1-9]\d*)(?P<sep>\s*[的:：]?\s*)(?P<value>'+PAIR+r')')
def sourced_counts(text,ps,ident,alignments):
    def align(m):
        ref=m['ref']
        if ref not in ps:return m[0]
        original=ps[ref]['text']
        pattern=NUMBER+r'\s*'+re.escape(m['unit']+m['link'])+NUMBER+r'\s*'+re.escape(m['unit'])
        candidates=list(dict.fromkeys(re.findall(pattern,original)))
        if m['value'] in candidates:return m[0]
        require(len(candidates)==1,ident+' 保护栏所指 '+ref+' 的数量组合不能唯一核回，请改用原文或仅写段号与指标名称')
        exact=candidates[0]
        alignments.append(dict(candidate_id=ident,field='protect',ref=ref,quote=exact))
        return ref+m['sep']+'“'+exact+'”'
    return COUNT_REF.sub(align,text)

def assemble(pack,draft):
    """Validate structure and literal anchors. Semantic review remains with the caller."""
    if isinstance(draft,list):draft={'rows':draft}
    require(isinstance(draft,dict) and isinstance(draft.get('rows'),list),'需要 rows 数组')
    require(not (set(draft)-{'rows','skip','unresolved','uncertainties','run','checks','scope','anchors'}),'存在未知草稿字段')
    hs,ps=pack['hs'],pack['ps']
    seen=set()
    used=set()
    rows=[]
    alignments=[]
    skipped=draft.get('skip',{})
    lost=draft.get('unresolved',{})
    doubts=draft.get('uncertainties',[])
    overrides=draft.get('anchors',{})
    require(isinstance(overrides,dict),'anchors 应为编号到高亮号的映射')
    require(isinstance(doubts,list) and all(isinstance(s,str) and s.strip() for s in doubts),'uncertainties 应列出事实')
    for mapping in (skipped,lost):
        require(isinstance(mapping,dict) and all(isinstance(v,str) and v.strip() for v in mapping.values()),'排除/缺项须逐一解释')
    require(set(skipped)<=set(hs),'skip 含未知高亮')
    expected=set(pack['roster'])|set(pack['groups'])
    if not pack['roster']:expected.update(pack.get('guide',{}))
    bound=inventory(pack)
    for ident,seq in bound.items():
        if pack['roster'] and ident not in pack['roster']:continue
        expected.add(ident)
        if ident not in lost:
            require(not set(seq)&set(skipped),ident+' 有编号锚点被跳过。candidate_groups 只补充组信息，逐一处理全部编号。若确有冲突，核实清单并登记未决。')
    for h,m in hs.items():
        if h not in skipped and not pack['roster']:expected.update(m['ids'])
    for row in draft['rows']:
        if isinstance(row,list) and len(row)==7:
            ident,verdict,feature,role,why,action,protect=row
            row=[ident,overrides.get(ident,'auto'),feature,verdict,role,'',why,action,protect]
        require(isinstance(row,list) and len(row)==9,'每行九列，检查 '+str(row)[:45])
        ident,refs,feature,verdict,role,extra,why,action,protect=row
        for x in (ident,feature,role,why,action,protect):
            require(isinstance(x,str) and x.strip() and x.strip() not in ('无','略','待定','...','同上','N/A'),'缺必需字段 '+str(ident))
        require(verdict in ('应修改','应保留'),ident+' 判断须严格二选一')
        protect=sourced_counts(protect,ps,ident,alignments)
        require(ident not in seen and ident not in lost,ident+' 重复或同时标作无法定位')
        if pack['roster']:require(ident in pack['roster'],ident+' 超出输入清单')
        if ident in pack['locked_ids'] or pack['roster'].get(ident,{}).get('locked') is True:
            require(verdict=='应保留',ident+' 已锁定')
        require(not re.search(r'(改写为|替换为|建议改为|润色后|改成|重写为|改后)[：:“「『"]',action),ident+' 不交付替换稿')
        seq=bound.get(ident,[]) if refs=='auto' else tokens(refs)
        require(seq and len(seq)==len(set(seq)),ident+' 缺少或重复定位')
        marks=[]
        guide=pack.get('guide',{}).get(ident,[])
        proof=ident in pack['roster'] or ident in pack['groups'] or bool(guide)
        for h in seq:
            require(h in hs and h not in used and h not in skipped,ident+' 未知、重复使用或排除的锚点 '+h)
            m=hs[h]
            require(not m['ids'] or ident in m['ids'],ident+' 与 '+h+' 的编号冲突 '+str(m['ids']))
            proof=proof or ident in m['ids']
            used.add(h)
            marks.append(dict(ref=h,p=m['p'],start=m['start'],end=m['end'],text=m['text'],notes=m['notes']))
            require(ps[m['p']]['text'][m['start']:m['end']]==m['text'],h+' 锚点文本不符')
        if ident in pack['groups']:
            group=pack['groups'][ident]
            require(group and all(h in seq for h in group),ident+' 组成员缺失或未可靠定位')
        # A reason may mention an index even when the model omitted it in column six.
        cited=re.findall(r'(?<![A-Za-z0-9_-])(?:P[1-9]\d*|N\d+)(?![A-Za-z0-9_-])',
                         ' '.join((role,why,action,protect)))
        linked=[]
        for m in marks:
            linked.extend(hs[m['ref']].get('preceding_notes',[]))
            for note in m['notes']:
                txt=pack['notes'].get(note,'')
                if re.sub(r'候选(?:编号)?|[\s，,、。：:；;【】\[\]（）()]','',txt.replace(ident,'')):
                    linked.append(note)
        guidance=guide[0]['refs'] if len(guide)==1 else []
        refs=list(dict.fromkeys([m['p'] for m in marks]+tokens(extra)+cited+linked+guidance))
        evidence=[cite(pack,k,marks) for k in refs]
        if not proof:
            require(any(re.search(re.escape(ident)+r'(?![0-9A-Za-z])',e['quote']) for e in evidence),ident+' 未找到编号依据。补引含编号的清单或批注')
        require(set(bound.get(ident,[]))<=set(seq),ident+' 还有同号高亮未合并')
        if ident in pack['groups']:
            require(not re.search('连续.{0,4}段首',feature) or re.search('非连续|不是连续|并非连续|不等同|不属于',feature),ident+' 请核实段落，段内序号不能称为连续段首')
        seen.add(ident)
        rows.append(dict(candidate_id=ident,observed_feature=feature,verdict=verdict,contextual_function=role,
                         anchors=marks,evidence=evidence,rationale=why,handling_direction=action,protect=protect))
    require(set(overrides)<=seen,'anchors 中的编号没有判断行')
    require(not set(hs)-used-set(skipped),'未处理高亮 '+str(sorted(set(hs)-used-set(skipped))))
    require(not expected-seen-set(lost),'缺少输入编号 '+str(sorted(expected-seen-set(lost))))
    require(rows or lost or doubts,'无可确认的候选，说明材料问题')
    if pack['issues'] and not draft.get('checks') and not doubts:
        raise ValueError('须说明 CHECK 的核对结果或未决影响')
    if pack['roster']:
        require(set(lost)<=set(pack['roster']),'未决编号超出清单')
    if lost:doubts=doubts+[k+' '+v for k,v in lost.items()]
    state='无法判断' if not rows else ('部分完成' if lost or doubts else '成功')
    meta=dict(pack['source'],anchor_index='P 按正文与表格统一顺序，T/R/C 为表、行、单元格。字符偏移从0开始，右端不含。H 为黄色片段，N 为原生批注。',
              candidates=[row['candidate_id'] for row in rows],highlight_count=len(hs),excluded=skipped,groups=pack['groups'],
              scope=draft.get('scope','依 Word 委托范围'),checks=draft.get('checks',''),warnings=pack['issues'],
              run=draft.get('run','由宿主执行，模型与随机配置未报告'))
    if alignments:meta['sourced_counts']=alignments
    return dict(case_id=pack['case_id'],result=rows,evidence=meta,status=state,uncertainties=doubts)

def main():
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest='cmd',required=True)
    p=sub.add_parser('read')
    p.add_argument('input',type=Path)
    p.add_argument('packet',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--docx',type=Path)
    p=sub.add_parser('build')
    p.add_argument('packet',type=Path)
    p.add_argument('draft',type=Path)
    p.add_argument('output',type=Path)
    a=parser.parse_args()
    files=[v.resolve() for v in vars(a).values() if isinstance(v,Path)]
    require(len(set(files))==len(files) and a.output.suffix=='.json' and a.packet.suffix=='.json','使用不同的输入与输出路径，工作包和结果须为 JSON')
    if a.cmd=='read':
        if a.input.is_dir():
            entries=[a.input/n for n in ('input.json','case.json') if (a.input/n).is_file()]
            require(len(entries)==1,'本案目录应有一份 input.json 或 case.json，若并存请核对后传明确文件名')
            a.input=entries[0]
            require(a.input.resolve() not in files,'禁止覆盖输入文件')
        try:pack=prepare(a.input,a.docx)
        except (OSError,ValueError,KeyError,TypeError,AttributeError,RuntimeError,BadZipFile,ParseError) as e:
            out=failed(a.input,e)
            save(a.output,out)
            print('STOP',json.dumps(out,ensure_ascii=False))
            return 2
        save(a.packet,pack,compact=False)
        print('原件',pack['source']['document'],pack['source']['selection'],pack['source']['hash_check'])
        print('委托配置',json.dumps(pack['config'],ensure_ascii=False,separators=(',',':')))
        render(pack)
    else:
        pack=load(a.packet)
        draft,n=load_draft(a.draft)
        out=assemble(pack,draft)
        if n:
            out['evidence']['draft_trailing_commas']=n
            print('草稿解析时排除末尾多余逗号',n)
        for fix in out['evidence'].get('sourced_counts',[]):
            print('请核保护栏按原段取回的数量',fix['candidate_id'],fix['ref'],fix['quote'])
        save(a.output,out)
        print(out['case_id'],out['status'],len(out['result']),'rows',out['evidence']['candidates'],'sha256',sha(a.output))
        for r in load(a.output)['result']:
            print(r['candidate_id'],r['verdict'],','.join(e['ref'] for e in r['evidence']),
                  r['handling_direction'],'｜',r['protect'])
    return 0
if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    try:sys.exit(main())
    except (ValueError,TypeError,AttributeError,KeyError,IndexError,OSError) as exc:
        print('CHECK:',exc,file=sys.stderr)
        sys.exit(1)
