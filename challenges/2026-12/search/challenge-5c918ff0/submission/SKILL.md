---
name: source-bound-literature-federation
description: Use when an organizer supplies Crossref, Europe PMC, publisher or retained citation evidence for multi-database literature search. Reconcile editions, replay captured scopes, preserve field provenance, and deliver the case-native result.
---

# 多数据库联合检索

先读 `/input/case.json` 和 `task.md`。原始契约决定任务、判断标准、字段、顺序与交付文件。材料限于案例提供的响应与文件。出版、撤稿、全文和本地入库各按实际证据判断。

## 一次准备

```sh
python3 /skills/weekly-skill/scripts/federate.py prepare --input /input --work /app/work --brief
```

用该命令打印的摘要，它含实际来源、请求与页数、去重条目、字段原值和位置、保留的引用边、入库差异及待复核项。摘要也保存在 `/app/work/summary.json`。需要全量时查看 `ledger.json`，特定证据不全时直接打开所指位置。本地用相应的 input、work 和 output 路径。

- 主题检索只统计实际查询回执，出版商与引文的明细用于补证。保留各库实际参数、原始行数、去重数、独有条目、已知未取回页与失败库。批次的 `rows: null` 表示保留行数未知，`rows: 0` 表示已核对的空响应。
- 以 DOI 等确切标识核对同一出版版次，保留冲突、不同版次和来源别名。以字段选择证据为准，区分缺字段、未知和权限失败。
- 引用扩展按案例指定种子、方向、跳数和实际保留边，写出每条路径的原位置。前后入库使用声明的快照成员，保留无法解析成员。查询迭代按同一已给范围记录增、减、保留。
- 逐篇应用实际科研标准。引用字段时附原始值或能核对结论的原句，以及文件和位置。没有证据的状态纳入缺口。报告中提出但尚未执行的检索式标明为计划。

## 交付

发现未识别材料时按 [接口](references/plan.md) 补所缺的计划项，再运行 `run`。有自定义谓词或输出字段时，在同一次实际计算中用摘要或台账生成原生结果。契约与台账字段对应时可填 `judgments.json` 并运行 `assemble`。使用已生成的文件完成交付和一次复核。

尽早在契约允许的状态下写 `/app/output/result.json` 和指定文件。保留正确 `case_id`、所有必需字段、逐条来源、失败范围、不确定性及查询调整。最终核对真实文件、行数、候选、指针、排序和状态。人工生成的 JSON 可用以下命令查结构。

```sh
python3 /skills/weekly-skill/scripts/federate.py check --case /input/case.json --result /app/output/result.json
```

Python 3.10+ 标准库。详细适配、覆盖范围及可复跑样例见 [接口](references/plan.md) 和 [最小示例](references/minimal.md)。
