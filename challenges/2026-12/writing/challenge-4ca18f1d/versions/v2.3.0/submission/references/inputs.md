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

## 续修时只交变化的资料

有完整新索引时继续使用 source_index。缺掉的旧依据会重新评定，相关词条可能转待补。若只是更新一个入口，将上次输出保存为同级 previous 目录，在新配置中把 existing_library 和 evidence_file 换成 previous_output，把 source_index 换成 source_delta。两种来源模式选一。

```json
{"case_id":"revision","mode":"maintain","previous_output":"previous",
 "source_delta":"delta.json","change_requests":"requests.json",
 "network_policy":"offline_materials_only"}
```

没有额外请求时，requests.json 写 {"requests":[]}。delta.json 与来源索引同形，按 source_id **整项替换或新增**，其余只继承上版允许保留的内容，并重核所有条目。撤掉某一入口的引用权限可提交 {"sources":[{"source_id":"book","quote_allowed":false}]}。不要交受限原文。许可恢复时须提供完整的新卡片。若权限按作品生效，要同时处理该作品全部入口。变更记在 changes.json 的 source_revision、changes、old_evidence_checks 和 evidence_delta，分别对应入口、词条前后值、旧句判断和证据号的增减。修订后的旧译只在原词义上提示，不能作禁用词清单。

## 核稿与导出

双击成品 glossary.html，在“检查稿件”粘贴短段落，点左边的提示查用词和原句。浏览器只在本页处理，点击原出处才会联网。命令行可运行 python scripts/porelex.py check --out OUT --input draft.txt，按 UTF-8 文本逐行定位，从 1 开始计行列。只匹配相邻的表述和常用单位，复杂句、否定、跨行关系及特殊量纲可能漏检或误报。不要自动替换。

如需编辑表格，运行 python comparison/measure.py --case OUT --csv new.csv。待补证项仍保存在 OUT/pending.json。人工修订另存目录，记录 actor=human、理由和修改前后的值，保留原始快照。
