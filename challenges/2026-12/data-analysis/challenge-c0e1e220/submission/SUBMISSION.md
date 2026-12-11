# 统计分析与结果解读 · 提交说明

作品：可被 Agent 调用的统计分析与结果解读 Skill（`statistical-analysis-and-interpretation`）。
题号 `challenge-c0e1e220`（ARMI:2611.000144v1），赛期 2026-12。

> 本提交包只含文本文件（Skill、脚本、参考文档、示例与示意输出）。图件为 Skill 运行时产物；包内示例的图件以 SVG（文本）保留，PNG/PDF 属二进制，已按提交规则移除。

## 好任务：解决什么真实问题

科研人员拿到的往往不是干净的表，而是实验记录、随访表、组学结果或数据库导出。要回答的问题很具体：两组/多组之间有没有差异，差异多大，这个结论有多确定，能不能写进报告。

现有 Agent 与统计工具能在几秒内算出一串数字，问题出在数字之外：缺失值当成 0 或整行删除却不说；异常值没识别就进均值；重复记录不去重让 n 凭空变大；三组被塞进两样本 t 检验；正态性与方差齐性从未检验；报告只有 p 值没有效应量和置信区间；`p=0.04` 被写成“证明有效”；多重比较不校正；换台机器因包版本报错；数据库字段单位是 μg 还是 mg 无人交代。结果是任务边界不清、过程不可复核、关键证据缺失。

这道题值得做，因为它把“高频、可检查、可复跑”的统计分析做成标准流程：**结果能算、能核、能解释，且异常从不被静默掩盖。**

## 好作品：Skill 怎么用、关键流程

入口为 `SKILL.md`，配一条确定性脚本流水线。

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 "$SKILL_DIR/scripts/stat_case.py" --case /input/case.json --out /app/output --work /app/work
python3 "$SKILL_DIR/scripts/check_result.py" --result /app/output/result.json --out /app/output
```

**关键流程**（`scripts/stat_case.py` 一条命令串起）：

1. **载入** `case.json` 与数据：CSV/TSV/JSON/JSONL/SQLite（只读查询或表）/内联记录；编码自动尝试 utf-8/gbk；字段类型取自 `data_dictionary`。记录输入 SHA-256。
2. **剖析**：字段类型、缺失、重复、异常、分组结构，并识别分析类型（组间比较 / 相关 / 分类关联 / 单变量描述）。
3. **清洗（不静默）**：缺失按 token 逐行排除、**不插补**；异常用 Tukey 1.5×IQR 标记、**不删除**；重复行计数保留（相同测量可能是真实重复），仅当案例声明主键时按主键折叠，并附**去重敏感性**重算；`cleaning.where` 行过滤记录在 `change_log`；重复读数按**实验单元**先聚合，避免伪重复。
4. **描述统计**：每组 n、均值、样本标准差、中位数、Q1/Q3、极值、偏度、峰度、均值 95% CI，单位来自字典。
5. **假设检查**：Shapiro-Wilk 正态性（每组）+ Brown-Forsythe 方差齐性；不满足时改换检验并写明。
6. **推断统计**：两组 Welch t（近正态/n≥30）或 Mann-Whitney；多组 ANOVA 或 Kruskal-Wallis；分类卡方；相关 Pearson/Spearman。**n<3、零方差、组数不足时不给 p 值**，写明原因，`status="partial"`。
7. **效应量与区间**：Cohen's d / Hedges g、η²/ω²、rank-biserial、Cramér's V、r/ρ，关键估计给 95% CI；不可估写 `not_applicable`，不留空。
8. **结果解释**：区分统计显著与实际意义，说明检验取舍、方向、样本量与多重比较状态；观察性数据不写因果。
9. **交付**：`result.json`=契约字段 + `case_id` + `canonical`（完整计算）+ `output_contract_echo`（逐字段解析情况）；另附 `cleaned.csv`、`figures/`、`code/`、`run-manifest.json`。固定种子、无时间戳，两次运行字节一致。

**输入输出**：输入 `/input/case.json` + `task.md`；输出 `/app/output/result.json` 及附属产物。字段映射、契约与异常处理见 `references/`。

**适用条件与边界**：覆盖描述/推断/假设/效应量/区间/解释、SQLite 只读查询、重复测量按单元聚合；不含实验设计、样本量估算、因果推断、生存分析、混合模型、论文写作。见 `SKILL.md` 末尾。

## 好效果：对照与验证

**与基础 Agent 的对照由平台生成**：平台用同一案例与任务分别交给基础 Agent 与加载本 Skill 的 Agent。本 Skill 的增益点：

- **质量**：默认产出带单位、效应量、置信区间与假设检查的完整结果；自动拦截常见误用（缺失当 0、异常直接入均值、三组用 t 检验、只报 p 值）。
- **效率**：一条命令替代“写脚本—试错—核对—写解释”的反复；清洗规则、假设结论与解释文本自动生成。
- **可验证**：无静默删值；`check_result.py` 用独立代码路径从清洗表重算并比对；`run-manifest.json` 记录输入哈希与版本；固定种子保证复跑一致。

**本地验证（本地合成与公开数据，非官方白板）**：用与本题相同的公开数据集形态（UCI Concrete、Iris、Wine + 重复测量 TSV）和一组合成边界数据，共 5 个案例运行。全部：契约字段 0 缺失；独立回读 0 失败（15–19 项/案）；scipy/pandas 金标准复核 0 不一致；6 类异常输入（坏 JSON、缺数据、仅表头、GB18030、无数据、零方差）均 `exit 0` 且写出结构化 `result.json`；同输入两次运行 `result.json` 字节一致。完整复现见 `validation/` 与 `README.md`。

**限制如实说明**：以上为本地数据的自检结果，不代表任何官方案例分数；无 scipy 时改用文档化启发式并在 `assumptions` 标注；效应量区间用近似法（正文注明口径）。

## 多模型交叉评审与修正（可追溯）

首版经四个模型（deepseek-v4.1-flash / step-5 / hy4 / doubao-seed-2.1-turbo）独立审查，结论存于 `validation/reviews/r1-*.md`。据可复现证据修正并逐条加回归测试（`validation/regression_bugs.py`）：

| 问题（可复现） | 修正 |
|---|---|
| ω² 公式分子误用 `SS_total`，结果 > η² | 改为 `(SS_between −(k−1)MS_within)/(SS_total+MS_within)` 并夹取 `[0,1]`；`verify_stats.py` 增 `ω²≤η²` 不变量 |
| `p_value or 1` 使 `p=0.0` 被判“不显著”，与文本矛盾 | 判定改用未舍入 p；p 以科学计数法/`<0.0001` 表达 |
| 正态性/方差齐性结果为 numpy 布尔，`is not False` 恒真 | 统一 `bool()` 归一；异方差多组改 **Welch ANOVA** 并记 caveat |
| 单组零方差/常量样本 scipy 返回 nan 被写成“确定不正常” | 记为 `not_applicable` 并说明 |
| 实验单元按 unit 聚合未含分组，跨组同 id 被合并、丢组 | 按 `(unit, group)` 聚合；跨组 unit 记 `units_in_multiple_groups` |
| 缺失分组标签被当成可检验的“(missing)”组 | 排除并计入剔除行，不进统计组 |
| 图件/清单含 matplotlib 时间戳，两次运行不一致 | `savefig(metadata={Date/CreationDate:None})` + 固定 `svg.hashsalt`；全套产物字节一致 |
| `check_result.py` 复用生产代码、非组设计误报 FAIL | 重写为不导入流水线，独立重算；覆盖相关/单变量设计 |
| 契约包装字段解析丢字段、别名取值路径错误、`field_map` 未接 | 修正 `fields_of` 包装层、按解析后的 canonical 键分派、接入 `case.field_map` |
| 失败路径丢弃契约与 `case_id` | 失败也保留 `case_id` 并解析契约（字段留空并如实报缺） |
| SQLite 查询失败整单崩溃 | 单源失败记入 `sources.error` 并继续，状态 `insufficient_input` |

以上均以本地最小反例复现后修正，并在 `validation/` 保留通过记录。
