---
name: statistical-analysis-and-interpretation
description: 统计分析与结果解读。分析 CSV、SQLite 或批次汇总，依研究设计给出描述统计、组间或配对检验、效应量、区间、多重校正及实际判断。Use for auditable statistical decisions on raw or summarized data.
---

# 先确定要判断的差异

合读 `case.json`、`task.md`、实际表头和字典。确认独立单位、比较方向、应用门槛和输出字段。参数已明确时，直接执行这一条，无需遍历源码、示例或说明。

```bash
python3 -B /skills/weekly-skill/scripts/stat_case.py --check
```

本地命令为 `python -B -X utf8 skill/scripts/stat_case.py --check`。自动使用 `input/` 和 `output/`，平台使用 `/input` 和 `/app/output`。命令会落盘并复算，终端显示结论、缺项与检查结果。计算中间文件放工作目录。仅在字段未声明或识别有误时追加参数，用实际列名替换。

- 选表与原始观测可用 `--data data.csv --group group --value y --unit ms --order B A`，即 B 减 A。SQLite 可加 `--table 表名`。`--inspect` 只预览。
- 每条读数不一定独立。`--key record_id` 用于重导去重，`--uid unit_id` 用于单元内平均，同一单元两种条件另加 `--paired`。不要按行号配对。
- 每行若为不重叠独立观测的批次汇总，追加 `--summary n mean sd`。第三列为标准误时另加 `--sem`。批次数不能替代样本数，边际汇总无法恢复配对或个体分布。
- 只和指定基准比较时用 `--reference 基准名`。若题目要求整个同时区间支持最小改善，追加 `--margin 数值 --better lower` 或 `higher`。是否异于零与达到实际门槛分别回答。

按原工单交付 `result.json`、分析表与代码，核实 `case_id` 和每个原字段。检查器通过仅代表已实现的回读。结论用用户的方向和原量纲说明差多少、区间能排除什么、能否推荐及适用范围。需要其他检验、多结局或专门文件时，从实际数据补算并按原契约整理，保留依据。缺数据、缺单位和执行失败分别说明。细节按需看 [接口](README.md)。
