"""Read original materials into a replayable, 1-based evidence index. Offline, no shell."""
import argparse
import hashlib
import json
import re
import subprocess
import zipfile
from pathlib import Path
from xml.etree import ElementTree
from statscheck import leads
from bindings import tables,describe

def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def write(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2)+"\n",encoding="utf-8")

def fingerprint(path):
    h=hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda:stream.read(1024*512),b""):
            h.update(block)
    return h.hexdigest()

def pdf(path):
    try:
        raw=subprocess.run(["pdftotext","-layout","-enc","UTF-8",str(path),"-"],
                           capture_output=True,check=True,timeout=80).stdout.decode("utf-8")
        pages=raw.split("\f")
        if pages and not pages[-1].strip():
            pages.pop()
        if pages and any(page.strip() for page in pages):
            return "pdftotext -layout",pages
    except (OSError,UnicodeError,subprocess.SubprocessError):
        pass
    try:
        import fitz
        with fitz.open(path) as doc:
            return "PyMuPDF text sorted",[page.get_text("text",sort=True) for page in doc]
    except ImportError:
        from pypdf import PdfReader
        return "pypdf text",[page.extract_text() or "" for page in PdfReader(str(path)).pages]

def word(path):
    with zipfile.ZipFile(path) as z:
        if z.getinfo("word/document.xml").file_size>42_000_000:
            raise ValueError("DOCX XML exceeds local reader limit")
        root=ElementTree.fromstring(z.read("word/document.xml"))
    ns="{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    for i,para in enumerate(root.iter(ns+"p"),1):
        yield i,"".join(t.text or "" for t in para.iter(ns+"t"))

EXCLUDE={"case_id","output_contract","task","instructions","instruction","rubric",
         "output_schema","required_fields","evaluation","constraints","review_facets",
         "domain","topic","source_files","budget"}
def strings(node,ptr=""):
    if isinstance(node,(dict,list)):
        for key,v in (node.items() if isinstance(node,dict) else enumerate(node)):
            if not ptr and key in EXCLUDE:
                continue
            sub=ptr+"/"+str(key).replace("~","~0").replace("/","~1")
            yield from strings(v,sub)
    elif isinstance(node,str):
        yield ptr,node

def brief(obj):
    if isinstance(obj,dict):
        return {k:brief(v) for k,v in list(obj.items())[:60]}
    if isinstance(obj,list):
        return [brief(v) for v in obj[:5]]+(["…"] if len(obj)>5 else [])
    return obj[:200]+"…" if isinstance(obj,str) and len(obj)>240 else obj

def inspect(root,work):
    root,work=root.resolve(),work.resolve()
    if not root.is_dir() or root==work or root in work.parents:
        raise ValueError("use distinct INPUT and WORK directories")
    work.mkdir(parents=True,exist_ok=True)
    rows,files,notes=[],{},[]
    case={}
    try:
        casepath=root/"case.json"
        if casepath.is_symlink():
            raise ValueError("symlink")
        case=load(casepath)
        if not isinstance(case,dict):
            raise ValueError("case must be an object")
    except (ValueError,OSError) as e:
        case={}
        notes.append(f"case.json unavailable ({e}). Inspect task manually.")
    contract=case.get("output_contract")
    if "case_id" not in case or contract is None:
        notes.append("Check case_id and contract manually. Supply only confirmed values.")
    for path in sorted(root.rglob("*")):
        name=path.relative_to(root).as_posix()
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            notes.append(name+": skipped link")
            continue
        if not path.is_file():
            continue
        file=files[name]={}
        before=len(rows)
        def add(line,text,**where):
            if text.strip():
                rows.append(dict(id=len(rows)+1,file=name,line=line,text=text,**where))
        try:
            file["sha256"]=fingerprint(path)
            ext=path.suffix.lower()
            if name=="task.md":
                file["method"]="instructions, read directly"
                continue
            if name=="case.json":
                file["method"]="inline fields; verify role"
                for pointer,value in strings(case):
                    for line,text in enumerate(value.split("\n"),1):
                        add(line,text.rstrip("\r"),pointer=pointer)
                continue
            if ext==".pdf":
                method,pages=pdf(path)
                file.update(method=method,pages=len(pages))
                if not pages:
                    notes.append(name+": no readable pages")
                for p,page in enumerate(pages,1):
                    if len(re.sub(r"\s+","",page))<40 or "\ufffd" in page:
                        notes.append(f"{name} p{p}: sparse/broken text; render page to inspect")
                    for line,text in enumerate(page.splitlines(),1):
                        add(line,text,page=p)
            elif ext==".docx":
                file["method"]="DOCX paragraph in document.xml, including tables"
                for p,text in word(path):
                    add(p,text,paragraph=p)
                notes.append(name+": check table association, drawings and notes separately")
            elif ext in (".xlsx",".xlsm"):
                import openpyxl
                book=openpyxl.load_workbook(path,read_only=True,data_only=True,keep_links=False)
                file["method"]="cached cell values only"
                for sheet in book:
                    for i,row in enumerate(sheet.values,1):
                        add(i,"\t".join(str(v) if v is not None else "" for v in row),sheet=sheet.title)
                book.close()
                notes.append(name+": blank formula cache is not evidence of missing observations")
            elif ext in (".txt",".md",".markdown",".tex",".csv",".tsv",".rst",".json",".jsonl",
                         ".xml",".html",".htm",".yaml",".yml",".log",".srt",".bib",".r",".py"):
                file["method"]="UTF-8 physical lines"
                with path.open(encoding="utf-8-sig") as source:
                    for i,text in enumerate(source,1):
                        add(i,text.rstrip("\r\n"))
            else:
                notes.append(name+": unparsed format; inspect original separately")
                continue
            if len(rows)==before:
                notes.append(name+": no extracted evidence")
        except Exception as exc:
            notes.append(f"{name}: extraction incomplete ({type(exc).__name__}: {str(exc)[:180]})")
        finally:
            if len(rows)>before:
                file["rows"]=[before+1,len(rows)]
    if not rows:
        notes.append("No readable text. Do not infer a finding from the title or filename.")
    data=dict(root=str(root),case_id=case.get("case_id"),contract=contract,
              files=files,warnings=notes,rows=rows)
    data['bindings']=tables(rows)
    write(work/"bindings.json",data['bindings'])
    write(work/"index.json",data)
    numbered=[]
    for r in rows:
        pos=("p"+str(r["page"])+":" if "page" in r else
             str(r.get("sheet",r.get("pointer","")))+":" if "sheet" in r or "pointer" in r else "")
        numbered.append(f"{r['id']}\t{r['file']} {pos}L{r['line']}\t{r['text']}")
    raw="\n".join(numbered)
    (work/"lines.txt").write_text(raw+"\n",encoding="utf-8")
    if "task.md" in files and files["task.md"].get("method"):
        try:
            print("TASK (read rest from input if truncated):", (root/"task.md").read_text(encoding="utf-8-sig")[:2800])
        except (OSError,UnicodeError):
            print("Need manual review of task.md")
    print("CASE (abridged metadata; read task.md and full contract in input):")
    print(json.dumps(brief({k:v for k,v in case.items() if k!="output_contract"}),ensure_ascii=False)[:2400])
    print("CONTRACT",json.dumps(contract,ensure_ascii=False)[:4500])
    print("FILES",json.dumps(files,ensure_ascii=False)[:3300])
    print("RECHECK",json.dumps(notes,ensure_ascii=False)[:1500])
    if len(raw)<=11000:
        print(raw)
    else:
        cues=re.compile(r"^(?:\s*#|\s*(?:[\d.]+\s*)?(?:abstract|introduct|methods?|results?|discussion|conclusions?|material|data|analysis|appendix|references|figure|table|supplement|设计|方法|摘要|讨论|结果|图|表|参考文献))",re.I)
        print("Read lines.txt in sections, ID = nonempty row index, L = actual line. Cues only:")
        print("\n".join(line[:145] for line,r in zip(numbered,rows) if cues.search(r["text"]))[:3300])
    hits=leads(rows)
    write(work/"leads.json",hits)
    print("Nominal leads in leads.json (first 50 matches). Check model & tails. No automatic verdict.")
    for hit in hits[:15]:
        c=hit["conditional"]
        detail=c.get("tails",{}).get("two",c.get("tails",{}).get("upper",c))
        print(hit["row"],hit["printed"],json.dumps(detail,ensure_ascii=False))
    series=data["bindings"]["series"]
    if series:
        print("ID=value@row (check units and subject identity). In draft use {{value:T1:ID}}, {{cut:T1:>=0}}, {{pair:T1}} for independent paired differences only.")
        for tag,record in list(series.items())[:6]:
            print(tag,describe(record))
    if data["bindings"]["skipped"]:
        print("Unresolved tables (see bindings.json):",data["bindings"]["skipped"][:4])
    return data

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("input",type=Path)
    parser.add_argument("work",type=Path)
    args=parser.parse_args()
    inspect(args.input,args.work)
