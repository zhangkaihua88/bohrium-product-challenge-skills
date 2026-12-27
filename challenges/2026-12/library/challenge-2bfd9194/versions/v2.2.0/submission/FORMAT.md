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
- `handover` 填目录名时，按登记路径交付已确认有效的 primary、supplement、attachment 和具有文献 ID 的 unclassified。也可用 `{"r1":"project/A/file.txt"}` 指定目标。无足够证据的主件不生成，保留失败或待确认项。原件始终归档在 shelf/data 内，通过 inventory 对照实际路径。
- `versions` 每项如 `{"from":"r1","to":"r2","scope":"administrative","source":{"path":"notice.txt","line":2,"quote":"R2 replaces R1"}}`。管理变更、内容修订、出版修订分别用 administrative、content、publication，方向旧到新。附件用 attachment，主体到附件。两端须有记录，引用须有原文支持。核实端点、引文和循环后仍需人工核对语义。管理角色 administrative 默认不入科研索引。
- `queries` 每项保留 id，提供单个 query 或 terms 数组，mode 取 any 或 all，scope 取 all、text、metadata、alias 或 path。可用 roles、documents 列表与 where 字段值筛选。兼容字符和大小写归一后字面检索，按文献 ID 去重，保留每个词第一处命中。无据、不适用和失败分别说明。每批最多 64 个请求、128 个不同词，每项最多 12 词，最多 24 篇展示片段，ID 集仍保留。

## 如何认定有效版本

同一文献有多份内容时，先按完整摘要识别相同字节。只有经过引文定位和端点核验的 content、publication 替代边参与正文选择。所有不同内容必须沿唯一去向到达同一个终点。缺端点、缺依据、出现环路、分叉或互不关联时暂缓自动发布，保留全部原件和问题记录。行政边和附件关系不改写正文版本。版本边来自工单适配者对真实变更单的判读，工具核对位置和字节，不理解否定语义。给定同一内容的多个 ID 不代表多次科学修订。

`index.json` 的 documents 以文献 ID 为键。current_id 指明唯一有效记录，未确定时为 null。versions 下每项的 revision_state 区分 current、superseded、same_bytes、unresolved。明确指定历史导出路径时保留 historical_export，并不将其当作有效版本。

别名查询默认精确匹配，`"match":"contains"` 可指定子串。旧称沿已核准的替代链指向当前内容，并保留 alias_from 和原别名声明来源。不同文献共享别名时须看 ambiguous_aliases，不能强并。历史回查用 `{"scope":"text","query":"待查词","history":true}`，按记录保留证据。documents 始终按文献去重，历史副本需要显式指定 replica 角色。正文有截断或有效版本不明时，未命中须同时读 incomplete_documents 和 issues。

## 文件和边界

`inventory.json` 列实际原件、模式、时间、字节、指纹和交付位置。`index.json` 将文献、别名、元数据、有效路径和简短预览关联。`shelf/manifest.json` 记目录和跳过项，`catalog.json` 保留记录、冲突、同名组及来源，`relations.json` 保留版本依据和开头差异，`searches.json` 含查询和引文。`changes.json` 与 `audit.json` 给出操作、故障和校验摘要。复制使用 64 KiB 块和临时文件，落盘重算后才发布到新位置。摘要相同的原件共享一份归档对象，各原始路径单独保留。

默认处理 3000 项、40 层、单件 256 MiB、原件共 512 MiB。`limits` 的 entries、depth、file_bytes、total_bytes 可调，上限依次为 10000、96、2 GiB、4 GiB。超限报告未完成，不递归展开压缩包。单表不超过 512 KiB，数据记录总数不超过 5000。索引 text_bytes 默认每件 1 MiB，all_text_bytes 默认共 16 MiB，lines 默认每件 60000 行，上限为 4 MiB、64 MiB、150000 行。长行只看前 8192 字符，共保留最多 4096 个词位置。UTF-8 或带 BOM 的 UTF-16 文本可读，PDF 文字抽取每件限时 15 秒。信息不全时记录覆盖缺口，不自行脑补。副本、当前主件和原树会分别占空间。缺权限、磁盘不足、写失败时，按失败清单缩小批次并换新目录；没有封存摘要的目录不能交接。

## 离线复核

接收方取得完整 shelf 和独立渠道保存的 audit.json 内 seal_sha256。先校验，再按需恢复。

```sh
python -B -X utf8 transfer.py audit SHELF EXPECTED_HASH
python -B -X utf8 transfer.py receive SHELF EXPECTED_HASH NEW_OUT
python -B -X utf8 transfer.py restore SHELF NEW_TREE
python -B -X utf8 transfer.py search SHELF QUERIES.json NEW_HITS.json
```

receive 重放检索，重建有效主件和 before 原树；不恢复原属主、ACL、时间戳、外部账户或工单的人工回答。restore 只还原原样路径和字节。search 针对封存对象批量读一次授权文本，不依赖原盘。独立摘要不能替代来源认证。若需严格的字段和 ID 检查，运行 `python -B -X utf8 handoff.py CASE.json CANDIDATE.json NEW_RESULT.json`，仅覆盖常用 JSON Schema 子集。
