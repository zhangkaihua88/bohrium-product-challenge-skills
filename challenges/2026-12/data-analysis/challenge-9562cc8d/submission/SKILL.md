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

读 `/input/task.md` 和 `/input/case.json`。逐项提取目标数据表、样本筛选、面板及横纵轴、统计单位、误差口径、输出规格和 `output_contract`。先完成题目要求的面板。根据真实数据记录任何缺失、额外假设或无法交付的字段。

## 检查输入并生成

用实际 Skill 路径运行。官方环境的默认路径如下。

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 "$SKILL_DIR/scripts/viz_case.py" --case /input/case.json --inspect
```

按顺序检查 `selected_source`、`expected_fields`、`suggested_plan` 和 `planning_issues`。把建议与原题中的面板、变量方向、误差定义和输出规格逐项对照。建议吻合时可直接运行。有差异时把修正写入 `/app/work/figure-plan.json`。 [最小示例](examples/README.md) · [计划与契约](references/plan.md)

- 多表 SQLite 选实际目标表。题目给了 SQL 时保留其范围和顺序。自己写查询时使用只读 SQL，按题意设置稳定顺序。表格范围可以在 `cleaning.where` 声明。
- 样本行默认保留。按面板处理缺失和非有限值。测量层级与实验单位不同时，均值或分布面板声明 `unit`。图中和图注同时给出两级样本量，可用 `count_labels` 写出名称，例如 `{"units":"Pots","observations":"Plant measurements"}`。
- 任务要求 A、B 等多个面板时逐项写入计划。各列单位来自实际字典。用形状和颜色区分类别。要同时给出组内与合并相关系数时使用 `"correlation_scope":"both"`。热图可用 `"annotate_n":true` 标出每格有效样本量。
- 用 `field_map` 将特有契约字段映射到真实结果，例如 `{"retained_n":"statistics.n_rows_analysed"}`。无法得到的数值保留证据和原因。

```bash
python3 "$SKILL_DIR/scripts/viz_case.py" --case /input/case.json \
  --plan /app/work/figure-plan.json --work /app/work --out /app/output
```

采用自动建议时省略 `--plan`。读 `result.json` 的 `status`、`output_contract_echo.missing_required` 和 `canonical.quality_checks`。打开成图与灰度预览，检查单位、误差线、图例和样本量。修正计划后重跑，使用回读器检查交付目录。仍有缺失时交付可用产物及实际限制。

## 交付检查

- `result.json` 含原始字段、`case_id`、状态、来源和每个面板的摘要。
- `figures/` 包含图件及可单独读懂的图注，`data/panel-values.json` 保存源行位置和精确数值。
- `run-manifest.json` 记录版本和哈希。在输出目录内运行 `python code/analysis.py --out ../replayed`，将随附输入和计划重放到新目录。
- 从输出目录运行 `python code/check_result.py --result result.json --out .`。要核验实际图件的重渲染一致性，在相同绘图环境添加 `--replay`。 [回读方法](references/evidence.md)

运行时只使用案例实际材料和可用工具。平台提供固定案例和白板，本 Skill 交付的是可重复执行的流程。
