"""Standalone, synthetic worked example and smoke tests. Does not read a case."""
import argparse
from pathlib import Path
from finish import build
from readpaper import inspect,load,write
from statscheck import ratio,holm,test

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
    # Show that extra native fields outside the standard review are not lost.
    extra=root/"appendix"
    extra.mkdir()
    write(extra/"case.json",dict(case_id="extra",output_contract=["case_id","status","review","sources"]))
    (extra/"task.md").write_text("示例：仅核范围内的原表。",encoding="utf8")
    (extra/"area.csv").write_text("plot,area_m2\nZ3,6.0\nZ1,5.0\nZ8,3.0\n",encoding="utf8")
    inspect(extra,root/"w2")
    write(root/"w2/draft.json",dict(case_id="extra",status="complete",sources=["area.csv"],
        review=dict(supported="仅描述三块样地。",recalculation="{{mean|area.csv|plot|area_m2|>5}}",findings=[])))
    build(root/"w2",root/"o2","audit.md")
    note=(root/"o2/audit.md").read_text(encoding="utf8")
    assert "1/3" in note and "Z3" in note and "Z1" in note
    assert load(root/"o2/result.json")["review"]["recalculation"] in note
    # A single device with more runs must not silently get more weight.
    from importlib.util import find_spec
    if find_spec('scipy'):
        original=root/"repeat"
        original.mkdir()
        write(original/"case.json",dict(case_id="repeat",output_contract=["case_id","summary","status"]))
        (original/"task.md").write_text("各工位等权，对同一工位内的配对差先取均值。",encoding="utf8")
        (original/"times.csv").write_text("station,pass,X,Y\nR,1,17,12\nK,1,9,11\nR,2,24,19\nR,3,25,20\nM,1,20,26\n",encoding="utf8")
        inspect(original,root/"w3")
        write(root/"w3/draft.json",dict(case_id="repeat",status="complete",summary="{{pairs|times.csv|station/pass|X|Y|>=1}}"))
        build(root/"w3",root/"o3","review.md")
        result=load(root/"o3/result.json")["summary"]
        assert "逐行均差 1.4" in result and "均差 -1，" in result and "1/3" in result and "3/5" in result
        print(result)
    print("Example OK:",o)
if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("new_directory",type=Path)
    smoke(ap.parse_args().new_directory)
