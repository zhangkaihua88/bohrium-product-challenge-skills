# 清单接口

`python3 -B scripts/coverage.py` 使用 Python 3.10+ 标准库。清单为 `coverage-audit/v1` UTF-8 JSON，资料路径相对 `--root`，路径坐标相对输入根目录。案例自己的输出字段以该案 `output_contract` 为准。 [最小清单](../examples/manifest.json)

## 参考和来源

| 键 | 用法 |
| --- | --- |
| `case_id`, `scope` | 保留原始案例 ID。`scope.question` 写研究问题，可另外记录纳排规则、日期、库、授权和范围的证据位置。 |
| `reference` | 填 `version`、`basis`、`locator`、`description`、`pages`。`basis` 是 `provided`、`review`、`guideline`、`expert`、`prior_protocol` 或 `other_independent`。明确参考独立来源及纳入理由。 |
| `reference.default_eligibility` | 默认为 `pending`。`include` 只适用于已经给定的合资格集合，配合 `default_reason`。行可用 `eligibility` 和 `reason` 覆盖。`exclude` 须有逐条理由。 |
| `sources[]` | `id`、`locator`、`pages`、`scope`。可另填 `captured_at`、`endpoint`、`status` 和 `detail`。`complete: true` 需有证据证明是完整的指定本地集合，声明空集合另需 `closed_empty: true`。 |
| `graph` | `pages` 每条边有 `citing`、`cited` 和可选 `locator`，方向是引用者到被引者。也可用 `crossref_sources` 提取原始响应里的 DOI 引用。图完整性来自 `complete` 和 `locator`。 |

一页可写 `{"path":"responses/search.json","at":"/resultList/result"}` 或 `{"rows":[...],"locator":"review.pdf#page=6,table=2"}`。只有实际读过的材料才能形成行；逐条原始坐标放 `locator`。支持 JSON（含单条 Crossref `/message`）、CSV、TSV、JSONL。嵌套行或不同表头用 `fields`，例如 `{"doi":"/identifiers/DOI","title":"/article/title"}`。显式单对象使用 `"singleton": true`。表格输出中的 `#record` 从第一条数据行开始计数。`record_id`、`doi`、`pmid`、`pmcid`、`arxiv`、`title`、`first_author` 或 `authors`、`year`、`abstract`、`keywords`、`venue`、`url`、`publication_status`、`access` 均为可映射键。受控工作空间 ID 可用 `identifiers`，例如 `{"local.case":"work-12"}`，引用中写 `local.case:work-12`。路径和版本不随检索结果变化。

## 查询和补检

每条 `runs[]` 填 `id`、`phase`（`baseline` 或 `supplement`）、`source`、`mode`、可复核的 `query`。用 `locator` 定位查询记录。人工确定的执行状态用 `status`，取 `ok`、`missing`、`partial`、`failed`、`timeout`、`permission_denied`。

| `mode` | 参数与证据 |
| --- | --- |
| `retained` | `pages` 指向实际查询的响应，可附 `fields`、`from`、`to` 等已知约束。结果已由来源返回，只有可证实整个约定返回范围已留存时才设 `complete: true`。若需要全查询分页，填 `completion_boundary: "all_results"` 和已知的 `page` 编号。台账保存可读的原响应计数。有响应体的空数组与没有响应文件分别处理。 |
| `filter` | 在指定本地源上运行。`fields` 可选 `title`、`abstract`、`keywords`、`venue`、`authors`。`all` 是 AND 连接的概念组，每组内 OR，比如 `[["heat pump","thermal pump"],["defrost"]]`。`none` 为短语排除。保留精确术语和可验证字段。全表盘点须明确设置 `match_all: true`。 |
| `lookup` | `keys` 如 `doi:10.0000/example`、`pmid:123` 或 `rec:local-1`，也可用 `titles` 进行标准化后的标题完全匹配。非目标条目在该查询的单元格记为 `out_of_scope`。 |
| `citations` | `direction` 为 `backward` 或 `forward`。`seeds` 为带命名空间的 ID 数组，或 `"baseline_hits"`，以后者使用实际基线命中的记录标识。也可用 `parent_new_hits`，仅由父轮实际新增工作的返回行产生种子。遍历一跳，未定位的端点列入图台账。 |

日期 `from`、`to` 含边界，允许年、月、日。`date_field` 选 `published`、`online`、`print`、`indexed`、`imported`。局部字段缺失和跨越边界的日期精度进入复核。局部 `limit` 按输入先后保留前 N 行，并记录已知被截断的匹配。它不同于远端接口分页完整性。

`budget.supplement_queries` 是补检执行上限，每个实际补检尝试消耗一个单位，失败也计入。`freeze` 和 `run` 可用 `--case` 绑定原案例，识别其显式 `supplement_queries`、`supplement_query_budget` 和 `total_queries`。其他形式由调用者对照原任务。用 `run --baseline-only` 保存初检检查点以设计补检，无须重新冻结参考。为计划指定 `parent`、`repairs`（见方法中的类别）和可选 `target_refs`。允许依赖已执行的补检。为案例强制执行的步骤填 `required: true`。`--policy targeted` 优先执行必需步骤及其前置任务，再按边界内可达的未确认工作数、受上限约束的可能触达数排序，同分按清单顺序。`--policy declared` 依声明顺序执行可用步骤，用于同预算对照。两种模式共享初检、参考和查询执行器。声明模式只用显式计划。注意记录每个模式实际用量。

`observations` 可提供来自原始任务、索引记录或查询记录的归因笔记，须有 `ref_id`、`run_id`、`code`、`reason`、`locator`。这类证据显示为 `source_note`。`adjudications` 使用 `ref_id`、候选精确 `location`、`decision`（`accept` 或 `reject`）、`reason` 和 `evidence` 数组。证据须包含两侧已经记录的坐标。实质判定由复核者负责。`screening` 使用候选 `location`、`decision`（`include`、`exclude` 或 `review`）、`reason`、`evidence`，可以另记质量维度和人工裁决。

## 显式授权的本地补检

仅在可探索本地变体时填写 `local_repair`。必需的 `parents` 是初检过滤器 ID 数组。允许的额外字段放在 `allow_fields` 数组，出版日期的可选外边界是 `earliest_published` 和 `latest_published`。可选 `max_limit` 是已有上限可扩到的最大本地行数。未授权的条件保持原值。脚本从已观察阻碍生成单项和联合方案，实际选择后按次扣额度。若原案只允许固定查询菜单，直接声明菜单即可。既有真实执行历史要按时序放在计划前部并标必需。一次请求对应一个查询单位的规则下，分开记录重试和另收费页。

`retained` 可附 `diagnostic_filter`，格式同本地字段和条件。用它检查已知集元数据产生的假设单独记为 `reference_metadata_only`，不能独立触发补检。对留存响应缺页、资料复用、错误映射、导入时点和版本分歧分别记账。

## 复核产物

- `reference-lock.json` 保存参考版本、原始记录与去重簇、输入哈希及成员证据。首次可以在 `run` 上使用 `--freeze-to`，已存在的锁将复用并校验。冻结后可增补查询，若参考发生变化则需要新版本并重跑两组。
- `summary.json` 保存初检与最终状态分组、逐源独有与共享贡献、新增命中的双侧坐标、原漏检与未观测区分、零收益查询和残余检查建议。
- `audit.json` 保存候选排序、逐记录来源、逐查询字段和完整性、逐参考命中、漏检证据、每轮新增、停止理由和未完成项。
- `match-matrix.csv` 便于回查，`report.md` 提供摘要。用 `check --root ... --manifest ... --lock ...` 读取证据、复算台账并重跑。再加 `--case ... --result ...` 检查常见契约字段和类型。`manual_review` 表示有待核对的契约约束。`audit_status` 保留材料和运行的实际完成状态。
