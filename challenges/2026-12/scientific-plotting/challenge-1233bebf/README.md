# 关系图的箭头校正与版面重排

玻尔 2026 年 12 月产品挑战赛「科研绘图」赛道作品，题号为 challenge-1233bebf。

v1.1.0 支持按关系表校正箭头、重排原图并保留原有图例。绘图脚本搜索交叉更少的走线，导出后逐条复核端点、标记、文字区域、虚线间隙和显式 PNG 线色。自备的 12 边压力图用同一输入复跑，交叉从 1 处减至 0，保留全部边标签及 29 px 节点字号。光学反馈示例按图像编辑草稿落位，生成符合尺寸和交付契约的 PNG。

从 [Skill 入口](submission/SKILL.md) 开始，按 [图稿清单与交付绑定](submission/references/graph.md) 准备输入。脚本使用 Python 3.10 及以上版本，栅格导出和像素回读使用 Pillow。 [提交说明](submission/SUBMISSION.md) · [MIT 许可证](submission/LICENSE.txt)

[固定版本](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-1233bebf-v1.1.0/challenges/2026-12/scientific-plotting/challenge-1233bebf/submission) · [官方题面](https://play.bohrium.com/challenge/challenge-1233bebf/guide)
