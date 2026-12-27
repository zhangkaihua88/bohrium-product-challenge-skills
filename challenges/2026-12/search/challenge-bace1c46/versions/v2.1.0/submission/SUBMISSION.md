# 文献研究质量评价 v2.1.0

## 好任务

科研人员收到一篇新论文后，需要判断该研究的设计、统计和报告能支持哪个具体结论。摘要很难说明不同结局的失访、调整口径或可复核性。本 Skill 把每个结果的判断、证据位置、风险和缺项整理成可以逐行回到原文的记录。

## 好作品

将本目录作为 Agent Skill 安装并让 Agent 读取 `SKILL.md`。给它研究问题、要评价的论文或实际候选材料、目标结果和可获得的全文/附件。本地要求 Python 3.10+，文本处理用标准库。PDF 推荐 Poppler，已有 PyMuPDF 或 pypdf 可作后备；扫描件由 Agent 用运行环境已有的 PDF 渲染或 OCR 工具复查。

在本目录可复跑以下**合成示例**。`examples/input/` 是演示材料，`examples/draft.json` 是示意性的人工草稿；实际工作由 Agent 阅读输入后写入自己的草稿。Windows 可把 `python3` 换为 `python`。

```sh
python3 scripts/quality.py prepare --case examples/input/case.json --work ../quality-demo-work --output ../quality-demo-output
python3 scripts/quality.py assemble --check --case examples/input/case.json --work ../quality-demo-work --output ../quality-demo-output --draft examples/draft.json
```

示意结果为 `case_id=demo-survey`，`design=observational`，总体风险为 `insufficient`，保留抽样、测量、无精度的描述性统计和未控制潜在混杂的直接证据，明确缺失数据、选择性报告等检查的证据缺口。`result.json` 提供结构化入口，`audit.json` 留完整证据和状态，TSV 提供评价与待复核记录。

按 [接口说明](references/interface.md) 替换真实输入和草稿，按 [量表](references/rubric.md) 确定评价单元、阈值与来源优先级。遇到材料不完整时，保留已核实事实、限制、可复查出处和追补动作。对定性和超出本量表范围的设计，先写适用性限制，再给可核实的通用条目。脚本重放文本和核算汇总，研究解释由评估者复核。

## 好效果

原流程可以定位实证结果，却容易把方案计划误作已观察人数。现在，若一个实证判断仅凭 protocol 支持，脚本保留原判并对该判断弃权。若评价对象本身是研究方案或数据说明，可在四个维度上分别复核八项文档主张，等级范围仅涵盖所评计划或用途。已完成研究的实际结果仍按对应设计与原始计量单位评价。

可以在本地复制示例草稿，将 D2 唯一引文的 role 改成 protocol，再次编译。原文仍能定位，但 D2 改为 insufficient，n_analyzed 暂留空。恢复全文角色后，评级和人数恢复。这个对照检验脚本对证据角色的处理。角色本身、表头语义、真实分母和因果推断需要复核者回到原文确认。不能由该示例推算模型节时或正式得分。
