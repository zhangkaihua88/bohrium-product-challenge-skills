# 专业领域中英术语库建设

玻尔 2026 年 12 月产品挑战赛学术写作赛道 · PoreLex v1.0.0

[固定版本](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-4ca18f1d-v1.0.0/challenges/2026-12/writing/challenge-4ca18f1d/submission) · [官方题面](https://play.bohrium.com/challenge/challenge-4ca18f1d/guide) · [Skill 入口](submission/SKILL.md) · [版本说明](submission/SUBMISSION.md)

PoreLex 用多孔材料气体吸附的离线文献摘录维护中英术语。可以从[建表结果](submission/records/C02/summary.md)阅读六个概念，也可以查看[维护版](submission/records/C03/summary.md)中的第七个概念、合并记录与待补证笔记。收录状态反映整理者判断，尚未经第三方审定。

在 submission 目录下使用 Python 3.9 或更高版本，无需安装第三方包。输出路径应为空。

```bash
python scripts/porelex.py batch --input public --out replay
python reader.py replay/C03 glossary.html
python comparison/measure.py
python comparison/stress.py
```

双击生成的 glossary.html 可按中英词形、别名或旧编号检索，展开证据查阅引用位置。每案的原始快照在 records 下。参赛者的[公开输入](submission/public/manifest.json)按官方主题自行整理，原始参考包未随附的材料没有被当成官方原件。

[对照实验](submission/comparison/README.md)保留输入和原始结果的指纹。公开版将六个本机会话标识替换成 SHA-256，原始结果文件内容不变。

本作品的原创代码和原创说明采用 [MIT 许可证](submission/LICENSE.txt)。比赛任务说明、第三方文献原句及相关材料的权利归各自权利人，详见[来源与阅读范围](submission/references/sources.md)。
