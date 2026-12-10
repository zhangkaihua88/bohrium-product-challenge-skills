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

先读 `/input/task.md`、`/input/case.json` 和案例的数据字典。确认来源、目标表或查询、列和单位、组别、图型、导出规格及原始 `output_contract`。识别用户指定的图和分析，再起草简短图件计划。例如 Concrete 的龄期可能指不同试样的测量条件，相同龄期有多个观测时，散点比逐点连线更贴合数据结构。

## 在评测环境中执行

从实际安装路径运行脚本。评测入口一般在 `/skills/weekly-skill`，工作文件放 `/app/work`，面向用户及评测的结果放 `/app/output`。

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 "$SKILL_DIR/scripts/viz_case.py" --case /input/case.json --inspect
```

检查返回的文件、SQLite 表、列和案例契约。材料有多个版本时，按任务选择并记录原因。多表数据库须指定表或执行可复核的查询。样本行默认保留，只有案例要求时才去除完全相同的记录。缺失按每个图所用变量排除，保留计数和源行位置。关联和组间差异按提供的样本解释。

在 `/app/work/figure-plan.json` 写任务对应的 `source`、`panels`、`layout`。可参考 [计划与契约](references/plan.md) 和 [最小调用示例](examples/README.md)。对只要求一个关系或数值的任务，计划只需覆盖对应的图和统计。若直接运行无计划模式，核对推断出来的图型和列是否覆盖任务。

```bash
python3 "$SKILL_DIR/scripts/viz_case.py" --case /input/case.json \
  --plan /app/work/figure-plan.json --work /app/work --out /app/output
python3 "$SKILL_DIR/scripts/check_result.py" --result /app/output/result.json --out /app/output
```

运行后打开实际图件和灰度预览，按案例逐条检查轴标、单位、刻度、图例、样本量、误差定义、面板编号和可读性。核对 `result.json` 中原始字段的类型和路径。对于案例特有字段，在计划的 `field_map` 指向已生成的真实结果并重跑。脚本会生成保留证据的 `partial` 或 `failed` 状态。遇到缺字体或缺依赖时，从实际环境核实可用工具，记录限制后交付可核验的部分结果。

## 交付检查

- `result.json` 保留原始字段名、`case_id`、状态、分析结果、来源、异常及不确定性。
- `figures/` 包含图件和可单独阅读的图注。把可用的图与任务所需的格式对应。
- `data/cleaned.csv` 和 `data/panel-values.json` 提供行位置、统计值和排除依据。先读回原始输入快照，再检查统计和图的关系。
- `code/analysis.py` 可从随附的代码、计划和输入快照复跑。运行版本和产物哈希在 `run-manifest.json`。

运行时只使用案例实际材料和可用工具。平台提供固定案例和白板，本 Skill 交付的是可重复执行的流程。
