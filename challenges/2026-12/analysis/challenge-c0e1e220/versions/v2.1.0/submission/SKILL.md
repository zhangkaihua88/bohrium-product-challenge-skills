---
name: statistical-analysis-and-interpretation
description: 分析科研数据表或 SQLite，核对原始样本、分组与配对、统计假设、效应量、置信区间、多重比较和实际解释。Use for reproducible group comparisons, stratified or paired estimates, association and result interpretation.
---

# 统计分析与结果解读

先读原始 `case.json`、`task.md`、实际字典和表头。按任务确认每个问题的观测单位、分母、组别方向、结局与单位。**优先回答原问，并保留原字段和附件要求。** 不按数据集名称猜结局或主键。

若已给出表和字段，直接运行。脚本会读取数据并回读产物，无需浏览源码。

```bash
python3 -B /skills/weekly-skill/scripts/stat_case.py --case /input/case.json --out /app/output --check
```

本地相对目录用 `python -B -X utf8 skill/scripts/stat_case.py --case input/case.json --out output --check`。在 `/app/work` 或本地 `work` 做额外计算。命令末行给出核验情况，前一行含实际样本和结论。查看 `report.md` 和图，核对 `result.json`。按需读 `analysis.json` 中的精确值，无需抄写整份 JSON。

**任务只用文字说明时，直接追加相应参数。** 用实际列名替换示意值。`--inspect` 可预览表头、前两行和契约。
- 选表和方向可用 `--data test.csv --group mode --value duration --order B A --unit ms --estimand mean`，计算 B 减 A。SQLite 用 `--data log.db --table records`。无表头加 `--no-header --columns 列名1 列名2 …`。
- `--key record_id` 去重导出。`--uid sample_id` 在单元内汇总技术读数。配对另加 `--paired`，需有匹配依据。不能把重复读数或相同数据的多个快照相加。
- 只有题目给出共同比例且组层独立时，才加 `--by class --mix low=0.4 high=0.6`。分清观测粗差、层内差和目标构成差。未给权重不默认等权；总体检验不能证明每层都适用。
- 多个结果分别运行到工作子目录，按原问题合并并明确校正族。脚本适合单一主要结局。复杂设计、指定的其他方法、特殊字段或额外图表请用同一来源补写并执行代码，保留其输入与结果。

**交付前**确认 `case_id`、每个原契约字段的实际值与类型。对照 `row_audit.csv`、`cleaned.csv` 和 `analysis.json` 中的计划、异常及假设。检查来源覆盖、样本量、方向、统计量、适用的 df、p、效应和区间。解释实际大小与剩余不确定性，避免把不显著当等效、把组间关联当因果。若有缺失映射或仅尽力匹配的类型，按 [接口说明](README.md) 补足。无法确定单位、查询失败或样本不足时保留可证部分，说明影响和恢复方法。自检不能代替研究判断。
