# 交给作者的文件

每案单独保存 UTF-8 输出。自动结果另存 raw/。人工改动单列。
- terms.json 的 library_version 和 terms 数组。条目给 term_id、zh、en、subfield、definition、usage_boundary、aliases、evidence_ids、status、status_reason。收录用 collected，审定另标。pending.json 同用 terms 数组，状态 pending。
- sources.json 的 sources 列出文献标识、入口与实际阅读范围，保留摘录。evidence.json 的 evidence 每项给 evidence_id、term_id、source_id、excerpt_id、quote、locator、support_type、concept_note。引文字字有据，区分 term_usage、bilingual_mapping、definition。
- changes.json 用 changes 数组，记录旧值、新值、理由、证据和合并去向，维护说明逐项结果。空表仍交。
- run-log.json 只记模式、输入、模型、工具、网络、起止、人工改动和限制。summary.md 给编辑写作用词、修订要点和未决事项。
