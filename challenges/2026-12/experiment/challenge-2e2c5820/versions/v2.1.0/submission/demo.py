"""Self-test on the bundled synthetic rendering example only. No case auto-dispatch."""
import argparse
from pathlib import Path
from ledger import schedule, verify, bill, limits, resume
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
    many = [[f"local{i}",1,"cpu",""] for i in range(8)] + [
        ["send",1,"cpu",""],["audit",8,"reader","send"]]
    urgent = schedule({"cpu":[[0,9]],"reader":[[1,9]]}, many, 9)
    assert urgent["complete"] and urgent["spans"]["send"] == [0,1] and urgent["finish"]==9
    # A valid copy of the index saves the last slot. Labels can run concurrently.
    run = resume({"cpu":[[0,4]],"desk":[[0,6]]},
                 [["index",2,"cpu",""],["labels",3,"desk",""],["render",4,"cpu","index"],
                  ["review",2,"desk","render labels"]],6,approved=["render"],changed=["render"],
                 recover=["index","labels"],rates={"cpu":2,"desk":1},paid=2,cap=15)
    assert run["decision"]=="conditional" and run["now"]["cost"]==19
    assert [x["need"] for x in run["options"]]==[["index"]]
    assert run["options"][0]["cost"]==15 and run["options"][0]["time"]["finish"]==6
    print("export",urgent["spans"]["send"],"minimum receipts",run["options"][0]["need"])
    report = dict(case_id=case["case_id"], status="合成示例，已审查，未运行渲染",
                  reviews=rows, sources={"question": case["goal"], "scope": case["access"],
                                         "exception": case["quality"]["recheck"]},
                  gates=["建议 b，管理员须在准备前提供覆盖 GPU 8–19 分钟的独占预约凭据，否则暂停。",
                         "复核人按 /goal 核验两场景全部配对输出及耗时。像素不符则本次不通过，数据缺失则暂不判读。"],
                  uncertainty=["没有未来实测值。GPU 余 1 分钟，推迟 2 分钟即无法按原窗运行，完整重跑需重新核期核费。"],
                  changes=["a→b 每场景每算法 1→2 次，渲染增加 4 次，费用增加 7 元，仍满足预算。"])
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
