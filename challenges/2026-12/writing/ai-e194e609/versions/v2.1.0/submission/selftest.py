"""Offline regression cases. No network, package installs, external prompts or official answers."""
from pathlib import Path
from tempfile import TemporaryDirectory
from argparse import Namespace
from zipfile import ZipFile
import sys

from audit import tokens,compare,audit,witness_merges
from word import read_doc,suggest,marker_info,row_refs,from_comment_locks,scope_edits,commission,table_locks
from exercise import build
from edit import scan,read,collect,dump,hash_file,source_file

def tests(folder):
    passed=[]
    def ok(test,label):
        if not test:raise AssertionError(label)
        passed.append(label)
    f=build(folder/"demo")
    source_hash=hash_file(f)
    doc=read_doc(f)
    c,opts=suggest(doc,["E01","E02","E03"])
    ok(c=={"E01":"P0012","E02":"P0013","E03":"P0014"},"table excluded, comment-only ID assigned")
    ok(len(doc["paras"])==15 and doc["paras"][5]["cell"]=="T1R2C2","cell address")
    ok(row_refs("E04 至 E06")=={"E04","E05","E06"},"inclusive assignment range")
    ok(marker_info(doc["paras"][13],"E03")=={"source":"comment","printed":None,"comment_ids":["7"]},"no invented visible label")
    ok(marker_info(doc["paras"][11],"E01")["printed"]=="【E01】","printed label comes from the source")
    ok(from_comment_locks({"comments":[{"note":"Keep the label verbatim","quote":"Call it “side panel”."}]})==["“side panel”"],"comment locks literal quotation")
    p=dict(text="【E01】 Keep. Very long. Keep.",comments=[
        dict(id="3",range=[12,22],note="Edit only the selected words. Leave the rest unchanged.",quote="Very long.")])
    d={"parts":["Short."]}
    scope=scope_edits(p,"E01",d)
    ok(not from_comment_locks(p) and d["rewrite"]=="Keep. Short. Keep.","edit permission differs from a lock")
    ok(scope[0]["source_text"]=="Very long." and scope[0]["target"]==[6,12],"selection indexes")
    try:scope_edits(p,"E01",dict(rewrite="Keep. Short. Altered."))
    except ValueError:ok(True,"outside selection protected")
    else:raise AssertionError("outside change accepted")
    text="One. One. One."
    p=dict(text=text,comments=[dict(id="4",range=[5,9],note="仅改本批注选区",quote="One.")])
    d=dict(parts=["Two."])
    scope_edits(p,"E02",d)
    ok(d["rewrite"]=="One. Two. One.","middle repeated form identified by range")
    table={"paras":[dict(cell=c,text=t,loc=str(j)) for j,(c,t) in enumerate(
        [("T1R1C1","编号"),("T1R1C2","逐字保留"),("T1R2C1","E04"),("T1R2C2","没做。")])]}
    ok(table_locks(commission(table)["E04"],"查了，没做。")==["没做。"],"literal comes from named table column")
    ok(doc["paras"][11]["highlights"][0]["quote"]=="在具体的操作实施方面，","yellow across runs")
    ok(doc["paras"][13]["comments"][0]["quote"].strip().endswith("proposed a coding scheme."),"native comment endpoints")
    ok(doc["paras"][-1]["highlights"] and "P0015" not in c.values(),"unnumbered highlight excluded")
    ok(source_file(folder/"missing.docx",source_hash,[f.parent])[:2]==(f.resolve(),source_hash),"hash-based recovery")
    ok(source_file(f,"0"*64,[])[0] is None,"wrong hash refused")
    for a,b in [
        ("误差为 12%。","误差为 21%。"),("n=18，P < 0.01","n=18，P > 0.01"),
        ("2.0 mm","2.0 cm"),("10²","10³"),("4°C","−4°C"),
        ("Zhou et al. (2021)","Lane et al. (2021)"),
        ("Lin (2020, p. 12)","Liu (2020, p. 12)"),("[1–4]","[1–3]")]:
        ok(compare(a,b)[0],"hard difference "+a)
    for a,b in [
        ("拟检测样本。","已检测样本。"),("未见显著差异","有显著差异"),
        ("李明（2020）","王芳（2020）"),
        ("A 升高，B 升高。","A 降低，B 升高。"),
        ("The invented exchange illustrates it.","The exchange demonstrates it."),
        ("A rose (Lin, 2020). B fell.","A rose. B fell (Lin, 2020)."),
        ("三组","四组"),("X may explain Y.","X drives Y.")]:
        ok(compare(a,b)[1],"review "+a)
    ok(not any(compare("5 °C 和 p < 0.05","5°C 和 p<0.05")),"unit spacing")
    ok(not any(compare("three people voted.","Three people voted.")),"capitalizing a count")
    source="外框长 24 mm。也就是说，外框的长度是 24 mm。"
    target="外框长 24 mm。"
    pairs=[["外框长 24 mm","外框长 24 mm","长度"],["外框的长度是 24 mm","外框长 24 mm","同一长度"]]
    proof=witness_merges(source,target,pairs,"重复的长度只写一次")
    ok(bool(proof) and proof[0]["source"]==[[4,9],[22,27]],"two sources for one reading")
    ok(not witness_merges(source,target,pairs,"核实长度"),"no automatic merge without instruction")
    ok(not witness_merges(source,target,pairs[:1],"重复的长度只写一次"),"two references required")
    ok(not witness_merges(source,target.replace("mm","cm"),pairs,"重复的长度只写一次"),"unit cannot change")
    ok(from_comment_locks({"comments":[{"note":"封条没拆这一句逐字保留。","quote":"编号不变。封条没拆。"}]})==["封条没拆。"],"an unquoted named sentence keeps its punctuation")
    src="前期报告称，甲组通过率高于乙组[9]。"
    dst="前期报告称甲组通过率高于乙组[9]。"
    d=dict(rewrite=dst,locks=["甲组"],checks=[[src,dst,"前期报告的组间方向与来源相同。"]],
           diagnosis="引述内停顿多余",change="合并引述",boundary="不外推")
    ok(not audit(src,d)[0],"paired evidence")
    ok(audit(src,{**d,"locks":["报告称，"]})[0],"loss of locked phrase")
    ok(audit(src,{**d,"checks":[["[9]","[9]","no claim"]]})[0],"detached citation")
    src_en="Bell (2022) proposed a coding scheme. The vignette is fictional."
    moved="A coding scheme was proposed. The vignette, which Bell (2022) proposed, is fictional."
    bad=dict(d,rewrite=moved,locks=[],checks=[[src_en,moved,"same year"]],explanation="year retained")
    ok(audit(src_en,bad)[0],"wrong claim hidden in whole paragraph")
    bad["checks"]=[["Bell (2022) proposed a coding scheme.","which Bell (2022) proposed,","same verb"]]
    ok(audit(src_en,bad)[0],"same author and verb, object missing")
    bad.update(rewrite="This fictional vignette illustrates the coding scheme of Bell (2022).",
               checks=[["Bell (2022) proposed a coding scheme.","This fictional vignette illustrates the coding scheme of Bell (2022).","terms alone"]])
    ok(audit(src_en,bad)[0],"narrative author loses predicate")
    ok(audit(src,{**d,"checks":[["原文没有的短语",dst,"mismatch"]]})[0],"fabricated source quote")
    ok(audit(src,{**d,"rewrite":src})[0],"unchanged needs permission")
    ok(not audit(src,{**d,"rewrite":src,"checks":[[src,src,"保留理由"]]},True)[0],"explicit keep")
    args=Namespace(input=f,work=folder/"scan",case="Sample",find=[],config=f.parent/"settings.json")
    scan(args)
    draft=read(args.work/"edits.json")
    draft["author_requirements"]="据 Word 委托处理独立摘录"
    for item in draft["edits"].values():item["skip"]="故意测试证据不足分支"
    dump(args.work/"edits.json",draft)
    rows,out=collect(args.work)
    ok(out["status"]=="无法判断" and not out["result"]["replacements"] and len(rows)==3,"unavailable status")
    ok(hash_file(f)==source_hash,"Word remains byte-identical")
    f.write_bytes(f.read_bytes()+b" ")
    try:collect(args.work)
    except ValueError:ok(True,"source changed after scan")
    else:raise AssertionError("stale input accepted")
    return passed

if __name__=="__main__":
    parent=Path(sys.argv[1])
    parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=parent) as tmp:
        passed=tests(Path(tmp))
        print(len(passed),"checks passed")
        print("\n".join(passed))
