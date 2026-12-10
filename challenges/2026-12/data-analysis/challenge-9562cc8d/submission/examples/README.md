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

## 合成配对比较

`paired/` 中的 14 条测量来自 6 个完整对和 2 条孤立记录。标识 `001` 和 `1` 各自代表一件试样。案例登记了单栏图件和双侧配对 t 比较。

```bash
python scripts/viz_case.py --case examples/paired/case.json --out paired-out --work paired-work
python paired-out/code/check_result.py --result paired-out/result.json --out paired-out --replay
```

示例按 After 减 Before 得到 **1.75 g**，95% CI 约为 **[0.133, 3.367] g**，p 约为 **0.03883**。 `data/panel-a-pairs.csv` 记录逐对源行和差值，`data/panel-a-unmatched.csv` 列出两条未配对记录。清洗表保留 14 条有效记录。
