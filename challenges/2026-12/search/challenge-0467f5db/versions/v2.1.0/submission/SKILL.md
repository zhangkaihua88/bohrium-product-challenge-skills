---
name: research-coverage-audit
description: 检索覆盖率、已知论文逐篇对齐、漏检归因与限额补检。Audit known-item recall against independent references, distinguish publication versions and verify newly recovered papers from retained searches.
---

# 哪些论文漏了，补检找回了谁

先读输入目录中的 `case.json` 和 `task.md`，确认独立已知集、实际查询、可用来源、预算及输出字段。材料已给参考文件 `reference_set` 和检索日志 `query_log` 时直接执行。Python 3.10+ 标准库，离线运行。按实际安装路径替换示例目录。

```bash
python3 -B /skills/weekly-skill/scripts/answer.py /input /app/output
```

本地相对路径示例为 `python -B skill/scripts/answer.py input output`。可合并读取两份任务说明，再直接运行。常规案例无需先读源码、示例或清单文档。此命令读原件、冻结合格分母、按次重放、生成并回读 `result.json`。先看命令返回的计数与 `needs_attention`，再读 `report.md`。已有文件不必抄成文献表。各类来源可在同一命令后加参数，路径相对输入根目录。

- **角色只写在任务说明中**。加 `--known refs.csv --history searches.tsv`。无日志表可按原式加 `--first 来源 '原查询' 初检.json --extra 来源 '补检式' 补检.json`。两参数可各自重复。已有阶段须保留，只记实际尝试。
- **允许新补检**。当地资料明确是有序检索目录时，用 `--known refs.csv --catalog works.json --term '原题名词' --expand abstract`。有原始 Crossref 引文且获准追踪时可加 `--cited-in records.json`。仅已证实当前约定范围完整时加 `--complete`。缺资格列但原案明确全体合格，可加 `--eligible '纳入依据和位置'`。仅按原案明示额度补 `--budget N`。没有独立清单时选 `--no-reference`，保留候选，覆盖率未定义。
- **复杂输入**。原文或 PDF 仅取实查页、表与行。精确的多组布尔式、窗口、指定方向、有人工裁决的记录见[清单说明](references/interface.md)，用 `--manifest /app/work/manifest.json`。缺参数时仅补所需项。禁止用返回集充当已知集。
- **原案要求其他字段**。`findings.json` 有逐篇 `works`、`coverage`、`recovery_evidence`、`supplementary_queries` 和残余。可用 `--rename 原字段=coverage.final.confirmed_fraction` 绑定语义相同的字段。按原契约补足未映射的专题判断、证据、局限和变更。改写完成后用原命令加 `--check` 复核，`manual_fields` 需另查原件。工作文件放 `/app/work`。

交付时逐项检查分母与排除理由、初检漏项、每次新增和重复、补检后残余及下一步。区分确认漏检找回和未决项转为确认。说明版本冲突、权限与实际数据范围。新入库时间不能代替发表时间。无证据时不声称全库缺失、全文可读、完整引文图或检索式因果。优先人工抽查新增和争议，保留双侧坐标。详见[口径](references/method.md)和[示例](references/example.md)。
