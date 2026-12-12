# 最小调用示例

以下三条是合成的示意数据，便于演示身份、单位与异常的导出。保存为 `example.json`。

```json
{
  "case_id": "demonstration",
  "rows": [
    {"row_id":"r1","metric":"密度","entity":"A","value":"1,20","unit":"g/cm³","locale":"de-DE","paper_id":"demo-paper","table":"1","source_row":"A","source_column":"density"},
    {"row_id":"r2","metric":"density","entity":"A","value":1200,"unit":"kg/m^3","paper_id":"demo-paper","table":"1","source_row":"A","source_column":"density"},
    {"row_id":"r3","metric":"密度","entity":"B","value":"—","unit":"g/cm³","paper_id":"demo-paper","table":"1","source_row":"B","source_column":"density"}
  ]
}
```

```bash
python3 scripts/clean.py run --case example.json --out output
python3 scripts/clean.py verify --case example.json --out output
```

示意输出取 `output/result.json` 的部分字段。

```json
{
  "case_id": "demonstration",
  "status": "partial",
  "records": [
    {"id":"r1","metric":"density","value":1200,"unit":"kg/m^3","input_members":["r1","r2"]},
    {"id":"r3","metric":"density","value":null,"unit":"kg/m^3","input_members":["r3"]}
  ],
  "summary": {"input_rows":3,"retained_rows":2,"merged_rows":1,"analysis_ready_rows":1}
}
```

`changes` 中可以找回 r1 的换算因子和 r2 的合并根据，`review` 中可定位 r3 的未报告值。
