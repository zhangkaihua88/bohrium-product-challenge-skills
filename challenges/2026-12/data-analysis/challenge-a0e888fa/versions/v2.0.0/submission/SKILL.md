---
name: clean-research-tables
description: 按科研数据字典与清洗工单处理汇总表、混合单位、重复和冲突、缺失与删失、异常值及质量报告。Use for research table cleaning, per-metric unit and QC rules, auditable deduplication, case.json and task.md.
---

# 科研数据清洗与处理

交付可分析的表、逐行变更、字段报告和可复跑代码。批量读取原工单、数据字典、单位与 QC 规则、文件头和实际记录。常规平表只需本文和原始材料，无需通读脚本。已发表的汇总量不能当作原始实验，禁止填补缺失或无效值、估算总体。业务字段、文件名和状态优先遵从本次要求。

## 一次运行并交付

Harbor 中读 `/input/case.json`、`task.md` 与实际材料，在 `/app/work` 工作，成果放 `/app/output`。本地替换成实际目录。Python 3.10+ 标准库即可。把以下短例的表名、字段、规则及依据换成本次真实内容。可在同一段 Python 中完成清洗、复算和结果映射，无需手改表或另存中间表。

```python
import json, sys
from pathlib import Path
sys.path.insert(0, "/skills/weekly-skill/scripts")
from clean import run_table

out = Path("/app/output")
plan = {"version":1, "source":"替换为来源表与字典位置", "fields":{
  "id":{"type":"text","trim":True,"basis":"工单§1"},
  "value":{"type":"number","basis":"字典§2","missing":{"ND":"not_measured"},
           "censor":["<"],"unit":{"column":"u","target":"m",
             "from":{"cm":{"factor":"0.01","basis":"单位表§2"}}},
           "qc":{"min":"0","action":"flag","basis":"质控§3"}}},
  "dedupe":{"key":["id"],"keep":"first","basis":"工单§1"}}
q = run_table("/input/table.csv", out/"cleaning", plan)
print(q["status"], q["input_rows"], q["output_rows"], q["review_counts"])
```

已有 JSON 规则时直接执行 `python3 /skills/weekly-skill/scripts/clean.py run --data /input/table.csv --plan /app/work/plan.json --out /app/output/cleaning`。每次用新目录。运行会自动回读、精确反算、按快照重放，并在交付目录附上代码和规则。无需再写清洗引擎。

- **一列多指标**。数值规则加 `"select_by":"metric","by":{"压力":{...},"温度":{...}}`，按规范后的指标分别填 `unit` 和 `qc`。顶层 `report_by:["metric"]` 给出各指标的输入与留用口径。多个列共用单位时直接共用 `column`。标准差可写 `{"type":"number","unit_of":"mean","difference":true,"basis":"字典§4"}`，只乘比例，不加偏移。缺失码和超界规则仍按各字段指定。见[可运行汇总表示例](references/summary.json)。
- **重复与冲突**。依据工单选完整复合键，包括必要的时间、分组和重复次序。仅用明确许可的大小写、别名和空格规则。去重可用 `compare` 指定比较列，排除导出流水号，保留测量、单位、分层及不确定度。等值按 `keep` 选代表。冲突默认留整组。若工单要求冲突组内每种等值版本各留一条，再加 `"on_conflict":"distinct","conflict_basis":"工单位置"`。缺键、未知单位、无从判断的冲突保留核查，勿把冲突版本重复计入独立样本。
- **原值与异常**。按字段区分 `missing`、`not_measured`、`not_applicable`、`censored` 与真零。已知上界用 `censor` 保存比较符与换算后的界值，测量值留空。单位先换算，后按目标单位 QC。默认标记保留，明文要求清空才用 `action:"null"`。数值用十进制字符串，避免浮点取整。不要把编码错误、千分位和小数逗号混作缺失。
- **格式和失败**。CSV、TSV、JSON 记录和 JSONL 可直接读。用 `input` 指定 `encoding`、`delimiter`、`header_aliases` 等。孤立坏字节可用 `encoding_errors:"replace"`，能识别行界的错列可用 `ragged_rows:"quarantine"`。读取失败时保留原始数据和已验证部分，报告位置、影响及下一步。在独立表单、PDF、嵌套格式或跨表任务中，按真实布局写最短适配代码，交付原件、提取代码和源坐标。合并时检查键基数、丢失与多配。按需查[规则](references/rules.md)和[示例](references/example.md)。

## 交付前核对

仅打印摘要和关键行。读回 `cleaning/cleaned.csv`、`report.md` 和 `quality.json`。从源表独立抽核一次换算方向、空值与真零、异常和重复组。核对输入减错列隔离、等价删行和冲突删行等于留用行。保留 `row_audit.jsonl`、`duplicates.json`、`rules.json`、`original.*`、`manifest.json` 与 `clean.py`。若要求额外表、图或查询，仅基于允许的留用范围计算，记录分母、单位、排除与失败原因。

**最后写输出根的 result.json**。复制原 `case_id`，逐项遵循原始 `output_contract` 的所有字段、类型、枚举、嵌套和路径。按要求给实际结果、状态、表格或行号证据、异常和不确定性。区分材料缺失、无法判断和程序失败。不要只交目录或固定示例。多步骤时先存能验证的部分结果。可运行 `python3 /skills/weekly-skill/scripts/contract.py check --case /input/case.json --result /app/output/result.json`，路径字段可重复加 `--artifact 字段名`，仍需人工对照原契约中的文字条件。
