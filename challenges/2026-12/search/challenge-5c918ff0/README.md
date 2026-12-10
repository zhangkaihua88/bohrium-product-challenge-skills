# 多数据库联合检索

玻尔 AI 产品挑战赛 2026 年 12 月赛，文献检索赛道。题号 `challenge-5c918ff0`。 [官方题目](https://play.bohrium.com/challenge/challenge-5c918ff0/guide)

v1.3.0 重放保存的 Crossref、Europe PMC、出版商响应、引用图和本地快照，保留逐请求统计、字段冲突原值、逐种子路径及证据。用 `prepare` 生成台账与摘要，用 `finish` 校验原生结果，并从同一 JSON 生成明确关联的表格。运行需要 Python 3.10+ 标准库。

同输入的本地压力对照分别用 DeepSeek Flash High 和 Step 5 High 运行两轮。v1.3.0 的 12 次运行通过全部 108 项原生产物检查，冻结包另通过 108 项回归测试。

[Skill 入口](submission/SKILL.md) · [最小示例](submission/references/minimal.md) · [运行接口](submission/references/plan.md) · [MIT 许可证](submission/LICENSE.txt) · [v1.3.0 冻结版本](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-5c918ff0-v1.3.0/challenges/2026-12/search/challenge-5c918ff0/submission) · [v1.2.0 历史版本](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-5c918ff0-v1.2.0/challenges/2026-12/search/challenge-5c918ff0/submission)
