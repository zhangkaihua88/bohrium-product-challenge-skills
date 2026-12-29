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

from lens import linked, hits
# Same words, different owners. Only one locator is valid for each.
words = "室内误差降低。"
b = {"files": {}, "warnings": [], "text": {
    "test.json#/0/source":"report","test.json#/0/results/summary":words,
    "test.json#/1/source":"digest","test.json#/1/quote":words}}
draft = {"evidence":[{"source":k,"quote":words} for k in ("report","digest")]}
copy,added,pending = linked({},draft,b)
assert len(hits(b,words))==2 and len(added)==2 and not pending
assert [r["loc"] for r in copy["evidence"]]==["test.json#/0/results/summary","test.json#/1/quote"]
assert all("loc" not in r for r in draft["evidence"])
print("4. 同一句引文见于原报告和转述，按来源分别定位，原稿不变。")
b["text"]["test.json#/0/abstract"] = words
copy,added,pending = linked({},draft,b)
assert len(added)==1 and len(pending)==1 and "loc" not in copy["evidence"][0]
print("5. 原报告内部两处都能对上，保留待核，不替作者选择。")
