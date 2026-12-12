# 研究前沿与趋势分析 · 1.0.0

## 好任务

一项技术在晚期样本中频繁出现，可能来自口径变化、同义词或同一工作的重复报道。给做选题的研究者一份能复算、能推翻的判断，回答研究路线何时改变、有哪些阶段性贡献、哪些条件下的证据仍不足。适合有明确范围的科研文献、索引快照和论文原件。有限材料不能证明全球首创或穷尽全领域。

## 好作品

Agent 读 [SKILL.md](SKILL.md)，对照案例任务书筛查和摘录，调用 scripts/frontier.py。Python 3.9+ 标准库，无需密钥。PDF 文字层另需系统 pdftotext。物理页、图表与 OCR 结果需回看原件。程序负责清点、引文核对、归一化、跨年复算、代表作覆盖和契约字段回读。作者、动因、偏倚与可比性由 Agent 对照原文裁决。[接口](references/interface.md) 给出字段、恢复和局限，[分析判据](references/method.md) 给出计数、冲突和反证规则。

下面从本目录执行可运行的合成示例。Harbor 使用原始案例，不能套用示例判断。

```sh
python3 -c "import shutil; shutil.copytree('examples/input','demo/input')"
python3 scripts/frontier.py prepare --root demo
python3 scripts/frontier.py build --root demo --fill examples/fill.json
python3 scripts/frontier.py verify --root demo
```

示意输出（合成）。年度计数 [1, 0, 1]，2022 年增长率为 null，S 按见刊年移动到 2021。两阶段各一项，任删一项即无法判方向。可在 demo/output/result.json 追到对应的 text 字段，demo/output/frontier-audit.json 保存完整分析。新案例另建目录；修订同一案例只需更新指定行后重新 build、verify。

## 好效果

开发阶段用 9 份合成原件、10 条记录，在相同提示、同一原始输入和每次 420 秒上限内，用四种模型分别跑无 Skill 与首轮加载版。本地回读中，6 年的工作数和 ID 集合全部正确的会话由 3/4 到 4/4。零篇年逐主题明确返回 null 的会话由 1/4 到 4/4。两组均有模型漏掉语义细节；一份加载版的阶段计数表正确，文字却多写一项，后续增加了分母提示与复核。小样本开发观察不能预测官方成绩或保证提速。

增益可独立复核。改变示例中的引文后再 build，检查未核引文警告和完整结果保护；改变输出数字后 verify，应出现 mismatches。相邻窗口除了绝对数、年均和占比，还保留逐项移除的方向变化，可识别由单篇驱动的信号。它不能代替效应合并或因果推断。

## 来源与维护

本题分析、脚本及示例整体维护于 1.0.0。contract.py 改编自作者 [文献研究质量评价 1.0.0](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-bace1c46-v1.0.0/challenges/2026-12/search/challenge-bace1c46/submission)，沿用 [MIT 声明](LICENSE.txt)。参考 [bibliometrix](https://github.com/massimoaria/bibliometrix) 的分期演化和 [ASySD](https://github.com/camaradesuk/ASySD) 的重复线索思想，同题方法参考 [bestwishCT](https://github.com/bestwishCT/bohrium-12yue/tree/4d0f8c70e21b0aa7724d0683c4825f6cd03e4599/5.3-研究前沿与趋势分析)、[CFZWzsc](https://github.com/CFZWzsc/bohr-p4-challenge-073af7d3)、[hehekevin](https://github.com/hehekevin/boerproduct)。未引入这些第三方项目的代码、数据或运行依赖。修改统计规则时同步更新示例，复核日期切换、未定年、重复发表、空窗与负结果。
