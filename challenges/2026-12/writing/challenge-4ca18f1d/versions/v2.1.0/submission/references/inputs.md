# 新稿从哪里开始

沿用公开任务的相对路径，或把以下内容另存 input.json，旁边放 sources.json。在同一任务目录中运行单案命令。

```json
{
  "case_id":"draft", "mode":"build", "domain":"材料科学",
  "subfield":"气体吸附与孔结构表征", "themes":["单位质量表面大小"],
  "target_term_count":1, "source_index":"sources.json", "network_policy":"offline_materials_only"
}
```

下例是自拟练习，不能作为学术出处。换稿时换成许可使用、能回到具体位置的文献片段。每个片段有本入口内唯一的编号。

```json
{"sources":[{"source_id":"M","work_id":"manual","citation":"自拟教学卡片",
"language":"zh-en","url":"urn:sample:manual","access_status":"read",
"reading_scope":"表题与定义句","excerpts":[
 {"excerpt_id":"a","locator":"表5 中文表题","quote":"试样的比表面积"},
 {"excerpt_id":"b","locator":"Table 5, caption","quote":"Specific surface area of the specimens"},
 {"excerpt_id":"c","locator":"§2","quote":"Specific surface area is the surface area per unit mass."}
]}]}
```

## 取证

- 任务路径相对 input.json，材料放在本案或包含 cases 的任务根内。只允许本地 JSON。可用 brief 路径指向含 themes 的主题表。读到的材料、阈值和执行条件记在 run-log.json。
- 给来源标识、作品标识、书目信息、链接、语言、阅读范围和访问状态。有 DOI 时优先用 DOI 归并。入口只读 read，其他按 missing、unread、access_failed 分记。可用 allowed_source_ids 列出允许的入口，可在入口或单个摘录写 quote_allowed 为 false 阻止取用与转存该引文。只交可读的书目与必要短摘录。程序无法判断版权，请在摘录之前确认使用范围，不输入敏感原文。
- 按原始位置给出题注、连续定义短句、关键词与摘要中的必要上下文。图号与分图、英文对象、顺序、区间和气体不能冲突。对于其他布局可在中英摘录中指定同一个 parallel_group。单列同义词、单个缩写、仅一端题注或任意两段摘要不够。把编者解释放在注释，保留 quote 原话，包括否定与限定。
- 自动判据限微孔、介孔、孔容、孔隙率、比表面积、孔径分布、吸附等温线与吸附回滞环。全称加括号、首字母相符时可提取缩写。缺少展开、跨表格或跨文献隐含对应、未见过的叙述方式可能漏检。用例表中的 by 显示对齐方法。编者搭配不是可直接引用的句子。

## 连续修订

将上轮目录放在新案的 previous/ 内，完整当前引文索引放在 sources.json，再提供 requests.json。例如在上述 input.json 中改 mode 为 maintain，加入 previous_output 为 previous 和 change_requests 为 requests.json。无需合并主表和待补表。新引文索引必须保留仍然允许且可用的旧证据，否则依赖它的词条会退出写作表。旧引文被限制引用时，历史检查只存号码和遮除标记。

审外部库时用 audit 和 existing_library、evidence_file。若显式给出这两份，优先于 previous_output。词库用 library_version、terms、可选 pending、merged_ids，历史证据用 evidence 数组。维护再加 requests 数组，每项给 request_id、action、term_ids、request，操作为 mapping、merge、works、boundary、add、limits。新增目标与比较对象分开写。未知动作留待人工。

批量任务的 manifest.json 如果存在，将先核验 sha256 中每个相对路径和原文件指纹。旧版本和原始快照保持独立。把已有一案转成单文件离线检索页用 `python reader.py OUT glossary.html`。