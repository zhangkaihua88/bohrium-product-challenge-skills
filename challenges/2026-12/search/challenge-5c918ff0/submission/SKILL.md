---
name: source-bound-literature-federation
description: Use when an organizer supplies Crossref, Europe PMC, publisher or retained citation evidence for multi-database literature search. Reconcile editions, replay captured scopes, preserve field provenance, and deliver the case-native result.
---

# 多数据库联合检索

读 `/input/case.json` 和 `/input/task.md` 后先运行 `prepare`。按原生字段、顺序和文件交付，依据给定的响应、图和本地状态。

## 一次准备

```sh
python3 /skills/weekly-skill/scripts/federate.py prepare --input /input --work /app/work --brief
```

从终端摘要取所需数据。被省略的部分在 `/app/work/summary.json`，完整原始观察在 `ledger.json`。如有明确的查询、图或字段尚未识别，调整 `plan.json` 后用 `prepare --plan /app/work/plan.json` 重放。`result.preview.json` 只提供可机械映射的字段。原生字段要求 DOI 时使用 `fields.doi` 或 `dois_in_response_order` 中的实际 DOI 值。工作标识中的 `doi:` 是台账命名空间前缀。

- 检索按 `queries` 的阶段取 `works_in_response_order`、`raw_occurrences`、`source_stats` 和 `iteration`，其中 `iteration.dois` 给出相应的 DOI 数组。`retained_rows` 的 `null` 表示未知，`0` 表示确认的空响应。同一供应方的同一请求总量只记一次。`topic_coverage` 和 `topic_shared` 仅统计主题回执。`works` 的 `sources` 保留提供该条目字段的来源名称，`field_conflicts` 保留每个不同值及位置。
- 本地查询按任务选择逐记录或逐出版条目判定。条目模式的 `term_evidence` 给出实际字段和原文。引用用 `reference_paths` 的逐种子、逐方向路径、到达的边界及图缺口。每一步含实际边 ID、文件及指针。选用案例指定的标识后，按交付规则重新排列。
- 入库用 `import_comparisons` 的原序快照成员和证据、实际观察差及两侧共有的未解析原始 ID。一侧未提供时保留已知成员，增量待定。用 `works` 核对发表年。用 `quality_claims[].evidence.pointer` 引用完整的版本或撤稿关系对象，复核关系类型和目标标识。全文链接仅证明链接可见。
- 按研究判据给出相关性理由和实际原句。摘要的 `file` 是相对 `/input` 的路径，例如 `captures/ref.json`。JSON 证据的 `pointer` 从原文件根开始，可连同 `file` 直接使用。用 `field_sources` 绑定同一出版条目的选值，撤稿或版本关系引用实际的关系声明。

## 交付

在 `/app/work/result.native.json` 写案例原生结果，保留 `case_id`、状态、缺口和真实证据。可用短脚本从摘要取数、按原生规则排列。契约以 `rows_from`、`result_pointer` 或 `values_from` 明确关联 JSON 行的表格由 `finish` 生成。其余必需文件按题面先写入 `/app/output`。

```sh
python3 /skills/weekly-skill/scripts/federate.py finish --input /input --work /app/work --out /app/output
```

`finish` 预检结构、证据、已识别条目的字段归属和文件约束，通过后写入 `result.json`。修正 `finish-report.json` 的错误，并按原文要求完成其中的人工复核项。Python 3.10+ 标准库。 [接口](references/plan.md) · [最小示例](references/minimal.md)
