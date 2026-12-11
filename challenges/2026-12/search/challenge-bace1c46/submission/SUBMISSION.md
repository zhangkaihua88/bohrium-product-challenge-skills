# 文献研究质量评价 v1.0.0

## 好任务

科研人员收到一篇新论文后，需要判断该研究的设计、统计和报告能支持哪个具体结论。摘要很难说明不同结局的失访、调整口径或可复核性。本 Skill 把每个结果的判断、证据位置、风险和缺项整理成可以逐行回到原文的记录。

## 好作品

将本目录作为 Agent Skill 安装并让 Agent 读取 `SKILL.md`。给它研究问题、要评价的论文或实际候选材料、目标结果和可获得的全文/附件。本地要求 Python 3.10+，文本处理用标准库。PDF 推荐 Poppler，已有 PyMuPDF 或 pypdf 可作后备；扫描件由 Agent 用运行环境已有的 PDF 渲染或 OCR 工具复查。

在本目录可复跑以下**合成示例**。`examples/input/` 是演示材料，`examples/draft.json` 是示意性的人工草稿；实际工作由 Agent 阅读输入后写入自己的草稿。Windows 可把 `python3` 换为 `python`。

```sh
python3 scripts/quality.py prepare --case examples/input/case.json --work ../quality-demo-work --output ../quality-demo-output
python3 scripts/quality.py assemble --case examples/input/case.json --work ../quality-demo-work --output ../quality-demo-output --draft examples/draft.json
python3 scripts/quality.py verify --case examples/input/case.json --work ../quality-demo-work --output ../quality-demo-output
```

示意结果为 `case_id=demo-survey`，`design=observational`，总体风险为 `insufficient`，保留抽样、测量、无精度的描述性统计和未控制潜在混杂的直接证据，明确缺失数据、选择性报告等检查的证据缺口。`result.json` 提供结构化入口，`audit.json` 留完整证据和状态，TSV 提供评价与待复核记录。

按 [接口说明](references/interface.md) 替换真实输入和草稿，按 [量表](references/rubric.md) 确定评价单元、阈值与来源优先级。遇到材料不完整时，保留已核实事实、限制、可复查出处和追补动作。对定性和超出本量表范围的设计，先写适用性限制，再给可核实的通用条目。脚本重放文本和核算汇总，研究解释由评估者复核。

## 好效果

评价流程保留结构化的正向依据、反向证据、证据不足与不适用，并将可定位的原文和整体等级绑定到同一个结果。本地用两篇公开论文和一个合成缺证用例做同模型、同输入、同量表的三组配对。两组各覆盖 36 个评价条目，并命中同样的 25 个预定关键事实检查。按统一规则回读前置状态、原文定位和缺证判断后，免补修条目由 23/36 增至 36/36。复核工作量用需补修条目数估计，熟悉论文的研究者可继续复核判断和裁决。平台固定案例、白板与官方得分由评测生成。
