---
name: evidence-linked-review
description: "系统性文献综述、两轮筛选、研究质量和冲突证据综合。先登记协议再打开文献，按独立研究分层复算，生成符合现场契约的循证结论。Systematic review and synthesis."
---

# 先登记，再筛选

**不要先通读案例包。** 先读任务说明和本页，直接用以下三条命令。无需读源码或示例。Python 3.9+ 标准库，离线。下例为本地目录；在平台将 `skill/review.py input work output` 中的路径分别换成 `/skills/weekly-skill/review.py`、`/input`、`/app/work`、`/app/output`。实际命令的阶段名在脚本后。

## 1 · 登记问题、范围与规则

`python -B -X utf8 skill/review.py start input work output`

- 原件内有 protocol（scope、rules、search.fields、search.terms、decision）时自动采用。题录、来源位于独立文件时在命令末加 `--records '文件名#/记录数组' --sources '文件名#/来源表'`，同文件则用 / 开头指针，默认 /records 与可选 /sources。全文为硬条件加 `--full-required`。若有具体阈值，按下段同步登记。
- 若只显示约束，先在 work/plan.json 写 `{"version":"1","question":"…","scope":"库/年份/语言/限制","records":"/records","fields":["title","abstract"],"terms":{"对象":["词","同义词"],"方法":["词","别名"]},"rules":{"I":"满足…","T":"题录明确…","F":"全文明确…","U":"缺全文","P":"待定","D":"重复报告","V":"同一研究多报告"},"synthesis":"预设分层、冲突与判断规则"}`，按需加 sources、full_required、gate，重跑 start。补充受控词及出处或说明无。原设条件、版本和输出要求优先，不能依据结果事后调宽。
- 仅在预设明确按**差值的 95% 区间下限**与独立研究数判定时启用自动计算。自动方案加 `--gate C-T ms 3 2 random`，表示对照减处理，以毫秒计，下限≥3，需两项独立随机研究。按题替换，可用 T-C 或 all。手写方案用 `"gate":{"side":"C-T","unit":"ms","lower":3,"need":2,"design":"random"}`。其他问题按原标准综合，不套用此例。
- start 先记录协议和材料指纹，再执行本地字段布尔检索，输出题录和部分结果。只看其返回及 work/titles.json。若已见结局，在 changes 披露；登记不能倒签。仅拟定的外库检索式不得写成已执行。

## 2 · 只按题录初筛，逐行锁定后看全文

写 work/round1.json，以题录键为键，值取下列数组之一。短引必须来自当前行的题名、摘要或年份等元数据。未命中仍筛，不确定就推进。

- 复筛候选用 `["初筛理由","连续原句"]`。题录明确不符用 `["T","条款编号","理由","原句或年份字符串"]`。
- 同一报告重复导出用 `["D","条款编号","同源依据","短引","保留行键"]`。同名不足以合并，同试验的独立报告应先进入复筛。

`python -B -X utf8 skill/review.py full input work output`

锁定后核读 work/bodies.json、实际附件及 case.json 的完整 output_contract。分清摘要、节选、全文与无权限。需全文时禁止用摘要补结果。PDF 页码、版本和单位须查原件。

## 3 · 综合与交付

写 work/picks.json。含 status、screen、studies、claims、synthesis、uncertainty 和 changes。默认单人 Agent 两轮，不虚构第二人。

- screen **只含进入复筛的行**。格式 `["I","条款编号","实际条件与理由","复筛短原句"]`。换 F 全文排除、U 缺材料、P 无法判断，后两者无原句填 null。V 为同一研究的补充、早版报告，再加第五项主报告行键，写明样本重叠与采用哪一版。D、V、缺全文和排除分开计。主分析只计独立研究，核对试验号、数据来源、批次、作者和共享对照。
- studies 只含 I 行。每行 `{"study":"原研究号","facts":{"设计":"…","组别与原始值":"…","时间和结局":"…"},"anchors":["方法短引","结果短引"],"qa":["LUU","设计依据","测量依据","精度依据"]}`。数值须见于本研究引文，推算量放 facts.derived 并给公式。qa 依次评设计与可比性、测量与缺失、精度与报告。L 有保障，U 不明，H 实质问题。分配数不当完成数，未报告缺失记 U。H 只供敏感性，U 谨慎解释。按领域具体说明局限怎样改变结论。
- 启用 gate 时每个研究再加 `"contrast":["同条件层","原单位",处理值,对照值,"CI95",下界,上界,true]`，填未换算值、原报**同版差值**区间及随机性 true/false/null。若为 SD、SE、IQR、NA 等，保留原误差和口径到 facts，contrast 两个界限填 null。勿从 ±、单组区间或其他版本反推。不同指标、对象、时间与条件要分层。
- claims 是对象数组，每项 `{"text":"一条有边界的判断","support":["行键"],"counter":[],"limit":"保留意见"}`。覆盖全部纳入，真正反证才入 counter。synthesis 直接回答问题，分条件比较估计与精度，解释为何冲突或不可比，按键引证。核对去除 H 后方向和决策是否改变，禁按票数下结论。uncertainty 数组写偏倚、研究空白和可能改变判断所需的**全部条件**。区分事实、合理解释、待验建议。changes 记改判前后、人员、时间和理由，无则 []。

`python -B -X utf8 skill/review.py build input work output`

自动核对契约、定位和计数并回读 result.json。对照分层复算检查正文与反事实，用实际 output_contract 原字段、嵌套和类型，必要时按 [GUIDE](GUIDE.md) 映射。无法自动处理时保留已核实成果与明确局限，按案例契约补全。最终答复给主要结论、关键证据、局限和交付路径。
