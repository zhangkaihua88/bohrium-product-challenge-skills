# 输入、输出与复核接口

## 运行布局

Harbor 下平台提供 `/input/case.json`、任务说明与原材料，安装目录为 `/skills/weekly-skill`。本地使用相同脚本并显式指定 `--case`、`--work`、`--output`，可选 `--input-root` 指定只读资料根，默认是 case 文件所在目录。工作和输出置于输入目录之外。文件定位使用原始资料根下的相对路径，路径区分大小写。

| 阶段 | 行为 | 落盘 |
| --- | --- | --- |
| `prepare` | 记录材料可读性和 SHA-256，按页抽取 PDF、为文本和结构化元数据建立定位索引，保存起始状态 | `work/inventory.json`、`work/indexed/`、`work/contract-review.json`、`output/result.json` |
| `assemble` | 审查 Agent 将工作草稿里的判断、证据及适配值交给脚本，脚本检查定位、降级、补齐适用维度并汇总 | `output/result.json`、`audit.json`、`assessment.tsv`、`review_queue.tsv` |
| `verify` | 从原材料重新提取引用文本并回读最终结果，检查引用、聚合和复核队列 | 标准输出的验证摘要。退出码 0 通过，1 有契约或核对问题，2 输入或运行失败 |
| `finish` | 一次执行 assemble 和 verify，保留编译草稿，修订后重复 | 同上。通过表示文件、证据及数值检查过程可复算，仍可能有合规弃权或待修项 |
| `compare --other 第二份audit.json` | 对照相同 case_id 下同一 paper_id、target 与 criterion_id 的两份独立评价 | `output/comparison.tsv` 含原判、证据位置和裁决栏。设计不同、缺行另列，匹配数与同级数单列 |

PDF 优先用 Poppler 的 `pdftotext -layout -enc UTF-8`。子进程受限时会尝试已经安装的 PyMuPDF 或 pypdf；复验沿用该记录的提取方法。普通文本、Markdown、CSV、TSV、JSON、JSONL、XML、HTML 和 YAML 可离线索引，JSON 缩进后重放行号，HTML 用可见文本定位。`inventory` 中的原始路径、SHA-256 和提取方法确定版本。单文件超过 64 MiB 时改为手工分段查看。页码从 PDF 第一页计 1，行号从该页或文本索引第一行计 1。视觉证据使用原始 PDF/图片位置和表号，通过复核队列追踪。

## 快速取证

使用 `prepare` 输出的 `first_sources` 或工作区 inventory.json 打开对应的 locator 文本。引用按该索引行号，空行也计数。示例 `L4`、`p0003 L0021-23 表1 模型B`、`2@p1L4 方案日期`。文件序号从 1 起指向本结果的 source_paths，缺省为第一个。前缀 `!` 表反证，`?` 表背景。如 `!2@L6 更正前`。系统自动提取短行原文再按源文件重新定位。每处限同页 8 行、8 至 600 字符。对稀疏表格需纳入表头和脚注定位，单行太长时改用原句对象。JSON 使用缩进后的索引行号。

`rows` 可写成按条目编号的字典。值为完整对象或 `[rating, rationale, evidence, gap, searched]`，后两项按需要填写；evidence 可用单个行号、多个行号列表或原句对象。弃权时无引文可填空列表，searched 仅在确实共用同一已查范围时可提到结果层。全文之外的附件、摘要和计划通过结果层 `source_roles` 逐文件声明，如 `{"plan.txt":"protocol","appendix.pdf":"supplement"}`。默认角色取正文，摘要及纯元数据访问时分别取 abstract 与 metadata。主体评价至少需正文或实质补充材料的支持，方案只能说明原计划。B3 有日期方案需含四位年份的引文并对照实际报告，时间是否早于分析由审查者核对。

见反证时同列支持和反向原文，使用完整行对象的 conflict 字段保留争议。未决例为 `{"status":"unresolved","issue":"同单位估计方向冲突"}`。能裁决时写 `{"status":"resolved","resolution":"具体版本日期、勘误或不同口径的依据"}`。单靠版本新旧或摘要偏好无法裁定。未决、缺少双方定位、声称材料未报告却给方向性判断时，程序降为 insufficient 并提示复核。若无可用全文，摘要独立的可见事实可以保留。

## 数值与结论

结果对象可含作者主张 claim、审查意见 interpretation、独立单位 independent_unit 和分析单位 analysis_unit。明确哪些推断成立、哪些不成立以及需要什么补证。保留原始单位和方向。切勿用入组、随访或描述表的 N 替代目标模型人数。

result_fact 中的数值 estimate、effect、effect_size、adjusted_estimate、ci95、interval、confidence_interval 从 E2 支持引文逐字核对；n_analyzed、analysis_n、target_model_n、adjusted_model_n 从 D2 核对。可用结果层 `"fact_links":{"batches":"D2#1","estimate":"E2#2"}` 锁到该行第几条证据。区间按原顺序同一引文核对，建议分别引用准确的行、列和单位。冲突未决、符号或数值不符时收回相应值并保留待核原填值，修订前为 partial。数值复现只证明字面值出现，不证明同名分母、方向、置信水平或列选择正确。小数逗号、跨页表头、换算及推导值请另列原值、单位和推导过程，人工复算。未知值主动填 null。

## 草稿字段

- `status` 为 `complete`、`partial`、`no_results` 或 `failed`。证据不足是一条判断状态，完整完成检查后仍可有合规弃权。全文缺失、无可评价论文、复核错误和契约缺项保留范围与状态。
- `scope` 记录问题、比较范围、已完成部分和适用界限。`candidates` 每项含 `paper_id`、题名、实见元数据、`source_paths`、`decision`、相关性依据及版本/缺项，必要时加排序键和原始顺序。`screening` 留逐篇决策和理由。`search_log` 留来源、查询/过滤、响应、时间范围、原始数量和去重结果。`reference_graph` 记录具体起点、方向、终点、来源与定位；`iteration_log` 记录前后集、策略及去重；`local_state` 放实际提供的导入状态、前后水位及未知项。`omissions`、`uncertainty`、`change_log` 保留遗留问题及修订。按实际案例填写要求的工作流。
- `assessments` 为结果级列表。每项用 `paper_id`、可选 `assessment_id`、明确的 `target`、`design`（按量表选取）、`design_basis`、主结果 `result_fact`、`access`（`full_text`、`partial_text`、`abstract_only`、`metadata_only`、`unavailable`）、`source_paths`、`scope_limit` 和 `rows`。按 case 原样保留 target_id 和必评标识，脚本检查 required_assessments、required_papers 以及可选的草稿 target_plan 列表，匹配 paper_id 及有指定时的 target_id 或 target。
- `rows` 每项给 `criterion_id`、`rating`、`rationale`、`evidence_state`、`evidence`，弃权和疑虑要写 `searched` 和 `gap`。`evidence_state` 为 `reported`、`partially_reported`、`unreported_in_supplied`、`access_limited` 或 `unclear`。存在冲突时给 `conflict` 对象，记录冲突和裁决 `resolution`，证据按支持或反向标记。
- B3 有方向的判断需要 `prespecification_basis`。`dated_target_plan` 要给实际有日期的计划原文（`role=protocol`）与目标结果正文定位；`documented_target_discrepancy` 要给原文明确显示该目标被选择性报告的描述，适用于有疑虑或高风险。其余情况记录注册或方案线索，并以 `insufficient` 说明待取得证据。
- 每个 `evidence` 对象使用 `path`、`role`（`full_text`、`supplement`、`protocol`、`abstract`、`metadata`、`graph`、`local_state`、`visual`）、`stance`（`supports`、`counter`、`context`）、`quote`、PDF `page`、可选 `line_start` 和 `line_end`，并在 `locator` 填可读章节、表号、行列或图文关系。`line_start` 单独出现时指一行，跨行给两端或仅给页，程序定位唯一原句。按实际来源角色填写，优先选短的连续原文。无效的支持或反向证据会阻止评级，附加背景会标记待复核。`possible_pages` 只作为下一轮核对提示。作者陈述与审查者推断分别写入 `quote` 与 `rationale`。

以 `case.json` 的原始 `output_contract` 为准。普通字段表、键列表和常见 JSON Schema 由脚本辅助检查。契约用别名时，在 `contract_values` 中按实际定义提供值或引用编译后的字段，例如 `{"quality_table":{"from_audit":"assessments"}}`。复杂形状、语义和额外文件需要 Agent 读原契约补齐。底层评价证据保留于 `audit.json`。未知的必填项用 `null` 及 `contract_issues` 明示，并继续补足可取得内容。确认 `case_id`、逐篇主结果及异常在最终文件中可读。

## 独立逐条复核

先从原始材料独立形成判断，再按 `assessment_id` 和 `criterion_id` 对照 `assessment.tsv`，打开原文锚点。`verify` 自动检查文本是否存在于所列位置、文件指纹、风险汇总和复核队列。复查者另外核对语义、版本、分母、表头和方向。用 `review_queue.tsv` 登记争议，保存原判、复核结果、裁决和依据。将修正写回草稿并重跑 `assemble` 和 `verify`。
