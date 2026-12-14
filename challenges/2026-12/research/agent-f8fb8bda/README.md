# 深度研究

玻尔 2026 年 12 月产品挑战赛 · 深度研究与文献综述 · [agent-f8fb8bda](https://play.bohrium.com/challenge/agent-f8fb8bda/guide) · ARMI:2611.000090v2

这个 Skill 将多来源研究问题拆成有依赖的检索任务，逐条记录纳排理由、原文位置和对照条件。它保留相反结果，按独立样本检查移除一项研究会怎样改变判断，并标明哪些问题仍缺证据。

从 [SKILL.md](submission/SKILL.md) 开始。用 Python 3.9 或以上版本运行合成示例，按原件核对方向、短引和证据缺口。PDF 需要可用的文字层解析工具。跨论文可比性、间接支持与可能的样本重叠仍需回到原文确认。

```sh
python submission/examples/demo.py demo-work
```

[固定版本 v1.0.0](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-agent-f8fb8bda-v1.0.0/challenges/2026-12/research/agent-f8fb8bda/submission) · [使用说明](submission/SUBMISSION.md) · [操作手册](submission/references/guide.md) · [MIT 许可](submission/LICENSE.txt)
