"""Demonstration only. Generate and check a small synthetic, human-coded assessment."""
import json
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent))
from lens import collect, load, pin, audit
from bounds import compare, plan


def demo():
    root = here / "input"
    case = load(root / "case.json")
    book = collect(root)
    axes = ["温度校正", "未调新机", "温差大于8℃", "逐日对照"]
    comp = compare(axes, {"x": "+-?-", "y": "-++-"},
                   {"方法": axes[:1], "新机温度校正": axes[:2], "完整条件": axes})
    assert comp["方法"]["same_record"] == ["x"]
    assert comp["新机温度校正"]["components_only"]
    assert comp["完整条件"]["never_matched"] == [axes[3]]
    facts = {
        "x": ("对见过的石英钟拟合线性温度校正。相对未校正的日绝对误差在室内平均降低 25%。",
              "方法先例。已见机器且为室内平均，不能推到新机每一日。"),
        "y": ("新石英钟回放，温差大于 8 ℃ 时，未校正的日绝对误差均值为 2 秒。未试温度校正。",
              "场景先例。仅未经校正的误差均值，无同日校正对照。")
    }
    evidence = []
    seen = {}
    for row in case["records"]:
        source = row["source"]
        quote, why = facts[source]
        if source in seen:
            evidence.append(dict(row, decision="重复，不另计", see=seen[source]))
        else:
            seen[source] = row["rid"]
            evidence.append(dict(row, decision="间接纳入", why=why,
                                 **pin(book, quote, "notes.json#/" + source)))
    caps = {"机时": (5, 1, 3)}
    return {
        "case_id": case["case_id"], "status": "合成示例，给定资料评估完成，未执行检索或试验",
        "decision": "不按两机原案启动。先确认有合格日，再用一台做反例检查。",
        "question": "对两台未调机，在温差>8 ℃的每个完整日，锁定校正后日绝对误差是否≤未校正值的80%？任一有效日改善<20%即可推翻。基线零则比例不可判，另报绝对值。",
        "search": {"done": "穷读 notes.json，3条记录归2源，均涉及对象，直接0、间接2。见证据行。",
                   "planned": '拟在 WoS 执行 TS=(("quartz clock*" OR "quartz oscillator*") AND (drift OR "temperature compensation"))。建库至立项日，不限语言。按 DOI 和版本去重，题摘保留石英钟实测，全文核验新机、温差和逐日对照。分歧回读，前后引文一轮无新增即停。'},
        "evidence": evidence,
        "novelty": "方法已见 one。two 只覆盖场景，两项不能拼成已验证组合。建议表述为检验既有方法在新机高温差下的逐日失效边界。若补见同条件逐日对照则降为复核。",
        "feasibility": {"basis": "case.json#/resources", "两机": plan(2, caps), "一机": plan(1, caps)},
        "uncertainty": "无直接可比的相反结果。两项均值会掩盖坏日。合格天、记录质量及执行人待核，一台不能证实两台全部达标。",
        "changes": "撤回首次方法表述。保持参数冻结，同日配对回放，质检缺失及温差标签，无合格日则停，出现反例则改查失效机制，否则补足机时再测另一台。"
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("pass a fresh output directory")
    out = Path(sys.argv[1]).resolve()
    if out.is_relative_to(here.parent):
        raise SystemExit("use a path outside the skill")
    out.mkdir(parents=True, exist_ok=True)
    dest = out / "result.json"
    result = demo()
    with dest.open("x", encoding="utf8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False, allow_nan=False)
    print(json.dumps(audit(load(here / "input/case.json"), load(dest), collect(here / "input")), ensure_ascii=False))
