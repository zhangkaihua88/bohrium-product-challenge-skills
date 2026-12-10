# 图件计划与输出契约

## 找到真实输入

用 `--inspect` 获得本地文件、SQLite 表名和处理后的样本数。案例 `source` 或材料角色 `primary` 可明确选择主表。在计划中使用相对于输入目录的 `source.path`。SQLite 指定 `table` 或只读 `query`，查询原文会保留。出现多个同等级候选时，选择任务对应的表再运行。CSV 可声明 `delimiter`、`encoding`、`header` 和 `columns`。字典可内联、使用 `{"path":"fields.json"}` 指向本地文件，或写入计划的 `dictionary`。

`analysis_plan` 可登记 `source`、`cleaning`、`layout`、`panels` 和 `field_map`。补充计划中的布局、清洗和字段映射按键合并。含 `id`、`type` 的完整 `required_panels` 可作为出图计划。交付前核对缺失面板与图形设置的异常记录。

## 写需要的面板

| 研究问题 | 面板配置 | 画法和检查 |
|---|---|---|
| 连续量分布 | `hist` 加 `y`，可指定 `bins` | 报区间边界和样本数。指定边界时列出落在范围外的观测数。 |
| 类别间连续量比较 | `box_strip` 加 `x`、`y` | 一组一箱，保留原始点。箱内线为中位数，箱体是 Q1–Q3，须按 1.5×IQR 规则解释。 |
| 比较均值与误差 | `bar_mean_err` 或 `point_interval` 加 `x`、`y`、`error` | 柱从零开始。误差可选 `none`、`sd`、`sem`、`ci95`。用 `unit` 按实际实验单位等权汇总。n<2 时缺少可估的误差。 |
| 观测配对与相关 | `scatter` 加 `x`、`y`，可加 `group` | 颜色和点形同时编码分组。按 `correlation` 选 `pearson`、`spearman` 或 `none`。分组时用 `correlation_scope` 选择 `groups`、`pooled` 或 `both`。仅明确需要时指定拟合。 |
| 按顺序记录的变化 | `line` 加 `x`、`y`，可加 `group` | 组内按 x 排序。重复 x 时使用散点，或按任务要求先做显式汇总。时点间线段只表示连接，应在图注解释缺测间隔。 |
| 类别计数和构成 | `bar_count` 加 `x` | `normalize: true` 时使用具有类别标签的记录数为分母。用条长比较类别和直接标签确认映射。 |
| 多变量关联 | `corr_heatmap` 加 `columns` | 选明确定义的列。色标固定在 −1 到 1，保存逐格配对 n 和每列有效源行。可用 `method` 选 Pearson/Spearman，`missing` 选 `pairwise` 或 `listwise`。 |

对于散点或折线，可用 `xscale: "log"` 或 `yscale: "log"` 显式声明显示对数轴。箱线只支持 y 对数轴。清洗日志和面板数据会记录排除，线性拟合需要明确分析尺度。均值柱和标题的统计口径以案例为准。未提供能支持推断的设计或检验条件时，报告描述统计、关联及局限。

声明 `unit` 的面板会在刻度和图注中给出实验单位数及原始观测数。用 `"count_labels":{"units":"Pots","observations":"Plant measurements"}` 按任务标注两者。采用单栏导出时请检查组名与计数是否清晰。

同一张图的 `layout` 可设 `span` 为 `single` 或 `double`，并覆盖 `width_mm`、`height_mm`、`columns` 和 `dpi`。用 `separate: true` 单独导出每个面板，用 `formats: ["tiff"]` 额外导出 TIFF。面板可声明唯一的 `id`（a 到 h）。Nature 预设宽 89 或 183 mm，450 dpi，以 PDF 或 SVG 作为可编辑文件。数值列给出实际单位。SVG 的编辑端需要可用字体。 [Nature 终稿指南](https://www.nature.com/nature/for-authors/final-submission)

用 `min_text_pt` 指定最低目标字号。多面板各自为轴标签和图例留空间。长组名在单栏内仍冲突时，图中使用短编号，并在组别键中保留全名和计数。热图默认用亮度单调的 Cividis，并对小矩阵标注带符号的数值。可选 `"cmap":"coolwarm"` 使用发散色谱和带符号标签，或用 `"annotate":true` 为大矩阵加注。实际网格太密时可增大画布或分面。导出 SVG 的单元格轮廓、颜色、标签和文字对比度会被回读。

## 检查输出契约

常用字段名和别名会按声明的结构或类型填入。用 `field_map` 将特有字段映射到 `canonical` 的路径。例如 `{"pearson_r":"statistics.panels.b.groups.0.r"}`。嵌套结果也可按子字段映射，例如 `{"counts":{"n":"statistics.n_rows_analysed"}}`。数组下标从零起。检查 `output_contract_echo.missing_required`。有关键字段未满足时补齐真实分析，或交付带原因的部分结果。

在根模式声明 `additionalProperties: false` 时，`result.json` 按声明交付，运行详情与字段核验记录写入 `run-evidence.json`。封闭模式需声明平台要求的 `case_id`。必填 TIFF 字段可直接触发对应导出。

## 复跑及独立核验

保留完整运行目录，移到别处后可运行 `python code/analysis.py --out ./rerun`。用 `python code/check_result.py --result ./result.json --out .` 从清洗表复算图中实际使用的统计。检查 PNG/PDF 物理宽度、矢量文本、源快照哈希和图注。原始值在 `code/input/`，清洗与图表排除依据分别记录于结果和 `data/panel-values.json`。成员索引是所选数据或查询结果的 1 基行位置，重视 SQL 行序时显式写 `ORDER BY`。

图件设计参考了小样本展示原始分布和无障碍颜色建议，分类增加点形或位置开辟读图方式。 [Weissgerber 等](https://doi.org/10.1371/journal.pbio.1002128) · [Crameri 等](https://doi.org/10.1038/s41467-020-19160-7)
