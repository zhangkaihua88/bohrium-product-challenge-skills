"""Local regression probe. All documents are created in a fresh temporary directory."""
from pathlib import Path
from tempfile import TemporaryDirectory
from argparse import Namespace
from exercise import build
from edit import load, compose, emit, read, hash_file, source_file
from audit import evaluate
from word import scope_edits

def verify(w):
    doc=build(w/"exercise")
    original=hash_file(doc)
    cfg=doc.parent/"settings.json"
    ctx=load(Namespace(input=doc,config=cfg,case="Sample",find=[]))
    assert list(ctx["targets"].values())==["P0012","P0013","P0014"]
    assert source_file(w/"lost.docx",original,[doc.parent])[0]==doc.resolve()
    assert source_file(doc,"0"*64,[])[0] is None
    d={
     "E01":["零点复核通过后，我们拟校准 3 台温度计。校准工作尚未开展。","保留通过复核的条件和未开展的进度。"],
     "E02":["湿态下，A 膜的断裂应变高于 B 膜。干态下，两者未见显著差异。","并列两个条件，干态仍只说未见显著差异。"],
     "E03":["Lane (2021) proposed a coding scheme. The invented exchange below illustrates the scheme but provides no evidence of uptake.","The source supports the proposal. The example is fictional."]}
    result,_=compose(ctx,d)
    assert result["status"]=="成功",result["uncertainties"]
    assert result["evidence"]["passages"][2]["marker"]["source"]=="comment"
    assert result["result"]["replacements"][0]["text"]==d["E01"][0]
    emit(ctx,d,w/"safe.json")
    saved=hash_file(w/"safe.json")
    for key,a,b in [("E01","通过后","通过前"),("E01","3 台","4 台"),("E03","2021","2011")]:
        changed={**d,key:[d[key][0].replace(a,b),d[key][1]]}
        out,_=compose(ctx,changed)
        assert out["status"]=="部分完成" and len(out["result"]["replacements"])==2
        assert any(r["id"]==key and r["review"] for r in out["result"]["fidelity_checklist"])
        try:emit(ctx,changed,w/"safe.json",replace=True)
        except ValueError:pass
        else:raise RuntimeError("incomplete result replaced successful output")
    assert hash_file(w/"safe.json")==saved
    s="外框长 24 mm。也就是说，外框的长度是 24 mm。"
    dst="外框长 24 mm。"
    assert evaluate(s,dst,"重复的长度只写一次",[],False)[2]
    assert evaluate(s,dst,"核实长度",[],False)[0]
    assert evaluate(s,dst.replace("mm","cm"),"重复的长度只写一次",[],False)[0]
    assert evaluate("内框长 24 mm。外框长 24 mm。",dst,"请合并重复项",[],False)[0]
    for a,b in [("p < 0.05","p > 0.05"),("3℃","−3℃"),("9²","9³"),
                ("Hale (2021) used the term.","Hale (2021) coined the term."),
                ("输出偶有延迟[1]。风扇也响。","输出偶有延迟。风扇也响[1]。")]:
        assert evaluate(a,b,"",[],False)[0],(a,b)
    assert not evaluate(s,s,"",[],True)[0]
    assert evaluate(s,s,"",[],False)[0]
    p={"text":"前。原句。后。","comments":[{"id":"2","range":[2,5],"note":"仅改选区"}]}
    obj={"parts":["新句。"]}
    scope_edits(p,"E01",obj)
    assert obj["rewrite"]=="前。新句。后。"
    try:scope_edits(p,"E01",{"rewrite":"改。新句。后。"})
    except ValueError:pass
    else:raise RuntimeError("protected suffix")
    assert hash_file(doc)==original
    doc.write_bytes(doc.read_bytes()+b" ")
    try:compose(ctx,d)
    except ValueError:pass
    else:raise RuntimeError("changed source accepted")
    print("PASS")

if __name__=="__main__":
    with TemporaryDirectory(dir=Path.cwd()) as w:verify(Path(w))
