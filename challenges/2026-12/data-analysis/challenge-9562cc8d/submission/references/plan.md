# 图件计划与输出契约

## 找到真实输入

用 `--inspect` 获得本地文件和 SQLite 表名，再读任务及字典。首选与任务明确对应的文件或查询。将相对于案例输入目录的 `source.path` 写入计划。SQLite 可以指定 `table` 或只读 `query`，原查询会写入来源记录。多表库没有显式选择时会返回可诊断状态。CSV 可按需声明 `delimiter`、`encoding`、`header` 和 `columns`。字典可在案例中内联，也可由计划的 `dictionary` 提供表头到说明、标签、单位、类型和角色的映射。

## 写需要的面板

| 研究问题 | 面板配置 | 画法和检查 |
|---|---|---|
| 连续量分布 | `hist` 加 `y`，可指定 `bins` | 报区间边界和样本数。指定边界时列出落在范围外的观测数。 |
| 类别间连续量比较 | `box_strip` 加 `x`、`y` | 一组一箱，保留原始点。箱内线为中位数，箱体是 Q1–Q3，须按 1.5×IQR 规则解释。 |
| 比较均值与误差 | `bar_mean_err` 或 `point_interval` 加 `x`、`y`、`error` | 柱从零开始。误差可选 `none`、`sd`、`sem`、`ci95`。用 `unit` 按实际实验单位等权汇总。n<2 时缺少可估的误差。 |
| 观测配对与相关 | `scatter` 加 `x`、`y`，可加 `group` | 颜色和点形同时编码分组。按 `correlation` 选 `pearson`、`spearman` 或 `none`。分组时用 `correlation_scope` 选择 `groups`、`pooled` 或 `both`。仅明确需要时指定拟合。 |
| 按顺序记录的变化 | `line` 加 `x`、`y`，可加 `group` | 组内按 x 排序。重复 x 时使用散点，或按任务要求先做显式汇总。时点间线段只表示连接，应在图注解释缺测间隔。 |
| 类别计数和构成 | `bar_count` 加 `x` | `normalize: true` 时使用具有类别标签的记录数为分母。用条长比较类别和直接标签确认映射。 |
| 多变量关联 | `corr_heatmap` 加 `columns` | 选明确定义的列。类别代码和 ID 应单列说明。色标固定在 −1 到 1，保留逐格配对 n。可用 `method` 选 Pearson/Spearman，`missing` 选 `pairwise` 或 `listwise`。 |

对于散点或折线，可用 `xscale: "log"` 或 `yscale: "log"` 显式声明显示对数轴。箱线只支持 y 对数轴。清洗日志和面板数据会记录排除，线性拟合需要明确分析尺度。均值柱和标题的统计口径以案例为准。未提供能支持推断的设计或检验条件时，报告描述统计、关联及局限。

声明 `unit` 的面板会在刻度和图注中给出实验单位数及原始观测数。用 `"count_labels":{"units":"Pots","observations":"Plant measurements"}` 按任务标注两者。采用单栏导出时请检查组名与计数是否清晰。

同一张图的 `layout` 可设 `span` 为 `single` 或 `double`，并覆盖 `width_mm`、`height_mm`、`columns` 和 `dpi`。用 `separate: true` 单独导出每个面板，用 `formats: ["tiff"]` 额外导出 TIFF。面板可声明唯一的 `id`（a 到 h）。Nature 预设宽 89 或 183 mm，450 dpi，以 PDF 或 SVG 作为可编辑文件。数值列给出实际单位。SVG 的编辑端需要可用字体。 [Nature 终稿指南](https://www.nature.com/nature/for-authors/final-submission)

## 检查输出契约

常用字段名和别名会按声明的结构或类型填入。用 `field_map` 将特有字段映射到 `canonical` 的路径。例如 `{"pearson_r":"statistics.panels.b.groups.0.r"}`。嵌套结果也可按子字段映射，例如 `{"counts":{"n":"statistics.n_rows_analysed"}}`。数组下标从零起。检查 `output_contract_echo.missing_required`。有关键字段未满足时补齐真实分析，或交付带原因的部分结果。

## 复跑及独立核验

保留完整运行目录，移到别处后可运行 `python code/analysis.py --out ./rerun`。用 `python code/check_result.py --result ./result.json --out .` 从清洗表复算图中实际使用的统计。检查 PNG/PDF 物理宽度、矢量文本、源快照哈希和图注。原始值在 `code/input/`，清洗与图表排除依据分别记录于结果和 `data/panel-values.json`。成员索引是所选数据或查询结果的 1 基行位置，重视 SQL 行序时显式写 `ORDER BY`。

图件设计参考了小样本展示原始分布和无障碍颜色建议，分类增加点形或位置开辟读图方式。 [Weissgerber 等](https://doi.org/10.1371/journal.pbio.1002128) · [Crameri 等](https://doi.org/10.1038/s41467-020-19160-7)
