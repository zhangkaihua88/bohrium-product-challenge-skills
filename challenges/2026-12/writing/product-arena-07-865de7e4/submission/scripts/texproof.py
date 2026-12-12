"""Inspect, rebuild and document an editable TeX project. Python 3.9+."""
import argparse
import collections
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

TEXT = {'.tex','.cls','.sty','.bib','.bst','.ltx','.cfg','.def','.dtx','.bbx','.cbx','.clo','.tikz','.csv','.tsv','.dat','.txt','.md'}
JUNK = ('.aux','.bcf','.blg','.bbl','.fls','.fdb_latexmk','.out','.log','.run.xml','.synctex.gz','.toc','.lof','.lot','.nav','.snm','.vrb','.xdv','.dvi','.idx','.ind','.ilg','.glo','.gls','.acn','.acr','.alg')
STATE = ('.aux','.bbl','.toc','.lof','.lot','.out','.nav','.snm','.bcf')
ENGINES = ('pdflatex','xelatex','lualatex')

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read(path):
    return path.read_text(encoding='utf-8-sig',errors='replace') if path.is_file() else ''

def write(path, data):
    path.parent.mkdir(exist_ok=True,parents=True)
    if not isinstance(data,str):
        data=json.dumps(data,ensure_ascii=False,indent=2)+'\n'
    path.write_bytes(data.encode('utf-8'))

def project(root, job=None, keep_bbl=False):
    if not root.is_dir():
        raise ValueError('expected source directory '+str(root))
    result={}
    for p in sorted(root.rglob('*')):
        rel=p.relative_to(root)
        if any(i in ('.git','.svn','__pycache__') for i in rel.parts): continue
        if p.is_symlink(): raise ValueError('symlink: '+str(rel))
        if not p.is_file(): continue
        if p.name.lower().endswith(JUNK) and not (keep_bbl and p.suffix=='.bbl'): continue
        if job and rel.as_posix().lower()==(job+'.pdf').lower(): continue
        result[rel.as_posix()]=p
    return result

def unremark(s):
    return re.sub(r'(?<!\\)(?:\\\\)*%[^\n]*','',s)

def inspect(files):
    tokens=collections.defaultdict(list)
    roots=[]
    issues=[]
    expected=[]
    types={}
    for name,p in files.items():
        if p.suffix.lower() not in ('.tex','.ltx','.bib','.bbl','.tikz'): continue
        raw=read(p)
        src=unremark(raw)
        if p.suffix=='.bib':
            for m in re.finditer(r'(?im)^\s*@(?!(?:string|comment|preamble)\b)\w+\s*[({]\s*([^,\s]+)',src):
                tokens['bib'].append([m[1],name,1+src[:m.start(1)].count('\n')])
            continue
        if re.search(r'\\documentclass\b',src): roots.append(name)
        stack=[]
        for m in re.finditer(r'\\(documentclass|usepackage|input|include|includegraphics|bibliography|addbibresource|label|(?:auto|eq|page|[cC]|v)?ref|[A-Za-z]*cite[A-Za-z]*|bibitem|begin|end)\*?\s*(?:\[[^\]]*\]\s*)*\{([^{}]+)\}',src):
            cmd,val=m.groups()
            line=src.count('\n',0,m.start())+1
            if cmd=='begin':stack.append((val,line))
            if cmd=='end':
                if not stack or stack[-1][0]!=val:issues.append([name,line,'check end',val,stack[-1:] or None])
                else: stack.pop()
            if cmd in ['begin','end']: continue
            key='cite' if 'cite' in cmd else 'ref' if cmd.endswith('ref') else 'bib' if cmd=='bibitem' else cmd
            if cmd=='label':
                for env,_ in reversed(stack):
                    typ=env.rstrip('*')
                    if typ in ('equation','align','gather','multline','table','longtable','figure'):
                        types[val]='table' if typ.endswith('table') else 'figure' if typ=='figure' else 'equation'
                        if typ=='table':
                            prev=src[:m.start()].rsplit(r'\begin{'+env+'}',1)[-1]
                            if r'\caption' not in prev:issues.append([name,line,'check label before caption',val])
                        break
            if key=='ref':
                near=src[max(0,m.start()-32):m.start()]
                match=re.search(r'(?i)(\beq(?:uation)?s?\.?|公式|式|\btab(?:le)?s?\.?|表|\bfig(?:ure)?s?\.?|图)[~\s(（]*$',near)
                if cmd=='eqref' or match:
                    token=match[1].lower() if match and cmd!='eqref' else 'eq'
                    want='table' if token.startswith(('tab','表')) else 'figure' if token.startswith(('fig','图')) else 'equation'
                    expected.append((name,line,want,val))
            for v in val.split(','):
                if v.strip() and v!='*': tokens[key].append([v.strip(),name,line])
        for env,line in stack:issues.append([name,line,'check unclosed',env])
    for used,defined in [('ref','label'),('cite','bib')]:
        counts=collections.Counter(v[0] for v in tokens[defined])
        for v,name,line in tokens[used]:
            if v not in counts:issues.append([name,line,'unknown '+used,v])
        for v,name,line in tokens[defined]:
            if counts[v]>1:issues.append([name,line,'duplicate '+defined,v])
    for name,line,want,val in expected:
        if val in types and types[val]!=want:issues.append([name,line,'reference type mismatch',val,want,types[val]])
    return dict(roots=roots,hints=issues,locations=dict(tokens),label_types=types,files=list(files))

def diff(original,files):
    result=[]
    for n in sorted(set(files)|set(original)):
        a,b=original.get(n),files.get(n)
        if a and b and sha(a)==sha(b): continue
        if (a or b).suffix.lower() not in TEXT:
            result.append(f'{n} {sha(a) if a else "-"} -> {sha(b) if b else "-"}\n')
            continue
        result.extend(difflib.unified_diff((read(a) if a else '').splitlines(True),(read(b) if b else '').splitlines(True),'a/'+n,'b/'+n))
    return ''.join(result)

def infer(root,files):
    text=read(root)
    magic=re.search(r'(?im)^%\s*!\s*tex\s+(?:TS-)?program\s*=\s*(pdf|xe|lua)latex\b',text)
    if magic:return magic[1].lower()+'latex'
    content=unremark(text+'\n'+'\n'.join(read(p) for p in files.values() if p.suffix in ('.cls','.tex','.sty')))
    if re.search(r'\\(?:directlua|luadirect)|luacode|luatexja',content):return 'lualatex'
    if re.search(r'fontspec|xeCJK|ctex|unicode-math|[\u3400-\u9fff]',content):return 'xelatex'
    return 'pdflatex'

def invoke(cmd,cwd,limit):
    env=dict(os.environ,openout_any='p',openin_any='p',shell_escape='f')
    if os.name=='nt' and cmd[0]=='biber':
        env.update(LC_ALL='C',LC_CTYPE='C',LANG='C')
    if cmd[0]=='lualatex':
        env['openin_any']='r'
        cache=cwd/'texproof-cache'
        cache.mkdir(exist_ok=True)
        env['TEXMFCACHE']='./texproof-cache'
    for key in ('TEXINPUTS','BIBINPUTS','BSTINPUTS','TEXMFOUTPUT','PLAYGROUND_TOKEN'):env.pop(key,None)
    try:
        run=subprocess.run(cmd,cwd=cwd,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=max(.2,limit),check=False)
        return run.returncode,run.stdout.decode('utf-8','replace')
    except subprocess.TimeoutExpired as e:
        return 124,(e.stdout or b'').decode('utf-8','replace')+'\nTIMEOUT'
    except OSError as e:
        return 127,str(e)

def diagnostics(log):
    items=[]
    for i,s in enumerate(log.splitlines(),1):
        m=re.search(r'^(.+?\.(?:tex|cls|sty|ltx|bbl|aux|def|cfg|bib)):(\d+):\s*(.*)',s,re.I)
        loc={}
        if m:
            loc=dict(file=m[1],line=int(m[2]))
        elif re.search(r'lines?\s+(\d+)',s):loc['reported_line']=int(re.search(r'lines?\s+(\d+)',s)[1])
        if m or s.startswith('!') or re.search(r'^ERROR - |^FATAL - |^Emergency stop|^Runaway argument|^I couldn.t open|^I was expecting',s):
            kind='error'
        elif re.search(r'Overfull \\[hv]box|Float too large|[Ff]loat\(s\) lost',s):kind='overflow'
        elif 'Missing character:' in s:kind='glyph'
        elif re.search(r'undefined (?:references|citations)|(?:Citation|Reference).*undefined|multiply defined|multiply-defined|duplicate (?:identifier|destination)|destination with the same identifier|didn.t find a database entry|not found in database|missing.*entry',s,re.I):kind='link'
        elif re.search(r'Rerun to |Please .*run (?:LaTeX|Biber|BibTeX)|Label\(s\) may have changed|rerun LaTeX|Please rerun',s,re.I):kind='rerun'
        elif re.search(r'Warning|WARN - |Underfull \\[hv]box',s):kind='warning'
        else:continue
        items.append(dict(kind=kind,log_line=i,message=s.strip()[:450],**loc))
    return items

def versions(cwd,job,log):
    details=re.findall(r'^(?:Document Class|Package|File): .+',log,re.M)
    deps={}
    for line in read(cwd/(job+'.fls')).splitlines():
        if not line.startswith('INPUT '):continue
        p=Path(line[6:])
        if p.suffix.lower() not in ('.cls','.sty','.clo','.bst','.otf','.ttf','.pfb','.ttc','.bbx','.cbx','.tfm','.fmt'): continue
        f=cwd/p
        if p.name not in deps and f.is_file():deps[p.name]=sha(f)
    return {'identification':list(dict.fromkeys(details)),'recorded_dependency_sha256':deps}

def pdfcheck(pdf,out):
    info={'file':pdf.name,'sha256':sha(pdf),'bytes':pdf.stat().st_size}
    for exe,flags,dest in [('pdfinfo',[],'pdfinfo.txt'),('pdffonts',[],'fonts.txt'),('pdftotext',['-layout','-enc','UTF-8'],'pages.txt')]:
        rc,t=invoke([exe,*flags,pdf.name]+(['-'] if exe=='pdftotext' else []),pdf.parent,15)
        info[exe]=rc
        write(out/dest,t)
        if exe=='pdfinfo':
            m=re.search(r'Pages:\s+(\d+)',t)
            if m:info['pages']=int(m[1])
        if exe=='pdftotext' and rc==0:
            info['unresolved_text_pages']=[n+1 for n,page in enumerate(t.split('\f')) if '??' in page or '[?]' in page]
    return info

def rebuild(args,files,main,engine,out,r):
    job=main.stem
    deadline=time.monotonic()+args.seconds
    with tempfile.TemporaryDirectory(prefix='texproof-') as tmp:
        cwd=Path(tmp)
        for name,file in files.items():
            to=cwd/name
            to.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(file,to)
        def step(cmd):
            ix=len(r['steps'])+1
            tool=cmd[0]
            if tool not in r['versions']:
                rc,version=invoke([tool,'--version'],cwd,60 if tool=='biber' else 15)
                if rc!=0:
                    r['problem']='missing or unusable '+tool+' (exit '+str(rc)+'): '+version[-450:]
                    return False
                r['versions'][tool]=version.splitlines()[:2]
            rc,stdout=invoke(cmd,cwd,min(80,deadline-time.monotonic()))
            prefix=f'{ix:02d}-{tool}'
            write(out/(prefix+'.txt'),stdout)
            istex=tool==engine
            ext='.log' if istex else '.blg'
            log=read(cwd/(job+ext)) or stdout
            write(out/(prefix+ext),log)
            notes=diagnostics(log)
            rec=dict(argv=cmd,code=rc,log=prefix+ext,diagnostics=notes)
            r['steps'].append(rec)
            if istex:r['final_tex']=notes
            else:r['backend_notes']=notes
            if rc:
                first=next((x for x in notes if x['kind']=='error'),{})
                r['problem']={'tool':tool,'exit':rc,'first':first,'tail':stdout[-650:]}
                return False
            return True
        last=None
        bib_sig=None
        for n in range(1,args.passes+1):
            if time.monotonic()>=deadline:
                r['problem']='build time limit'
                return
            if not step([engine,'-no-shell-escape','-file-line-error','-interaction=nonstopmode','-recorder',main.name]):return
            vector={p.relative_to(cwd).as_posix():sha(p) for p in sorted(cwd.rglob('*')) if p.is_file() and p.name.endswith(STATE)}
            r['steps'][-1]['state_sha256']=vector
            aux='\n'.join(read(p) for p in sorted(cwd.rglob('*.aux')))
            bcf=cwd/(job+'.bcf')
            bib=args.bib
            if bib=='auto':bib='biber' if bcf.is_file() else 'bibtex' if r'\bibdata{' in aux else 'none'
            sig=sha(bcf) if bib=='biber' and bcf.is_file() else re.findall(r'\\(?:citation|bibdata|bibstyle)\{.*?\}',aux)
            if bib!='none' and sig!=bib_sig:
                if not step([bib,job]):return
                bib_sig=sig
                last=None
                continue
            if vector==last and not any(d['kind']=='rerun' for d in r['final_tex']):
                r['converged']=True
                break
            last=vector
        for ext in ('.aux','.bbl','.toc','.fls','.log','.blg','.out'):
            p=cwd/(job+ext)
            if p.is_file():shutil.copyfile(p,out/p.name)
        write(out/'dependencies.json',versions(cwd,job,read(cwd/(job+'.log'))))
        pdf=cwd/(job+'.pdf')
        if not (pdf.is_file() and pdf.read_bytes()[:5]==b'%PDF-'):
            r['problem']='no fresh PDF'
            return
        shutil.copyfile(pdf,out/pdf.name)
        r['pdf']=pdfcheck(pdf,out)
        issues=[d for d in r['final_tex']+r.get('backend_notes',[]) if d['kind']!='warning']
        if not r['converged']:issues.append('auxiliary state not stable within pass limit')
        if r['pdf']['pdfinfo'] not in (0,127) or r['pdf'].get('pages')==0:issues.append('PDF failed inspection')
        if r['pdf'].get('unresolved_text_pages'):issues.append('possible unresolved placeholders in PDF')
        r['review']=issues
        r['status']='review' if issues else 'compiled'

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path,help='editable project root, containing the main file')
    parser.add_argument('--main',help='root-level TeX file; omit for single detected root')
    parser.add_argument('--engine',choices=ENGINES)
    parser.add_argument('--bib',choices=['auto','none','bibtex','biber'],default='auto')
    parser.add_argument('--passes',type=int,default=6)
    parser.add_argument('--seconds',type=int,default=150)
    parser.add_argument('--original',type=Path,help='original source directory for unified diff')
    parser.add_argument('--out',type=Path,help='new evidence directory; omit for static scan only')
    parser.add_argument('--copy-pdf',type=Path,help='also deliver PDF here on clean build only')
    args=parser.parse_args()
    src=args.source.resolve()
    keep=args.bib=='none'
    scan=inspect(project(src,keep_bbl=keep))
    if not args.out:
        print(json.dumps(scan,ensure_ascii=False,indent=2))
        return 0
    root=args.main or (scan['roots'][0] if len(scan['roots'])==1 else '')
    if not root or Path(root).name!=root or root.startswith('-') or not (src/root).is_file() or not root.endswith('.tex'):
        raise ValueError('select a root-level --main name.tex and set source to its project directory; candidates '+str(scan['roots']))
    out=args.out.resolve()
    if src==out or src in out.parents:raise ValueError('put --out outside source')
    if args.copy_pdf:
        dest=args.copy_pdf.resolve()
        if dest.suffix.lower()!='.pdf' or src in dest.parents or out in dest.parents:
            raise ValueError('choose a PDF path outside source and proof')
    out.mkdir(parents=True,exist_ok=False)
    main=src/root
    files=project(src,main.stem,keep)
    engine=args.engine or infer(main,files)
    r=dict(status='failed',main=root,engine=engine,converged=False,versions={},steps=[],sources={k:sha(p) for k,p in files.items()})
    write(out/'scan.json',scan)
    if args.original:
        original=project(args.original,main.stem,keep)
        write(out/'changes.diff',diff(original,files))
        r['template_or_bibliography_changes']=[n for n,p in original.items()
            if p.suffix.lower() in ('.cls','.sty','.bst','.bib','.bbx','.cbx') and
            (n not in files or sha(p)!=sha(files[n]))]
    try:
        rebuild(args,files,main,engine,out,r)
        if r.get('converged'):
            active=read(out/(main.stem+'.fls')).replace('\\','/')
            for issue in scan['hints']:
                if issue[2] in ('reference type mismatch','check label before caption') and issue[0] in active:
                    r.setdefault('review',[]).append(issue)
                    if r['status']=='compiled':r['status']='review'
        if args.copy_pdf and r['status']=='compiled':
            dest.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as f:
                f.write((out/r['pdf']['file']).read_bytes())
            os.replace(f.name,dest)
            r['delivered']=dest.name
    except (ValueError,OSError) as e:r.update(status='failed',problem=str(e))
    write(out/'build.json',r)
    write(out/'recipe.txt','Working directory: clean editable source root. Commands actually attempted, as argument arrays in order.\n'+
        '\n'.join(json.dumps(x['argv'],ensure_ascii=False) for x in r['steps'])+'\n'+json.dumps(r['versions'],ensure_ascii=False,indent=2))
    print(json.dumps({k:v for k,v in r.items() if k in ['status','engine','problem','converged','pdf','review','template_or_bibliography_changes']},ensure_ascii=False)[:2600])
    print('Steps:',[x['argv'][0] for x in r['steps']],'| evidence:',out)
    return {'compiled':0,'review':1,'failed':2}[r['status']]

if __name__=='__main__':
    try:sys.exit(main())
    except (OSError,ValueError) as err:sys.exit(str(err))
