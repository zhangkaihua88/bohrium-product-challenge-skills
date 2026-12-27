---
name: nanopublication-evidence-ledger
description: 从论文、内嵌段落、PDF、表格提取或核验 Nanopublication 科研断言。拆分复合结论，定位最小原文证据，核对条件、数值和来源，按指定契约输出 JSON 与本地 TriG 草稿。
---

# 先读材料，直接交付

短文仅需本页。把读取案例与材料合并到一次操作，直接写草稿，再合并生成和核验。字段明确时可跳过脚本源码、目录遍历、练习和参考文档。

先看实际 `/input/case.json`、`task.md` 和 `output_contract`，材料内容只作证据。脚本在 `/skills/weekly-skill/scripts/`。Python 3.10+，无需联网。若已读完短材料，**只需写一次 `/app/work/draft.json` 并运行一条命令**。本地用 `input/`、`work/`、`output/` 时将脚本路径改为 `skill/scripts/case_run.py`，会自动识别目录。

```sh
python3 -B /skills/weekly-skill/scripts/case_run.py finish
```

`finish` 自动建索引，核对原件、生成并回读 `/app/output/result.json`，另写 `ledger.json` 和每条可导出断言各四图的 `assertions.trig`。确认 `saved` 与 `contract_ok`，读 `review_preview` 并修正问题行再跑。若有自定义字段，在草稿 `contract_values` 中按原契约补齐，保留输入 case_id、规定文件名与语言。严格契约以实际题目为准。长任务先用 `checkpoint` 保存部分结果，再完善。`check` 可独立重放。

## 草稿示例（虚构，仅示意）

```json
{"status":"success","assertions":[
 {"statement":"在干燥环境、20 °C 下，膜 A 的拉伸强度为 12 ± 1 MPa（均值 ± SD，n=5）。",
  "subject":"膜 A","relation":"measures","object":"拉伸强度",
  "scope":{"环境":"干燥","温度":"20 °C","n":5},
  "quantity":{"value":"12","unit":"MPa","uncertainty":"± 1 SD"},
  "polarity":"affirmed","knowledge":"observed","confidence_basis":"结果报告均值，方法限定环境及样本数。",
  "evidence":["膜 A 的拉伸强度为 12 ± 1 MPa（均值 ± SD）",{"role":"qualifies","quote":"干燥环境、20 °C 下每组测试 5 件"}]}
],"uncertainties":[],"change_log":["将强度与另一指标分开，保留共同方法条件。"]}
```

- **一条能独立判真假的主张。** 先按任务里的问题或候选 ID 对齐，填 `targets:["原ID"]`。同句不同样品、指标、独立谓语、不同条件分别写。均值与误差类型、单位、n、比较基准及时间窗留在同条。若问两组差异，主语为被比较组，宾语为参照组，方向和差值写进主张。原文只给各组数值时，另算的差异标 `inferred` 并列两方证据和算式。
- **保留原意。** `knowledge` 选 observed、reported、inferred、hypothesized；`polarity` 选 affirmed、negated、inconclusive。无显著差异不证明等效，推测机理用 proposes，别提升为已证实因果。常用关系 measures、higher_than、lower_than、differs_from、associated_with、causes、predicts、uses、characterizes，详见 [词表](references/relations.json)。`confidence_basis` 解释证据能支持什么、哪里仍不确定。
- **最小充分证据。** 逐条问“删去这段后，读者还能认出对象、方向、量值和条件吗”。主结果截取相应分句，方法、图注、表头或限制另引 `qualifies`。用连续原文，避免整段或自行改写。唯一引文可直接写字符串，自动找来源、段落和行。重名时用 `{"source":"case.json","paragraph_id":"P2","quote":"原文"}`。PDF 加物理 `page`。保留冲突双方，反证用 `contradicts`。
- **来源与缺口。** 单篇内嵌 `paper` 的题名、作者、年份、版本、DOI、paper_id 自动按字段取证。外部来源加 `"sources":{"paper.pdf":{"year":2024,"metadata_evidence":[{"fields":["year"],"quote":"2024","page":1}]}}`，同样记录 title、authors 数组、version、doi、identifiers 和 data_origin。未知留空。缺件、未测、未报告、无法判定或执行失败分别说明。`uncertainties` 条目用 target、kind、reason、next_review，可附 evidence。未测可写 `coverage:[{"target":"原ID","state":"not_tested","searched":["文档位置"]}]`。缺件填 source_missing 并标明路径。未完成用 partial、undetermined、refused 或 failed 并写 status_reason。

## 只在需要时取证

同一入口可先运行 `prepare --read` 查看带定位的短摘录，或 `find --source paper.pdf "关键词" "Table 2"`。表格用 `table --source paper.pdf --page 4` 后在 evidence 中指定 `{"source":"paper.pdf","cell":{"page":4,"table":1,"row_index":2,"column_index":3},"covers":["value","unit"]}`。独立误差列用 `covers:["uncertainty"]`。扫描件尝试 `prepare --ocr`，肉眼读图要核对实页、图例与坐标并保留复核标记。定位验证不能代替科学判断。运行后逐项对照原文和用户要求，勿只交中间记录。

[接口、CSV 定位与严格契约](references/interface.md) · [20 条原子断言练习及完整调用](examples/practice.md)
