# 曲线图片的数据恢复与可编辑重绘

面向 2026 年 12 月产品挑战赛「科研绘图」赛道的作品，题号为 **challenge-c429b75d**。

v1.0.0 从一张 PNG/JPG 曲线图和配套 `meta.json` 出发：读取坐标说明完成像素到数值的
标定（线性轴、log10 轴、按坐标框高度比例），按颜色竞争式分离不同系列，逐像素列提取
折线、按列聚类提取竖棒，输出 `data.csv`（表头 `series,x,y`）、文字可编辑且数据为真实
矢量的 `figure.svg`，以及 `result.json`。恢复的是图上可辨认的估读值，不声称找回实验
原始记录。

从 [Skill 入口](submission/SKILL.md) 开始；运行时调用方式为
`python3 digitize.py <图片> <meta.json> <输出目录>`。PNG 用标准库解码，JPEG 需 Pillow。
字段兼容与标定细节见 `submission/references/`，使用说明见 [提交说明](submission/SUBMISSION.md)，
许可见 [MIT 许可证](submission/LICENSE)。

[固定版本](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-c429b75d-v1.0.0/challenges/2026-12/scientific-plotting/challenge-c429b75d/submission)
· [官方题面](https://play.bohrium.com/challenge/challenge-c429b75d/guide)
