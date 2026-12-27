# 研究前沿与趋势分析 · 2.1.0

## 好任务

研究者要判断一条新路线值不值得跟进。文献库在后期增加收录、新旧术语交替或最后一年只覆盖数月，都可能使最近的论文看起来更多。把工作占比和方法表现分开，让读者能检查哪些结论经得住改变年份、来源和代表作的检验。

## 好作品

按 [SKILL.md](SKILL.md) 阅读实际案例与原件。短记录直接选 ID 和主题，补入有依据的判断，运行 finish 保存并复算。长文可先 prepare，核对原件、页图和逐行证据。仅需 Python 3.9+ 标准库。PDF 文字层另需 pdftotext。默认离线。输入、契约投影与恢复见 [接口](references/interface.md)，分子分母、来源影响和缺证反例见 [方法](references/method.md)。

在本目录的空闲路径运行下列合成示例，或用 `python3 -B scripts/selfcheck.py` 在临时目录验证内嵌原文、打乱顺序的分表、错误引文和完整结果保护。

```sh
python3 -c "import shutil; shutil.copytree('examples/input','demo/input')"
python3 scripts/frontier.py finish --root demo --fill examples/fill.json
python3 scripts/frontier.py verify --root demo
```

示例的年度工作数为 [1, 0, 1]，2022 年增长率为 null。S 按见刊年从 2020 移到 2021，仍在原窗内。两条记录均不足以证明湿态多层性能。demo/output/result.json 保存案例要求的字段，frontier-audit.json 保留完整分析。新案例请用独立目录，回放时保留工作草稿和原件。

## 好效果

每个库同时列出它在全部样本中的权重和该库内部的主题份额。两个分数相等时统一报持平，任一侧分母为空时只报不可比较。主结论与口头复述可直接引用同一份 source_summary，防止把来源收入的工作变多理解为该来源内主题更常见。

以相同的自造工程文献和逐条注释对照 2.0.0。旧版按全部在册年份计算同比，且未提供固定收录来源构成下的份额。新版能保留残年的真实计数，停止把它当成完整年度作同比。完整年份内可分别回读总分母、各来源分母、共同来源合计与等权结果，再分解构成变化和各来源内部的变化。删除一篇导致某库完全失去对照时明确提示。另用短记录简写核对，省去了逐条重复输入原句和定位的步骤。

局部对照不代表平台成绩。来源等权是一种敏感性分析，不能消除选择偏倚。收录边界和来源标签须有依据。论文本身的偏倚、条件可比性、实验可行性及选择何种分母仍需要原文判断。不同版本、不同主题口径之间不宜直接合并结果。

## 来源和维护

在作者自有 2.0.0 上继续开发，保留 [MIT 声明](LICENSE.txt)。contract.py 沿用作者 [文献研究质量评价](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-bace1c46-v1.0.0/challenges/2026-12/search/challenge-bace1c46/submission) 的改编。方法对照 [bibliometrix](https://github.com/massimoaria/bibliometrix/blob/master/R/sourceGrowth.R) 的来源年度产出和 [ASySD](https://github.com/camaradesuk/ASySD) 的重复线索。工作流程对照 [starbilibili](https://github.com/starbilibili/bohr-skill-research-frontier/tree/02b5108dc9d35a98a9c80688a3d08a36c03bee61)、[tjyyy3](https://github.com/tjyyy3/bohrium-contest-skills/tree/0c41fe1242dfe82ecdfcf9ef27290748754c6592/bohr-product-2026-12/challenge-073af7d3)、[bestwishCT](https://github.com/bestwishCT/bohrium-12yue/tree/4d0f8c70e21b0aa7724d0683c4825f6cd03e4599/5.3-研究前沿与趋势分析) 等同题实现。未打包第三方代码或文献。修改接口后同步运行内置自检，并另查残年、来源支持及年度分母。
