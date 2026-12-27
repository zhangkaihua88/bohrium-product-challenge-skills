---
name: literature-data-standardization
description: Standardize scientific extraction tables and trace each measurement back to its paper. Use for 文献数据清洗与标准化、列映射、独立来源表、单位与误差换算、重复抽取与实验冲突.
---

# 文献数据清洗与标准化

先读原始任务、case.json、表头和数字规则。已有数值抽取表时直接运行以下命令。Python 3.10+ 标准库，安装位置按实际环境调整。

```bash
python3 /skills/weekly-skill/scripts/clean.py run --case /input/case.json --out /app/output
```

**先看摘要。** 核对输入行数、展开的指标列、关联来源数、合并成员及未映射列。若有漏列，直接在同一命令末尾加参数，原表保持不动。

- 抽取表和来源表未注明角色时，加 `--input data.csv --identities sources.csv`。两表按抽取 ID 关联。案例已给出材料角色时自动读取。
- 陌生列用 `--map "row_id=导出号" --map "mass=称量值"`。第二项同时识别「称量值 [g]」与「称量值 SD [mg]」。仍需指定列、精度或合同对应时看[配置示例](references/usage.md)。
- 对照原表、表头和脚注。每项测量独立判断，同一行的一个指标冲突不能抹去另一指标的一致观测。只合并同源、同条件、未舍入数值与误差语义一致的重复抽取。不同论文和实验分别保留。
- 打开 result.json 与输出的 CSV，回读原合同字段、位置及文件名。把 run 换成 verify 可独立复算。按 ID 解释合并、异常与回查位置。只对 analysis_ready 为真的同指标、同条件数据做相应均值分析，限值、缺失、未知单位与冲突不代填。

只有 PDF 时先按原文页、表、行列提取并保留原值。额外交付按实际任务补足。无法核实的内容说明原因和可接管位置。

[规则和边界](references/rules.md) · [最小示例](references/example.md)
