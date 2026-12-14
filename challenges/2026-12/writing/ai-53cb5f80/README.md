# AI 特征是否构成编辑问题

玻尔 2026 年 12 月产品挑战赛学术写作赛道，题号 ai-53cb5f80。

将 [submission](submission/) 作为 Skill 安装，向模型提供带候选编号的 Word 原稿、input.json 和本次编辑要求。工具按正文和表格顺序提取黄色高亮与原生批注，合并同一编号的多处标记。模型逐项判断应保留或应修改，给出依据、处理方向及不可丢失的信息。它只审查给定候选，保留原稿。

脚本只依赖 Python 3.9 以上的标准库。需要模型完成语义判断。对缺失或无法核实的材料，报告缺项和影响。开发验证采用自编 Word，公开开发原件的可得性见 [材料记录](submission/M02.md)。

[官方题面](https://play.bohrium.com/challenge/ai-53cb5f80/guide) · [固定版本 v1.0.0](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-ai-53cb5f80-v1.0.0/challenges/2026-12/writing/ai-53cb5f80/submission) · [Skill 入口](submission/SKILL.md) · [使用与验证](submission/SUBMISSION.md) · [本题 MIT 许可证](LICENSE)
