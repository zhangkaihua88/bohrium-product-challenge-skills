# 最小调用示例

[示例输入](../examples/audit.json) 是 8 行自造抽取和一份打乱顺序的身份表。从 Skill 目录运行。

```bash
python3 scripts/clean.py run --case examples/audit.json --out output --check
python3 scripts/clean.py trace --out output --id m2
```

示意结果节选如下。

```json
{
  "case_id": "demo-lab",
  "status": "partial",
  "summary": {"input_rows": 8, "retained_rows": 7, "merged_rows": 1, "analysis_ready_rows": 3},
  "records": [
    {"id": "m1", "input_members": ["m1", "m2"], "value": 1250, "unit": "mg"},
    {"id": "m6", "value_kind": "range", "lower": 200, "upper": 400, "qualifier": "[)", "unit": "mg"}
  ]
}
```

`m1` 的 `1,250 g` 按指定小数逗号解释，换算为 1250 mg。按 `m2` 回查可找到 m1 与 m2 的各自原值、身份行、论文表 T3 的 B2 单元格以及重复指向。m3 来自另一批次，保留。m4 与 m5 的湿法和干法条件不同，均留待核查。m7 的缺值和 m8 的未知单位保持空值。
