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
from finish import quick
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
    (src/"case.json").write_text(json.dumps(dict(case_id="demo",output_contract={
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
    short=folder/"scratch"
    short.mkdir()
    file=short/"reply.json"
    file.write_text(json.dumps(dict(answers=[dict(id="r",question="样品重量有何改动？",answer="从 7.1 mg 改为 27.1 mg。",
        _refs={"历史":["old.md#1"],"现行":["copy.md#1"]})]),ensure_ascii=False),"utf8")
    (src/"registry.json").write_text(json.dumps(docs,ensure_ascii=False),"utf8")
    recipient=folder/"handover"
    quick(src,file,recipient,restore=True,notes=True)
    hits=lookup(recipient/"book/index.sqlite","样品重量",kind="note",current=True,source="current.md")
    assert hits["total"]==1 and hits["hits"][0]["evidence"][1]["path"]=="copy.md"
    assert [e["quote"] for e in hits["hits"][0]["evidence"]]==[first,content.splitlines()[0]]
    assert "改为 27.1 mg" in (recipient/"book/notes.md").read_text("utf8")
    print("Both original lines and the new reading note were found by question in the recipient's copy.")
    print("Synthetic tests passed: context, recovery, Word, numeric precision, source aliases, selectors and export.")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("work",type=Path,help="existing writable work directory")
    with TemporaryDirectory(dir=p.parse_args().work) as td:check(Path(td))

