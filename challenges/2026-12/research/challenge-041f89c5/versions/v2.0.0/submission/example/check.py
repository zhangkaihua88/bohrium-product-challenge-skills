"""Small public controls for claim scope, anchoring and a shared cap."""
from run import demo, here
from bounds import compare, plan, shared
from lens import collect, load, audit

root = here / "input"
book = collect(root)
case = load(root / "case.json")
result = demo()
assert audit(case, result, book)["bound_to_loc"] == 2
result["evidence"][0]["loc"] = "notes.json#/y"
assert audit(case, result, book)["issues"]
print("1. 同一摘录仍存在于材料中，换错段落后定位核对失败。")

axes = ["温度校正", "未调新机"]
rows = {"x": "+-", "y": "-+"}
assert all("+" in column for column in zip(*rows.values()))
pair = compare(axes, rows, {"combined": axes})["combined"]
assert pair["components_only"] and pair["same_record"] == []
rows["z"] = "++"
assert compare(axes, rows, {"combined": axes})["combined"]["same_record"] == ["z"]
print("2. 原资料分开覆盖两个条件，合并覆盖数为零。加入假想联合先例 z 后变为一。")

one = plan(1, {"hour": (5, 1, 3)})["hour"]
two = plan(2, {"hour": (5, 1, 3)})["hour"]
assert one["status"] == "within" and two["shortfall"] == "2"
assert shared(5, [1, 3, 3])["minimum_shortfall"] == "2"
print("3. 每台单独都能做。两台合计且质检只算一次，仍差 2 机时。")


from bounds import window
assert window(1, 3, [2, 2], 5)["status"] == "blocked"
assert window(1, 3, [2, 3], 5)["first_complete_slot"] == 2
print("4. 单次回放需要连续 3 机时。两个 2 小时时段不能完成，第二段延至 3 小时后可行。")

# Every quotation is genuine. Only the owner of the second one is wrong.
nested = {"text": {"sample.json#/0/source": "new", "sample.json#/1/source": "seen",
                   "sample.json#/0/panel/result": "新钟误差上升。",
                   "sample.json#/1/panel/result": "已见钟误差下降。"},
          "files": {}, "warnings": []}
spec = {"case_id": "demo", "output_contract": ["case_id", "evidence"]}
row = {"source": "new", "support": {"loc": "sample.json#/0/panel/result", "quote": "新钟误差上升。"}}
output = {"case_id": "demo", "evidence": [row]}
assert not audit(spec, output, nested)["issues"]
row["support"] = {"loc": "sample.json#/1/panel/result", "quote": "已见钟误差下降。"}
assert row["support"]["quote"] in nested["text"][row["support"]["loc"]]
assert audit(spec, output, nested)["issues"]
print("5. 把已见钟的结果归给新钟时，引文仍与段落逐字匹配。再核所属来源即可发现错误。")
