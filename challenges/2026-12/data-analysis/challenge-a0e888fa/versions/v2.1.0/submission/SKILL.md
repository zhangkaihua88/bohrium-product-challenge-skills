---
name: clean-research-tables
description: 按数据字典和清洗工单处理科研汇总表、缺测与真零、格式与单位、QC、同键冲突和有效版本。输出可追溯的主表、排除表与对账报告。Research table cleaning and quality checks.
---

# 科研数据清洗与处理

先合读实际工单、字典、单位与质控规则、原表和交付契约。在 Harbor 读 `/input/case.json`、`task.md` 与原件，工作目录为 `/app/work`，交付根为 `/app/output`。以下一段 Python 即可生成并复核成品，无需遍历源码。Python 3.10+，无第三方依赖。

## 从原表直接交付

将下面示例中的文件、字段、规则和依据换为本次真实内容。本地把脚本目录改成 `skill/scripts`，在 Skill 根目录试样例则用 `scripts`。**先确定工单是保留问题行，还是只交合格代表。** 只有后者且有选优依据时才用下例的 `best_valid`。

```python
import sys
sys.path.insert(0, "/skills/weekly-skill/scripts")
from clean import run_table
plan = {"version":1, "source":"示例工单 E2", "fields":{
 "id":{"type":"text","basis":"E2.1"},
 "x":{"type":"number","basis":"E2.2","unicode_minus":True,
      "missing":{"ND":"not_measured"},"numeric_missing":{"-99":"missing"},"censor":["<"],
      "unit":{"column":"u","target":"mm","embedded":True,
              "from":{"m":{"factor":"1000","basis":"E2.2"}}},
      "qc":{"min":"-120","max":"120","basis":"E2.3"}}},
 "dedupe":{"key":["id"],"compare":["x","u"],"keep":"first","basis":"E2.1",
           "on_conflict":"best_valid","required":["x"],"conflict_basis":"E2.3",
           "rank":{"field":"source","order":["final","draft"]}}}
q = run_table("references/selection.csv", "example-run", plan)
print(q["status"], q["output_rows"], q["numeric_checks"][:10], q["pending_keys"][:5])
```

已有 JSON 规则可运行 `python3 /skills/weekly-skill/scripts/clean.py run --data 原表 --plan 规则.json --out /app/output/cleaning`。规则和源表自动存档。用 `cleaned.csv` 作为主表，`excluded.csv` 为所有未留用记录的原始字段、源行、原因和可用的代表行。人读报告 `report.md` 和机读 `quality.json` 都从产物复核。保留整个目录，内含代码和逐行证据。

## 按工单调整

- **保留问题行**时去掉 `on_conflict`、`required`、`rank`、`conflict_basis`，仅合并等价副本。若不授权去重就删掉 `dedupe`。冲突默认整组保留。若要求每种版本各留一条，改用 `on_conflict:"distinct"` 并给 `conflict_basis`，不传 `required` 和 `rank`。
- **只交合格代表**时，`best_valid` 先排掉缺键、必需字段非有效值及超界行，再选最高有效等级。同等级等值按 `keep` 选首或末条。最高有效等级仍有差异，整键待核，不降级。无等级就去掉 `rank`。比较列包括规范值、单位与必要的分层、端点、误差，不含流水号。
- **一列多指标**时数值字段加 `select_by:"指标列"` 与 `by:{"指标名":{"unit":{…},"qc":{…}}}`，顶层用 `report_by:["指标列"]`。多列可共用原单位。标准差可用 `{"type":"number","unit_of":"均值列","difference":true,"basis":"字典位置"}`，不加温标偏移。例见 [summary.json](references/summary.json)。
- **缺测与零**严格按字段区分。字面码用 `missing`，仅工单授权原数的不同写法等价时才用 `numeric_missing`。它在源单位换算前匹配，不会把换算结果同值的真测量当成缺码。删失留空并保存原界及规范界。禁止填补缺失或无效值、从汇总量推断总体。
- **抽查与复跑**。在原始材料独立抽核换算方向、真零、源位置、冲突和空格分母。按需指定顶层 `checks:["数值列"]` 求分指标有效数、真零与校验和，仅用于核对留用数据。进入交付目录运行 `python clean.py check --out . --replay`。增量更新基于原件，输出到新目录。[示例](references/example.md) · [规则、格式与失败处理](references/rules.md)。

最后在输出根写 **result.json**，复制原 `case_id` 并遵守 `output_contract` 的全部字段、形状、路径和状态。列清主结果、来源定位、规则、待核与局限。区分材料缺失、无法解释和执行失败。需要时运行 `contract.py check --case 案例.json --result 结果.json` 查常见形状。仅展示摘要和关键记录，不打印全量审计。
