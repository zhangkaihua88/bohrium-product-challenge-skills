# 研究前沿与趋势分析 · 2.0.0

## 好任务

研究者用有限文献决定是否继续一条路线，往往同时关心产出变化、阶段贡献、证据冲突和仍能验证的研究问题。一篇缺少在线年的工作可以不进年表，却足以推翻“从未实测”的判断。版本、发表口径、研究条件与证据范围必须分开核实。

## 好作品

从 [SKILL.md](SKILL.md) 开始。适用于带记录表、摘要或原文的可核查语料。Python 3.9+ 标准库，默认离线。PDF 文字层需系统 pdftotext，图表与扫描页另核原件。Agent 阅读任务，执行 prepare，按原文填写精简注释，再用 finish 保存并复算。脚本生成年度分布、阶段工作、术语映射、逐条证据和缺证假设的反例。只对已明确编码的条件作比较。字段、附件、失败恢复见 [接口](references/interface.md)，变化判据和边界见 [方法](references/method.md)。

在本目录运行 `python3 -B scripts/selfcheck.py`，临时目录会依次走通内嵌原文与打乱顺序的分表原文，验证定位、零分母、条件核查、错误引文和已完成结果保护。若要保留示例输出，在另一个空目录中准备 demo/input，或从本目录运行下列命令。

```sh
python3 -c "import shutil; shutil.copytree('examples/input','demo/input')"
python3 scripts/frontier.py prepare --root demo
python3 scripts/frontier.py finish --root demo --fill examples/fill.json
python3 scripts/frontier.py verify --root demo
```

示例仅为合成演示。年度工作数为 [1, 0, 1]，2022 年增长率为 null。改按见刊年，S 从 2020 移至 2021，仍属于原窗口。两条记录均不足以证明湿态多层性能。demo/output/result.json 保留案例字段，frontier-audit.json 供完整复算。原件、草稿与实际来源指纹须一起保留。

## 好效果

用相同原件和相同注释在本地重跑公开 1.0.0 和本版。合成薄膜资料有 8 条候选、7 份打乱顺序的来源。两版的年度计数均为 [1, 2, 1, 1]。独立程序按最终 JSON 中的路径、行和字符区间读取原句，旧版能读回 0/8，新版 8/8。故意把同源重复项也标成纳入时，旧版把 2021 年多计一项，新版隔离待核。逐项编码条件后，未定年的长时实测可以直接反驳“没有长时实测”的假设。

另一组存储索引材料中，年份区间和不存在的日历日期曾被计入年表，本版将两项单列。在该组中，目标方法按在线年占比从 1/3 到 2/3，改为见刊年则从 1/2 到 2/5。脚本标出演化方向随口径改变，分界前后移动一年和未定年归属分别复算。这些是局部功能对照，无法估算官方增益或推断任何学科整体趋势。误编码、未报告精度、选择偏倚和超出材料范围的因果判断仍需研究者复核。

## 来源和维护

作者自有 [1.0.0](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-073af7d3-v1.0.0/challenges/2026-12/research/challenge-073af7d3/submission) 基础上继续开发。contract.py 沿用作者 [文献研究质量评价](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-bace1c46-v1.0.0/challenges/2026-12/search/challenge-bace1c46/submission) 的改编与 [MIT 声明](LICENSE.txt)。方法参考 [bibliometrix](https://github.com/massimoaria/bibliometrix) 的分期演化和 [ASySD](https://github.com/camaradesuk/ASySD) 的重复线索，调用和审计方式对照 [starbilibili](https://github.com/starbilibili/bohr-skill-research-frontier/tree/02b5108dc9d35a98a9c80688a3d08a36c03bee61)、[bestwishCT](https://github.com/bestwishCT/bohrium-12yue/tree/4d0f8c70e21b0aa7724d0683c4825f6cd03e4599/5.3-研究前沿与趋势分析)、[CFZWzsc](https://github.com/CFZWzsc/bohr-p4-challenge-073af7d3) 与 [hehekevin](https://github.com/hehekevin/boerproduct)。未打包第三方代码或文献。更新接口时同步修改示例、运行自检，另查跨版日期、重复项和反向证据。
