---
name: source-bound-literature-federation
description: Use when an organizer supplies Crossref, Europe PMC, publisher or retained citation evidence for multi-database literature search. Reconcile editions, replay captured scopes, preserve field provenance, and deliver the case-native result.
---

# 多数据库联合检索

读 `/input/task.md` 和 `/input/case.json`。以给定响应、图和本地状态为依据，采用案例规定的字段、类型、标识、排序和文件。

## 一次准备

```sh
python3 /skills/weekly-skill/scripts/federate.py prepare --input /input --work /app/work --brief
```

先用终端摘要。按 `additional_in_summary_json` 回读 `/app/work/summary.json` 中所需的段落，例如逐字段的 `works[].field_observations`。筛选可参考 `/app/work/judgments.json` 的题名、摘要和证据，逐篇核对原文。仅在案例明确要求的步骤缺失时补计划，用 `prepare --plan /app/work/plan.json` 重放。

- 检索按实际批次与阶段给出原始行、去重条目、报告总量和失败状态。`null` 表示未知，`0` 表示确认的空响应。`topic_coverage` 只反映主题回执，元数据补证按各自用途引用。
- 用案例指定的标识。DOI 字段及 DOI 列表取 `fields.doi`、各覆盖项的 `dois`、`only_here_dois` 和 `outside_topic_dois`。来源名称取 `source_labels`。终端证据的 `file` 相对 `/input`，JSON `pointer` 从原文件根开始。保留字段冲突各值及其出处。
- 查询迭代保留实际命中、条件与范围变化。引用按每个种子和方向给路径、原始边及可到达的未知端点。用案例指定的别名与排序交付。
- 入库按快照实际成员比较。单侧缺失时把增量留待判定。出版年取发表字段，撤稿和版本关系引用完整原对象，链接可见只证明存在链接。相关性判断逐篇给出判据和实际引文。

## 交付

先把已核对的结果写入 `/app/output/result.json`，保留原生 `case_id`、状态和未完成范围。直接更新这份结果，逐条补齐证据和交付。按题面完成所需文件。对契约明确声明行链接和表头的缺失 CSV 或 TSV，检查时可用 `--materialize-tables` 生成。同一份 JSON 应支持表格和复核。

```sh
python3 /skills/weekly-skill/scripts/federate.py check --case /input/case.json --result /app/output/result.json --evidence-root /input --materialize-tables
```

按检查报告和题面继续修订原生文件。`check` 核对结构、可定位证据和声明的文件，`--materialize-tables` 仅新建明确关联的表格。Python 3.10+ 标准库。 [接口](references/plan.md) · [最小示例](references/minimal.md)
