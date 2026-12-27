"""Editable synthetic example only. Never apply to a real review."""
import sys,json
from pathlib import Path
p=Path(sys.argv[1])
d=json.loads(p.read_text("utf8"))
assert d["case_id"]=="demo-foil" and d["status"]=="partial"
by={r["record_id"]:r for r in d["evidence"]}
by["p1"].update(full_screen="include",reason="冷压与原箔同期比较，随机各5片，8 N 对 7 N。",
    quality="设计有随机支持，测量盲法与缺失不明，未报方差，精度存疑。")
by["p2"].update(title_screen="duplicate",full_screen="not_reached",duplicate_of="p1",reason="同一来源 S 的另一库导出。")
by["p3"].update(title_screen="exclude",full_screen="not_reached",reason="综述，非原始试验。")
d["synthesis"]={"answer":"差为 8−7=1 N [p1]，仅单次试验，未证实可重复。","without_high_risk":"无严重风险项可移除，结论不变。"}
d.update(status="complete",uncertainty=["需在另一批独立重复并报告离散度。"],changes=[])
p.write_text(json.dumps(d,ensure_ascii=False),"utf8")
