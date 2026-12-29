"""Self-test on the bundled synthetic rendering example only. No case auto-dispatch."""
import argparse
from pathlib import Path
from ledger import schedule, verify, bill, limits, revise
from review import strict, dump, check, cite


def calculate(case, plan):
    terms, qc = case["contract"], case["quality"]
    n, k = plan["n"], plan["k"]
    renders = 2*n*k
    gpu = terms["setup"] + terms["minutes_per_render"]*renders
    jobs = [["prep", terms["prepare"], "analyst", ""],
            ["run", gpu, "gpu", "prep"],
            ["review", terms["review"], "analyst", "run"]]
    cal, due = terms["windows"], terms["due"]
    time = schedule(cal, jobs, due)
    if time["state"] == "fits":
        if verify(cal, jobs, due, time["spans"]):
            raise RuntimeError("slot mismatch")
    fees = bill([["gpu", gpu, 5, terms["price_per_5_gpu"]],
                 ["analyst", terms["prepare"]+terms["review"], 1, terms["analyst_per_min"]]], terms["cap"])
    rules = limits([
        ["独立场景", n, ">=", qc["n_min"], "个", "/quality/n_min"],
        ["可用量", n, "<=", qc["available_scenes"], "个", "/quality/available_scenes"],
        ["重复", k, "=", qc["k_required"], "次", "/quality/k_required"],
        ["预算", fees["total"], "<=", terms["cap"], terms["currency"], "/contract/cap"],
        ["排程", None if time["state"]=="unknown" else time["state"], "=", "fits", "状态", "/contract/windows"],
        ["已锁定", terms["booking_confirmed"], "=", True, "回执", "/contract/booking_confirmed"]])
    verdict = "拒绝原版" if rules["violated"] else ("暂缓，待证" if rules["pending"] else "所列门槛满足")
    return dict(**plan, renders=renders, gpu_min=gpu, schedule=time, fees=fees, rules=rules,
                decision=verdict, shared_evidence=["/goal","/quality/recheck","/access"])


def demo(target):
    path = Path(__file__).resolve().parent/"example"/"case.json"
    case = strict(path)
    rows = [calculate(case, p) for p in case["plans"]]
    for i, row in enumerate(rows):
        row["inputs"] = [cite(case, f"/plans/{i}/"+key, row[key]) for key in ("version","n","k")]
    # Assertions are regression expectations for this synthetic example.
    assert [r["fees"]["total"] for r in rows] == [24, 31, 31]
    assert [r["rules"]["violated"] for r in rows] == [["重复"], [], ["排程"]]
    assert rows[1]["schedule"]["finish"] == 26
    assert rows[2]["schedule"]["example_branch_only"]["gap"] == 3
    assert all(r["rules"]["pending"] == ["已锁定"] for r in rows)
    assert limits([["edge", 2, "<", 2, "min", "/test"]])["violated"] == ["edge"]
    assert verify({"r":[[0,4]]}, [["x",2,"r",""],["y",2,"r",""]], 4,
                  {"x":[0,2],"y":[1,3]}) == ["r:collision x y"]
    # Hold the source, price and quality rules fixed; vary only the signed booking.
    versions = {p["version"]:p for p in case["plans"]}
    options = {"n":[2,3],"k":[1,2]}

    def measure(old, point):
        row = calculate(case, point)
        return row["fees"]["total"], row["rules"]["violated"], row["rules"]["pending"]

    first = revise(versions,options,measure)
    assert first["complete"] and not first["best"]
    assert all(s["waiting"] == 1 for s in first["versions"].values())
    # A hypothetical confirmation changes eligibility, never the original record.
    case["contract"]["booking_confirmed"] = True
    what_if = revise(versions,options,measure)
    case["contract"]["booking_confirmed"] = None
    assert what_if["best"] == [{"from":"b","params":{"n":2,"k":2},"changed":[],"cost":31,"delta":0}]
    assert what_if["versions"]["a"]["best"][0]["delta"] == 7
    assert what_if["versions"]["c"]["best"][0]["delta"] == 0
    print("As filed:", first["best"], "If booked:",what_if["best"])
    report = dict(case_id=case["case_id"], status="合成示例，已审查，未运行渲染",
                  reviews=rows, sources={"question": case["goal"], "scope": case["access"],
                                         "exception": case["quality"]["recheck"]},
                  gates=["建议 b，管理员须在准备前提供覆盖 GPU 8–19 分钟的独占预约凭据，否则暂停。",
                         "复核人按 /goal 核验两场景全部配对输出及耗时。像素不符则本次不通过，数据缺失则暂不判读。"],
                  uncertainty=["没有未来实测值。GPU 余 1 分钟，推迟 2 分钟即无法按原窗运行，完整重跑需重新核期核费。"],
                  changes=["仅假设预约已确认时，b 无需修改。a 把重复数 1→2，增加 4 次渲染、7 元。c 把场景数 3→2，减少 4 次渲染、费用不变。三者均到同一配置，当前均未锁定。"])
    errors, _ = check(case, report)
    if errors:
        raise RuntimeError(str(errors))
    if target.exists():
        raise FileExistsError("Use a new path to keep the previous example")
    dump(target, report, "x")
    if strict(target) != report:
        raise RuntimeError("readback mismatch")
    print([(r["version"], r["gpu_min"], r["fees"]["total"], r["decision"]) for r in rows])
    print("synthetic self-test OK", target)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("target", type=Path, help="new demonstration JSON file")
    demo(p.parse_args().target)
