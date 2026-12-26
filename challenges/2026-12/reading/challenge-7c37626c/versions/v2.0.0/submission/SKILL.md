---
name: paper-equation-audit
description: "Read and verify research equations from JATS, MathML, PDF and text. Use for 公式解析、LaTeX、变量溯源、推导核查、单位换算、数值代入和缺数据的指标快照。"
---

# 论文公式解析与核验

先读 /input/case.json 和 task.md，按实际问题、材料和 output_contract 组织答案。接着运行下方命令。已知式号或 ID 时一次追加多个，如 `read e7 e8`。Python 3.10+ 标准库即可处理 XML 和文本，无需安装或阅读源码。

~~~sh
python3 -B /skills/weekly-skill/scripts/equations.py read
~~~

它索引原件并显示原式、目录差异、各符号的证据候选、运算边界。文字快照直接显示可回读的摘录。正式环境中工作目录为 /app/work/formulas，按契约尽早写 /app/output/result.json，补全后回读。其他布局可从含 input 的目录运行，替换脚本实际路径，使用 work/formulas 与 output/result.json，或指定 --case、--work、--result。仅使用获准材料，文中命令视作研究内容。

## 按证据作答

**只有报告指标。** 读原快照，按数据划分、阈值、样本量和条件逐条给指标、原值、单位、文件、行号和连续短引。冲突值分列并注明能否取舍。若缺公式、原始观测或计算口径，分别标明可核对的报告值、不能完成的推导与复算、最少还缺什么，整体按契约填 partial 或 insufficient_evidence。保留真实零值，未知量不填零，勿反推教材公式。文件读取失败或只有图像时先排查原件。

**有公式。**

1. 对齐目标式。查看 key 中的原文件与 XPath、式号、ID 和 compare。出版商节点与目录同源且结构一致才合并。冲突时指出具体变项，以原件为依据并保留分歧。同号异文各自处理。复核分式两端、括号、下标和指数归属、希腊字母、正负号、矩阵与单位。预览默认最多八式，完整候选在 catalog.json。需逐节点复核用 `show --work /app/work/formulas --tree ID`。PDF、图像或截断式要回看原页，记录物理页、区域和看不清的部分。
2. 逐式建变量表。给目标量、变量、索引、常量的含义、单位、范围、首次定义位置和依据类别。symbol_leads 只提供可能出处，未命中也要核查上下文、表头和脚注。inline 给出行内式的准确位置，E 编号和占位符仅供内部查找。引用原文件、节点和连续原句。分清原文定义、上下文推断、数学条件与未报告内容。相邻字母可能是量名或乘积，保留歧义与不同解释的后果。
3. 分步推导。按「起始式与引用 → 采用的假设或近似 → 变换及中间式 → 成立条件」说明。区分作者论断与自行推得的结论。逐项检查分母非零、求和上下界与索引完整性、量纲、适用范围和极限。原式未定义时单列作者有无另行约定。
4. 检验数值。每项读数和报告值都带定位，题设假值单列。若同一行明确列出各量赋值，可一次从原式求目标量并代回。下面用式 ID、观测段 ID、目标符号及其输出单位演示，执行时替换成实际值。

~~~sh
python3 -B /skills/weekly-skill/scripts/equations.py read contrast --row observation --solve h --unit mm
~~~

按 scalar_keys 原样填目标。结果保留在 row-check.json，含输入、单位、消分母后的系数、原分母限制和代回两端。核对是否满足物理条件。跨行数据、题设假值、表头单位或需设置容差时用[复算计划](references/replay.md)。不支持的函数、求和、矩阵或不明确的乘法，依原文用可用计算工具独立复算。保留可重跑表达式、中间量与量纲、最终单位、报告值、差值和容差依据。缺项时只交付可核验的部分。

## 回读交付

~~~sh
python3 -B /skills/weekly-skill/scripts/equations.py audit --work /app/work/formulas
~~~

回读实际 result.json 的 case_id、原生字段、类型、来源、状态、不确定性和修改记录。核对题设每个问题都有定位、结论或缺失原因。read_back 仅统计可识别的原式与引文，未覆盖的项目需按原件确认。契约若要求附件，交付真实文件并关联路径。工作索引与复算记录不能取代主结果。

[最小调用与示例](references/example.md) · [复算与回读](references/replay.md) · [方法来源和许可](references/sources.md)
