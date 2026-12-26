"""Standalone, synthetic worked example and smoke tests. Does not read a case."""
import argparse
from pathlib import Path
from finish import build
from readpaper import inspect,load,write
from statscheck import ratio,holm,test,interval
from bindings import tables,resolve,find_issues

def stress():
    # Independent synthetic mini-case. Probe the checks with deliberately wrong draft statements.
    records=[{"id":i,"file":"meter.csv","line":i,"text":line}
             for i,line in enumerate(["id,offset_W","P5,2.4","P2,0.0","P4,2.0"],1)]
    records.append({"id":5,"file":"notes.txt","line":1,"text":"计划另有一版，附表未提供。"})
    idx={"rows":records,"bindings":tables(records)}
    proof={"file":"meter.csv","line":4,"quote":"P4,2.0"}
    plan={"file":"notes.txt","line":1,"quote":"计划另有一版，附表未提供。"}
    marked={"findings":[dict(id="X",basis="P4=0.0。未比较临界值。",evidence=[proof,plan],
                                   revision="请删除“各台都合格”。")]}
    alerts=find_issues(marked,idx)
    assert {a['code'] for a in alerts}=={'label_value','absence','revision_target'}
    corrected=resolve(idx["bindings"]["series"],"cut","T1","<2")
    assert "1/3" in corrected and "编号 P2" in corrected and "边界 P4" in corrected
    assert interval("ratio",".80","1.30",".02")["comparison"]=="needs_material"
    assert interval("ratio",".80","1.30",".02",same_test=True)["comparison"]=="disjoint"
    assert interval("difference","0.0","1.3",".02",same_test=True)["comparison"]=="uncertain"
    print("Synthetic redraft checks:",[a["code"] for a in alerts],corrected)

def smoke(root):
    root.mkdir(parents=True,exist_ok=False)
    src,w,o=(root/name for name in ("input","work","output"))
    src.mkdir()
    w.mkdir()
    write(src/"case.json",dict(case_id="demo",output_contract=[
        "case_id","status","sources","checks","findings","uncertainty","change_log"]))
    (src/"task.md").write_text("示例：审查数据清单，保留能核实和待复核的事项。",encoding="utf8")
    (src/"inventory.txt").write_text(
        "A census of 25 meters on the test rack was performed. No units were excluded.\n"
        "A meter passed if absolute deviation was below 2 W. Counts were not weighted.\n"
        "Table 1. Passed: 9/25 (40%).\n"
        "Scope: this rack only. Raw deviations are retained by the site.\n",encoding="utf8")
    inspect(src,w)
    calc=ratio(9,25,"40")
    assert not calc["compatible"] and calc["percent"]==36
    assert test("z","1.96",".05",tail="two")["tails"]["two"]["comparison"]=="compatible"
    assert holm(.2,.01,.01)["adjusted"]==[.2,.03,.03]
    draft=dict(case_id="demo",status="complete",sources=["inventory.txt（合成示例）"],
        checks=[
          dict(area="研究设计",status="通过",basis="本架普查，结论范围与抽样匹配，见 {{1.loc}}、{{4.loc}}。"),
          dict(area="变量定义",status="待复核",basis="界值为绝对偏差 < 2 W，见 {{2.loc}}。缺逐台数据，分类正确性待核。"),
          dict(area="统计方法",status="通过",basis="未加权的描述性计数，未见推断要求，见 {{2.loc}}。"),
          dict(area="样本量",status="通过",basis="25 台全纳入，见 {{1.loc}}。不要求功效分析。"),
          dict(area="结果报告",status="问题",basis="见 A1。引用支持未检查，材料无外引。论证限于本架。数据可得性见 {{4.loc}}。")],
        findings=[dict(id="A1",facet="事实核验、统计报告",type="计算不一致",severity="中等",
          evidence=[{"$cite":2,"quote":"Counts were not weighted."},{"$cite":3}],
          basis="按普通计数 100 × 9/25 = 36，整百分比 40 的舍入范围 [39.5,40.5] 不含 36。直接证据强。",
          impact="表内比例相差 4 个百分点，现有材料不能判定计数与百分比哪一项录错。",
          revision="请按 < 2 W 逐台清点。若 9/25 无误，将表 1 改为 36%，否则同步更正分子和百分比。")],
        uncertainty=["{{4}} 未提供逐台偏差，请提供原表以确认分子。"],
        change_log=["示例复核了分母及普通计数百分比，未修改原稿。"])
    write(w/"draft.json",draft)
    summary=build(w,o,"review.md")
    assert summary["file_line_quotes_checked"]==2 and not summary["possible_missing_keys"]
    assert "inventory.txt L3" in (o/"review.md").read_text(encoding="utf-8")
    assert load(o/"result.json")["findings"][0]["evidence"][-1]["quote"]=="Table 1. Passed: 9/25 (40%)."
    stress()
    print("Example OK:",o)
if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("new_directory",type=Path)
    smoke(ap.parse_args().new_directory)
