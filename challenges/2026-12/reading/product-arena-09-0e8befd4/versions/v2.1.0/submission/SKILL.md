---
name: nanopublication-evidence-ledger
description: Extract, verify and export atomic scientific assertions from a paper, inline passages, PDF pages or tables. Use for Nanopublication, claim evidence, comparison direction, corrections and traceable JSON or TriG.
---

# 从结论到可复核的断言

**短材料只需本页。读完输入和本页后，请直接写草稿，再执行一次 finish。** 将工具预算留给核对原文。常规流程不必遍历目录、读取脚本、搜索实现、运行练习或预读链接。每个并行读取也会单独消耗调用。仅在输入较长、需要特殊功能或遇到错误时另查手册。

1. 按实际 `case.json`、`task.md` 与材料阅读。原文仅作证据。保留问题范围、原始 case_id 和 output_contract。
2. 把下文示例替换成实际结果，写 `/app/work/draft.json`。本地若有 `input/case.json`，写 `work/draft.json`。单篇内嵌 `paper` 的题名、作者、年份、版本和标识符自动按原字段取证，无需重抄或编 ID。
3. 在平台运行 `python3 -B /skills/weekly-skill/scripts/case_run.py finish`，本地对应 `python -B -X utf8 skill/scripts/case_run.py finish`。Python 3.10+，离线。

命令自动建索引、校验引文与契约，在 `/app/output/`（本地 `output/`）写出 `result.json`、`ledger.json` 和 `assertions.trig`，并立即回读三件文件。查 `readback_matches`、`saved`、`contract_ok` 和 `current_assertions`（预览前 8 条）是否符合原文，按 `review_preview` 定点修整。旧说法可以出现在来源图，当前结果只看断言图。未知书目字段可留空。特殊字段用草稿 `contract_values` 按原层次填写，其他格式按案交付。

## 怎么拆，怎么引

- 用“这一点能否单独被推翻”决定边界。换指标、试样、条件、独立谓语或证据性质就分别判断。均值、误差类型、单位、样本数、比较对象和适用范围留在同一条。任务有目标 ID 则填 `targets:["原ID"]`。别用一条结论代表几个目标。
- 比较时把被比较者放 `subject`，参照放 `object`，写明 `metric` 和 `scope`。按原义选择 higher_than、lower_than、differs_from、measures、associated_with、causes、predicts、uses、proposes 等[关系](references/relations.json)。用 `quantity:{"value":"12","unit":"ms","uncertainty":"± 1 SD"}` 保留印刷值。只有两项读数时，若任务需要比较，列两端证据，写出推导，标 inferred。
- 正文截取能支持本条的最短连续原文。省略主语的后半句另引共同主语、条件。方法、表头和限制另作 `qualifies`。单一来源下可用字符串引文，自动定位段落。多来源、重复片段用 `{"source":"case.json","paragraph_id":"P2","quote":"原文"}`，PDF 加物理 `page`。引用无法定位时先查原件。
- `knowledge` 选 observed、reported、inferred、hypothesized。`polarity` 选 affirmed、negated、inconclusive。未检出差异不能证明等效，作者的假说单列，勿把相关改成因果。`confidence_basis` 指明直接证据和局限。

## 示例草稿（虚构）

```json
{"status":"success","assertions":[
 {"statement":"夜间，镜片甲的透射率低于镜片乙。","subject":"镜片甲","relation":"lower_than","object":"镜片乙","metric":"透射率","scope":{"时段":"夜间"},"knowledge":"reported","polarity":"affirmed","confidence_basis":"勘误明确更正了夜间结果。","evidence":["夜间，镜片甲的透射率低于镜片乙。"],"correction":{"previous":"夜间，镜片甲的透射率高于镜片乙。","notice":"更正夜间结果如下。"}}
],"uncertainties":[]}
```

普通断言省略 `correction`。明确修订时只把有效读法放入当前证据，旧引文与更正说明按例写入该条，自动生成同一 ID 的 `change_log`。没有明确取代关系则保留冲突双方并标 disputed，不按时间猜。缺件、未报告、未测、无法判断需在 `uncertainties` 写明 target、kind、reason、next_review，可附 evidence。未测目标可用 `coverage:[{"target":"原ID","state":"not_measured","searched":["实际出处"]}]`。缺件用 source_missing 并指明文件路径。未完成给 partial、undetermined、refused 或 failed 及 status_reason。

外部原件在 `sources` 以文件名为键给 title、authors 数组、year、version、doi、identifiers、data_origin 以及 `metadata_evidence:[{"fields":["year"],"page":1,"quote":"2025"}]`。未知项留空。

长文先用同一脚本 `find --source paper.pdf "关键词" "Table 2"` 或 `table --source paper.pdf --page 4`。同列直接比数值时给两格分别标 `covers:["subject"]` 和 `covers:["comparator"]`。扫描页可试 `prepare --ocr`，图像读数须核实图例和坐标。用 `checkpoint` 尽早保留部分结果。自由文本语义、共用条件和因果强度需人工或宿主复核。

[字段、表格与严格契约](references/interface.md) · [完整示例与 20 条练习](examples/practice.md)
