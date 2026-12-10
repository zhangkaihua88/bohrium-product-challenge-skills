# 分析范围与回读

原始输入快照、有效计划、清洗表和成图都随输出保存。源行是所选表或查询结果的 1 基位置。SQL 有顺序要求时使用稳定的 `ORDER BY`。以下三个例子适用于任务明确给出相应要求的情况。

| 要求 | 计划片段 | 回读证据 |
|---|---|---|
| 只分析龄期 28 天 | `"cleaning":{"where":[{"column":"age","op":"eq","value":28}]}` | 原始行数、保留行数和被排除的源行 |
| 盆为实验单位，株为子样 | `{"type":"point_interval","x":"treatment","y":"mass","unit":"pot","error":"sem","count_labels":{"units":"Pots","observations":"Plant measurements"}}` | 每盆均值和源行映射，每组盆数、株数和误差区间 |
| 同图报告分组及合并相关 | `{"type":"scatter","x":"a","y":"b","group":"class","correlation_scope":"both"}` | 两种相关系数各自的有效样本量与范围 |

`cleaning.where` 中多个谓词同时成立才保留行。操作支持 `eq`、`in`、`gt`、`ge`、`lt`、`le`。日期和数值可排序。CSV 中如 `01` 的实验单位标识保留其字面形式。重复规则针对读入的原始记录，数值清洗和筛选的顺序会记录。

要求用 SQL 定义样本范围时，将所需列、筛选条件和顺序写入 `source.query`。合成语法示例为 `"source":{"path":"samples.sqlite","table":"measurements","query":"SELECT sample_id, treatment, mass FROM measurements WHERE day = 7 ORDER BY sample_id"}`。使用实际源表及具有稳定顺序的列。程序会将执行的查询写入结果，附加 TIFF 可在计划中指定 `"layout":{"span":"double","formats":["tiff"]}`。

SD 使用分母 `n − 1`。SEM 用样本 SD 除以 `√n`。95% t 区间的临界值通过 t 分布的尾概率求解，大自由度采用渐近公式。核心执行无需 SciPy。每个组按单位均值等权汇总。具体分析设计由题面或声明的单位提供，成图和描述统计本身无法验证独立假设。 [R 统计文档](https://stat.ethz.ch/R-manual/R-patched/library/stats/html/TDist.html) · [NIST 不完全 Beta 函数](https://dlmf.nist.gov/8.17)

明确要求一次均值比较时，可在均值或分布面板写 `"comparison":{"method":"welch_t","groups":["A","B"]}`。配对比较用 `"comparison":{"method":"paired_t","groups":["Before","After"],"pair":"specimen_id"}`。差值方向始终为后一组减前一组。按字面标识和组别连接，每个标识在每一组各有一条测量。未配对记录保留在清洗表与台账，图件统计使用完整对。接受一个预先声明的双侧比较。输出效应、95% CI、p 和假设，标准误为零或样本不足时记录不可估。 [配对 t 方法](https://www.itl.nist.gov/div898/handbook/prc/section3/prc311.htm) · [Welch t 方法](https://itl.nist.gov/div898/handbook/eda/section3/eda353.htm)

每个配对面板附两张 CSV，分别列出匹配 ID、两次测量的源行与变化，以及未配对的 ID、组别和值。对应路径位于 `statistics.panels.<面板>.comparison`。独立回读按源行复算两张表，并核对生成的图注。没有未配对记录时，第二张表保留表头。

相关热图每个系数的源行是两个 `column_source_rows` 列表的交集。SVG 回读检查网格的矢量路径、颜色映射、数值符号和至少 4.5:1 的标签对比度。灰度预览用于核对不同系列的形状或纹理、线型和数值。 [文字对比度计算依据](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html)

默认回读先从源快照重做选表和清洗，再用独立统计函数检查面板的计数、均值、误差界、相关性和导出尺寸。可选 `--replay` 使用保存的计划重新生成成图，对比 SVG、PDF、PNG、TIFF 及数值台账的字节。跨环境时核对软件和字体，优先比较数值和物理规格。对整个可写目录的长期存档，使用目录之外的可信哈希。
