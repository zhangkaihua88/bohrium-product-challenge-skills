---
name: literature-data-standardization
description: Clean numeric data extracted from papers into a typed table with locale and unit conversion, source-aware duplicate decisions, per-row provenance, and a review queue. Use for literature extraction tables, 文献数据清洗, 字段映射, 复合单位换算, 重复抽取, or a case asking for auditable standardization.
---

# 文献数据清洗与标准化

从实际抽取表和论文来源定位出发，保留原值、相应规则及不能确认的记录。适合已有科研抽取行的数值型表。PDF 仅提供查证位置时，继续用原件确认歧义。只有 PDF 时，先在工作目录抽取并保留页、表、行列位置，再调用清洗程序。

## 执行

1. 在评测环境使用 `python3 /skills/weekly-skill/scripts/clean.py inspect --case /input/case.json`。同时读 `/input/task.md`（若实际文件在其他位置，跟随任务说明）、抽取数据、输入规则及原论文中相关行。优先核对案例 ID、输出字段和类型、数字区域规则、目标单位与精度、重复抽取身份以及条件列。仅用标签无法确定这些信息。
2. 输入列已经匹配默认字段时直接运行脚本。外部表用 `--input`，嵌套行用 `--pointer /inputs/rows`（以实际路径为准）。按 [运行与改规则](references/usage.md) 编写小型 profile，覆盖案例要求的字段别名、目标单位、已确认单位来源、区域规则和实体词表。宽表用 `wide` 展开。源文件保持完整。若必须整理为中间行，保留每条原始 ID、来源定位、原值、原单位和条件，对照原输入行数。
3. 先跑 `python3 /skills/weekly-skill/scripts/clean.py run --case /input/case.json --out /app/work/draft --draft`，并带上上一步所需参数。读草稿摘要、异常和有差异的原始行，优先核对同一来源内的重复提取、冲突、单位换算和缺值。换算过的值仍须区分样品、方法、实验条件、误差口径和来源语境。仅有同值、同名或同表时保持独立。补规则时记录依据并复跑。
4. 按原 `output_contract` 严格输出 `/app/output/result.json` 和案例要求的可编辑表格。常见顶层名自动识别。陌生或嵌套字段用 `--binding /app/work/binding.json` 明确对应；案例指定 CSV 路径时，从本次生成的文件按要求复制或导出。检查原始 `case_id`、每个要求的字段与文件、主结果数值和来源。移除 `--draft` 后向最终目录运行，并用同参数 `verify` 回读复算。若合同包含脚本无法验证的语义、格式或额外产物，按原题面补齐并逐项核验。
5. 尽早保存有证据支持的结果。材料缺失、字段或含义无法判断、处理失败分别说明。未知单位和缺失留空，区间、检测限和误差按原类型保存。无法确认的冲突留在 review 并说明具体接管位置。失败重跑先在工作目录检查，已核验结果的发布应晚于检查。

默认规则、公式和边界见 [规则参考](references/rules.md)，从输入到回读的示例见 [最小调用示例](references/example.md)。
