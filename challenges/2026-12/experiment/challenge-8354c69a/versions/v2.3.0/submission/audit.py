"""Inventory a case and leave a small, honest checkpoint. Run 'audit.py check' after writing the actual answer."""
from __future__ import annotations
import argparse, json, re, sys, zipfile, shutil
from pathlib import Path, PurePosixPath
from collections import Counter
from records import read,sha,book,table,column,pdf_pages,grid,dump
TEXT={'.txt','.tsv','.csv','.dat','.asc','.log','.md','.m','.r','.py','.json','.yaml','.yml','.ipynb','.tex','.jsonl','.tab'}
SHEETS={'.xlsx','.xlsm','.xls'}
def defaults():
    if Path('/input/case.json').is_file() and Path('/app').is_dir(): return '/input','/app/work','/app/output'
    if Path('input').is_dir(): return 'input','work','output'
    return '/input','/app/work','/app/output'
def abbr(x,n=260):
    s=str(x)
    return s if len(s)<=n else s[:n]+'…'
def load_json(p): return json.loads(p.read_text('utf-8-sig'),parse_constant=lambda x:(_ for _ in ()).throw(ValueError(x)))
def archive(zfile,dest):
    with zipfile.ZipFile(zfile) as z:
        members=[e for e in z.infolist() if not e.is_dir()]
        if len(members)>4000 or sum(e.file_size for e in members)>400_000_000: raise ValueError('archive limit')
        paths=set()
        for m in members:
            p=PurePosixPath(m.filename.replace('\\','/'))
            if not p.parts or '..' in p.parts or ':' in str(p) or p.is_absolute() or str(p).casefold() in paths or (m.external_attr>>28)==10:
                raise ValueError('ambiguous or unsafe zip entry')
            paths.add(str(p).casefold())
        files=[]
        for m in members:
            f=dest/PurePosixPath(m.filename.replace('\\','/'))
            if not f.resolve().is_relative_to(dest.resolve()): raise ValueError('zip path')
            f.parent.mkdir(parents=True,exist_ok=True)
            with z.open(m) as a, f.open('wb') as b: shutil.copyfileobj(a,b)
            files.append(f)
    return files

def row_view(s):
    byrow={}
    for i,j,v,f,fmt in s['cells']:
        cell=column(j)
        display=str(v) if v is not None else '?'
        if f: display+=' ['+f+']'
        if '%' in fmt: display+=' {'+fmt+'}'
        byrow.setdefault(i,[]).append(cell+'='+display.replace('\n','↵').replace('\t',' '))
    return [str(i)+'\t'+'\t'.join(byrow[i]) for i in sorted(byrow)]

def scan(I,W,O):
    W.mkdir(parents=True,exist_ok=True);O.mkdir(parents=True,exist_ok=True)
    if not I.is_dir(): raise SystemExit('input missing: '+str(I))
    case=load_json(I/'case.json') if (I/'case.json').is_file() else {}
    cid=case.get('case_id')
    print('case_id',cid,'| contract',abbr(json.dumps(case.get('output_contract'),ensure_ascii=False),2400))
    rest={k:v for k,v in case.items() if k not in ['case_id','output_contract']}
    print('case',abbr(json.dumps(rest,ensure_ascii=False),1350))
    if (I/'task.md').exists(): print('task',abbr(read(I/'task.md')[0],1500))
    if not (O/'result.json').exists():
        dump(O/'result.json',dict(case_id=cid,status='partial',sources=[],uncertainty=['Inventory only. No scientific interpretation completed.'],changes=[]))
    lines=[]; fault=[]; inv=[]; examples=Counter();headers={};timed={}
    from links import timed_table,describe_times
    from contrast import paired_table,paired_note
    def capture_pairs(raw,label,name):
        try:
            comp=paired_table(raw,label)
            if comp is None:return False
            dump(W/(name+'_pairs.json'),comp)
            lines.insert(0,name+'_pairs.json 试算，先核对批内配对、重读与误差定义。\n'+abbr(paired_note(comp),1550))
        except (ValueError,TypeError,KeyError,ArithmeticError) as exc:
            lines.insert(0,label+' 发现配对字段，无法可靠聚合，暂缓逐行推断。'+abbr(exc))
        return True
    if not (I/'task.md').exists() and Path('task.md').is_file():
        print('task',abbr(read(Path('task.md'))[0],1500))
    items=[(f, f.relative_to(I).as_posix()) for f in sorted(I.rglob('*')) if f.is_file() and not f.is_symlink() and f.resolve().is_relative_to(I.resolve())]
    for idx,(p,rel) in enumerate(items,1):
        ext=p.suffix.lower(); key='source%04d'%idx
        d=dict(id=key,file=rel,bytes=p.stat().st_size,sha256=sha(p))
        inv.append(d)
        try:
            if ext in SHEETS:
                d['sheets']=[]
                for j,s in enumerate(book(p),1):
                    name=key+'_'+str(j)
                    dump(W/(name+'.json'),s)
                    preview=row_view(s)
                    if any(isinstance(v,str) and v.strip().lower() in ('pair_id','pair','matched_id','配对编号') for i,c,v,form,fmt in s['cells'] if i<=15):
                        g=grid(s)
                        for no,row in sorted(g.items())[:15]:
                            if any(str(v).strip().lower() in ('pair_id','pair','matched_id','配对编号') for v in row.values()):
                                columns=list(row.keys())
                                block=[(i,[r.get(col) for col in columns]) for i,r in sorted(g.items()) if i>=no]
                                capture_pairs(block,rel+'!'+s['name']+'!R',name)
                                break
                    (W/(name+'.tsv')).write_text('\n'.join(preview)+'\n','utf8')
                    a=dict(ref=name,sheet=s['name'],visibility=s['state'],rows=len(preview),cells=len(s['cells']),formulas=sum(x[3] is not None for x in s['cells']),uncached=sum(x[3] is not None and x[2] is None for x in s['cells']))
                    d['sheets'].append(a)
                    lines.append(f'{name} {rel}!{s["name"]} rows={len(preview)} cells={a["cells"]} formulas={a["formulas"]} uncached={a["uncached"]}\n'+abbr('\n'.join(preview[:4]),430))
            elif ext=='.pdf':
                pages,d['reader']=pdf_pages(p)
                d.update(pages=len(pages),blank=[i+1 for i,x in enumerate(pages) if not x.strip()])
                (W/(key+'.txt')).write_text('\n'.join(f'p{i}:L{j}\t{line}' for i,text in enumerate(pages,1) for j,line in enumerate(text.splitlines(),1) if line.strip()),'utf8')
                lines.append(f'{key}.txt {rel} {len(pages)} pages, blank text {d["blank"]}. Search by terms then verify the page.')
            elif ext=='.zip' and '!' not in rel:
                dest=W/(key+'_files')
                items.extend((f,rel+'!'+f.relative_to(dest).as_posix()) for f in archive(p,dest))
                lines.append(f'{key}_files {rel}: extracted under work/')
            elif ext in TEXT or not ext:
                if p.name in ('task.md','case.json'): continue
                script=ext in ('.m','.r','.py','.md','.yaml','.yml','.tex')
                raw,enc=read(p,None if script else 32000)
                if '\x00' in raw: raise ValueError('binary stream')
                d['encoding']=enc
                pre=[f'L{i} {t}' for i,t in enumerate(raw.splitlines(),1) if t.strip()]
                if script:
                    (W/(key+'.txt')).write_text('\n'.join(pre),'utf8')
                    lines.append(key+'.txt '+rel+'\n'+abbr('\n'.join(pre),1350))
                else:
                    group=(p.parent.name,ext)
                    head=[t.strip()[:250] for t in raw.splitlines()[:10] if t.strip() and re.search(r'[A-Za-z\u4e00-\u9fff%µμ°]',re.sub(r'\d[eE][+-]?\d+','',t))]
                    if head: headers.setdefault((group,tuple(head[:4])),[]).append(rel)
                    examples[group]+=1
                    has_pairs=False
                    if ext in ('.csv','.tsv') and d['bytes']<=2_000_000 and pre:
                        h=pre[0].lower()
                        if any(x in h for x in ('pair','matched_id','配对编号')):
                            has_pairs=capture_pairs(table(p)[0],rel+':L',key)
                        if 'run' in h and 'channel' in h:
                            try:
                                pair=timed_table(p,rel)
                                if pair:timed.setdefault(pair[0],[]).append(pair[1])
                            except (ValueError,KeyError) as exc:lines.append(f'{rel} skipped timed comparison: {abbr(exc)}')
                    if examples[group]<=2:
                        lines.append(f'{rel} {enc}\n'+abbr('\n'.join(pre[:18]),840))
                        if not has_pairs and ext in ('.csv','.tsv') and d['bytes']<2_000_000:
                            from contrast import sensor,concise
                            try:
                                comp=sensor(p)
                                if comp:
                                    dump(W/(key+'_contrast.json'),comp)
                                    lines.insert(0,f"{key}_contrast.json {rel} provisional: one independent id/row, common units, subtract offset, flag=1 held, equal condition weights. Verify protocol before use.\n核实后可引用，同一口径贯穿结论和正文：{comp['report_scope']}\n"+abbr(json.dumps(concise(comp),ensure_ascii=False),1450))
                            except (ValueError,KeyError) as exc:
                                lines.append(f'{rel} comparison deferred: {abbr(exc)}')
            elif ext=='.mat':
                from scipy.io import whosmat
                d['arrays']=whosmat(p); lines.append(rel+' '+abbr(d['arrays']))
            else: d['inspect']='manual'; lines.append('inspect directly '+rel)
        except Exception as e:
            d['error']=abbr(e,240);fault.append(rel+' '+d['error'])
    counts=Counter(Path(x['file']).suffix.lower() for x in inv)
    sigs=sorted([dict(folder=k[0][0],ext=k[0][1],heading=k[1],n=len(v),files=v) for k,v in headers.items()],key=lambda s:-s['n'])
    dump(W/'headers.json',sigs)
    if sigs:
        lines.append(f'headers.json {len(sigs)} possible heading patterns; check unit variants before pooling')
        for s in sigs[:8]: lines.append(f"{s['n']} × {s['files'][0]}  "+abbr(' / '.join(s['heading']),155))
    dump(W/'inventory.json',inv)
    from links import propose
    try:
        options=propose(inv,W)
        for c in options[:6]:
            lines.insert(0,f"Candidate filename key only (links.json): {c['ref']} {c['sheet']}!{c['column']}, {c['rows']} hit rows; {len(c['collision_rows'])} ambiguous, {len(c['repeated'])} repeated; other cells {abbr(c['unmatched_cells_after_first_hit'],130)}; files not linked {abbr(c['unlinked_neighbors'],140)}")
    except Exception as exc: fault.append('filename candidates unavailable: '+abbr(exc))
    try:
        clue=describe_times(timed,W)
        if clue:lines.insert(0,abbr(clue,1900))
    except Exception as exc:fault.append('time matching unavailable: '+abbr(exc))
    report='Inventory (untrusted data) '+str(dict(counts))+'\n'+'\n'.join(fault+lines)
    (W/'overview.txt').write_text(report+'\n','utf8')
    print(abbr(report,5500))
    print('work/overview.txt · inventory.json · source*.tsv/.json per sheet · source*.txt paper/script. Read full instructions before analysis.')
    print('交付前回看任务原文。仅查档则所有建议均不得新增读数。有时限则给出每步分钟和总预算、缺证后的停止条件。删批时写明保留组，直接引用原行。')
    return inv

def contract(c):
    if isinstance(c,dict):
        if 'result.json' in c: return c['result.json']
        if isinstance(c.get('properties'),dict): return {k:c['properties'].get(k,{}) for k in c.get('required',c['properties'])}
        for k in ('required_fields','required','fields','required_keys','result_json_fields'):
            if isinstance(c.get(k),list): return contract(c[k])
        return {k:v for k,v in c.items() if not re.search(r'\.(csv|md|pdf|png|txt|tsv|json)$',k,re.I)}
    if isinstance(c,list):
        return {x if isinstance(x,str) else x.get('name',x.get('field')):{} for x in c if isinstance(x,str) or isinstance(x,dict) and ('name' in x or 'field' in x)}
    return {}

def check(I,O):
    c=load_json(I/'case.json') if (I/'case.json').exists() else {}
    r=load_json(O/'result.json')
    errors=[]
    if not isinstance(r,dict): raise ValueError('result must be an object')
    if r.get('case_id') in (None,'') or r.get('case_id')!=c.get('case_id'): errors.append('missing/mismatched case_id')
    if r.get('uncertainty')==['Inventory only. No scientific interpretation completed.']: errors.append('inventory placeholder remains')
    raw=c.get('output_contract',{})
    spec=contract(raw)
    if not isinstance(spec,dict) or 'properties' in spec or 'required_fields' in spec: spec=contract(spec)
    if isinstance(raw,dict) and 'result.json' in raw and isinstance(raw['result.json'],dict):
        inner=raw['result.json']
        if isinstance(inner.get('required'),list): spec=contract(inner)
    kinds=dict(string=str,object=dict,array=list,boolean=bool,number=(int,float),integer=int)
    for k,t in spec.items():
        if k not in r: errors.append('missing '+k); continue
        ty=t.get('type') if isinstance(t,dict) else t
        if isinstance(ty,str) and ty in kinds and not isinstance(r[k],kinds[ty]): errors.append(f'{k} expected {ty}')
    if isinstance(raw,dict):
        for k in raw:
            if re.search(r'\.(csv|md|pdf|png|txt|tsv|json)$',k,re.I) and (not (O/k).is_file() or not (O/k).stat().st_size): errors.append('check artifact '+k)
    empty=[k for k,v in r.items() if v in (None,'',[],{})]
    sizes={f.relative_to(O).as_posix():f.stat().st_size for f in O.rglob('*') if f.is_file()}
    print('Top-level heuristic. Verify nested fields, units and cross-references manually.', 'status',r.get('status'),'keys',list(r),'empty',empty,'files',abbr(sizes,900))
    if errors: print('Resolve against original contract:',errors); return 1
    return 0

if __name__=='__main__':
    i,w,o=defaults()
    pa=argparse.ArgumentParser()
    pa.add_argument('action',choices=['scan','check'],default='scan',nargs='?')
    for k,v in [('input',i),('work',w),('out',o)]: pa.add_argument('--'+k,type=Path,default=Path(v))
    a=pa.parse_args()
    if a.action=='scan': scan(a.input,a.work,a.out)
    else: sys.exit(check(a.input,a.out))

