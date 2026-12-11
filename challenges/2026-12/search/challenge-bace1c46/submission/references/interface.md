# 输入、输出与复核接口

## 运行布局

Harbor 下平台提供 `/input/case.json`、任务说明与原材料，安装目录为 `/skills/weekly-skill`。本地使用相同脚本并显式指定 `--case`、`--work`、`--output`，可选 `--input-root` 指定只读资料根，默认是 case 文件所在目录。工作和输出置于输入目录之外。文件定位使用原始资料根下的相对路径，路径区分大小写。

| 阶段 | 行为 | 落盘 |
| --- | --- | --- |
| `prepare` | 记录材料可读性和 SHA-256，按页抽取 PDF，索引实际元数据和引用，保存起始状态 | `work/inventory.json`、`work/indexed/`、`work/catalog.json`、`work/contract-review.json`、`output/result.json` |
| `assemble` | 审查 Agent 将工作草稿里的判断、证据及适配值交给脚本，脚本检查定位、降级、补齐适用维度并汇总 | `output/result.json`、`audit.json`、`assessment.tsv`、`review_queue.tsv` |
| `verify` | 从原材料重新提取引用文本并回读最终结果，检查引用、聚合和复核队列 | 标准输出的验证摘要。退出码 0 通过，1 有契约或核对问题，2 输入或运行失败 |

PDF 优先用 Poppler 的 `pdftotext -layout -enc UTF-8`。子进程受限时会尝试已经安装的 PyMuPDF 或 pypdf；复验沿用该记录的提取方法。普通文本、Markdown、CSV、TSV、JSON、JSONL、XML、HTML 和 YAML 可离线索引，JSON 缩进后重放行号，HTML 用可见文本定位。`inventory` 中的原始路径、SHA-256 和提取方法确定版本。单文件超过 64 MiB 时改为手工分段查看。页码从 PDF 第一页计 1，行号从该页或文本索引第一行计 1。视觉证据使用原始 PDF/图片位置和表号，通过复核队列追踪。

## 草稿字段

- `status` 为 `complete`、`partial`、`no_results` 或 `failed`。证据不足是一条判断状态，完整完成检查后仍可有合规弃权。全文缺失、无可评价论文、复核错误和契约缺项保留范围与状态。
- `scope` 记录问题、比较范围、已完成部分和适用界限。`candidates` 每项含 `paper_id`、题名、实见元数据、`source_paths`、`decision`、相关性依据及版本/缺项，必要时加排序键和原始顺序。`screening` 留逐篇决策和理由。`search_log` 留来源、查询/过滤、响应、时间范围、原始数量和去重结果。`reference_graph` 记录具体起点、方向、终点、来源与定位；`iteration_log` 记录前后集、策略及去重；`local_state` 放实际提供的导入状态、前后水位及未知项。`omissions`、`uncertainty`、`change_log` 保留遗留问题及修订。按实际案例填写要求的工作流。
- `assessments` 为结果级列表。每项用 `paper_id`、可选 `assessment_id`、明确的 `target`、`design`（`rct`、`observational`、`computational`、`synthesis`、`other`）、`design_basis`、主结果 `result_fact`、`access`（`full_text`、`partial_text`、`abstract_only`、`metadata_only`、`unavailable`）、`source_paths`、`scope_limit` 和 `rows`。
- `target_plan` 为任务明确要求的目标列表，每项用 `paper_id` 和任务指定的 `target` 原文或 `target_id`。它与 case 的 `required_papers`、`required_assessments` 一同检查遗漏。一个明确的不可评价目标也应保留独立条目。
- 可用 `fact_checks` 将 `result_fact` 中的数值或数值数组绑定到原文证据，例如 `{"field":"/ci95","evidence":[{"path":"study.pdf","page":3,"role":"full_text","stance":"supports","quote":"95% CI (329, 955)","locator":"Table 2, target comparison"}]}`。数值按证据顺序重放。对于未匹配的值，主结果保留空值，审计保留原填值与待查证据。读者仍需核对表头、方向及分母的含义。
- `catalog.json` 保留可识别的 Crossref、Europe PMC、通用书目记录列表与本地导入快照。引用记录用 `from_doi`、`to_doi`、`direction`（`cites` 或 `cited_by`）和 `source_path`；已知准确位置可用 `source_ref: {"path":"crossref.json","pointer":"/message/reference/0"}`。本地状态用 `paper_id` 或 `doi`、`before`、`after`、`before_source`、`after_source`。单个快照含前后字段时用 `source_path`。合并后的候选变化可用 `before_ids`、`after_ids` 复算 `added_ids`、`removed_ids`。以上记录的结论范围限于实际供应的输入。
- `rows` 每项给 `criterion_id`、`rating`、`rationale`、`evidence_state`、`evidence`，弃权和疑虑要写 `searched` 和 `gap`。`evidence_state` 为 `reported`、`partially_reported`、`unreported_in_supplied`、`access_limited` 或 `unclear`。存在冲突时给 `conflict` 对象，记录冲突和裁决 `resolution`，证据按支持或反向标记。
- B3 有方向的判断需要 `prespecification_basis`。`dated_target_plan` 要给实际有日期的计划原文（`role=protocol`）与目标结果正文定位；`documented_target_discrepancy` 要给原文明确显示该目标被选择性报告的描述，适用于有疑虑或高风险。其余情况记录注册或方案线索，并以 `insufficient` 说明待取得证据。
- 每个 `evidence` 对象使用 `path`、`role`（`full_text`、`supplement`、`protocol`、`abstract`、`metadata`、`graph`、`local_state`、`visual`）、`stance`（`supports`、`counter`、`context`）、`quote`、PDF `page`、可选 `line_start` 和 `line_end`，并在 `locator` 填可读章节、表号、行列或图文关系。`line_start` 单独出现时指一行，跨行给两端或仅给页，程序定位唯一原句。按实际来源角色填写，优先选短的连续原文。无效的支持或反向证据会阻止评级，附加背景会标记待复核。`possible_pages` 只作为下一轮核对提示。作者陈述与审查者推断分别写入 `quote` 与 `rationale`。

以 case 的 `output_contract` 为准。字段表、键列表、常见 JSON Schema 及其本地引用由脚本辅助检查。改名字段在 `contract_values` 中引用已编译的字段，例如 `{"quality_table":{"from_audit":"assessments"}}`。严格模式下按契约裁去多余字段，完整证据仍在 `audit.json`。对复杂结构按原契约供值，另外生成明确要求的文件。修改主结果时更新草稿并重跑 `assemble`，`verify` 会发现最终 JSON 或表格被直接修改。契约无效的重跑如遇同一输入已有合格结果，会保留该交付，并把待修结果写入 `work/rejected-result.json`。

## 独立逐条复核

先从原始材料独立形成判断，再按 `assessment_id` 和 `criterion_id` 对照 `assessment.tsv`，打开原文锚点。`verify` 自动检查文本是否存在于所列位置、文件指纹、风险汇总和复核队列。复查者另外核对语义、版本、分母、表头和方向。用 `review_queue.tsv` 登记争议，保存原判、复核结果、裁决和依据。将修正写回草稿并重跑 `assemble` 和 `verify`。
