---
name: research-data-visualization
description: >-
  Produce verifiable scientific figures from the actual data in a case or user-supplied
  table. Select the chart and columns from the research question, then export PNG, editable
  SVG, embedded-font PDF, a caption, portable plotting code and per-panel source evidence.
  Use for publication figures, grouped distributions, mean and error bars, trends, associations,
  correlation matrices, compositions and plots from a read-only SQLite query.
---

# 科研数据可视化

读 `/input/task.md` 和 `/input/case.json`。逐项提取目标数据表、样本筛选、面板及横纵轴、统计单位、误差口径、输出规格和 `output_contract`。案例给出 `analysis_plan`、`panels` 或完整的 `required_panels` 时可直接运行。根据真实数据记录缺失、额外假设和无法交付的字段。

## 检查输入并生成

用实际 Skill 路径运行。官方环境的默认路径如下。

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 "$SKILL_DIR/scripts/viz_case.py" --case /input/case.json --inspect
```

读取返回的源表、筛选后行数、`expected_fields`、`planning_issues` 和 `suggested_plan`。优先用结构化信息完成一轮出图。题面另有要求时把修正写入 `/app/work/figure-plan.json` 后再运行。 [最小示例](examples/README.md) · [计划与契约](references/plan.md)

- 多表 SQLite 选实际目标表。需要筛选的 SQL 使用只读查询并写出 `ORDER BY`。表格范围可以在 `cleaning.where` 声明。
- 样本行默认保留。按面板处理缺失和非有限值。测量层级与实验单位不同时，均值或分布面板声明 `unit`。图中和图注同时给出两级样本量，可用 `count_labels` 写出名称，例如 `{"units":"Pots","observations":"Plant measurements"}`。
- 明确要求配对或 Welch t 比较时用 `comparison`。配对按实际标识符连接，生成逐对差值和未配对记录的 CSV。图注报告组别方向、范围、单位、差值、95% CI 和双侧 p 值。 [比较方法](references/evidence.md)
- 任务要求 A、B 等多个面板时逐项写入计划。各列单位来自实际字典。用形状和颜色区分类别。分组与合并相关系数需要分别注明分析人群。
- 用 `field_map` 将特有契约字段映射到真实结果，例如 `{"retained_n":"statistics.n_rows_analysed"}`。无法得到的数值保留证据和原因。

```bash
python3 "$SKILL_DIR/scripts/viz_case.py" --case /input/case.json \
  --plan /app/work/figure-plan.json --work /app/work --out /app/output
```

采用自动建议时省略 `--plan`。先核对生成的面板、统计口径和必填字段，再打开成图和灰度预览。需要修正时修改计划或字段映射并重跑。以生成的 `result.json`、`quality-check.json`、`run-manifest.json` 和图件为交付，附加核验单独保存。`--summary` 会报告通过项数和失败字段。

## 交付检查

- `result.json` 含原始字段和 `case_id`。关闭额外字段的契约把运行元数据保存在 `run-evidence.json`。
- `figures/` 包含图件、灰度预览和独立图注。`data/panel-values.json` 保存精确数值、来源行和每列热图观测范围。必填 TIFF 会随其他格式导出。
- `run-manifest.json` 记录版本和哈希。在输出目录内运行 `python code/analysis.py --out ../replayed`，将随附输入和计划重放到新目录。
- 从输出目录运行 `python code/check_result.py --result result.json --out . --summary`。生成文件由运行脚本维护。使用相同绘图环境时，添加 `--replay` 可进一步复核成图的一致性。回读通过即可交付。 [回读方法](references/evidence.md)

运行时只使用案例实际材料和可用工具。平台提供固定案例和白板，本 Skill 交付的是可重复执行的流程。
