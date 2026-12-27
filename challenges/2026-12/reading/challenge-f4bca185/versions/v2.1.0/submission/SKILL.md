---
name: literature-data-standardization
description: Standardize literature extraction records with their row identities, number locales and unit rules. Use for 文献数据清洗与标准化、原文抽取表、换算、同义词、重复与科学冲突复核.
---

# 文献数据清洗与标准化

先读本案 task.md、case.json 和所指材料。用 Python 3.10+ 标准库直接处理原始记录、身份表和规则。

```bash
python3 /skills/weekly-skill/scripts/clean.py run --case /input/case.json --out /app/output
```

程序按材料角色读取文件，关联抽取 ID，换算后判重，最后回读结果。先核对打印出的总行数、身份关联数量、规则来源与待审原因。打开 result.json 和打印出的 CSV，核实每个合同字段及要求的文件名。只提交本案实际运行的结果。

**交付时讲清三件事。**

1. 说明输入、合并、保留及可用行数。只将 `analysis_ready=true` 的同指标、同条件数据用于相应分析。区间和检测限不能充当点估计。
2. 用真实行 ID、原值、换算式、目标值和原文位置说明关键处理。去重还要核实同一观测、物质、来源语境、条件与误差口径。跨实验或不同论文的同值独立保留。
3. 对同一观测换算后仍不同的数值，列出双方及回查位置，查阅原表、脚注和方法，不取平均。未知单位、未报告值保留空缺。区分未报告、材料不足和处理失败。

**仅在必要时补参数。** 角色未注明或同类文件不唯一，用 `--input` 指定抽取表，`--identities` 指定身份表，`--profile` 指定规则。遇到陌生字段或合同先看[两份小配置](references/usage.md)，在 /app/work 写映射后用同一命令重跑。原件只有 PDF 时先定位原表，保留逐行页码、表号和原始值。其他非表格要求按原合同补齐。用相同参数把 run 换成 verify 可从原文件独立复算。

[最小示例](references/example.md) · [规则与停止条件](references/rules.md)
