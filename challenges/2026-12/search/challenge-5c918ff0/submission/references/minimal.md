# 最小调用示例 v1.4.0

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

## 运行示例

把以下契约保存为 `demo/case.json`。

```text
{"case_id":"demo","output_contract":{"type":"object","required":["case_id","status","records"],"properties":{"case_id":{"type":"string"},"status":{"type":"string"},"records":{"type":"array"}},"artifacts":[{"path":"catalog.csv","rows_from":"/records","header":["doi","title","year"]}]}}
```

从 Skill 目录准备证据。

```sh
python3 scripts/federate.py prepare --input demo --plan demo/plan.json --work demo-work --brief
```

根据摘要核对两份原始响应。把下面的合成示意结果保存为 `demo-output/result.json`。演示任务回放题名谓词和去重结果。

```text
{"case_id":"demo","status":"completed","records":[{"doi":"10.5555/demo.1","title":"A Duplicate Detection Study","year":2025,"evidence":[{"file":"cr.json","pointer":"/message/items/0/title/0","quote":"A Duplicate Detection Study"},{"file":"epmc.json","pointer":"/resultList/result/0/doi","quote":"https://doi.org/10.5555/DEMO.1"}]}]}
```

核验实际文件，根据契约生成 `demo-output/catalog.csv`。

```sh
python3 scripts/federate.py check --case demo/case.json --result demo-output/result.json --evidence-root demo --materialize-tables
```

台账有两条来源记录和一个出版条目。两个来源都命中 `joint`。DOI 对应 Crossref 的 `/message/items/0/DOI` 与 Europe PMC 的 `/resultList/result/0/doi`。`catalog.csv` 有 `doi,title,year` 表头和一条记录。

`judgments.json` 提供一行筛选模板和实际题名引文。真实案例需要筛选时，按研究问题填写 `include`、`exclude` 或 `review` 与依据。

真实案例使用 `prepare --input /input --work /app/work --brief` 自动发现来源、生成摘要和台账。真实案例另有明确的本地谓词或字段映射时，补充计划后用 `--plan` 重放。

