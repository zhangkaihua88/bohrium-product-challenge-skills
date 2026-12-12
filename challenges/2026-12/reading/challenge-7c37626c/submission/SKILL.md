---
name: paper-equation-audit
description: "Parse and check equations in supplied research papers. Use for 公式解析、LaTeX、MathML、变量表、推导检查、数值复算, including publisher XML and PDF or figure evidence. Preserve equation structure, resolve source identities, and report what cannot be derived from the available material."
---

# 论文公式解析与核验

## 先读取契约并交付已有证据

读实际的 case.json 和 task.md。正式运行输入从 /input 开始，工作文件放 /app/work，最终写 /app/output/result.json。接收的题目目录有其他布局时，使用该目录给出的真实路径。查看可用工具清单，限制在已给材料。以 case_id、题设问题和原始 output_contract 决定字段、类型、枚举、语言和范围。每个字段放在契约指定位置。只有证据足够的内容才标完成。尽早写出能接受的部分结果，再增补并回读最终文件。契约要求正式附件时，创建实际附件并在 result.json 内关联。

**若材料只有报告指标的快照。** 确认原件可读且缺公式与可复算记录时，直接走此分支。逐条摘录指标、数据划分、阈值、已报告条件与证据位置。推导和复算字段只交付证据状态、材料实际说明的内容和所缺材料，例如「部分完成，已定位报告值，复算需要逐类统计与原计算口径」。题目要求限于所给材料时，交付前逐条检查推导字段，移除未获要求的教材公式和背景表达式。按契约保存结果并完成自查。

## 识别公式对象和来源

先用 index 和 show 确定目标式及上下文。Python 3.10+ 标准库即可处理 XML、文本、契约和数值。PDF 文本使用已装 pdftotext 或 PyMuPDF。示例命令中的 Skill 路径应指向当前安装的目录。

~~~sh
python3 /skills/weekly-skill/scripts/equations.py index --case /input/case.json --work /app/work/formulas
python3 /skills/weekly-skill/scripts/equations.py show --work /app/work/formulas "实际公式 ID"
~~~

- summary.json 列文件状态、原始契约和可用结构，catalog.json 可按编号、ID 或转写内容找到目标。show 接受多个 ID、标签或完整 key，给出转写、来源节点、关联公式与上下文候选。复杂结构加 --tree 回读。证据可在 evidence.jsonl 按文件路径、节点 ID、xref 或关键词检索。材料定位保留文件名及原始节点 ID、XML 路径、物理页或文本行。
- 先核对出版商原节点与同一公式号的派生记录。目录的 same_structure 需有来源 ID 和结构同时对应。different_structure 先看原节点，说明差异出现在哪个分子、下标、单位或运算项。多个候选保留分歧，其他论文的同号公式独立记录。目录缺 ID 时，读出版商原文，注明链接依据和不确定性。
- MathML 转写先交付目标公式和编号，再回读括号层级、分式两端、根式阶数、上下标附着、希腊字母、运算符、矩阵行列及单位。结构树留存原始分组，标点或单格排版可以说明后规范化。needs_review、视觉公式与 PDF 用实际渲染的目标页对照，记录页码和式号或图内位置。文字层和 OCR 可用于找位置。符号模糊、缺页或截断时写出可见部分和歧义，纯图片材料用已装的查看或渲染工具。

## 建变量表并说明推导

- 每个公式按作用域核对目标量、输入、带下标项、索引、求和界、常量与算子。变量表给名称、定义、单位、范围及对应证据。特别核对同一字母在不同公式里的含义。公式树的 symbols 是定位候选，最终逐个确认语义，并读前后段、脚注、表头及跨式引用。
- 原文定义引用可定位的短句，引文指向所在文字节点。由公式本身得出的条件注明公式定位和数学依据。上下文推断给出依据与推断理由。缺少定义、单位、取值范围或假设时填写未报告状态。原文片段出现在相邻句仍需检查它是否定义了该符号。
- 推导按「由哪一式、用了什么前提、做了何种变换、得到什么」逐步写。区分作者陈述、数学成立条件和本案例推断。非零分母、索引范围、单位或适用区间要逐式核对。缺少推导时可解释可观察关系，指出还需要哪项假设。不同结果之间有冲突时保留各自证据。

## 检验有输入的数值主张

先列所需量、来源和单位，按原始方程复算。遇到简单标量等式，使用 references/replay.md 的计划格式调用 replay。它从结构树编译右侧、给出中间量和量纲并核对报告值。条件成立、舍入与误差口径由题设和原文确定。遇到不支持的求和、矩阵、隐式运算或函数，可在可用科学工具中按论文定义复算，保留可重跑的代码或表达式、输入、绝对/相对误差与边界。手工转写的算术检查需说明转写依据和核验范围。题设假设单列，计算结果注明仅在假设下成立。

将数值核验的输入、报告值及其文件名和段落、表格行或页码投影到最终 result.json 的计算或来源字段。保留 replay 的中间值及比较单位，审阅者据此能重新定位原始读数。未知数值保持缺失。材料打不开、内容缺失和数学上未定义各给原因。

## 核查实际落盘结果

~~~sh
python3 /skills/weekly-skill/scripts/equations.py audit --case /input/case.json --result /app/output/result.json
~~~

上述命令检查字段和形状。做来源核对时，在工作目录按 references/replay.md 建立轻量台账，加 --work 和 --ledger 回读最终公式、结构指纹和索引短引。核查后重新打开 result.json，对每个题设要求确认最终字段有主结果或明确的缺失原因。抽查短引原位、变量与正负号、单位、分母条件、误差、报告值和独立复算的区分。语义和推导仍需回原文复核。

- [最小调用示例](references/example.md)
- [复算计划与核对台账](references/replay.md)
- [方法依据和许可证](references/sources.md)
