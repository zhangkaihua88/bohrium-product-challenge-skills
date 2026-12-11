---
name: evidence-paper-writing
description: Draft or revise a scientific paper section, abstract, result paragraph, caption, or citation-bearing discussion from supplied research materials. Use when the editable draft needs claim-level source locations, numerical checks, and a reviewable change record.
---

# 从科研材料到可核验的论文稿

1. **先定本案交付。** 阅读原始 case.json 和 task.md，确定写作环节、受众、语言、字数、已有草稿、格式、实际可读材料和原始 output_contract。以文件内容判定研究与证据，遇到标签错配时用材料口径。Harbor 从 /input 读取，/app/work 保存中间文件，/app/output 保存稿件和最终 result.json。脚本路径相对于安装目录 /skills/weekly-skill。本地复跑用本目录的实际路径。尽早保存已确认的段落和带原始 case_id 的阶段结果。
2. **从实际来源取证。** 运行 python3 /skills/weekly-skill/scripts/paper.py prepare，打开 /app/work/paper-write/inventory.json。按实际需要读取对应 index/S*.jsonl，复看原件。先找控制分析的记录版本和目标分析集，再核对原始数据、图面、旧稿、论文正文与题目要求。未抽取出的附件、嵌入图片、表格或扫描页应定向阅读或渲染。图证记录图号、图版、轴、误差棒、图例或区域。文献题将书目字段与支持该句论断的正文分开核验。见 [材料、写作与引用](references/writing.md)。
3. **写出要求的成稿。** 沿给定体裁和章节交付连贯、可直接编辑的正文。可发表正文只陈述本研究与来源支持的内容，历史错误百分比、过期 DOI、原稿反驳和编辑过程留在修改记录。引用放在它直接支撑的句子旁。写明比较量、子集和时间窗。只给误差或性能的绝对值时，原样报告该量和条件。写「减少」「改善」前核对同一指标的比较组或基线，包括开头和综合句。单一地点或一次短期观察保持描述性。未测试的环境或时间窗写成「该条件下表现尚待验证」。某来源观察到无改善时，把这一结果限定到它实际观测的样本，逐句检查综合段是否越界。指定数据或图面的关键值写进正文，逐行观测可放事实台账。缺依据的显著性、伦理、数据公开和署名按原契约标成待确认。双语时回读两版的符号、数值、单位、样本口径、缩写和引文。要求一项声明时可在同一项里写双语。
4. **对最终稿逐条定位。** 按 [接口与例子](references/interface.md) 写 evidence.json。每项绑定最终稿中的实际措辞与原件的页/行、行/列、段落/表格、JSON 指针或视觉区域。对关键派生量保存筛选口径、分母和复算过程。将对应证据、旧→新及原因、缺项与运行状态填进原生 result.json。带类型与嵌套约束的字段保持原名及原形状。正式结果含本案 case_id。只在契约允许时添加额外字段。正稿可用独立台账，输出字段要求数组时实际提供数组。
5. **回读并修复。** 运行 python3 /skills/weekly-skill/scripts/paper.py audit --manuscript <最终稿相对路径>，每个指定文件用 --artifact <相对路径>。在 /app/work/paper-write/audit.json 检查错引、不可回放的摘录、文本漂移、未绑定的量与 DOI。定稿前再搜旧稿中的错误数字和错引，检查来源是否支撑同一指标、组别、方向、单位、图版和论断强度。按原任务复查段落、图号、引文、声明和未完成项。指定 Office 时打开真正的文件，并实际渲染并检查 PDF 或 PNG。可用 paper.py render，详见接口。修稿后重跑检查。

缺材料用 missing_material，材料在但结论无法判断用 cannot_determine，互相冲突用 conflict，工具或运行失败用 execution_error。给出受影响的句子、来源、目前能交付的范围和一个可执行的复核问题。900 秒和 64 次模型请求内优先交主要产物，再处理边缘材料。读入超长材料时按必要章节、表格与页码定向取证。
