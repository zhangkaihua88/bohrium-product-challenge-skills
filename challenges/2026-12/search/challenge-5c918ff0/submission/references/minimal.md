# 最小调用示例 v1.1

以下为演示接口的合成输入。先建立工作目录 `demo`，在其中保存两个响应与一个检索计划。示例输出均标注为合成示意，不冒充正式案例结果。

`cr.json`

```json
{"message":{"items":[{"DOI":"10.5555/demo.1","title":["A Duplicate Detection Study"],"author":[{"given":"Rui","family":"Li"}],"published":{"date-parts":[[2025,6]]},"type":"journal-article"}]}}
```

`epmc.json`

```json
{"hitCount":1,"resultList":{"result":[{"source":"MED","id":"10001","doi":"https://doi.org/10.5555/DEMO.1","title":"A Duplicate Detection Study","pubYear":"2025","abstractText":"This example compares duplicate detection methods."}]}}
```

`plan.json`

```json
{
  "case_id":"demo",
  "sources":[
    {"id":"cr","source":"Crossref","file":"cr.json","role":"search"},
    {"id":"ep","source":"Europe PMC","file":"epmc.json","role":"search"}
  ],
  "queries":[{"id":"joint","mode":"local","batches":["cr","ep"],"fields":["title"],"all":[["duplicate detection"]]}]
}
```

## 推荐流水线

从 Skill 目录执行：

```sh
python3 scripts/federate.py run --input demo --plan demo/plan.json --out demo/ledger.json
python3 scripts/federate.py judge --input demo --ledger demo/ledger.json --out demo/judgments.json
python3 scripts/federate.py assemble --input demo --plan demo/plan.json --ledger demo/ledger.json \
  --judgments demo/judgments.json --out demo/output --work demo/work
python3 scripts/federate.py check --input demo --plan demo/work/plan.final.json --ledger demo/work/ledger.final.json \
  --result demo/output/result.json
```

真实案例的输入根目录通常还包含 `requests.json`（请求、URL、SHA-256）和 `case.json`（`case_id`、研究问题、`output_contract`）。此时可以把第一步替换为自动发现：

```sh
python3 scripts/federate.py discover --input /input --out /app/work/plan.json --report /app/work/discovery.json
```

`discover` 会识别 Crossref、Europe PMC、出版商和引用页，并生成与上面手写计划同结构的文件；只有请求证据显示实际查询时才生成 `captured` 查询。

## 合成示意结果

- 台账有两条出现记录和一个出版条目 `doi:10.5555/demo.1`。`joint` 的两个来源命中归并到该条目的 `hits`。DOI 从 Crossref 的 `/message/items/0` 下 `/DOI` 取得；PMID 及摘要可回到 Europe PMC 的 `/resultList/result/0` 下 `/id` 和 `/abstractText`。
- `judge` 为 `doi:10.5555/demo.1` 给出一行判断模板，`suggested_evidence` 引用实际题名。
- `assemble` 写 `demo/output/result.json`、`report.md` 和 `assemble-report.json`；记录带来源出现位置和逐字段来源。若没有 `case.json` 契约，输出为完整规范台账视图；有契约时按 `output_contract` 投影，缺失字段列为 gap，不编造内容。
- 因输入只演示关键词查询，未填判断时条目为 `unassessed`。实际案例由执行者按研究问题填写 `include`/`exclude`/`review` 与理由。

## 实际案例的快速入口

`prepare --input demo --work demo-work` 可在不改写输入的情况下生成 `summary.json`、`ledger.json` 和判断模板。前述显式计划仍适用于自定义检索范围和字段映射。进入实际案例后，用实际契约指定的字段和文件产出结果。
