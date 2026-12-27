---
name: research-frontier-trends
description: Evidence-linked literature review and research trends. 研究前沿与趋势分析、年度分布、主题演化、代表作、对立证据、空白与下一步判断。
---

# 研究前沿与趋势分析

合读 input/task.md、input/case.json 和实际原件。要解决哪个决策，哪两段直接支持或挑战它？**先定证据能支持的范围，再写结论。** 同一指标出现相反结果，只说明观察不一致。若没有按同一条件分组的对照，不能推断已有某类对象适用，也不能宣布全部无效。主句要交代当前决定和仍未知的适用条件。把可能的分组因素留给下一步检验。

短摘要直接写 work/fill.json 再执行一条命令，本页足够。只写一次判断，不抄引文、不重录表格，不需读程序源码。

```sh
python -B -X utf8 skill/scripts/frontier.py finish --root . --fill work/fill.json
```

Harbor 从 /input 取材，改用 `python3 /skills/weekly-skill/scripts/frontier.py finish --fill /app/work/fill.json`。自动清点、复算、重读原文与 output/result.json。核验结果直接看命令回显，完整表见 output/frontier-audit.json。

## 填写示意

要求分析趋势、主题演化或变化原因时，必须填 change，说明时间、机制、证据和替代解释。若契约只需简报与分期统计，可省 change，由程序按实际分子分母生成样本内观察。

```json
{
  "protocol":"实际检索范围、纳排、去重和分期依据",
  "topics":{"方法一":["文献甲"],"方法二":["文献乙","文献丙"]},
  "copies":{"副本":"保留ID"},
  "exclude":{"其他ID":"排除原因"},
  "decision":"回答当前能否采用。若结果相反，说明能否识别适用对象。",
  "support":"文献乙#2",
  "counter":"文献丙#1",
  "next":"按哪个条件分层复核、与谁比、看什么指标。",
  "change":"样本何时从什么变为什么、根据及另一种解释，标注[文献甲][文献乙]。",
  "gap":"最接近的反例[文献丙]缺什么条件，范围内还缺什么证据。",
  "uncertainty":["可比性、精度和外推限制"]
}
```

替换示例，用真实 ID。topics 按主测主题分组，对照和计划不另计。copies 要核对同一工作。无副本、排除或反证可省对应字段。support 是有利于所评路线的材料，counter 是对立结果，仅限制外推的材料用 boundary。按空行分段，从 1 起算，选段必须匹配对象、条件和指标。单段即 #1。没有反例时说清查过哪里，禁造相反结论。

程序将 decision、原句与 next 合成一段，年表与统计另列。篇幅上限写整数 limit。**检查 review、mismatches 和 final_text**。逐句核对适用范围，只有原文明确分层且比较成立，才可报告具体组内观察。程序只提示部分过强措辞。需修正时改判断或换段再跑。最终回复逐字复述已核实的 final_text。比例相等为持平，空分母不判方向，工作份额不能证明性能。

自动继承题内 question、basis、windows。若只在文字中给出，补实际日期口径和连续闭区间。核对原输出字段与附件，字段映射如 `"fields":{"answer":"@/synthesis","evidence":"@/evidence_matrix"}`。长文、PDF、多正文栏、原句超长时先 prepare 再按 [逐行示例](examples/fill.json) 和 [接口](references/interface.md) 处理。受约束方案核算工时与对照，区分拟议和已执行。默认离线，读不到或无法判断时保留部分结果与恢复步骤。
