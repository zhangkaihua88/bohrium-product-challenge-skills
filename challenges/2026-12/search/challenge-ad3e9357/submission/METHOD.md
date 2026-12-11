# 运行与字段说明

版本 1.0.0。Python 3.10+。JSON 使用 UTF-8。核心流程在本地有限语料上运行。准备案例已授权的原始材料、接收方的 case.json 和对应的 catalogue。该目录同时包含完全虚构的最小接口示例。

## 本地最小调用

在 Skill 根目录运行以下命令，输出到独立工作目录。Windows 可用 python 替换 python3。

    python3 -B patent.py plan --case example.case.json --material-root .
    python3 -B patent.py run --case example.case.json --material-root . --catalog example.catalog.json --out ../example-output
    python3 -B patent.py check --case example.case.json --result ../example-output/result.json

示意输出（虚构接口示例）中的 case_id 为 example-only，编号查询的 hits 记录文献 ID 和匹配角色，主题查询含 patent_hits、literature_hits 和排除记录，legal_status.current 为 unknown。evidence-ledger.json 是供复核的全量台账。

若提供的记录和查询分别来自两份文件，可以用 run --records 读取记录并合并原案例的查询。--early-result 将已产出的初版写到最终路径，包含待补字段及运行状态。其后用 finalize 补入已核对的结果。

## Catalogue 字段

| 层级 | 字段与口径 |
| --- | --- |
| 顶层 | case_id 对应输入。sources、patents、literature、queries 为数组。as_of 是状态核验所问的日期，运行日期另记。默认无现行官方登记授权。 |
| sources | id 唯一。tier 为 green、yellow、red。kind 可为 official_document、provided_record、official_register、publisher 或 ocr。可填 name、version、retrieved_on、terms、retention。对授权材料提供相对 --material-root 的 path 或可复核 url。state 可记录 rate_limited、auth_failed、missing 等实际情况。yellow 只填许可可展示的定位，red 只填非敏感来源标识和类别。 |
| patents | record_id、source_id、locator。document_number 为某版公开文献上的完整国别、号与种类码。title、applicant、classifications、abstract_summary 可空。application_number 配 application_locator（可另指定 application_source_id）。filing_date 和 document_date 分开。文献阶段从国别和种类码判断，少见种类按原始来源核验。 |
| patents.priorities | 每项带 number、date、locator，可另带 source_id。来源完整且实读时才置 priority_set_complete_in_source=true。只按号码边连接，优先权日期冲突保留。 |
| patents.related_applications | 每项带 application_number、relation、locator，可另带 source_id。relation 支持 pct_national_stage_of、continuation_of、division_of、continuation_in_part_of。 |
| patents.claims | 每项带 document_id、number、locator、summary，可另带 source_id 和 depends_on。basis 用 visual_verified 或 provided_claim_section。visual_verified 需要带文件哈希的原版公布件，locator.page 是正整数的物理页。可在来源带 page_count。OCR 归属待核的数据放在单独的观察表中。 |
| patents.status_observations | 可选的验证入口。提交当前状态需同时有官方登记来源、同辖区同版身份、verified_current=true、observed_on 等于 as_of、明确定位，并且当前案例授权 official_register_allowed=true。本题当前状态按未知处理。其它观察在案例结果中作为带日期和来源的历史事件补充。 |
| literature | record_id、source_id、locator、title、doi、year、version、abstract_summary。比较采用实际实验或方法定位，清点时保留 DOI 或持久链接。 |
| queries | id、mode。number 用 value 和可选 role（auto、document、publication、grant、application、priority）。document 包含公开文献各版本，publication 限申请公开或国际公开，grant 限授权文献。topic 用 concepts（元素含 id、terms、可选 required，默认 true）和可选 classification_prefixes。其它明确筛选以实际案例的条件记录、执行和复核。 |

locator 可为原始结构化记录定位或结构化对象。优先使用文件内能直接核对的位置，例如 CSV 列、JSON Pointer、PDF 页和印刷栏、论文页和图表。source_id 可追至来源版本、查询日期及可用的原始文件哈希。用小型摘要表达含义，访问、展示和留存按输入约定。无原始本地文件的数据源保留实际 URL、版本与查询记录。源网址、文献发布日期和查询日期分别记录。

## 检索方法与限制

- 编号采用有类型的标准化和有限候选匹配。保留 kind、PCT 身份、原串、原始证据和日期角色。缺国家/种类码、同号冲突或 OCR 疑字使用实际候选并记录待核。某国号码或校验格式不明确时保留来源原值。
- 主题按概念组匹配。必要概念全部命中才入选，组内取最高字段证据分。各项分数为视觉核对权项 6、标题 4、给定权项文本 3、摘要 2、分类号前缀加 1。同文本重复扩词不反复加分。专利和论文各自排序，保留未入选及各组命中理由。该分数用于透明筛选，技术等价、可实施性及权利范围需回读材料后评价。
- 族关系输出保留每条边及双端证据。相同申请号只连接观察到的版本。相同优先权集合或交集会保留口径与潜在日期冲突。连通组是有限语料的导航索引。官方简单族和扩展族需要相应登记口径，成员间可有不同权项。
- PDF 文本页索引和 OCR 片段索引只给复核候选。能定位归属后再记录源版、页和权项。影印 OCR 识别结果、跨页、双栏、附图、页码映射、文件无文字层需要人工或视觉复核。Python 包可选 PyMuPDF，优先使用环境自带的 pdftotext。
- 空结果、材料缺失、权限不足、冲突和查询失败有不同原因。给出可用部分、尚未确认的字段以及允许范围内的人工复核路径。重跑需使用同一范围、原始文件 SHA-256 和查询条件。

字段口径参考 [USPTO 种类码](https://www.uspto.gov/patents/search/authority-files/uspto-kind-codes) 和 [USPTO 公开编号结构](https://www.uspto.gov/patents/apply/applying-online/publication-number)。

申请号规则依据 [USPTO 申请号格式](https://www.uspto.gov/patents/apply/filing-online/info-application-number) 和 [EPO 申请号与校验位](https://www.epo.org/en/legal/guidelines-epc/2026/a_ii_1_7.html)。

族与状态口径参考 [EPO 简单族](https://www.epo.org/en/searching-for-patents/helpful-resources/first-time-here/patent-families/docdb)、[EPO 扩展族](https://www.epo.org/en/searching-for-patents/helpful-resources/first-time-here/patent-families/inpadoc) 和 [EPO 法律事件说明](https://www.epo.org/en/searching-for-patents/helpful-resources/patent-knowledge-news/legal-information-legal-event-legal)。
