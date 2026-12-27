# 研究前沿与趋势分析 · 2.3.0

## 好任务

工程组要决定是否采用一种新方法。一篇文章里可能有两种工况，结论相反。读者看到一个引用编号，仍然不知道作者采用了哪段证据。需要将研究决策、支持原句、反向证据和下一步核验放在同一段，年度趋势与可比性另有依据可查。

## 好作品

从 [SKILL.md](SKILL.md) 入手。阅读原件，按主题分配工作，用 ID 和段号分别指定有利材料与反证，写出自己的判断与核验建议。程序从原文提取整段，按记录 ID、行和字符位置回读，并保留这些工作的阶段代表性。不要求研究者复制原句、重录年表或重算占比。保留 [完整行模式](references/interface.md)，适用于需要逐页核实或自定义归并的材料。

使用 Python 3.9+ 标准库，默认离线。PDF 文字层另需系统 pdftotext，扫描页和图表要核实原图。运行 `python3 -B scripts/selfcheck.py` 可检查内嵌与分表材料、空年、错误引文和完整成品保护。以下为自造示例，需使用空闲的 demo/input。

```sh
python3 -c "import shutil; shutil.copytree('examples/input','demo/input')"
python3 scripts/frontier.py finish --root demo --fill examples/brief.json
python3 scripts/frontier.py verify --root demo
```

示意输出为两条干态观测、年度计数 [1,0,1]，中间年份无主题占比分母。主结论带 S、T 第一段的位置，说明湿态多层证据尚缺。demo/output/result.json 保存交付视图，frontier-audit.json 保存完整复核材料。手动逐行模式可在另一个工作目录改用 examples/fill.json。

## 好效果

用同一批自造工程摘要和逐项注释对照 2.0.0。把正确原句误标为同文另一个条件的段落，两套程序都能在正文中找到这句。旧版只检查到记录级的全文包含关系，仍给出完整状态。本版独立复查主结论的指定段落，错误归属转待核。直接选段的简写方式省去逐句抄写。读者可以按 decision_evidence 逐条核验正反证据。

这些是本地功能验证。原文位置正确不足以证明作者的解释正确。仍需判断术语是否同义、对照是否匹配、试验是否独立，来源不完整时不作全领域判断。样本中的份额变化不能直接解释性能优劣。[复核判据](references/method.md) 列出分期、冲突及外推限制。

## 来源与维护

本版从作者的 [2.0.0](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-073af7d3-v2.0.0/challenges/2026-12/research/challenge-073af7d3/versions/v2.0.0/submission) 继续维护。contract.py 继承作者 [文献研究质量评价](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-bace1c46-v1.0.0/challenges/2026-12/search/challenge-bace1c46/submission) 的改编及 [MIT 声明](LICENSE.txt)。参照 [Hypothesis](https://github.com/hypothesis/client) 的原句和位置双重定位思路，并核对 [starbilibili](https://github.com/starbilibili/bohr-skill-research-frontier/tree/02b5108dc9d35a98a9c80688a3d08a36c03bee61) 与 [CFZWzsc](https://github.com/CFZWzsc/bohr-p4-challenge-073af7d3) 的同题方法。未打包第三方代码、文献或运行依赖。更新接口时同步重跑小例、跨表、段号错位和引用回读。
