# 方法与边界

**多指标的决策。** 分开排除每个指标缺失的读数，配对时按 ID 对齐，先在每个对象和条件内求平均。每项用自己的完整对象集，不要求所有结局共用同一批对象。给出共同完整集的描述性差值作为核查。双侧检验以每个主要结局为一项，在同一工单内用 Holm 校正。各自 95% 区间和校正 p 的用途不同，不能把一组单项区间解释成 95% 同时覆盖。方向和阈值以任务为准。区间只要触及严格门槛，证据就还不充分。小样本中差值显著偏离正态时，注明 t 区间局限。参见 [SciPy 配对 t 检验](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.ttest_rel.html)。

**汇总表。** 先按唯一键去重。冲突批次隔离，不把未知离散度当零。对互不重叠的观测集合，N=Σnᵢ，M=Σnᵢmᵢ/N，样本方差为 [Σ(nᵢ−1)sᵢ²+Σnᵢ(mᵢ−M)²]/(N−1)。保留批内、批间两项。单个观测对批内平方和贡献为零。不能从批次均值恢复中位数、离群点、配对协方差或原始分布检验。输入 SD 舍入、有效 n 口径及批次内相关会影响推断。

**与基准比较。** 对候选减基准，以各组 s²/n 之和开平方求 SE，按 Welch–Satterthwaite 自由度计算双侧 t 与 p。Hedges g 用合并样本 SD 和修正 1−3/(4N−9)。m 个预定组对仅对零差异检验作 Holm 逐步校正。Bonferroni 同时区间采用每对 1−0.05/m 的置信水平，依赖 Welch 近似。降低越好时要求差值上端严格低于负门槛，增加越好时要求下端严格高于正门槛。多候选同时通过不证明它们彼此有差异。使用未舍入数值判定。

**原始观测。** 排除必需字段缺测，真实零保留。无键同值记录仅标记。以组或层内 1.5 IQR 标记异常（至少 4 个单位），保留进入主分析。报告样本 SD、线性分位数和矩偏度，均值区间用 t 分位数。配对检验根据单位内差值，报告 d_z。检查各独立组或配对差的 Shapiro–Wilk，n>5000 改用 D’Agostino–Pearson，独立组另查中位数中心 Levene。分布检验不能证明独立性。

`--estimand mean` 保留均值目标。无指定基准时，两组采用 Welch，多组在未拒绝方差齐性时用单因素 ANOVA，否则用 Welch ANOVA。η² 按原始平方和比例，ω² 用组内均方校正并截负值。`--estimand rank` 或自动模式下小样本 n<30 拒绝正态性时，独立组采用 Mann–Whitney U 或 Kruskal–Wallis，分别报告 2U/(n₁n₂)−1 或 H/(N−1)。秩检验一般不能简化为中位数比较。η² 和秩效应区间按组内重抽样百分位法，2000 次、种子 7801。3 至 12 组的普通事后比较用同一结局全组对 Holm，未指定基准时均值区间为单对。预设改善门槛的比较另按上段办理。分组不足、常量组或 n<3 的自动推断受限。

独立组层指定共同比例时，目标差为层内差加权和。每格贡献 w²s²/n 给总方差，按独立线性对比近似自由度。相关以完整数对计算 Pearson 与 Spearman，偏态时优先秩相关，Fisher z 区间对秩相关仅近似。分类给未校正 Pearson χ² 与 Cramér V，稀疏 2×2 用 Fisher 双侧检验，未估计 V 的区间。

计算口径可查 [SciPy 的汇总量比较](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.ttest_ind_from_stats.html)、[NIST 的同时区间](https://www.itl.nist.gov/div898/handbook/prc/section4/prc473.htm) 与 [R 多重校正说明](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/p.adjust.html)。同题参考 [StatLab](https://github.com/winter8161026/statlab-c0e1e220) 的独立核验和 [统计分析工作流](https://github.com/yangpei401-commits/statistical-analysis-skill) 的短入口，两者 MIT。仅参考思路，代码和教学输入均来自本项目。
