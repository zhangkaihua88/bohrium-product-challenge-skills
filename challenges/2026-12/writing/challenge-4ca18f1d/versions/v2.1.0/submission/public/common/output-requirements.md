# 给作者的文件

UTF-8。每案单独输出。保留以下名称和 JSON 顶层键。
- terms.json 给 library_version、terms。每行含 term_id、zh、en、subfield、definition、usage_boundary、aliases、evidence_ids、status、status_reason。状态用 collected，外部审定状态另记。
- pending.json 同用 terms 数组，状态 pending，解释尚缺什么。changes.json 的 changes 数组列修订、合并和新增前后值及依据。空表仍落盘。
- sources.json 的 sources 保留文献标识、入口、语言、实际阅读范围和所引摘录。evidence.json 用 evidence 数组，每项给 evidence_id、term_id、source_id、excerpt_id、quote、locator、support_type、concept_note。类型取 term_usage、definition 或 bilingual_mapping，原句和位置与材料相符。
- run-log.json 记录实际模型、工具、运行模式、网络状态、起止、人工修改和限制。summary.md 给出结果、关键用词和未决事项。自动输出另在 raw/ 保存一份。人工修订另留痕。
