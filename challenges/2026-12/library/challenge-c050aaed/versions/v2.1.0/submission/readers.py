"""Read-only page streams and native annotation spans for Reading Ledger."""
from html.parser import HTMLParser
import io
import csv
import re
import shutil
import subprocess
from zipfile import ZipFile
from xml.etree import ElementTree as ET

def marker(start, end, kind, **attrs):
    return dict(type=kind, spans=[[start,end]] if start < end else [], **attrs)

class Markup(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.s = ""
        self.marks, self.opened = [], []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script","style","noscript"): self.skip += 1
        if self.skip: return
        if tag in ("br","p","li","div","h1","h2","h3","tr"): self.s += "\n"
        if tag in ("mark","u","ins","del"):
            self.opened.append((tag,len(self.s),dict(attrs)))

    def handle_endtag(self, tag):
        if tag in ("script","style","noscript"): self.skip = max(0,self.skip-1)
        if self.skip: return
        if self.opened and tag == self.opened[-1][0]:
            name,start,a = self.opened.pop()
            self.marks.append(marker(start,len(self.s),name,comment=a.get("data-comment",a.get("title")),
                color=a.get("data-color",a.get("style")),author=a.get("data-author"),
                tags=a.get("data-tags"),date=a.get("data-date"),html_id=a.get("id")))
        if tag in ("p","li","div","h1","h2","h3","tr"): self.s += "\n"

    def handle_data(self, data):
        if not self.skip: self.s += data

def word(data):
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    comments, opened, marks, issues = {}, {}, [], []
    s = ""
    with ZipFile(io.BytesIO(data)) as z:
        def xml(name):
            if z.getinfo(name).file_size > 32_000_000: raise ValueError("oversize XML")
            raw = z.read(name)
            if b"<!DOCTYPE" in raw: raise ValueError("DTD")
            return ET.fromstring(raw)
        if "word/comments.xml" in z.namelist():
            for c in xml("word/comments.xml").iter(W+"comment"):
                comments[c.get(W+"id")] = dict(comment="".join(t.text or "" for t in c.iter(W+"t")),
                    author=c.get(W+"author"),date=c.get(W+"date"))
        for num,p in enumerate(xml("word/document.xml").iter(W+"p"),1):
            if num > 1: s += "\n"
            for n in p.iter():
                key = n.get(W+"id")
                if n.tag == W+"commentRangeStart":
                    opened[key] = (len(s),num)
                if n.tag == W+"commentRangeEnd":
                    left,para = opened.pop(key,(len(s),num))
                    if key not in comments: issues.append("comment body missing #"+str(key))
                    marks.append(marker(left,len(s),"comment",paragraph=para,source_id=key,
                                        **comments.pop(key,{})))
                if n.tag != W+"r": continue
                left = len(s)
                s += "".join(("\t" if t.tag==W+"tab" else "\n" if t.tag==W+"br" else (t.text or ""))
                            for t in n if t.tag in {W+"t",W+"tab",W+"br"})
                for kind in ("highlight","u"):
                    style = n.find(W+"rPr/"+W+kind)
                    if style is not None and style.get(W+"val") not in ("none","0","false"):
                        color = style.get(W+("val" if kind=="highlight" else "color"))
                        # A change in font weight splits a continuous highlight into XML runs.
                        prev=next((m for m in reversed(marks[-3:]) if m["type"]==kind),None)
                        if prev and prev["spans"] and prev["spans"][-1][1]==left and (
                            prev.get("color"),prev.get("paragraph"))==(color,num):
                            prev["spans"][-1][1]=len(s)
                            prev["run_boundaries"].append(len(s))
                        else:
                            marks.append(marker(left,len(s),kind,color=color,paragraph=num,run_boundaries=[left,len(s)]))
    for key in set(comments)|set(opened):
        marks.append(marker(0,0,"comment",source_id=key,**comments.get(key,{})))
        issues.append("comment range missing #"+str(key))
    return s,marks,issues

def ocr(data, lang):
    if not shutil.which("tesseract"): raise ValueError("missing tesseract")
    if not re.fullmatch(r"[a-zA-Z0-9_+]+",lang): raise ValueError("invalid OCR language")
    cp = subprocess.run(["tesseract","stdin","stdout","-l",lang,"tsv"],input=data,
                        capture_output=True,timeout=25,check=True)
    lines = {}
    for row in csv.DictReader(io.StringIO(cp.stdout.decode()),delimiter="\t",quoting=csv.QUOTE_NONE):
        if not row["text"].strip(): continue
        key = tuple(row[k] for k in ("block_num","par_num","line_num"))
        lines.setdefault(key,[]).append(row)
    return "\n".join(" ".join(w["text"] for w in line) for line in lines.values()), [
        dict(text=w["text"], confidence=float(w["conf"]),
             xywh_px=[int(w[k]) for k in ("left","top","width","height")])
        for line in lines.values() for w in line]

def inside(pt, corners):
    # PDF markup quadrilaterals are ordered UL, UR, LL, LR in PyMuPDF.
    poly = [corners[i] for i in (0,1,3,2,0)]
    turns = [(b[0]-a[0])*(pt[1]-a[1])-(b[1]-a[1])*(pt[0]-a[0]) for a,b in zip(poly,poly[1:])]
    return min(turns)>=-0.01 or max(turns)<=0.01

def pdf(data, lang):
    try:
        import fitz
    except ImportError:
        if not shutil.which("pdftotext"): raise ValueError("missing PyMuPDF and pdftotext")
        cp = subprocess.run(["pdftotext","-layout","-","-"],input=data,capture_output=True,
                            timeout=60,check=True)
        texts = cp.stdout.decode().split("\f")
        if texts[-1]=="": texts.pop()
        return texts,[],["pdftotext only, native marks not checked"],{"engine":"pdftotext"}
    pages, marks, issues = [],[],[]
    with fitz.open(stream=data,filetype="pdf") as doc:
        if doc.needs_pass: raise ValueError("encrypted")
        meta = dict(engine="PyMuPDF "+fitz.VersionBind,metadata=doc.metadata,geometry=[],layout={})
        for index in range(len(doc)):
            num=index+1
            pages.append("")
            try:
                page=doc[index]
                meta["geometry"].append(dict(page=num,crop=list(page.cropbox),rotation=page.rotation))
                buf,centers=[],{}
                meta["layout"][str(num)]=layout=[]
                for bi,block in enumerate(page.get_text("rawdict",flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)["blocks"]):
                    for line in block.get("lines",[]):
                        box=[round(x,2) for x in line["bbox"]]
                        layout.append((bi,box))
                        for span in line["spans"]:
                            for c in span["chars"]:
                                x,y,X,Y=c["bbox"]
                                for ch in c["c"]:
                                    centers[len(buf)]=((x+X)/2,(y+Y)/2)
                                    buf.append(ch)
                        buf.append("\n")
                s=pages[index]="".join(buf)
                if not s.strip():
                    issues.append("page %s no text, inspect scan"%num)
                    if lang and page.rect.get_area()*4 < 24_000_000:
                        try:
                            pages[index],words=ocr(page.get_pixmap(matrix=fitz.Matrix(2,2)).tobytes("png"),lang)
                            meta.setdefault("ocr",{})[str(num)]=dict(zoom=2,lang=lang,words=words)
                        except Exception as err: issues.append("OCR %s %s"%(num,err))
                for a in page.annots() or []:
                    info=a.info
                    kind=a.type[1]
                    m=dict(type=kind,source_id=info.get("id"),xref=a.xref,page=num,author=info.get("title"),
                           comment=info.get("content"),subject=info.get("subject"),date=info.get("creationDate"),
                           modified=info.get("modDate"),color=a.colors,rect=list(a.rect),vertices=a.vertices,spans=[])
                    marks.append(m)
                    vertices=m["vertices"] or []
                    if kind not in ("Highlight","Underline","StrikeOut","Squiggly"):continue
                    for i in range(0,len(vertices)-3,4):
                        quad=vertices[i:i+4]
                        hits=[k for k,c in centers.items() if inside(c,quad)]
                        if not hits: m["incomplete"]=True
                        for k in hits:
                            if m["spans"] and k==m["spans"][-1][1]: m["spans"][-1][1]+=1
                            else: m["spans"].append([k,k+1])
                    if len(vertices)%4: m["incomplete"]=True
            except Exception as e: issues.append("page %s: %s"%(num,e))
    return pages,marks,issues,meta

def extract(data, ext, lang=None):
    if ext==".pdf" or data.startswith(b"%PDF-"): return pdf(data,lang)
    if ext==".docx":
        text,marks,issues=word(data)
        return [text],marks,issues,dict(engine="OOXML body",unit="paragraph")
    if ext in (".png",".jpg",".jpeg",".tif",".tiff",".bmp"):
        if not lang: raise ValueError("image needs review or --ocr LANG")
        text,words=ocr(data,lang)
        return [text],[],["OCR provisional, verify against pixels"],dict(engine="tesseract",ocr={"1":dict(words=words,lang=lang)})
    if data.startswith((b"\xff\xfe",b"\xfe\xff")): text=data.decode("utf16")
    elif b"\x00" not in data: text=data.decode("utf-8-sig")
    else: raise ValueError("binary format, convert authorized copy")
    if ext in (".html",".htm",".xhtml"):
        h=Markup()
        h.feed(text)
        h.close()
        return [h.s],h.marks,["unclosed marker"] if h.opened else [],dict(engine="HTML visible text")
    return text.split("\f"),[],[],dict(engine="plain")

