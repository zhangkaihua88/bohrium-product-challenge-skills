# 接入新材料

**最小输入**　复制 public/cases 下对应模式的 input.json 到新任务目录，换成真实的子方向、范围、目标和相对路径，保留 UTF-8。材料放在本案内，或放在 cases 所在任务根下。新任务重建独立清单，不能修改已冻结原件。只接受本地 JSON。没有做 PDF 自动阅读、全文授权判断或外网检索。

**来源索引**　sources 为数组。每个入口提供 source_id、work_id、citation、doi（没有时给空串）、language、url、reading_scope、access_status 和 excerpts。身份优先按小写 DOI，找不到 DOI 采用已核 work_id。只对 read 入口采证。excerpts 每项包含该来源内唯一的 excerpt_id、逐字 quote 和 locator。不得剪掉否定词、单位或比较对象。并列双语题注给同一 parallel_group，只在同一来源内分组。分组表示对齐位置，脚本仍要检查词序和定义。来源卡是索引的阅读副本。只有非结构化来源卡时，先读原件，再另存有定位的摘录并记录转换，保留原件。

**输入差异**　build 读取 brief 的 themes，不读旧表。audit 读 existing_library 的 terms、可选 pending 及 evidence_file 的 evidence。maintain 另读 change_requests 的 requests，每项给 request_id、action、term_ids 和 request。操作包括 mapping、merge、works、boundary、add 和 limits。按全表检查证据，再回执每一项。未知操作保留原请求。合并只针对已识别的等义词形，原行在 changes.json 中可查。

**继续维护**　将上轮 terms.json 复制为新任务的旧表，在该对象中加入 pending 字段，值取上轮 pending.json 的 terms 数组。保留 library_version、merged_ids 和旧 ID，evidence_file 指向上轮 evidence.json 的副本，更新本次可读的 sources 和请求。建表产生的标识由领域、子方向、概念生成。后续保留既有 ID，不应因更正拼写而改号。

**规则来源**　scripts/concepts.py 是本作品自编的领域判据 v1.0，含词形、定义要件和编者表述。依据 public/materials/sources.json 内的 IUPAC 定义、应用论文用例及单位约定编制，未导入既有词库。它限定可识别概念，不包含案例结果、来源编号或引文位置。新主题要增补适用判据、带定位的中英用法和定义。若只有检索词或摘要，没有定义，保持 pending。未经同标准测试的领域不在声明范围内。

**回查**　lookup 接收主词、别名或 ID，合并前的编号指向保留项。查询返回证据及状态。若结果包含多义候选，结合限定语选择，不做全局替换。
