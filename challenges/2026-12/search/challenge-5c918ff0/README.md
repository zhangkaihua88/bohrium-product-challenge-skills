# 多数据库联合检索

玻尔 AI 产品挑战赛 2026 年 12 月赛，文献检索赛道。题号 `challenge-5c918ff0`。 [官方题目](https://play.bohrium.com/challenge/challenge-5c918ff0/guide)

v1.4.0 重放保存的 Crossref、Europe PMC、出版商响应、引用图和本地快照。用 `prepare` 检索证据台账，按原生契约先保存结果，再用 `check` 核对字段、证据位置及附属文件。脚本使用 Python 3.10+ 标准库。

公开数据回放保留 21 条来源记录、18 个出版版次和 12 条引用边。123 项本地回归通过。与 v1.2.0 的 15 组同输入配对中，两版均通过 235/235 项原生产物检查。

[Skill 入口](submission/SKILL.md) · [最小示例](submission/references/minimal.md) · [本地对照](submission/SUBMISSION.md) · [MIT 许可证](submission/LICENSE.txt) · [v1.4.0 冻结版本](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-5c918ff0-v1.4.0/challenges/2026-12/search/challenge-5c918ff0/submission) · [v1.3.0](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-5c918ff0-v1.3.0/challenges/2026-12/search/challenge-5c918ff0/submission) · [v1.2.0](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-5c918ff0-v1.2.0/challenges/2026-12/search/challenge-5c918ff0/submission)
