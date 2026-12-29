"""Portable example, wholly synthetic. Writes only into the selected output directory."""
from pathlib import Path
import sys
from plan import study, Trial, read, finish, cite

ROOT=Path(__file__).resolve().parent
case=read(ROOT/"example.json")
rules=case["basis"]
cal=case["calendar"]
terms=case["terms"]
speeds=terms["minutes_per_print"]

def run(x, revised):
    n,dpi=x["n"],x["dpi"]
    count=n+1
    t=Trial(terms["cap"], cal["windows"], cal["blocked"] if revised else {})
    t.meta.update(drawings=n, standard=1, prints=count)
    t.check("domains",all(x[k] in levels for k,levels in case["domains"].items()))
    t.check("independent drawings",n>=terms["minimum"],n)
    t.check("calibration",str(dpi) in speeds,dpi)
    t.fee("P / print",count,terms["price_per_print"])
    t.fee("H / batch",1,terms["price_per_review"])
    if str(dpi) in speeds:
        t.slot("export",terms["prep_minutes"]+count*speeds[str(dpi)],"P")
        t.slot("inspect",terms["review_minutes"],"H",after="export")
    else:
        t.check("time at unsupported dpi",None)
    return t.result()

def main(out):
    data=study(case["plans"],case["domains"],run,
               lambda x,r:(-x["n"],-x["dpi"],r["schedule"]["inspect"]["end"]),
               dict(windows=cal["windows"],busy=cal["blocked"]))
    data.update(case_id=case["case_id"],
                evidence=dict(rules={k:cite("example.json",v,root=ROOT) for k,v in rules.items()},
                              values=["example.json#/"+k for k in ("terms","domains","calendar","plans")]))
    sweep=data["revision"]
    best=sweep["best"]
    if best is None:
        data.update(steps=["暂停，复核窗口与报价后按原域重算。"],
                    risk=["不得绕开标准图和校准。"], uncertainty=["仅覆盖已检查的组合。"])
        return finish(data,out,case)
    a=best["audit"]
    data["changes"]["reason"]="增加 P 禁约后，原 4 图高分辨率工序无法连续完成。按图数、分辨率和交付时刻排序。降低分辨率可能漏掉细线。"
    data.update(
        steps=[
            "假设本批每张图的预标线宽均可保持在误差限内。固定渲染版本、缩放和线号，按图档编号去重，锁定原始真值。以工程图为独立单位。",
            f"P 先准备再导出 {a['facts']['prints']} 张，含标准图，使用 {best['params']['dpi']} dpi。按 revision.best.audit.windows 排期，留存图号、分辨率和版本。",
            "H 先检标准图排除尺度偏差，再对盲化文件按同一规则量取线宽，逐图算 |导出值−CAD 真值| mm。全图最大值 ≤0.1 mm 才通过，否则标出超差图。只判断这批图。"],
        risk=["标准图误差 >0.02 mm、缺图或版本漂移即暂停，保留原档与日志，复核标尺和输入后另约整批，重试未计费。"],
        uncertainty=["合成排期和价格。开工前由图档负责人核查使用权、设备授权、保存权限与校准。无实测结果。",f"单像素间距 {25.4/best['params']['dpi']:.4f} mm 大于标准图允差，需计量人员先验证亚像素线宽读数及不确定度。无法确认则暂缓。"])
    warnings=finish(data,out,case)
    assert not warnings
    assert read(out/"result.json")["validation"]["replay_ok"]
    print("synthetic", best["params"],a["total"],sweep["fits"],"/",sweep["checked"])

if __name__=="__main__":
    main(Path(sys.argv[1]) if len(sys.argv)>1 else Path("work/example"))
