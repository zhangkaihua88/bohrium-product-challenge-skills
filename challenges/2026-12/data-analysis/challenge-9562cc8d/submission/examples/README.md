# 合成称量示例

两批各三条质量观测。A 组有两条数值相同的独立观测，案例要求保留这两条记录。列字典给出单位 g。命令从 Skill 根目录运行。

```bash
python scripts/viz_case.py --case examples/case.json --plan examples/plan.json --out demo-out --work demo-work
python scripts/check_result.py --result demo-out/result.json --out demo-out
```

`result.json` 的部分预期字段如下。此处为合成示意，运行时会生成完整结果。

```json
{
  "case_id": "synthetic-mass-example",
  "status": "complete",
  "figure": "figures/fig1.pdf",
  "code_path": "code/analysis.py",
  "cleaned_table": "data/cleaned.csv"
}
```

面板数据应记录 A 组 n=3、中位数 4 g，B 组 n=3、中位数 8 g。PDF 宽 89 mm，PNG 保留相同物理宽度。可将 `demo-out/code` 移到独立目录运行 `analysis.py --out`。正式案例由平台在运行时提供。
