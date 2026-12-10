# 运行接口 v1.3.0

从 Skill 目录运行 `python3 scripts/federate.py --help`。`--input` 指向真实材料根目录，读入 UTF-8（可带 BOM），脚本使用 Python 3.10+ 标准库，仅处理本地材料。

## 自动发现、判断与投影

### prepare

`prepare --input ROOT --work WORKDIR [--case CASE] [--plan PLAN] [--brief]` 生成计划、全量台账、摘要及判断模板。可读契约下还会写 `result.preview.json`，包含机械投影和缺项。`--plan` 可以重放已补充步骤或字段的计划。`--brief` 打印精简结果，额外条目以 `additional_in_summary_json` 标出。`summary.json` 给出逐阶段计数、按实际返回顺序排列的条目 ID 和 DOI、逐种子路径、快照成员、关系原值及字段证据。`ledger.json` 保留逐条原始响应观察。

### discover

`discover --input ROOT --out PLAN [--report REPORT] [--case CASE]` 按内容识别 Crossref 作品列表/单篇明细、Europe PMC 检索结果/引用页、出版商 HTML、通用记录数组、JSONL/CSV/TSV、请求清单和前后快照。输出可直接交给 `run` 的 `plan.json`：

- `case_id` 取自 `case.json` 的 `case_id`/`id`/`task_id`，否则用输入目录名。
- 每个来源有唯一 `id`、`source`、`file`、`role`，并按需写 `adapter`、`pointer`、`request`、`request_evidence`、`snapshot`。
- `search` 表示实际检索回执，查询参数和位置从声明、清单或响应原字段提取。定位明细默认用 `metadata`。案例声明的 `queries`、`references`、`expand` 和 `imports` 在批次有效时优先。
- `case.json` 的 `sources`、嵌套的 `materials.responses` 等可用 `file` 或 `path` 声明文件、`id`、`source`、`role`、`adapter`、`pointer`、`request` 和 `state`。只有状态的超时或不可用来源也会进入缺口。
- 显式 `imports` 或 `local_membership` 声明的前后文件用来计算本地入库。命名为 `previous` 或 `current` 的书目批次也可比较，以识别结果为参考并用真实材料确认范围。
- 引用页从根 `request.source` 和 `request.id` 提取种子。普通保留的引用边可使用 `from` 和 `to`，也可使用 `citing_id` 和 `cited_id`，并可在 `reference_graph` 指定定位。
- 报告含 `batches`、`queries`、`graphs`、`expansions`、`imports`、`unclassified`、`warnings`；`warnings` 中的摘要不符、未知适配器或无效声明必须在交付说明中复核。

### judge

`judge --input ROOT --ledger LEDGER [--case CASE] --out TEMPLATE [--limit N]` 为每个出版条目生成紧凑判断行：`work`、`title`、`year`、`venue`、`sources`、`abstract_excerpt`、`suggested_evidence`、当前 `decision`/`reason`/`priority`。`suggested_evidence` 是取自实际题名字段的原句，可直接通过 `screen` 的引文核验。只填决定、理由和可选优先级；`unassessed` 与 `review` 都允许。

### assemble

`assemble --input ROOT --plan PLAN --ledger LEDGER [--case CASE] [--judgments FILE] [--override FILE] [--native FILE] --out OUTDIR [--work WORKDIR]` 生成并核对投影后的结果。先把 `OUTDIR` 指到工作目录，在通过契约与实际证据核对后把任务所需文件放进最终输出目录。

- 有 `--judgments` 时把判断并入计划并重放台账，写 `WORKDIR/ledger.final.json` 与 `WORKDIR/plan.final.json`；结果始终与最终台账一致。
- 把台账投影到 `output_contract`。字段按精确名、规范名和别名匹配（如 `records`/`papers`/`candidates`、`source_records`/`provenance`、`venue`/`journal`、`year`/`publication_year`）；递归处理对象、数组、`required`、`type`、`enum`、`const`、`items`、`additionalProperties`。
- 每个记录包含可回查的 `source_records`（occurrence、batch、source、file、locator）和 `field_sources`（逐字段状态、选值、原指针）。
- 无证据的必需事实标为缺项，具有阻塞缺项或契约错误时写 `result.draft.json`。重跑有误时原 `result.json` 仍可读取，`assemble-report.json` 记录此次失败与缺项。
- 输出检查包含结构、可解析原始证据和明确声明的文件。通过后写 `result.json`。`--native FILE` 可校验手工生成的原生 JSON。`--override FILE` 替换指定原生字段后重新检查。额外表格或报告由执行者按题面提供。
- 没有可读 `output_contract` 时写完整规范台账视图，保留全部证据，供执行者按原文契约再投影。

### finish

`finish --input ROOT --work WORKDIR --out OUTDIR [--case CASE] [--native RESULT]` 接受已按原题编写的 JSON。`RESULT` 默认是 `WORKDIR/result.native.json`。将输入、工作和交付物分别放在各自目录。命令使用工作目录的 `plan.json` 或重新发现来源，再重放以核对字段与出版条目的归属。

- 在契约里明确给出文件相对路径、表头及 JSON 行指针时，从检查的同一个原生结果生成缺失的 CSV 或 TSV。例如 `{"file":"catalog.csv","header":["doi","title"],"rows_from":"/records"}`。有效链接字段也包括 `result_pointer` 和 `values_from`。只通过题面文字指定的表格，由执行者按该要求编写。
- 预检原生结构、证据链接和声明的文件。复跑时可更新上次由脚本生成且指纹仍一致的表格，其他辅助文件按其实际内容核验。通过后写辅助文件，再写 `result.json`。失败草稿在工作目录，`finish-report.json` 记录校验范围、文件指纹和待复核约束。
- 有 `field_sources` 或 `field_provenance` 时，检查可识别的 DOI、PMID、PMCID、题名、期刊和发表年是否由同一出版条目的字段支撑。可解析的 `source_records` 也核对版次。研究结论及一般关系证据按任务原文复核。

## 响应选择与来源

`case_id` 采用案例标识。`sources` 为批次数组。每批用唯一 `id`、`source` 和相对输入根目录的 `file` 标识。`role` 取 `search` 或 `metadata`，默认 `metadata`。仅将实际主题查询的返回集合用作 `search`；只凭已知 DOI/PMID 获取的明细、引用列表中的文献元数据及出版商页面可作 `metadata`。同一来源的批次使用一致的库名。已知库名归一为 `crossref`、`europe_pmc`、`publisher`，命名出版商可通过 `adapter: "publisher"` 使用同一映射。

- JSON 使用 `pointer` 指向数组或一个对象，如 `/responses/0/records`。使用 RFC 6901，`~0` 代表 `~`，`~1` 代表 `/`。Crossref `message.items`、Crossref DOI 明细 `message`、Europe PMC `resultList.result` 自动识别。其他文件显式选择，根对象用 `""`。CSV/TSV 保留记录末尾的物理行号，JSONL 保留行号，HTML 保留 meta 元素行号。`format` 可显式指定。
- `request` 保留实际参数和检索式，`request_evidence` 记录原始出处，`snapshot` 可记录组织方的采集标签或时间。脚本同时独立保留响应中实际存在的查询、`hitCount`、总条数及游标。`observed_empty` 表示确实读到所选的空响应；没有响应文件时用 `not_provided`、`not_run`、`rate_limited`、`permission_denied`、`timeout`、`unavailable` 或 `error`，附 `reason`。局部响应可标 `partial`。总命中数和本次读取页的行数均按原口径列出。
- `fields` 为可选映射。如 `{"title":"/Title","doi":["/DOI","/doi"],"year":"/Publication Year"}`。列表表示有序备选。标准字段可见下表。自带标识 `record_id`、`doc_id`、`paper_id`、`work_id`、`uid`、`id` 会用于回溯；`PMID:1234`、`MED:1234` 和 DOI 链接可作引用端点。以多种标识查到不同条目时须报告歧义。

| 字段 | Crossref | Europe PMC | 出版商 |
| --- | --- | --- | --- |
| DOI、来源标识 | `DOI`，通用 PMID/PMCID 列 | `doi`、`pmid`、`pmcid`；`source + id` 为库内标识 | `citation_doi` 或保存的 DOI 字段 |
| 题名、作者 | `title[0]`、`author` 中的给定名和姓 | `title`、`authorList.author` 或 `authorString` | `citation_title`、多项 `citation_author` |
| 期刊 | `container-title[0]` 和简写 | `journalInfo.journal.title` 或 `journalTitle`，保留缩写 | `citation_journal_title` |
| 发表时间 | `published`、`published-online`、`published-print`、`issued`、`posted` | `pubYear`、`firstPublicationDate`、可见的电子版及印刷版日期 | `citation_publication_date` 等已发布字段 |
| 类型、摘要、页码 | `type`、去标签的 `abstract`、`page` | `pubTypeList`、`abstractText`、`pageInfo` | `citation_article_type`、`citation_abstract`、`citation_firstpage` 和 `citation_lastpage` |
| 状态与辅助信息 | `relation`、`update-to`、`is-referenced-by-count`、`indexed` | `isOpenAccess`、`fullTextUrlList`、`citedByCount`、`firstIndexDate` | 实际提供的出版状态与地址 |

`occurrences` 按批次和序号定位。字段观察保留指针、原始值和归一值，状态包括 `present`、`empty`、`unknown` 和 `invalid`；无该字段时为 `missing`。年份忽略入库与索引时间；跨源引文数和索引日保留源内口径。默认题名、期刊和出版信息优先用出版商，其次 Crossref 和 Europe PMC；DOI 优先 Crossref，PMID 优先 Europe PMC；摘要优先出版商和 Europe PMC。用 `field_priority` 按字段或 `"*"` 覆盖，库名按优先顺序列出。来源优先级相同时，实际检索记录先于补证，差异保留在观察值和选值证据中。

去重先用规范化 DOI，再联合检查相连的 PMID、PMCID 和 Europe PMC 库内标识；每次检查整个候选簇的标识符及明确版本类型。无矛盾的跨源条目可以用唯一的规范化长标题、首作者姓及年份组合归并，可通过 `allow_title_match: false` 只采用标识符。标题近似并且首作者姓相同、年份接近的条目进入待审；标识符争议亦保留证据。DOI 统一前缀、大小写与百分号编码，保留合法尾缀。多个出版版本通过原关系或人工证据关联。

## 查询、引用和入库

`queries` 的元素有 `id`、`mode` 和非空 `batches`。使用以下两种方式记录实际执行。

- `captured` 重放 `role: "search"` 的实存批次。`source_stats` 保留本阶段各库的记录行数、出版条目 ID、报告总量和可用状态。同库同检索参数的分页响应共用一个总量，报告值相冲突时保留观察值并置标量总量为 `null`。每批原请求、分页提示和来源位置留在台账。不同查询的总量各自保留。 [Crossref REST](https://www.crossref.org/documentation/retrieve-metadata/rest-api/) · [Europe PMC REST](https://dev.europepmc.org/RestfulWebService)
- `local` 重放给定批次上的本地谓词。默认字段 `title`、`abstract`，也支持 `venue`、`type`。`all: [["词 A", "同义词 A"], ["词 B"]]` 表示组间 AND、组内 OR；`exclude` 为排除词的 OR；`from_year`、`to_year` 为包含端点的出版年份。按规范化词或短语匹配。默认逐来源记录判定，`match_unit: "edition"` 可在同一已解析条目、限定批次内组合不同字段的观察。`types` 指定归一后确切的类型标签。字段缺失导致无法判定时保留 `unknown`。`compare_to` 返回两轮实际命中差、顺序及语料与条件的变化。

`references` 选择实际边列表，用 `id/file/pointer` 标识来源。`from`、`to`、`relation` 默认取 `/from`、`/to`、`/relation`。`from` 和 `to` 可用标识字典，如 `{"source":"/source","id":"/id"}`。若抓取的是固定种子的 Europe PMC references 响应，可将来源根的 `/request/id` 和 `/request/source` 放在 `context` 中，用 `from_context` 指定端点。缺省的边类型视为所声明引用列表中的 `cites`。`cited by` 会翻转方向；`reverse` 可依据案例显式指定。每条边保存原始方向字段、指针和未解析端点。

`expand` 元素使用 `id/seeds`，`direction` 取 `backward`（查种子引用的文献）、`forward`（查引用种子的文献）或 `both`。默认深度 1，`graphs` 可限定边来源。`paths_by_seed` 保留每个种子、每个方向的最短路径及深度内未知边界。`paths_by_direction` 给出合并视图。每一步保留原始边位置。`compare_to_query` 可对照同一次运行的主题查询。

`imports` 元素有 `id/previous/current`。每边可选实际 `batches`，或以 `file/pointer/field` 指定真实成员列表（`field` 指向标识，原始条目就是标识时省略）。记录前后共有、两侧独有的已解析成员，以及两侧实际出现的相同未解析原始 ID。`observed_entries` 保留快照原顺序和来源定位。字段变化按两边各自的观察值计算，单边填充记作可用性差异。缺少本地状态时标明比较范围不足。

## 筛选与交付

可选的 `screening` 记录人工或 Agent 作出的案例相关性判断。每项填写 `work`（台账 ID 或可唯一解析的来源标识）、`decision`（`include`、`exclude`、`review`）、`reason`，以及 `evidence`，形如 `[{"occurrence":"cr:1","field":"abstract","quote":"原始字段中的原句"}]`。脚本验证证据属于同一出版记录且引文出现在实际字段，语义判定由执行者对照任务完成。可填从 1 开始的 `priority`，并列项以稳定 ID 顺序列示，案例有其他并列规则则在原生输出执行。原文证据在原生结果内给出实际文件及段落、页码或行号。

台账是工作中间件。按 `output_contract` 保持原生字段、类型、标签和顺序。`check --case CASE --result FILE --evidence-root ROOT` 核对结构、可识别的原始文件指针或行号和引用片段。可核验的文件声明检查存在性、表头、行数与明确指定的 JSON 行映射，例如 `{"file":"catalog.csv","header":["doi","title"],"rows_from":"/records"}`。题面文字要求、引用与研究结论的相关性以及未识别的约束由执行者复核。依据 [PRISMA-S](https://pmc.ncbi.nlm.nih.gov/articles/PMC7839230/) 保留检索式、范围和去重口径，并按 [Crossref 版本说明](https://www.crossref.org/documentation/principles-practices/best-practices/versioning/) 核对更新方向。
