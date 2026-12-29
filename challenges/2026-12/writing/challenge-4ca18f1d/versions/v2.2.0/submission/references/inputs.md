# 接入和更新

把下列配置保存为 input.json。将带文献标识的本地资料放在同一目录。材料路径相对 input.json，支持本案或包含 cases 的任务根之内的文件。每案输出为新目录。

```json
{
  "case_id":"draft", "mode":"build",
  "domain":"材料科学","subfield":"多孔材料的气体吸附与孔结构表征",
  "themes":["孔大小的分布"],"target_term_count":1,
  "network_policy":"offline_materials_only","source_index":"sources.json"
}
```

来源文件只有一个 sources 数组。每个来源给 source_id、work_id、citation、doi（可空）、language、url、reading_scope、access_status、excerpts。excerpts 是带 excerpt_id、quote、locator 的数组。quote 逐字保留原句和限定条件，定位到节、段、表或分图。仅对 read 入口采证。实际未读、未提供和访问失败分开记录。仅输入授权资料。可在入口或具体片段上以 quote_allowed 为 false 标记不再使用的引文。先移除敏感内容，程序不代为核准授权或处理原件。

同一篇中可用实际表号、分图、带序号的关键词和有相同限定条件的双语摘要。其他布局可在对应片段标相同 parallel_group。表序、数值或气体不符时不采用。单一定义的数个短片段应保留相同的条目或段落定位，最后一项注明 clause 1、clause 2 等原序，能提供完整短句时优先用完整短句。关键词和未见上下文的缩写不能代替定义。

建表可直接给 themes 或用 brief 指向主题文件。自动判据限于微孔、介孔、孔容、比表面积、孔径分布、吸附等温线、吸附回滞环和孔隙率。判据不能消解所有否定、长距离指代和混合体系，缺可信定义就留待补。

审校时用 mode=audit，existing_library 指向旧表（terms、可选 pending、library_version、merged_ids），evidence_file 指向原证据数组 evidence。维护改用 mode=maintain，另给 change_requests 文件，requests 每项含 request_id、action、term_ids、request。操作支持 mapping、merge、works、boundary、add、limits。新增目标逐个写。若接续已有的整案输出，只需用 previous_output 指向该目录代替上述两个旧表路径。它会自动读上轮 terms、pending、evidence，保留旧编号和合并去向。

每次都给出本轮完整的可用文献索引。缺掉的旧依据可能使相应词条转待补。修订时检查 changes.json 的 old_evidence_checks 与 changes，分别查看旧句核查和前后值，evidence_delta 标出新增和退出的证据号。人工修订须另存目录和 actor=human 的变更记录，不修改原始快照。
