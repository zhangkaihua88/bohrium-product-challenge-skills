---
name: source-bound-literature-federation
description: Use when an organizer supplies Crossref, Europe PMC, publisher or retained citation evidence for multi-database literature search. Reconcile editions, replay captured scopes, preserve field provenance, and deliver the case-native result.
---

# 多数据库联合检索

读 `/input/case.json` 和 `/input/task.md`，用原生字段、顺序和文件交付。只回放给定响应、图和本地状态。保留无法判定的项及其原因。

## 一次准备

```sh
python3 /skills/weekly-skill/scripts/federate.py prepare --input /input --work /app/work --brief
```

终端给出证据摘要，全量在 `/app/work/summary.json`。按需查看原文件、`ledger.json` 和工作草稿 `result.preview.json`。摘要包含请求与原位置、保留行和报告总量、独有条目、选值与分歧。行数 `null` 表示未知，`0` 表示确认的空响应。

- 主题候选用实际主题请求的返回集合。补证、引文和入库按各自范围交付。字段冲突保留有据原值、取值规则和位置。
- 查询迭代分别记语料范围、条件改变和实际命中差，保留原生顺序。引用按要求独立向前或向后，逐跳保存原始边指针。只把到达范围内的未知端点写成该次扩展的缺口。
- 入库只比较指定的前后成员。一侧未提供时保留已知成员，增量待定。区分发表时间和索引时间。出版版本、更新通知和目标按显式关系核对。全文链接只证明链接可见。
- 未自动识别的明确谓词、图或字段按 [接口](references/plan.md) 补 `plan.json`，再用 `prepare --plan /app/work/plan.json` 刷新。逐篇执行研究判据，给出实际原句和文件位置。

## 交付

用摘要中的结果和必要的语义判断写 `/app/output/result.json` 及指定文件。兼容的字段可用草稿或 `assemble`，按 `blocking_fields` 补足依据。表格尽量从同一批最终行写出。最后复核原生顺序、必需文件，以及每条引用是否支持实际判断。

```sh
python3 /skills/weekly-skill/scripts/federate.py check --case /input/case.json --result /app/output/result.json --evidence-root /input
```

检查器核对结构、可定位的证据和声明明确的文件约束，语义与其他格式按题面完成。Python 3.10+ 标准库。 [接口](references/plan.md) · [最小示例](references/minimal.md)
