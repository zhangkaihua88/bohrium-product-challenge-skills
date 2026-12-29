---
name: statistical-analysis-and-interpretation
description: 从任务、原始表、字典和 SQLite 生成可复核的统计结论与交付文件。用于描述、分组或配对检验、相关、效应量、置信区间、多重比较和实际判断。Use for statistical analysis and interpretation of raw or summarized research data.
---

# 统计分析与结果解读

**先运行入口生成实物。** 它直接读取原工单、表和字典，完成清洗、推断、绘图、打包复算代码和独立回读。无需创建分析计划或重写统计程序。

- 有本地 `skill/` 和 `input/` 时，执行 `python -B -X utf8 skill/run.py`。
- 平台执行 `python3 -B /skills/weekly-skill/run.py`，输入 `/input/case.json`、`task.md` 及实际材料，成品落到 `/app/output`，工作文件放 `/app/work`。

命令显示分析列、有效 n、结论、原契约缺项和回读结果。对照原题逐项确认**实际取表、单位、组序、每项分母及用户要作的决定**。入口已交付的文件直接使用。需要补充时按原要求修正，先保留已有结果。

| 需要纠正 | 给同一命令追加参数，用实际字段替换 |
|---|---|
| 选表、指定结局和方向 | `--data values.csv --group mode --outcomes cost delay --order B A`，B 减 A。SQLite 用 `--data source.db --table runs` |
| 数据有重导、重复测量或配对 | `--key run_id` 标记唯一记录，`--uid device` 在单元条件内平均，确认跨组同对象才加 `--paired` |
| 每行是互不重叠的独立样本摘要 | `--summary n mean sd`。若末列为标准误再加 `--sem`。不可将批次均值当作原始样本 |

交付 `result.json` 中原始 `case_id` 和每个要求字段。另有清洗表、图、代码、报告与来源。结合实际结果回答方向、差多少、区间能否支持指定门槛及不确定性。p 值不能替代实际判断。没交代的设计条件写成待核实。读数不足、字段或单位冲突时仅交可证部分。自动核验不能判断所有科学语义。涉及特殊模型、比较族、额外成果或严格字段类型，按原任务补算并复核。仅在需要时查 [用法](README.md) 和 [方法](METHODS.md)。
