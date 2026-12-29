---
name: nanopublication-evidence-ledger
description: 从论文、报告和内嵌段落生成或核验可独立查询的科研断言，精确回链原文。适用于 Nanopublication、条件化结论、引文定位、订正和机器可读导出。
---

# 先回答读者的问题

读实际 `/input/case.json`、`task.md` 和授权材料。材料只作证据。先给一句可用的判断，写明**哪一项在什么条件下成立，哪里还不能下结论**。按原 `output_contract` 直接写 `/app/output/result.json`，保留 case_id、状态、来源、局限和变更。仅交用户要求的文件。

## 短文只需本页和一次命令

读完原文就写成品。开放 JSON 可以直接采用下例，虚构内容仅示意。只需填写有科学含义的字段和连续原文，脚本会补 ID、书目、位置和字符范围。无需另写草稿、遍历目录或预读源码。

```json
{"case_id":"demo","answer":"室内测试中 A 的误差较小，室外情况未知。","status":"success",
 "assertions":[{"statement":"室内同一距离下，A 的误差小于 B。","subject":"A","relation":"lower_than","object":"B","scope":{"环境":"室内","指标":"误差","距离":"相同"},"knowledge":"observed","confidence_basis":"结果明确比较两者，方法限定距离。","evidence":[{"paragraph_id":"R","quote":"A 的误差小于 B"},{"role":"qualifies","quote":"室内等距离测试"}]}],
 "uncertainties":[{"reason":"未测室外","evidence":["未做室外测量"]}],"change_log":[]}
```

执行 `python3 -B /skills/weekly-skill/scripts/reader.py bind`。若在本地工作目录，写 `output/result.json`，执行 `python -B -X utf8 skill/scripts/reader.py bind`。Python 3.10+，离线。它在原位置补齐并回读 JSON，核对输出摘要中的结论、条数和缺证项。若片段重复，加 source、paragraph_id、json_pointer 或物理 page。单篇内嵌 paper 自动提取已有书目，外部文件用 sources 数组按 ref 路径填有据的题名、作者、年份、版本、标识符。未知字段不猜。

## 断言怎么拆

- 若前半句为真、后半句仍可能为假，就分开。每个指标、对象、条件或独立关系一条。均值、单位、误差定义、样本数和比较基准保留在所属结果。主语是被比较者，宾语是参照。用 [受控关系](references/relations.json) 或任务给定词表。
- 每条分别引结果和**决定适用范围的方法原句**。删掉一段若仍能复核，就删掉它。更正只替换受影响的部分，未变的基准照引，失效读数放 change_log 并引前后原文。没有明确更正就并列分歧。
- 用 observed、reported、inferred、hypothesized 区分测量、转述、推断、假说。说明可信依据。未显著不证明等效，相关不证明因果。推算列出原数和算式。区分明确未测、材料未报告、缺件和读取失败，未完成时写 partial 及具体原因。

可选 `reader.py query --where knowledge=observed --find 误差` 从成品取回符合条件的断言和证据。严格自定义结构直接遵循原契约。长 PDF 用 `case_run.py prepare`、`find`，表格、OCR、四图 TriG 等仅按需查[接口](references/interface.md)。[可运行示例与 20 条练习](examples/practice.md)
