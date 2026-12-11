# 文字修正与中英双语排版

2026 年 12 月玻尔 AI 产品挑战赛科研绘图赛道，题号 `challenge-f2630d48`，题面 `ARMI:2612.000023v1`。 [官方题目](https://play.bohrium.com/challenge/challenge-f2630d48/guide)

Skill 根据原图、目标对象和批准文字修正科研图标签，并生成案例指定的中文、英文或双语版本。工作流以原图约束图像模型的编辑范围，用实际字库测量排版，并核对科学符号码位、标签归属及保护区像素。栅格脚本使用 Python、Pillow 和 fontTools。

从 `submission/SKILL.md` 加载入口，按案例 `output_contract` 输出实际图稿、逐标签核对及 `result.json`。 [Skill 入口](submission/SKILL.md) · [提交说明](submission/SUBMISSION.md) · [栅格脚本用法](submission/references/raster.md)

本地合成验证覆盖科学符号、长标签、同图双语、中英文分版及渐变背景补片。冻结包复跑通过 143 项检查。 [v1.0.0 冻结版本](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-f2630d48-v1.0.0/challenges/2026-12/scientific-plotting/challenge-f2630d48/submission)

流程参考了公开的目标文字核对与局部补片方法。此目录代码和说明采用 MIT 许可。 [同题公开实现](https://github.com/bestwishCT/bohrium-12yue/tree/4d0f8c70e21b0aa7724d0683c4825f6cd03e4599/8.4-%E6%96%87%E5%AD%97%E4%BF%AE%E6%AD%A3%E4%B8%8E%E4%B8%AD%E8%8B%B1%E5%8F%8C%E8%AF%AD%E6%8E%92%E7%89%88) · [PixText](https://github.com/ATH-MaaS/PixText/tree/3ba8100171ab54ce26271590332ddb5481664d7b) · [MIT 许可](submission/LICENSE)
