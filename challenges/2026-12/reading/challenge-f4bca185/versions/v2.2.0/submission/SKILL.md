---
name: literature-data-standardization
description: Standardize numeric data extracted from papers, preserve source evidence and uncertainty, resolve duplicate extractions and flag conflicts. Use for 文献数据清洗与标准化、单位换算、论文表格、异常审查.
---

# 文献数据清洗与标准化

先读实际任务说明和 case.json。核对记录表、数字区域、单位规则、身份列和输出要求。对已抽取的数值表，Python 3.10+ 标准库即可运行。按实际安装位置调整路径。

```bash
python3 /skills/weekly-skill/scripts/clean.py run --case /input/case.json --out /app/output
```

- **读回成品。** 命令打印总数、合并去向、待审行和文件路径。检查 result.json 与 CSV，核实每条原始 ID、合同字段和文件名。把 run 换成 verify，用相同参数复算。外部表加 `--input 文件`，嵌套行加 `--pointer /inputs/rows`。若规则或合同不匹配，按[示例](references/usage.md)在工作目录补 `--profile` 或 `--binding`，保留原输入。
- **核对证据。** 回查原文表头、单位、条件和冲突单元格。只有 PDF 时先在工作目录按页、图表、行列提取。只合并同来源同观测、实体条件与未舍入测量均一致的抽取。不同实验同值仍独立，来源矛盾或换算后不一致的双方都保留，不用均值代替裁决。
- **报告统计边界。** 区分原值和换算值、绝对温度和温差、SD 和 SE。均值与误差单位可不同。限值、区间、缺失、单位待核或冲突记录均不直接求均值。仅对 analysis_ready 为真的同指标、同条件数据做相应统计。用真实行号和文献位置说明合并、暂缓及需要复核的原因，其他交付按原题补齐。

[规则和优先级](references/rules.md) · [最小调用示例](references/example.md)
