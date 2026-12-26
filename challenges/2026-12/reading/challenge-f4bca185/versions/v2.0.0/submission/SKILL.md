---
name: literature-data-standardization
description: Clean literature extraction records, units, locales and duplicate identities into an auditable table. Use for 文献数据清洗与标准化, 科研抽取表, 同义归一, 原文回查, 单位换算, 富含缺值或重复的论文数据.
---

# 文献抽取表清洗与原文回查

用 Python 3.10+ 标准库。先读实际任务说明、案例和所引用的材料。**清点所有抽取行、单位与数字区域规则、行身份和合同**，再运行。工作文件放在 `/app/work`。在评测环境可直接执行以下命令。

```bash
C=/skills/weekly-skill/scripts/clean.py
python3 "$C" inspect --case /input/case.json
python3 "$C" run --case /input/case.json --out /app/output --check
```

第二行命令列出材料、内联表、列映射和合同。字段或规则需要调整时，在最后一行按实际材料追加选项。**以本案定义为准**，不得按领域标签推断单位、原值或重复身份。

| 情形 | 处理 |
| --- | --- |
| 抽取表在外部、候选数组不唯一 | 用 `--input /input/data.csv` 选择原始表，多表重复传入。内联行指定 `--pointer /inputs/rows`。路径按实物替换。 |
| 单独的行身份清单 | 用 `--identities /input/ids.csv` 按抽取 ID 关联。内联 `row_identities` 自动读。保留物质、实验条件、批次、来源语境和原始位置。 |
| 自定义列名、目标单位、数字区域或同义词 | [配置示例](references/usage.md)。按材料在工作目录写 `--profile /app/work/profile.json`。没有配置文件时可直接读 `cleaning_profile`、`target_units`、`unit_rules`、`locale_rules` 与 `entity_aliases`。新指标须给目标单位。 |
| 原论文可核查 | 优先读取有冲突、换算、重复、缺值的原表单元格和列标题。可独立转录为带位置的长表，传 `--paper-cells /app/work/original.json`。禁止从清洗行复制原文证据。只有 PDF 时先按页表行列抽取，保留证据，再运行。 |
| 合同含自定名或复杂结构 | 可先向工作目录运行 `--draft`，查看全量账本。按原 `output_contract` 写 [binding](references/usage.md)，正式运行移除草稿参数，追加 `--binding /app/work/binding.json`。 |

**交付前**检查所有合同字段、指定文件名和 `case_id`。核对物理输入行数、宽表展开数、保留数及合并去向。打开实际 CSV 和审阅队列。按需运行 `python3 "$C" trace --out /app/output --id 实际行ID` 回查某条原值、文献位置、合并成员、公式和待确认原因。合同指定的其他表格或叙述字段需直接按材料补齐并回读。不要用草稿覆盖交付。

仅数值或名称相同不能合并。不同条件、不同出处和未证实的冲突分开保留。未知单位、未报告值保持空值。区间和检测限按原类型统计。结果需说明已完成范围、待核实位置和接管方法。处理失败看错误码，修正输入或规则再复验。

[规则与边界](references/rules.md) · [本地最小示例](references/example.md)
