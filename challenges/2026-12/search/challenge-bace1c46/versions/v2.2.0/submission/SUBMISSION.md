# 文献研究质量评价 v2.2.0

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

本地用 [PACE-UP](https://doi.org/10.1371/journal.pmed.1002210) 和 [WALK 2.0](https://doi.org/10.1371/journal.pone.0180072) 的公开 PDF 复验。保留原有 24 项判断、短引文和章节说明，省去 35 处物理页码。原版需补写全部页码，当前版本在这两份文件中逐句唯一定位并回读了 35 处，恢复 22 项有依据的评级，另两项仍因缺少目标分析的预设资料而弃权。已填写的错误页码仍会报出。

这是对相同草稿的定位工作量比较。不同提取器、重复句及扫描件可能仍需人工定位。作者声称的效果、原文实际支持的结论和适用人群需由评价者判断。工具不能替代同行评审或用来作临床决策。
