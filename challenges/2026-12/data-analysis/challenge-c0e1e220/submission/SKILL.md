---
name: statistical-analysis-and-interpretation
description: >-
  Run a full, reproducible statistical analysis for a research data case and deliver a
  contract-complete result.json. Use when a case supplies grouped or paired measurements,
  a table (CSV/TSV/JSON/SQLite/inline) or a data dictionary and asks for descriptive
  statistics, group comparison, an association, a design-matched hypothesis test, effect
  sizes, confidence intervals, or a defensible interpretation. Cleans missing values,
  outliers and duplicate records without ever deleting silently; checks normality and
  variance homogeneity; withholds a test instead of faking one; maps every result into the
  case's own output_contract plus case_id. Maps /input/case.json + task.md to
  /app/output/result.json (+ cleaned.csv, figures/, code/). NOT for experimental design,
  sample-size planning, survival analysis, causal inference or paper writing.
---

# 统计分析与结果解读 (Statistical analysis and result interpretation)

给出一份科研数据表，产出**可复核的统计结果 + 可读解释 + 可复跑证据**。
所有数字来自实际数据；不能估的量写 `not_applicable`/原因，绝不编造；缺失、异常、重复一律登记，不静默处理。

## 运行时契约（Harbor）

- 输入：`/input/case.json`（含 `case_id`、数据引用与 `output_contract`）与 `/input/task.md`。
- 工作目录 `/app/work`；交付目录 `/app/output`。
- 输出：`/app/output/result.json`，**必须含 `output_contract` 声明的全部字段与 `case_id`**；另附 `cleaned.csv`、`figures/`、`code/`、`run-manifest.json`。
- 预算：64 请求 / 900 秒 / 每次 16384 tokens。**先落一份诚实的部分交付，再迭代**。
- 资源限制：Skill ≤50 个 UTF-8 文本文件、单文件 ≤500KB、合计 ≤2MB、无符号链接。
- 只读输入；**不插补、不静默删值、不伪造软件状态或数据**。

## 一条命令跑通

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 "$SKILL_DIR/scripts/stat_case.py" --case /input/case.json \
    --out /app/output --work /app/work
```

先 `--inspect` 看计划再运行：

```bash
python3 "$SKILL_DIR/scripts/stat_case.py" --case /input/case.json --inspect
```

`--inspect` 打印识别到的数据源、字段类型、分组/数值列与分析类型（`plan`）。若自动识别与题面不符，用 `case.json` 的 `group_column`/`value_column` 显式指定，或用 `field_map` 映射特殊契约字段。

## 处理流程（对应评分维度）

1. **载入与剖析**：CSV/TSV/JSON/JSONL/SQLite(只读查询或表)/内联记录；编码自动尝试 utf-8/gbk；字段类型取自 `data_dictionary`，否则按取值推断。记录输入 SHA-256。
2. **清洗（不静默）**：缺失按 token 识别并按变量逐行排除；异常用 Tukey 1.5×IQR 标记；重复行计数保留（相同测量可能是真实重复），仅在案例声明主键时按主键折叠，并给出**去重敏感性**重算。
3. **描述统计**：每组 n、均值、样本标准差、中位数、Q1/Q3、极值、偏度、峰度、均值 95% CI；单位与标签来自字典。
4. **假设检查**：Shapiro-Wilk 正态性（每组）+ Brown-Forsythe 方差齐性；不满足时改换检验方法并写明。
5. **推断统计**：两组用 Welch t（近正态/n≥30）或 Mann-Whitney（偏态小样本）；多组用单因素 ANOVA 或 Kruskal-Wallis；分类用卡方；连续相关用 Pearson/Spearman。**n<3、零方差、组数不足时不给 p 值**，写明原因，`status="partial"`。
6. **效应量与区间**：Cohen's d / Hedges g（两组）、η²/ω²（多组）、rank-biserial、Cramér's V、r/ρ；关键估计给 95% 置信区间。不可估时写 `not_applicable`，不留空。
7. **结果解释**：区分统计显著与实际意义，说明检验取舍、α、方向、样本量限制与多重比较状态；观察性数据不写因果；`p=0.04` 不写成“证明有效”。
8. **可复跑**：固定随机种子、无时间戳；输出 `code/`、`run-manifest.json`、输入哈希；两次运行字节一致。

## 输出契约

`result.json` = 契约字段 + `case_id` + `canonical`（完整计算） + `output_contract_echo`（哪些字段已解析、哪些缺失及原因）。
字段映射规则见 [output_contract](references/output_contract.md)：按字段名/别名词表映射，`field_map` 可显式覆盖，类型按声明的 JSON-schema 校验。

## 需要产出的三类内容

| 内容 | 字段 |
|---|---|
| 分析结果 | `descriptive`、`tests`、`effect_sizes`、`confidence_intervals`、`figures`、`code` |
| 质量与复现证据 | `sources`（输入快照+SHA-256）、`cleaning`、`quality_checks`、`change_log`、`run-manifest.json` |
| 异常说明 | `anomalies`、`uncertainty`、`missing_values`/`outliers`/`duplicates` |

## 异常处理表

| 情况 | 处置 | 状态 |
|---|---|---|
| `case.json` 缺失/非法 | 写结构化失败结果并正常结束（exit 0） | `failed` |
| 无数据 / 文件不可读 | 各字段显式说明，不崩溃 | `insufficient_input` |
| 只有表头 / 无可用数值列 | 说明原因 | `insufficient_input` |
| 找不到分组/数值列 | 退化为单变量描述并说明 | `partial` |
| 组数 < 2 | 不检验，只描述 | `partial` |
| 任一组 n < 3 | 不检验，给描述与原因 | `partial` |
| 组内方差为零 | 不计算 t/F，标注退化 | `partial` |
| 缺失比例 > 50% | 报告并标注结果不稳 | `partial` |
| matplotlib/scipy 缺失 | 仍给出可算的统计；缺口如实说明 | `partial` |

## 自检与复跑

```bash
python3 "$SKILL_DIR/scripts/check_result.py" --result /app/output/result.json --out /app/output
```

`check_result.py` 用独立代码路径从 `cleaned.csv` 重算组统计并比对 `result.json`，打印 PASS/FAIL，并写 `independent-check.json`。交付前确认：`case_id` 一致；`output_contract_echo.missing_required` 为空；`status` 合法；数字能逐条回溯。

## 参考文档

| 文档 | 何时看 |
|---|---|
| [statistical_methods](references/statistical_methods.md) | 检验选择、公式、区间口径、确定性 |
| [output_contract](references/output_contract.md) | 拼装/排查 `result.json` 字段 |
| [pitfalls](references/pitfalls.md) | 对照的常见误用清单 |
| [seven_checks](references/seven_checks.md) | 七类必覆盖情形与证据 |

## 最小调用示例（示例，非正式案例结果）

- 输入：`examples/demo_case.json` + `examples/demo_data.csv`（合成教学数据）。
- 调用：
  ```bash
  python3 "$SKILL_DIR/scripts/stat_case.py" \
      --case examples/demo_case.json --out /app/work/demo --work /app/work/demo
  ```
- 示意输出：`examples/demo_output/result.json`（含 `descriptive`、`tests`、`effect_sizes`、`confidence_intervals`、`interpretation`）与 `figures/fig1.png`。详见 [examples/README](examples/README.md)。

## 适用边界与限制

- 覆盖：描述、推断（两组/多组/分类/相关）、假设检查、效应量、置信区间、结果解释、SQLite 只读查询、重复测量按实验单元聚合。
- 不含：实验设计、样本量估算、因果推断、生存分析、混合模型、数据库写入、论文写作。
- 正态性是“指南”不是“闸门”；n≥30 时单一正态性拒绝不强制改用秩检验，两种结果都报告。
- 无 scipy 时用文档化的启发式替代并在 `assumptions` 标注；无 matplotlib 时仅少一张图。
- 无法解释的结果写入 `anomalies`，不返回占位。
