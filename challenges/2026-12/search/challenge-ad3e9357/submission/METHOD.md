# 运行与字段说明

版本 1.1.2。Python 3.10+。JSON 使用 UTF-8。核心检索使用标准库在授权的有限语料上运行。准备实际的 case.json 与案例授权材料。以下最小调用使用虚构示例。

## 本地最小调用

在 Skill 根目录运行以下命令，输出到独立工作目录。Windows 可用 python 替换 python3。

    python3 -B patent.py plan --case example.case.json --material-root .
    python3 -B patent.py run --case example.case.json --material-root . --catalog example.catalog.json --out ../example-output
    python3 -B patent.py check --case example.case.json --result ../example-output/result.json

示意输出（虚构接口示例）中的 case_id 为 example-only，编号查询的 hits 记录文献 ID 和匹配角色，主题查询含 patent_hits、literature_hits 和排除记录，legal_status.current 为 unknown。evidence-ledger.json 是供复核的全量台账。

run 可用 --records 或 --catalog，也可读取 case.json 中指向授权根目录内的 catalogue 或 records。采用原案例的查询与 as_of。目录记录可进一步收窄案例的登记许可。--early-result 将有实质进展的草稿写到交付路径，保留已有的合格成品。完整台账及工作稿一直写在 --out。

改名契约可传 --bindings 指定输出字段到台账 JSON Pointer 的映射。示例将候选结果和证据绑定到不同字段。

    {"candidates":"/queries/0/hits","evidence":"/sources"}

--add 可在映射前加入实际核实的材料，例如权项比较表。finalize 从同一案例草稿补入实际核对的字段，校验后原子保存。check 验证结构与案例身份，还需回读正文和证据判断完整性。原生 JSON Schema 的本地引用、分支和格式约束可由本机 jsonschema 4.x 处理。缺少可选验证器时用运行环境的校验器复核。远程引用要先由材料发布方提供本地定义。

## 原件检查

从实际案例取得授权来源清单。清单为 sources 数组或含 sources 的对象，path 相对 --material-root。只对 green 且 available 的来源读取本地文件。

    python3 -B patent.py scan --sources sources.json --material-root ./input --out ./work/scan --ocr

用 --source 只检查指定来源。scan.json 列出候选权项页，按 inspection 打开对应 source-NNN.json 看所选页、OCR、定位和原件哈希。默认优先取封面和最后五张物理页，对薄文字页可用 --ocr 回补。--tail 可按材料布局调整。PDF 采用 Poppler 或 PyMuPDF。Linux 和 Windows 的可选 OCR 均使用 PATH 中的 Tesseract，需有 eng 语言包，可用 tesseract --list-langs 核对。缺少 Tesseract 时，报告 local_ocr_unavailable 并保留已有文本和来源状态。遇到分页、识别空白或双栏乱序，用运行环境查看原页，保留等候核对的项。候选页或 OCR 行仅用于定位，页数以原件为准。原始页的身份、印刷栏位、权项起止和内容由回读确认。

可在 run 中用 --scan-report ./work/scan/scan.json 补入检查报告上的封面观察。原件版本、SHA-256 和权限必须吻合。已有元数据保留并记录异文。观察带物理页、提取行和采集方式。逐件 first_claim_review 提供权项 1 起始和相邻物理页的短段落线索。决定性字段须回读影印页。检查报告只在许可允许的工作空间留存。

对 OCR 文本来源在 run 中用 --ocr-source SOURCE_ID，可重复指定。保留混页与无可靠边界的区段。文本定位采用从 1 开始的 LF 原文行号和从 0 开始的半开字符区间，BOM 和换行按 UTF-8 文本方式解码。物理页需回原件核验。

## Catalogue 字段

| 层级 | 字段与口径 |
| --- | --- |
| 顶层 | case_id 对应输入。sources、patents、literature、queries 为数组。as_of 是状态核验所问的日期，运行日期另记。默认无现行官方登记授权。 |
| sources | id 唯一。tier 为 green、yellow、red。kind 可为 official_document、provided_record、official_register、publisher 或 ocr。可填 name、version、retrieved_on、terms、retention。对授权材料提供相对 --material-root 的 path 或可复核 url。source_document_id 是回读确认的单件专利公布号，含辖区和种类码。state 可记录 rate_limited、auth_failed、missing。yellow 只填许可可展示的定位，red 只填非敏感来源标识和类别。 |
| patents | record_id、source_id、locator。document_number 为某版公开文献上的完整国别、号与种类码。title、applicant、classifications、abstract_summary 可空。application_number 配 application_locator（可另指定 application_source_id）。filing_date 和 document_date 分开。文献阶段从国别和种类码判断，少见种类按原始来源核验。 |
| patents.priorities | 每项带 number、date、locator，可另带 source_id。来源完整且实读时才置 priority_set_complete_in_source=true。只按号码边连接，优先权日期冲突保留。 |
| patents.related_applications | 每项带 application_number、relation、locator，可另带 source_id。relation 支持 pct_national_stage_of、continuation_of、division_of、continuation_in_part_of。 |
| patents.claims | 每项带 document_id、number、locator、summary，可另带 source_id 和 depends_on。basis 用 visual_verified 或 provided_claim_section。视觉证据要求原件来源版本一致，locator.page 和可选的 end_page 在实际物理页数内。附定位栏、权项号和跨页关系。OCR 归属待核的数据放在观察表。 |
| patents.status_observations | 可选的验证入口。按指定日期核验状态，需要案例授权、同辖区同版本、verified_current=true 的官方快照、生效日与定位。有日期的历史快照用 state_as_of 单独声明快照所覆盖的日期，用 observed_on 记录观察日期。普通授权公布件保留历史事件，当前状态依授权证据报告。 |
| literature | record_id、source_id、locator、title、doi、year、version、abstract_summary。比较采用实际实验或方法定位，清点时保留 DOI 或持久链接。 |
| queries | id、mode。number 用 value、可选 jurisdiction 与 role（auto、document、publication、grant、application、priority）。document 包含公开文献各版本，publication 限申请公开或国际公开，grant 限授权文献。topic 用 concepts 或独立的 patent_concepts、literature_concepts。各概念组有 id、terms、可选 required，默认 true。classification_prefixes 是专利排序补充。 |

黄色来源只有许可允许公开的文献号和落点同时存在时，才可在清单记录 public_document_id 和 url。完整规范编号查询会单列这些定位候选。覆盖输出额外保留原清单计数和阻断数，按记录解释材料、授权、冲突或定位缺口。

patent_filters 支持 jurisdictions、applicants、document_date_from、document_date_through、required_classification_prefixes。按著录申请人完整值或列出的单个申请人核对。literature_filters 支持 year_from、year_through。下限和上限均包含端点。给定筛选项缺元数据时输出对应的排除原因。与概念无关的缺字段不会自行生成筛选条件。引证等来源特有查询按实际关系与原证据补查。

locator 可为原始结构化记录定位或结构化对象。优先使用文件内能直接核对的位置，例如 CSV 列、JSON Pointer、PDF 页和印刷栏、论文页和图表。source_id 可追至来源版本、查询日期及可用的原始文件哈希。用小型摘要表达含义，访问、展示和留存按输入约定。无原始本地文件的数据源保留实际 URL、版本与查询记录。源网址、文献发布日期和查询日期分别记录。

## 检索方法与限制

- 编号采用有类型的标准化和有限候选匹配。保留 kind、PCT 身份、原串、原始证据和日期角色。缺国家/种类码、同号冲突或 OCR 疑字使用实际候选并记录待核。某国号码或校验格式不明确时保留来源原值。
- 主题按概念组匹配。必要概念全部命中才入选，组内取最高字段证据分。各项分数为视觉核对权项 6、标题 4、给定权项文本 3、摘要 2、分类号前缀加 1。同文本重复扩词不反复加分。专利和论文各自排序，保留未入选及各组命中理由。该分数用于透明筛选，技术等价、可实施性及权利范围需回读材料后评价。
- 论文比较表保留有来源定位的摘要或方法说明，以及该论文在不同检索中的纳排依据。案例要求实验条件、结果或原文比较时继续回读相应章节，补充事实与边界。
- 族关系输出保留每条边及双端证据。同一申请、授权页中先前公布、PCT 关系与共享优先权各有证据类型。连通组可用于在有限语料里定位相邻记录。claim_review_pairs 保留具备同申请证据的两版权项定位。对齐前先比较各自核实的独立权项，再写共同、增删、收窄的要素及不确定性。官方简单族和扩展族需要相应登记口径。
- PDF 文本页索引和 OCR 片段索引只给复核候选。能定位归属后再记录源版、页和权项。影印 OCR 识别结果、跨页、双栏、附图、页码映射、文件无文字层需要人工或视觉复核。Python 包可选 PyMuPDF，优先使用环境自带的 pdftotext。
- 空结果、材料缺失、权限不足、冲突和查询失败有不同原因。给出可用部分、尚未确认的字段以及允许范围内的人工复核路径。重跑需使用同一范围、原始文件 SHA-256 和查询条件。

字段口径参考 [USPTO 种类码](https://www.uspto.gov/patents/search/authority-files/uspto-kind-codes) 和 [USPTO 公开编号结构](https://www.uspto.gov/patents/apply/applying-online/publication-number)。

申请号规则依据 [USPTO 申请号格式](https://www.uspto.gov/patents/apply/filing-online/info-application-number) 和 [EPO 申请号与校验位](https://www.epo.org/en/legal/guidelines-epc/2026/a_ii_1_7.html)。

族与状态口径参考 [EPO 简单族](https://www.epo.org/en/searching-for-patents/helpful-resources/first-time-here/patent-families/docdb)、[EPO 扩展族](https://www.epo.org/en/searching-for-patents/helpful-resources/first-time-here/patent-families/inpadoc) 和 [EPO 法律事件说明](https://www.epo.org/en/searching-for-patents/helpful-resources/patent-knowledge-news/legal-information-legal-event-legal)。
