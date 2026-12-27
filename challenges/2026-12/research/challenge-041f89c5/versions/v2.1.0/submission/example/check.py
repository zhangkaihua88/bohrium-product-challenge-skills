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

from lens import versions
records = [
    {"rid": "a", "source": "trial", "version": "draft", "date": "2023-09", "text": "初稿记录为改善。"},
    {"rid": "b", "source": "trial", "version": "revised", "date": "2024-02", "text": "更正后误差增大。", "replaces": "a"},
    {"rid": "c", "source": "trial", "version": "later", "date": "2025-01", "text": "扩大样本后效果不确定。", "replaces": "b"}
]
spec = {"case_id": "demo", "records": records, "cutoff": "2024-12-31", "output_contract": ["case_id", "evidence"]}
v = versions(spec)
assert [item[1] for item in v["entries"]] == ["superseded", "in_window", "outside"]
print("4. 年底评审按当时已发布的更正稿判断，翌年更新另列。")
index = {"text": {"case.json#/records/%s/%s" % (i, name): value
                  for i, row in enumerate(records) for name, value in row.items()},
         "files": {}, "warnings": []}
rows = [{**row, "loc": f"case.json#/records/{i}/text", "quote": row["text"]}
        for i, row in enumerate(records)]
out = {"case_id": "demo", "evidence": rows}
assert not audit(spec, out, index)["issues"]
rows[1].update(loc=rows[0]["loc"], quote=rows[0]["quote"])
assert audit(spec, out, index)["issues"]
print("5. 研究编号与引文均真实。把初稿结果归给更正稿时，版本核查能发现错误。")
