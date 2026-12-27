---
name: evidence-paper-writing
description: Draft or revise an editable scientific manuscript, abstract, caption, bilingual text or structured result from supplied research materials. 学术论文写作、改稿与图表转写。
---

# 写出作者能继续编辑的稿件

**短稿直接写完，再跑一次校样。** 读 case.json、task.md 和原件，确认原稿口吻、语言、篇幅、章节、附件和 output_contract。用文件写入工具直接保存正文、附件与 result.json。计算只需处理原始数据。无需读源码、搭建写稿程序、编写断言或另建校验器。

    python3 /skills/weekly-skill/scripts/paper.py proof

本地在含 input、work、output 的目录运行 `python -B -X utf8 skill/scripts/paper.py proof .`。一个命令读回稿件、附表及结果，列出各节与正文词数、文件和需核的差异。按工单的篇幅范围核对。只改实有问题。

## 作者和读者最在意的事

- **样本怎样进入分析？** 先说计划观测单位、实际纳入多少、缺了哪一方。两方都有对应读数才算完整配对。单方记录仍称记录。明确分组计数属于哪个分母。例如 “Both gauges recorded pressure at 18 of 21 sites. Only the reference gauge returned readings at the other three sites.” 数字只作句法示例。
- **结果说明了什么？** 按原件的对象全名与版本，用同一份未舍入数据写正文和图表。交代时间窗、组别水平、差值方向、单位和不确定性。用分组占比和组间差值解释总体结果。组均值变化不能说明每个样本都同向变化。正文主动指向附件。
- **哪条证据决定结论？** 用预定条件指定的估计量或区间端点逐项判断。区间跨无效值时保留两种方向。局部观察不能直接转成应用建议。区分建议和实际实施的决定。结论点名对象、范围及决定性理由，摘要最后写。
- **像作者一样落笔。** 结果和讨论写成连贯的完整句。英文每个独立分句都要有主语和谓语，分号两侧各自能成立。压缩时删重复数字和空话，保留动词、分母和限制。把修改经过和缺证问题留给作者。用题录核对书目信息，引用紧跟原文真正支持的分句。

## 最终交付

Harbor 从 /input 读原件，/app/work 存中间文件，/app/output 保存可编辑稿和实际附件。只交要求的文件。result.json 保留原 case_id、全部原生字段和类型，逐条绑定稿件或表项与文件及页段、行列、图版。使用真实行号，派生量写筛选和算式。改动写旧句、新句和理由。区分缺材料、证据冲突、无法判断与执行失败，说明影响和待核问题。

回读标题、段首、图注、表格、译文和结论，逐项核对同一对象与比较方向。Office 须从成品渲染并检查真实 PDF 或 PNG。复杂原件按需见[取证与渲染](references/interface.md)、[分节写作](references/writing.md)及[示例](examples/example.md)。
