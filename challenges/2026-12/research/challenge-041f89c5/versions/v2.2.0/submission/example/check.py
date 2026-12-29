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

from bounds import contrasts
axes = ["同环境", "缓存", "并行"]
rows = {"原版":"+--", "缓存":"++-", "两项全开":"+++", "外机并行":"--+"}
times = {"原版":10, "缓存":7, "两项全开":6, "外机并行":8}
selected = compare(axes, rows, {"方案":axes}, require=axes[:1])["方案"]
assert selected["maximal_shared_axes"] == ["两项全开"]
assert selected["one_change"]["并行"] == ["缓存"]
report = contrasts(axes, rows, times, axes[1:])
assert report["combined"]["gain"]=="4" and report["B_given_A"]["gain"]=="1"
assert report["positive_if_B"] == {"operator":">", "threshold":"9"}
assert report["interaction"] is None and report["missing"] == ["B"]
print("4. 合用省4秒，缓存上增加并行省1秒。外机结果不足以确认协同，同机单独并行须超过9秒才有正交互。")
rows["本机并行"]="+-+"
for value, answer in [(8, "-1"), (9, "0"), (10, "1")]:
    times["本机并行"] = value
    assert contrasts(axes, rows, times, axes[1:])["interaction"]==answer
print("5. 其余条件不动，单独并行用8、9、10秒时，交互收益分别为−1、0、1秒。")
