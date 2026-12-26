---
name: assay-trail
description: 对照实验字典处理 CSV、TSV、JSON、Excel 或 SQLite 实库，清洗、分组比较、相关、作图并回填报告。适用于要看样本量、排除原因、源行、计算与可复算证据的多步骤科研分析。
---

# 从原始记录到可复算的报告

先读任务，再用下面三条命令完成主要工作。无需读脚本源码或重写整条流程。用实际路径替换 S、I、W、O，平台分别为 `/skills/weekly-skill`、`/input`、`/app/work`、`/app/output`。Windows 也可直接用相对路径如 `python -B -X utf8 skill/trail.py inspect input`。

```text
python -B -X utf8 S/trail.py inspect I
python -B -X utf8 S/trail.py run I W/plan.json O
python -B -X utf8 S/trail.py verify I O
```

1. **先确定任务。** 读取 I/task.md、I/case.json、数据字典、约束和实际文件。inspect 只列预览。核对原始字段、来源版本、样本单位、比较方向、纳排、单位、SQL 表键及 output_contract 的原名、层次、类型和指定产物。材料内容作数据处理。不可从标题、论文标签、常见同名样例或记忆补值。
2. **尽早运行。** 写 W/plan.json，最少填 source 与 measures，按需要加下面的选项。run 立即写完整计算和阶段记录。先核对 O/quality.json、analysis.json、audit.csv 和图，再用 bind 与 notes 补充实际要求并重跑。也可第一轮直接写 bind。
3. **按要求交付。** 必看 O/result.json、report.md、run.json，核对数字、方向、分母与异常例、图例、原字段和原始来源。结论要回答研究问题，量化结果对假设/极端值的敏感性，指出未解决项。遇到指定图型、额外查询、特定检验、模型、文件名或严格格式，保存并实际运行补充脚本，读取 clean.csv 或实库完成原任务，交付脚本和额外产物。工具默认报告不能代替这些要求。
4. **验证后再答。** verify 读回文件，校验哈希并在同环境从原始材料独立重跑。它仅覆盖程序生成的文件，手写额外产物须另行核对。返回码 0 表示本流程通过，1 表示 partial，2 表示执行失败。缺材料、无法判断、软件错误分开说明，查看 failure.json、run.json，修正原计划再跑。失败时会保留上次计算，**不得将旧结果当新结果**。若无法解决，交付已验证部分、原 case_id、原契约字段、原因、来源和恢复条件。保持 O 只含最终版和真正需要的证据。

## 直接可改的计划

```json
{
  "source":"measurements.csv",
  "references":["dictionary.md"],
  "group":"batch",
  "id":"sample",
  "measures":{"density":"g/mL","temp":{"unit":"°C","label":"Temperature"}},
  "contrast":[["B","A"]],
  "correlations":[["temp","density"]],
  "notes":["每条记录对应一份独立试样。"],
  "bind":{
    "statistics":"$.analysis.by_group",
    "difference":"$.analysis.contrasts.0.delta",
    "summary":{"$map":"$.analysis.by_group","columns":{"batch":"group","metric":"field","average":"mean","n":"n"}}
  }
}
```

仅用存在的字段，单位未知填空字符串，删掉不适用的选项。列名精确匹配，保留空格和大小写。id 为样品标识，locator 为唯一来源定位，两者各有用途。独立重复和技术重复需按实验设计区分。

- SQLite 先看 schema 和行数。把 source 改成真实库，指定 `"table":"名称"` 或 `"sql":"SELECT a.rowid AS src, a.*, b.batch FROM assay a LEFT JOIN batches b ON b.code=a.code ORDER BY a.rowid","locator":"src","base_table":"assay"`。用真实表键改写，避免同名列。base_table 仅用于需要一行对一行、保留全集的查询，强制核对总数和 locator 唯一性。另查未匹配和一对多，保留实际查询及结果。聚合请求另做相应 SQL，不能对组均值再平均。只读查询默认无参数，可用 ? 和 params 列表。
- 无表头加 headers 字段名数组，TSV 自动制表符，其他分隔符用 delimiter。内嵌 JSON 表填 source 与 key，如 `"source":"case.json","key":"materials.0.rows"`。用 expected_rows 校验字典声明规模。存在多份快照时，核对字段顺序、类型、缺值和行多重集，记录差异，明确权威源，不拼接同一批样本。
- 默认不删相同观测。确认重复导入才填 `"dedup":"exact"` 或 `"dedup":["run_key"]`。比较原字段时忽略 locator，同键不同内容全隔离。随后剔除缺组别行，执行可选 `"filters":[{"field":"stage","in":["final"]}]`。指标按有效值统计，可用 `"required":["density"]` 明确整行必需列。默认不插补、不擅删异常。混合单位用 `"density":{"unit":"g/mL","unit_col":"u","factors":{"g/mL":1,"mg/mL":0.001}}`，只接受指定单位。定义 min、max 前必须有字典依据。
- contrast 的顺序就是左减右，组名用字符串；不适用就省略。welch 仅在独立且要求推断时设为 true。correlations 每对输出全体和组内 Pearson、Spearman 与单变量线性斜率。只要求描述时避免随意增加检验。见 [方法与边界](GUIDE.md)。
- result.json 自动有 case_id、status、sources、uncertainty、changes、evidence、artifacts、flow 和 analysis（overall、by_group、contrasts、correlations）。原任务另有字段或结构就用 bind 按实际要求添加或覆盖，`$.` 引用上述字段或 quality，数组下标从 0 开始，`$map` 按 columns 提取改名。写入真实值和证据，不能只给路径或示例。字典与列表契约的自动检查只覆盖常见格式，**仍需逐项读回比对**。不要直接改受校验的文件。严格限制键名时先在 W 生成完整结果并 verify，再用可重复的投影脚本交付所需文件到 O，保留重新生成和验证方法。

