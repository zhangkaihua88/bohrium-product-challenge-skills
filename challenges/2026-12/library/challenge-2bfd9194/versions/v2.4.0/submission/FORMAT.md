# 接收、检索与复核

所有路径使用 `/`，相对获准的资料根。Python 3.10+，无需联网，核心为标准库。文字层 PDF 可选系统 Poppler `pdftotext`。其他二进制保留字节，不声称读过原文。目录和文件必须在运行期保持静止。每次使用新的输出位置，不与源树嵌套。

## 最小例子和命令

```sh
python -B -X utf8 demo.py tryout
python -B -X utf8 transfer.py tryout/batch tryout/copy tryout/rules.json tryout/before
python -B -X utf8 transfer.py audit tryout/copy/shelf
```

示例只生成合成资料。登记册中 T 的原始文件已坏，另有同内容备份，且 A、B 为管理登记。示意输出为 `Example verified: 6 source files; Temperature = 18 K`。真任务先读授权，按实际字段编制小型 JSON 规则，可直接调用 transfer.py。输出根和原树目标均需可写。最后的回滚目录可选。

## 规则字典

- `include` 明确允许的文件或目录，默认不授予。若授权整个目录，填 `["."]`。`exclude` 显式排除优先。目录末尾斜线可省，按字面匹配，不允许通配、上跳、链接。不要对仅授权文件名的情况授权目录。权限记录来自实际文件模式与读取结果，不代表法律许可或 ACL。
- `tables` 用 `path` 读取 UTF-8 CSV、TSV 或 JSON 数组。嵌套 JSON 用 `key` 层级数组。`map` 将记录键关联到列名，`fields` 映射作者、项目等其他字段。别名列默认以竖线分隔。追溯来源按实际数据记录从 1 起。表自动归为管理证据。附加控制文件写入 `controls`。
- `records` 是数组，示例如 `{"id":"draft1","doc_id":"D","path":"x.txt","role":"primary","aliases":["old"],"fields":{"title":"Run"},"source":"x.txt#L1"}`。也可与表中相同的 ID 和路径合并。不同版本须有独立记录 ID 并保留共同的文献 ID。声明不一致时保留并列值，争议字段置 null。`required_fields` 指非管理记录必填字段。
- `registered_only` 只把登记的文献计入科研检索。未登记但内容与唯一文献一致的文件作为 replica，映射至同文献，未绑定对象仍留在原件库。`auto_recover` 默认关闭。独立可信的 `expected_sha256` 和来源齐备才可用内容一致的备份。手动指定 `recover_from` 时只认该备用路径。名称、时间、文风都不能证明替代关系。
- `handover` 填目录名时，按登记路径交付 primary、supplement、attachment 和具有文献 ID 的 unclassified。也可用 `{"r1":"project/A/file.txt"}` 指定目标。无足够证据的主件不生成，保留失败或待确认项。原件始终归档在 shelf/data 内，通过 inventory 对照实际路径。
- `versions` 每项如 `{"from":"r1","to":"r2","scope":"administrative","source":{"path":"notice.txt","line":2,"quote":"R2 replaces R1"}}`。管理变更、内容修订、出版修订分别用 administrative、content、publication，方向旧到新。附件用 attachment，主体到附件。两端须有记录，引用须有原文支持。核实端点、引文和循环后仍需人工核对语义。管理角色 administrative 默认不入科研索引。
- `queries` 每项保留 id，提供单个 query 或 terms 数组，mode 取 any 或 all，scope 取 all、text、metadata、alias 或 path。可用 roles、documents 列表与 where 字段值筛选。兼容字符和大小写归一后字面检索，按文献 ID 去重，保留每个词第一处命中。无据、不适用和失败分别说明。每批最多 64 个请求、128 个不同词，每项最多 12 词，最多 24 篇展示片段，ID 集仍保留。

## 批量绑定与证据

`tables` 可仅列文件相对路径。登记表存在唯一可识别列时自动映射记录 ID（id、record_id、记录编号）、文献 ID（doc_id、document_id、文献编号）、相对路径（path、file、filename、relative_path、文件路径）、旧名（alias、aliases、旧名、别名）、指纹（sha256、expected_sha256、sha-256、指纹）。普通字段保留 title、author、year、doi、project 等的原值和来源。列名有歧义或表未能解析时不自动选择，改用显式表项，例如 `{"path":"data.csv","map":{"id":"key","doc_id":"series","path":"where","aliases":"label","expected_sha256":"hash"},"fields":{"author":"owner"}}`。无登记表时去掉 tables，用 records 或获准目录的实际内容，勿默认启用 registered_only。

每个正文问题可以直接写入 queries。`alias` 是限定有效对象的精确别名，与 `scope:"alias"` 搜索别名本身不同。多个词优先绑定同一段落。`together:true` 要求这些词出现在同一段或一行可截取的连续原文中，适合防止不同实验条件被拼接。需要跨段时去掉 together，分别核查各片段。仅当单一命中有一个可核查正文片段、覆盖完整且无歧义时 citation 才返回结果。候选片段需人工审查语义和否定词，不能给出原文以外的测量条件。

Word 仅解析明确标为 .docx 的原件或恢复对象。用标准库读 word/document.xml，对相邻文本片段合并后定位。普通正文按主文档顶层自然段从 1 计数，空段占号，line 和 paragraph 同义，不虚构页码。表格按顶层表、行、单元格及单元格内段落编号，均从 1 起，表格证据没有正文行号。保留文件原字节，不提取媒体、宏、外链、页眉、文本框和图中内容。不展开普通压缩包。Word 包上限 8 MiB、1024 项，主文档 XML 不得超过可用文本预算，拒绝 DTD 和自定义实体。异常按未能提取报告。若文档包含复杂字段、嵌套表格或隐藏文字，应回原文件核对。

## 接手规则

读取权限和归位目标分别指定。`registry_targets` 默认关闭。登记表确实给出接收端位置时，才设为 true。此时允许依据已授权表格的路径，把名单内可信备份落到全新的输出目录。绝不据此打开来源端未授权路径。明确 exclude 的路径不参与此映射。缺指纹、冲突指纹、无可信备份或受限项不交付为主件。

`active` 可选，明确指定工单授权采用的记录 ID，例如 `{"D":"r2"}`。多个不同内容但没有明确决定时，保留可用的所有版本并标为未决。active 是接手方根据工单的明确选择，不自动解读正文版本历史。索引 documents 下的 current_id 给出唯一编号，selection 为 retained 的条目仅存档。管理角色和附件不参与正文首选。旧版文件字节和未归位副本仍可按库存清单查回。

`index.json` 的 lookup 按全半角、大小写归一后的完整 ID、别名或文献 ID 反查，记录实际源文件、授权归档对象和有效目标。旧称有多个有效候选时 status 为 ambiguous，不应采信第一条。`locate(p,别名)` 仅返回唯一记录。`queries` 中 alias 默认精确匹配，需要子串时显式设置 `"match":"contains"`。查历史版本加 `"history":true`，按记录返回片段。元数据字段出现冲突时，查看记录的 conflicts 中并列的 value 和 source。来源记为表名及 record 编号，不等同于原始文本行号。

## 文件和边界

`inventory.json` 列实际原件、模式、时间、字节、指纹和交付位置。`index.json` 将文献、别名、元数据、有效路径和简短预览关联。`shelf/manifest.json` 记目录和跳过项，`catalog.json` 保留记录、冲突、同名组及来源，`relations.json` 保留版本依据和开头差异，`searches.json` 含查询和引文。`changes.json` 与 `audit.json` 给出操作、故障和校验摘要。复制使用 64 KiB 块和临时文件，落盘重算后才发布到新位置。摘要相同的原件共享一份归档对象，各原始路径单独保留。

默认处理 3000 项、40 层、单件 256 MiB、原件共 512 MiB。`limits` 的 entries、depth、file_bytes、total_bytes 可调，上限依次为 10000、96、2 GiB、4 GiB。超限报告未完成，不递归展开压缩包。单表不超过 512 KiB，数据记录总数不超过 5000。索引 text_bytes 默认每件 1 MiB，all_text_bytes 默认共 16 MiB，lines 默认每件 60000 行，上限为 4 MiB、64 MiB、150000 行。长行只看前 8192 字符，共保留最多 4096 个词位置。UTF-8 或带 BOM 的 UTF-16 文本可读，PDF 文字抽取每件限时 15 秒。信息不全时记录覆盖缺口，不自行脑补。副本、当前主件和原树会分别占空间。缺权限、磁盘不足、写失败时，按失败清单缩小批次并换新目录；没有封存摘要的目录不能交接。

## 离线复核

接收方取得完整 shelf 和独立渠道保存的 audit.json 内 seal_sha256。先校验，再按需恢复。

```sh
python -B -X utf8 transfer.py audit SHELF EXPECTED_HASH
python -B -X utf8 transfer.py receive SHELF EXPECTED_HASH NEW_OUT
python -B -X utf8 transfer.py verify NEW_OUT EXPECTED_HASH NEW_OUT/before
python -B -X utf8 transfer.py restore SHELF NEW_TREE
python -B -X utf8 transfer.py search SHELF QUERIES.json NEW_HITS.json
```

audit 仅核对封存目录。verify 还检查输出根的清单、索引、实际主件、操作记录及可选回滚目录的已登记字节。校验不枚举未声明的交付文件，不替代人工问答审核。若交付后某主件被覆盖，verify 会停止，须从可信封存库另选新目录重新接收。receive 重放检索，重建有效主件和 before 原树；不恢复原属主、ACL、时间戳、外部账户或工单的人工回答。restore 只还原原样路径和字节。search 针对封存对象批量读一次授权文本，不依赖原盘。独立摘要不能替代来源认证。若需严格的字段和 ID 检查，运行 `python -B -X utf8 handoff.py CASE.json CANDIDATE.json NEW_RESULT.json`，仅覆盖常用 JSON Schema 子集。
