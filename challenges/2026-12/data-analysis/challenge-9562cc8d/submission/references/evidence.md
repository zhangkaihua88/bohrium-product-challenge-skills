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

默认回读先从源快照重做选表和清洗，再用独立统计函数检查面板的计数、均值、误差界、相关性和导出尺寸。可选 `--replay` 使用保存的计划重新生成成图，对比 SVG、PDF、PNG、TIFF 及数值台账的字节。跨环境时核对软件和字体，优先比较数值和物理规格。对整个可写目录的长期存档，使用目录之外的可信哈希。

相关矩阵按实际列顺序导出可编辑色块与文字。对角线及相关系数、每格样本量和配色范围都可以从保存的输入重算。某个格子的源行是 `source_rows_by_column` 中对应两列行号的交集。回读器会逐格核对 SVG 色块填色和文字内容。按阅读尺寸检查分组图时，可在 `quality_checks.export_checks` 查看图例与绘图区的重叠面积、页面余量和绘图区宽度。页宽参考 Nature 的 89 mm 和 183 mm 印刷规格，实际任务指定尺寸时以题面为准。 [Nature 图件规格](https://research-figure-guide.nature.com/figures/building-and-exporting-figure-panels/)
