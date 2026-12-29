---
name: clean-research-tables
description: 按科研数据字典和工单清洗汇总表，保留原件、缺测与删失、单位、QC、冲突版本和来源。Research table cleaning and audit.
---

# 科研数据清洗与处理

## 一次生成并核验整份交付

先合读原表、字典、工单与输出契约。若要主表、逐行记录和质量报告，直接调用 `deliver`。它已核对从原件到成品的每行去向、单位反算、报告和文件路径，写出并返回 **result.json**。无需先查源码、列出其他文件或另写清洗程序。

以下是自造示例 D，在作品根目录可直接运行。实际调用时把 `scripts` 改为 `skill/scripts` 或 `/skills/weekly-skill/scripts`，换成工单给的字段、规则、输入路径、输出根与 case_id。

```python
import sys
sys.path.insert(0,"scripts")
from clean import deliver
plan = {"version":1, "source":"D",
 "sources":{"supplement.csv":{"header_aliases":{"label":"sample","type":"property"}}},
 "fields":{"reading":{"type":"number","basis":"D2","unicode_minus":True,
   "missing":{"ND":"not_measured"},"numeric_missing":{"-99":"missing"},"censor":["<=","<"]}},
 "catalog":{"field":"reading","metric":"property","unit":"units","normalize_absent":True,
   "columns":{"metric":"property","unit":"from","target":"to"}},
 "dedupe":{"key":["sample","property"],"compare":["reading","units"],"keep":"first",
   "basis":"D1","on_conflict":"distinct","conflict_basis":"D3"},
 "view":{"sample":"sample","property":"property","reading":"reading","units":"units",
   "state":"reading.state","op":"reading.op","bound":"reading.bound","file":"@file","line":"@line"}}
result = deliver(["references/plate.csv","references/supplement.csv"], "demo",
                 plan, case_id="example-D", dictionary="references/scales.csv")
print(result)
```

在真实任务保留输出根的整个目录。默认 `table` 为 `cleaning/main.csv`，`audit` 为 `cleaning/row_audit.jsonl`，`report` 为 `cleaning/report.md`。status 为 ok，遇未知单位、待核冲突、解码恢复或空表等为 partial。运行异常不会捏造成功结果。报告含去重数和冲突键。只需从原表抽核有代表性的换算、界限、真零和去向。独立复核可在 cleaning 目录运行 `python clean.py check --out . --replay`。

## 按原工单改这几个位置

- **单表**直接传一个文件路径，删去 sources。多份同义表按优先顺序列出。sources 用文件名分别指定 encoding、delimiter、skip_lines、decimal、group、header_aliases 等。主键编号默认文本。
- **单位与质控**。字典每个指标和源单位各一行时，catalog.columns 用 metric、unit、target、factor、offset、min、max、action 映射原字典表头，同名可省。仅认所列源单位。工单要求缺测也用目标单位才选 normalize_absent。**无外部字典**就去掉 catalog 与 dictionary，在数值字段加例如 `"unit":{"column":"u","target":"m","from":{"cm":{"factor":"0.01","basis":"工单"}}},"qc":{"min":"0","max":"5","basis":"工单"}`。多指标可用 select_by 和 by。
- **读数**。正常 valid，超界默认保留规范值并标 flagged。未知单位 unresolved 留空且保留原单位。删失 censored 留空，op 保留原比较符，bound 使用目标单位。只有一个单位列时用规范单位，为避免歧义另存原单位可取 reading.raw_unit。missing 只匹配原文字面，unicode_minus 仅解析负数。仅授权等同排版负号时另开 missing_minus_variants，授权换算前任一等值原数都属缺码才用 numeric_missing。真负数与真零保留。不得填补或估计总体。
- **重复**。key 是实际联合主键。compare 填规范化后判断等价的列，数值列已连同状态、界限和比较符一起比，不加入来源行号。distinct 仅删除每种等价版本的后续副本，冲突的不同版本均保留。需留整个冲突组时去掉 on_conflict 与 conflict_basis。无去重授权则删掉 dedupe。
- **成品**。view 按“输出列名到来源字段”指定列序。逐行记录包含全部输入、留用位置及删留原因。若结果只需更改路径字段名，可给 deliver 传 `paths={"table":"main.csv","report":"quality.json","audit":"row_audit.jsonl","excluded":"excluded.csv"}`，按需增删。

Harbor 中以 `/input/case.json`、`task.md` 与原件为准，临时文件放 `/app/work`，成果放 `/app/output`。若要求嵌套结构、额外分析或其他状态枚举，用 `run_table(data, out, plan, dictionary=...)` 生成清洗包，按原 output_contract 的全部字段自行组装输出根 result.json。区分材料缺失、证据不明和执行失败。Python 3.10+ 标准库即可。其他情形见[规则](references/rules.md)和[保留的单表、优先级和多表实例](references/example.md)。
