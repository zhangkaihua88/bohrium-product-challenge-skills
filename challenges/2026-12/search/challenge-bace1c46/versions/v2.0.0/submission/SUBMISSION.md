# 文献研究质量评价 v2.0.0

## 好任务

科研人员收到一篇新论文后，需要判断该研究的设计、统计和报告能支持哪个具体结论。摘要很难说明不同结局的失访、调整口径或可复核性。本 Skill 把每个结果的判断、证据位置、风险和缺项整理成可以逐行回到原文的记录。

## 好作品

将本目录作为 Agent Skill 安装并让 Agent 读取 `SKILL.md`。给它研究问题、要评价的论文或实际候选材料、目标结果和可获得的全文/附件。本地要求 Python 3.10+，文本处理用标准库。PDF 推荐 Poppler，已有 PyMuPDF 或 pypdf 可作后备；扫描件由 Agent 用运行环境已有的 PDF 渲染或 OCR 工具复查。

在本目录可复跑以下**合成示例**。`examples/input/` 是演示材料，`examples/draft.json` 是示意性的人工草稿；实际工作由 Agent 阅读输入后写入自己的草稿。Windows 可把 `python3` 换为 `python`。

```sh
python3 scripts/quality.py prepare --case examples/input/case.json --work ../quality-demo-work --output ../quality-demo-output
python3 scripts/quality.py finish --case examples/input/case.json --work ../quality-demo-work --output ../quality-demo-output --draft examples/draft.json
```

示意结果为 `case_id=demo-survey`、`design=observational`。12 项均评过，11 处引文可回放。E2 由第 10–11 行支持，差异为 8 个百分点，区间未知。缺失机制 B1 是关键未决项，因此总体为 `insufficient`。流程可完整执行，同时保留证据缺口。`result.json` 提供结构化入口，`audit.json` 留证据和状态，TSV 提供评价与待复核记录。

`finish` 合并编译与回读。出现未裁决的方向性评级、数值不符或交付不一致时，查看 issues 和 repairs，回到定位文本改草稿再运行。若需双人复核，先给两位审查者相同材料和结果标识，各自独立生成 audit.json。用 `python3 scripts/quality.py compare --output ../quality-demo-output --other ../second-review/audit.json` 导出分歧与裁决栏。先保留两份原判，再把裁决依据、变动与仍未决处写入 change_log 后重跑。重复分歧应沉淀为更明确的检查问题和新反例。

按 [接口说明](references/interface.md) 替换真实输入和草稿，按 [量表](references/rubric.md) 确定评价单元、阈值与来源优先级。遇到材料不完整时，保留已核实事实、限制、可复查出处和追补动作。对定性和超出本量表范围的设计，先写适用性限制，再给可核实的通用条目。脚本重放文本和核算汇总，研究解释由评估者复核。

## 好效果

同一批本地草稿回放 21 个场景，初版通过 9 个，本版通过 21 个。9 个保留检查包括三篇公开原始 PDF 的试验、观察性分析和综述、仅有摘要、已裁决勘误与报告质量独立分级。其余 12 个故障注入用于检查漏评、协议被当作实际结果、反证未裁决、丢失负号、颠倒区间、错误分母及交付被改写等。分母检查只覆盖绑定文本中找不到该数值的情形，同一行内的不同人群仍需读者核对。对照是脚本级工程测试，不能据此推算临床或同行评审判断准确率、人工节时或正式得分。

公开 PDF 的研究标识为 [PACE-UP](https://doi.org/10.1371/journal.pmed.1002210)、[WALK 2.0 基线分析](https://doi.org/10.1371/journal.pone.0180072) 和 [坐时干预综述](https://doi.org/10.1371/journal.pone.0256828)。包内只有原创合成示例。可将示例 estimate 从 8 改为 80 并复跑，观察待核值、E2 弃权及非零退出码，再恢复原值复验。
