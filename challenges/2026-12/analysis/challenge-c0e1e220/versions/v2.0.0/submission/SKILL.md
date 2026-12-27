---
name: statistical-analysis-and-interpretation
description: 分析带字典的科研表或 SQLite。用于描述统计、独立组或配对比较、相关、分类关联、清洗、假设检查、效应量和置信区间解释。Produces auditable statistics, plots, rerunnable code and case-specific result.json.
---

# 统计分析与结果解读

先读 `case.json`、`task.md`、字典和实际表头，确认**问题、统计单位、差值方向、物理单位、纳入条件和必交字段**。同一个表的 CSV 与数据库镜像只计一次。不要把 ID、日期或数字组码当结局。以用户给定的分析问题和文件要求为准。

若输入已明确，直接执行下面一条命令。`--check` 会独立回读并打印要点，无需预读脚本或重写分析。

```bash
python -B -X utf8 skill/scripts/stat_case.py --case input/case.json --out output --work work --check
```

平台绝对路径对应 `python3 -B /skills/weekly-skill/scripts/stat_case.py --case /input/case.json --out /app/output --work /app/work --check`。脚本只读源材料。读短报告 `report.md`，核对 `result.json` 的原字段、`case_id` 与 `output_contract_echo`。查看图和样本去向，按任务补齐专门的解释与附件。

## 在使用结果前做三个判断

1. **谁贡献一个 n？** 用 `--inspect` 查看识别结果。缺参数时在工作目录另存小 JSON，加 `--plan work/plan.json` 重跑。仅写需要覆盖的设置，例如 `{"group_column":"mode","value_column":"loss","group_order":["new","old"],"experimental_unit":"part","design":"paired"}`。组序是前者减后者。`key_columns` 只填唯一记录键。对同一部件重复读数先在条件内平均。配对只取完整单元，检查差值分布。组内独立编号仅在确证后设 `design:"independent"`。无匹配依据不按行号配对。
2. **估计什么？** 均值问题明确设 `"estimand":"mean"`，秩比较设 `"estimand":"rank"`。若任务给定同单位的实际阈值，可追加 `--threshold 数值`。明确方向后对照原量纲区间。多组先看总体，再读 `pairwise.csv` 的 Holm 调整 p 和差值。若要求不同检验、加权、协变量、多个结局或复杂配对，直接按真实设计补写并执行专用代码，保留可复核样本与必要校正。不要把自动选中的第一列或一项总体检验当作整题答案。
3. **结论站得住吗？** 从来源行核查缺测、冲突键及异常的去向，查看 `canonical.sensitivity` 是否改变判断。报告纳入单位与 n、效应方向与量级、95% CI、假设与方法、统计量和适用的 df、p、多重比较、实际意义与局限。区分统计差异、达到阈值与因果解释。用题目语言直接回答。

检查器通过仅证明已实施的回读。必须核实请求与 `canonical.plan` 相符。字段缺失或类型不对可用 `field_map` 指向真实结果，见 [接口](references/output_contract.md)。必要时按原契约单独整理输出并重新核算。主表不明、量纲冲突、查询失败、样本退化或软件不可用，说明影响与恢复步骤，保留能交付的部分。不能补造数据、p 值或单位。

[安装与边界](README.md) · [方法与校验](references/statistical_methods.md) · [最小示例](examples/README.md)
