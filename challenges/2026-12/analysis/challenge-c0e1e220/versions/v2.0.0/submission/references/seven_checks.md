# 从报告回到来源

| 核查 | 重算入口 |
|---|---|
| 缺失 | `source_snapshot.csv` 为读取主表或查询结果后、筛选前的值。`row_audit.csv` 的 source_row 和 analysis_row 都是从 1 起的数据行号。按必需字段核查缺失与非法数字。 |
| 异常 | 按 `cleaned.csv` 的分析单位分组，以 1.5 IQR 标记。查看 `outliers` 和可计算的删减敏感性。 |
| 重复 | 在行清单里查 same_as 与 action，区分保留同值、键去重、冲突隔离及重复读数合并。 |
| 统计假设 | 复算配对差值或每个独立组的分布诊断，核对 `assumptions.decision`、自由度与方向。 |
| 图表 | 组间箱图与散点，配对连线与差值区间，相关散点与拟合线，分类计数条形图，单列直方图。查看 `figures` 中 PNG、PDF、SVG 与图注。 |
| 代码运行 | `code` 中有脚本和参数。`run-manifest.json` 保存版本、源指纹及分析附件摘要。运行 `python -B code/check_result.py --out . --result result.json` 复核。 |
| 数据库字段 | `sources` 保存实际 SQL、SQLite 声明类型和主键。用 `data_profile` 检查实值可解析性与字典单位。失败时核实表名、查询和只读权限。 |

回读器对组比较从快照与行映射还原分析值，核对均值、SD、样本量、主检验、适用的均值差区间及 Holm 家族。旧 SciPy 无 Welch ANOVA 接口时只复核其 F 尾概率。关联与单列分支只做基础核查。通过并不能证明选题、抽样、字段语义和所有外部契约都正确。
