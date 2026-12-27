# 输入、输出与复核接口

## 运行布局

Harbor 下平台提供 `/input/case.json`、任务说明与原材料，安装目录为 `/skills/weekly-skill`。本地使用相同脚本并显式指定 `--case`、`--work`、`--output`，可选 `--input-root` 指定只读资料根，默认是 case 文件所在目录。工作和输出置于输入目录之外。文件定位使用原始资料根下的相对路径，路径区分大小写。

| 阶段 | 行为 | 落盘 |
| --- | --- | --- |
| `prepare` | 记录材料可读性和 SHA-256，按页抽取 PDF、为文本和结构化元数据建立定位索引，保存起始状态 | `work/inventory.json`、`work/indexed/`、`work/contract-review.json`、`output/result.json` |
| `assemble` | 审查 Agent 将工作草稿里的判断、证据及适配值交给脚本，脚本检查定位、降级、补齐适用维度并汇总 | `output/result.json`、`audit.json`、`assessment.tsv`、`review_queue.tsv` |
| `verify` | 从原材料重新提取引用文本并回读最终结果，检查引用、聚合和复核队列 | 标准输出的验证摘要。退出码 0 通过，1 有契约或核对问题，2 输入或运行失败 |

PDF 优先用 Poppler 的 `pdftotext -layout -enc UTF-8`。子进程受限时会尝试已经安装的 PyMuPDF 或 pypdf；复验沿用该记录的提取方法。普通文本、Markdown、CSV、TSV、JSON、JSONL、XML、HTML 和 YAML 可离线索引，JSON 缩进后重放行号，HTML 用可见文本定位。`inventory` 中的原始路径、SHA-256 和提取方法确定版本。单文件超过 64 MiB 时改为手工分段查看。页码从 PDF 第一页计 1，行号从该页或文本索引第一行计 1。视觉证据使用原始 PDF/图片位置和表号，通过复核队列追踪。

## 草稿字段

可以直接 `assemble --check` 同时编译和复验。首次用单份全文时，rows 支持按 criterion_id 编号的对象，证据可用完整对象或 8 字符以上、唯一的原文短句。PDF 证据对象必须标物理页，表格还需 locator 说明表号、行列与单位。默认 stance 为 supports。单一来源默认填入 path，若同一份全文包含摘要、计划、引用或补充材料等不同角色，请显式填写对应 role。摘要仅为 context。多文件均用完整证据对象。

顶层可直接填写 output_contract 声明的额外字段。appraisals、quality_assessments、quality_appraisals 如为结果列表会自动使用编译后的 assessments，结果文件按契约名称保存一次。其他结构使用 contract_values 映射；如 case 要求指定量表、逐项扁平表、分数或额外文件，按原定义直接生成并核对，不能仅提交内部格式。verify 检查契约和映射列表与审计是否一致，无法判断任意自定义字段语义。

每项结果可加入 claim、interpretation 和 target_id，分别保留作者主张、可支持结论和原始标识。设计另可用 protocol 与 report，见量表的独立八项。前者默认 role 为 protocol，后者默认 full_text。主动标注计划人数 planned_n，技术验证值使用有单位的具体字段。仅有协议证据、方案本身或相应条目有未决冲突时，会撤下 n_analyzed、n_enrolled、analysis_n 或 estimate、effect、ci95、effect_size 等表示已观察结果的字段并保留待核数值。其他数字和口径由审阅者检查。原文同时给计划与观察结果时分开取证。B3 的 dated_target_plan 要包含可见年份及实际报告，年份先后和分析匹配需读者确认。

- `status` 为 `complete`、`partial`、`no_results` 或 `failed`。证据不足是一条判断状态，完整完成检查后仍可有合规弃权。全文缺失、无可评价论文、复核错误和契约缺项保留范围与状态。
- `scope` 记录问题、比较范围、已完成部分和适用界限。`candidates` 每项含 `paper_id`、题名、实见元数据、`source_paths`、`decision`、相关性依据及版本/缺项，必要时加排序键和原始顺序。`screening` 留逐篇决策和理由。`search_log` 留来源、查询/过滤、响应、时间范围、原始数量和去重结果。`reference_graph` 记录具体起点、方向、终点、来源与定位；`iteration_log` 记录前后集、策略及去重；`local_state` 放实际提供的导入状态、前后水位及未知项。`omissions`、`uncertainty`、`change_log` 保留遗留问题及修订。按实际案例填写要求的工作流。
- `assessments` 为结果级列表。每项用 `paper_id`、可选 `assessment_id`、明确的 `target`、`design`（`rct`、`observational`、`computational`、`synthesis`、`protocol`、`report`、`other`）、`design_basis`、主结果 `result_fact`、`access`（`full_text`、`partial_text`、`abstract_only`、`metadata_only`、`unavailable`）、`source_paths`、`scope_limit` 和 `rows`。
- `rows` 每项给 `criterion_id`、`rating`、`rationale`、`evidence_state`、`evidence`，弃权和疑虑要写 `searched` 和 `gap`。`evidence_state` 为 `reported`、`partially_reported`、`unreported_in_supplied`、`access_limited` 或 `unclear`。存在冲突时给 `conflict` 对象，记录冲突和裁决 `resolution`，证据按支持或反向标记。
- B3 有方向的判断需要 `prespecification_basis`。`dated_target_plan` 要给实际有日期的计划原文（`role=protocol`）与目标结果正文定位；`documented_target_discrepancy` 要给原文明确显示该目标被选择性报告的描述，适用于有疑虑或高风险。其余情况记录注册或方案线索，并以 `insufficient` 说明待取得证据。
- 每个 `evidence` 对象使用 `path`、`role`（`full_text`、`supplement`、`protocol`、`abstract`、`metadata`、`graph`、`local_state`、`visual`）、`stance`（`supports`、`counter`、`context`）、`quote`、PDF `page`、可选 `line_start` 和 `line_end`，并在 `locator` 填可读章节、表号、行列或图文关系。`line_start` 单独出现时指一行，跨行给两端或仅给页，程序定位唯一原句。按实际来源角色填写，优先选短的连续原文。无效的支持或反向证据会阻止评级，附加背景会标记待复核。`possible_pages` 只作为下一轮核对提示。作者陈述与审查者推断分别写入 `quote` 与 `rationale`。

以 `case.json` 的原始 `output_contract` 为准。普通字段表、键列表和常见 JSON Schema 由脚本辅助检查。契约用别名时，在 `contract_values` 中按实际定义提供值或引用编译后的字段，例如 `{"quality_table":{"from_audit":"assessments"}}`。复杂形状、语义和额外文件需要 Agent 读原契约补齐。底层评价证据保留于 `audit.json`。未知的必填项用 `null` 及 `contract_issues` 明示，并继续补足可取得内容。确认 `case_id`、逐篇主结果及异常在最终文件中可读。

## 独立逐条复核

先从原始材料独立形成判断，再按 `assessment_id` 和 `criterion_id` 对照 `assessment.tsv`，打开原文锚点。`verify` 自动检查文本是否存在于所列位置、文件指纹、风险汇总和复核队列。复查者另外核对语义、版本、分母、表头和方向。用 `review_queue.tsv` 登记争议，保存原判、复核结果、裁决和依据。将修正写回草稿并重跑 `assemble` 和 `verify`。
