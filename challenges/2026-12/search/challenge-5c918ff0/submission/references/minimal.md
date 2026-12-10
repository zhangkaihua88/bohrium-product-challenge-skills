# 最小调用示例 v1.3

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
- `assemble` 写 `demo/output/result.json`，诊断记录写入 `demo/work`。结果带来源位置和逐字段依据。没有可解析契约时输出规范台账视图，有契约时投影并报告原生缺项。
- 因输入只演示关键词查询，未填判断时条目为 `unassessed`。实际案例由执行者按研究问题填写 `include`/`exclude`/`review` 与理由。

## 原生交付示例

以下命令复用上述合成输入。示例先声明原生结果和关联表格，再从实际台账选取出版条目。

```sh
python3 - <<'PY'
import json
from pathlib import Path

case = {"case_id": "demo", "output_contract": {
    "type": "object", "required": ["case_id", "status", "records"],
    "properties": {"case_id": {"type": "string"}, "status": {"type": "string"},
                   "records": {"type": "array"}},
    "artifacts": [{"path": "editions.csv", "header": ["doi", "year"], "rows_from": "/records"}],
}}
Path("demo/case.json").write_text(json.dumps(case), encoding="utf-8")
PY
python3 scripts/federate.py prepare --input demo --work demo-work --plan demo/plan.json
python3 - <<'PY'
import json
from pathlib import Path

work = Path("demo-work")
summary = json.loads((work / "summary.json").read_text(encoding="utf-8"))
hits = set(summary["queries"][0]["works_in_response_order"])
records = [{key: row["fields"][key] for key in ("doi", "year")}
           for row in summary["works"] if row["id"] in hits]
result = {"case_id": "demo", "status": "completed", "records": records}
(work / "result.native.json").write_text(json.dumps(result), encoding="utf-8")
PY
python3 scripts/federate.py finish --input demo --work demo-work --out demo-output
```

`demo-output/editions.csv` 的合成示意行是 `10.5555/demo.1,2025`，与 `result.json` 同一条记录对应。实际案例还应按题面保留筛选依据、证据和未解决项。
