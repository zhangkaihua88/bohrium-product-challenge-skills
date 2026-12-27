"""Synthetic interface test and a first-occurrence baseline, run with python -B."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import shutil
import json
import hashlib
import argparse
from zipfile import ZipFile

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from ledger import build,verify
from ledger import handover
from finish import finish
from lookup import lookup

def check(folder):
    src=folder/"input"
    shutil.copytree(HERE/"input",src)
    marks=json.loads((src/"marks.json").read_text("utf8"))
    stream=(src/"field.md").read_text("utf8")
    first=[stream.count("\n",0,stream.index(m["quote"]))+1 for m in marks]
    assert first==[2,2]
    out=folder/"book"
    plan=json.loads((HERE/"plan.json").read_text("utf8"))
    b=build(src,out,plan)
    c1,c2=b["cards"]
    assert c1["anchors"][0]["line"]==2 and not c2["anchors"]
    assert [x["line"] for x in c2["candidates"]]==[2,3]
    q=lookup(out/"index.sqlite","冷却",kind="card",tag="采样")
    assert q["total"]==1 and q["hits"][0]["mark_id"]=="m1"
    assert lookup(out/"index.sqlite","冷却",kind="card",include_review=True)["total"]==2
    assert verify(out,src)
    old=src/"archive.md"
    old.write_text("东站，冷却 18 分钟后记录。","utf8")
    digest=hashlib.sha256((src/"field.md").read_bytes()).hexdigest()
    plan["documents"]+=[dict(path="archive.md",doc_id="night",version="1",status="obsolete"),
                        dict(path="shelf/restored.md",doc_id="night",version="2",status="alias",expected_sha256=digest)]
    plan["marks"]=[dict(id="m3",path="field.md",type="note",quote="冷却 18 分钟后记录。")]
    out=folder/"updated"
    b=build(src,out,plan,restore=True)
    mismatch=next(c for c in b["cards"] if c["mark_id"]=="m3")
    assert mismatch["state"]=="quote_absent"
    assert any(a["path"]=="archive.md" and a["matches"] for a in mismatch["other_versions"])
    assert (out/"library/shelf/restored.md").read_bytes()==(src/"field.md").read_bytes()
    assert not lookup(out/"index.sqlite","18 分钟",current=True)["hits"]
    assert verify(out,src)
    # A manuscript can split a visually continuous highlight at every style change.
    with ZipFile(src/"log.docx","w") as z:
        base='<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p>'
        for i,part in enumerate(("检查","水位","标记")):
            bold="<w:b/>" if i==1 else ""
            base+=f'<w:r><w:rPr>{bold}<w:highlight w:val="yellow"/></w:rPr><w:t>{part}</w:t></w:r>'
        z.writestr("word/document.xml",base+"</w:p></w:body></w:document>")
    (src/"times.txt").write_text("冷却 120 分钟\n冷却 1200 分钟\n","utf8")
    out=folder/"test_search"
    b=build(src,out,plan,restore=True)
    word=[c for c in b["cards"] if c["path"]=="log.docx"]
    assert len(word)==1 and word[0]["evidence"]=="检查水位标记"
    assert lookup(out/"index.sqlite","12 分钟",kind="passage",source="times.txt")["total"]==0
    assert lookup(out/"index.sqlite","冷却",kind="card",since="2026-1-8")["total"]==1
    assert verify(out,src)
    # A separate transfer: an old magnitude is a substring in the new file.
    src=folder/"queue"
    src.mkdir()
    first="试片 7.1 mg。"
    content="试片 27.1 mg。\n左侧复查。\n右侧复查。"
    (src/"old.md").write_text(first,"utf8")
    (src/"copy.md").write_bytes(content.encode())
    digest=hashlib.sha256(content.encode()).hexdigest()
    i=content.rindex("复查。")
    docs=[dict(path=path,doc_id="weight",version=ver,status=status,expected_sha256=h,aliases=names)
          for path,ver,status,h,names in [("old.md","a","obsolete","",[]),
              ("current.md","b","current",digest,["样品清单"]),("copy.md","b","alias",digest,[])]]
    marks=[dict(id="one",path="current.md",quote="7.1 mg。"),
           dict(id="two",target=dict(source="样品清单",selector=[
               dict(type="TextQuoteSelector",exact="复查。"),dict(type="TextPositionSelector",start=i,end=i+3)])),
           dict(id="three",path="copy.md",quote="27.1 mg。",tags=["质量"])]
    question="现在试片的质量是多少？"
    (src/"case.json").write_text(json.dumps(dict(case_id="demo",questions=[dict(id="q",question=question)],output_contract={
        "inventory":"array","cards":"array","answers":"array","operations":"array","edges":"array","status":"string","handover":"object"})),"utf8")
    out=folder/"ready"
    b=build(src,out,dict(documents=docs,marks=marks),restore=True)
    app=folder/"delivered"/"book"
    handover(out,app,b)
    result=app.parent/"result.json"
    finish(out,src,result,{"answers":[{"id":"q","answer":"现行 27.1 mg。","_refs":["current.md#1"]}]},app)
    payload=json.loads(result.read_text("utf8"))
    assert payload["answers"][0]["evidence"][0]["quote"]==content.splitlines()[0]
    assert payload["cards"][0]["state"]=="quote_absent"
    assert payload["cards"][1]["anchors"][0]["line"]==3
    assert lookup(app/"index.sqlite","27.1",current=True,tag="质量",kind="card")["total"]==1
    assert verify(out,src,result,app)
    assert not lookup(app/"index.sqlite",question,kind="passage")["hits"]
    found=lookup(app/"index.sqlite",question,kind="answer",current=True)["hits"]
    assert len(found)==1 and found[0]["checked_quotes"]==1 and found[0]["answer"]=="现行 27.1 mg。"
    assert found[0]["evidence"][0]["path"]=="current.md" and [x["path"] for x in found[0]["readers"]]==["copy.md"]
    assert payload["cards"][2]["note"]["answer_ids"]==["q"]
    assert lookup(app/"index.sqlite","q",kind="answer",version="a")["total"]==0
    print("Question replay passed: current quote found, alias annotation linked, old numeric fragment excluded.")
    print("Synthetic tests passed: context, recovery, Word, numeric precision, source aliases, selectors and export.")
    try:
        import fitz
    except ImportError:
        print("PDF example skipped: PyMuPDF unavailable.")
        return
    src=folder/"papers"
    src.mkdir()
    with fitz.open() as pdf:
        page=pdf.new_page()
        page.insert_text((42,50),"East: 12 minutes.")
        m=page.add_highlight_annot(page.search_for("12 minutes.")[0])
        m.set_info(title="Reader",content="check")
        m.update()
        key=m.info["id"]
        pdf.save(src/"a.pdf")
    (src/"b.txt").write_text("West: 12 minutes.","utf8")
    plan={"documents":[dict(path="a.pdf",doc_id="A",version="1",status="obsolete"),
                       dict(path="b.txt",doc_id="A",version="2",status="current")],
          "marks":[dict(path="a.pdf",id=key,type="highlight",author="Reader",page=1,quote="12 minutes.",comment="check",tags=["time"])]}
    book=build(src,folder/"pdfbook",plan)
    assert len(book["cards"])==1
    card=book["cards"][0]
    assert card["tags"]==["time"] and card["origin"]["exports"] and card["original"]["vertices"]
    assert card["other_versions"][0]["comparison"]=="changed_line"
    print("PDF passed: one reading, two channels, original geometry retained, changed context flagged.")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("work",type=Path,help="existing writable work directory")
    with TemporaryDirectory(dir=p.parse_args().work) as td:check(Path(td))

