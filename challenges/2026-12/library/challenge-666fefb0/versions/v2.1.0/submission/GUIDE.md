# 交接手册 2.1

## 可复现实例

在技能根目录执行。三个目标目录首次使用时为空，所有路径互不包含。

```
python -B -X utf8 desk.py run examples/raw demo-work demo-out
python -B -X utf8 demo-out/shelf.py find demo-out alias:旧藏号5
python -B -X utf8 demo-out/shelf.py find demo-out tag:湖泊 tag:声学
python -B -X utf8 demo-out/shelf.py restore demo-out demo-restored
```

自造输入及示意结果见 examples/raw 与 examples/expected.json。M 和 N 同路径，P 是另一条路径的重复下载。M 与 U 共用旧名，检索时应显示两项。U 无证据待核。4 条登记，3 条原路径，2 个实体。按相同工单再次执行不会再创建副本。

## 范围和权限

仅依赖 Python 3.10+ 标准库。解析 PDF 按顺序尝试环境中已装的 PyMuPDF、Poppler pdftotext、pypdf 或 PyPDF2，有其一可用即可。允许安装时可选 `python -m pip install pypdf`。未装依赖、损坏、加密及无文字层分别记录。没有 OCR。支持 UTF-8、有 BOM 的 UTF-16，试读 GB18030 需人工确认。DOCX/PPTX 只读正文或幻灯片文字，图片、公式、工作簿和未知二进制文件需另查。每项索引上限约 400 万字符。链接和不可读文件跳过。mode 只反映扫描时文件属性，不能代替 ACL 或共享授权。

自动识别输入根的 registry、register、manifest、library_manifest、metadata、inventory、catalog、files、documents、清单、登记表，扩展名 csv、tsv、json。JSON 记录可用数组或 records、items、files、documents 数组。常用字段有 id/doc_id、path/file_path、alias/aliases、access/permission。标明 open、read、public、只读等允许本次操作时才处理，显式受限、metadata_only、未知非空权限值拒绝复制。默认无权限列时仅在工单已授权的资料库运行。非标准情况应先排除禁读件。工作区和输出仅供获授权人员使用。

## 归档、关系与例外

1. 以登记号为检索单元，来源与权限按路径记录。重复路径保留所有 ID，只有字节完全一致才共用目标。ID 被多个路径复用时后续记录追加扫描号，保留 source_id。内容不同均待核。重复旧名会列出所有匹配，不能直接取首条。DOI、标题和作者相近只能提供关联线索。不同字节的预印本、刊发版、馆内注记和补充件分别留存。版本候选需核对登记说明，不能推定出版方认可。
2. 标签在前 450 个非空行定位，优先标题、关键词及方法结果，过滤简单否定、背景和参考文献。未提供词表时使用明确的关键词或主题栏。正文优先，书目字段缺失可从登记值补，来源冲突留两方。HTML/Office 行号取提取块，PDF p 是物理页，L 是文本行。混排、跨行、同义词、极短标题和间接关联仍需核查。
3. 目录默认 library/主主题或待核/类型/作者-年份-标题。缺值回退佚名、n.d 和原名干，元数据保留 null。清除跨平台禁用字符，截短，撞名追加摘要。调整可在工作区 plan.json 设 levels、template、material_root、registry、aux、deny、rules、queries。输入根为默认基准，使用子目录基准时需列清其他非馆藏附件。
4. 允许局部例外。只写争议项即可。以下是示意，support 每个主题给原文单行子串，补字段用 field_quotes 指向原句，跨件限同字节或明确关联该 ID/文件名的侧表行。hold 或 low 置信度进入待核。relations 为来源 ID、关系、目标 ID 与出处，keep 指定同字节主件。原计划或输入变化请换空目录重建，保全前版。

```json
{"items":[{"src":"a.txt","id":"M","kind":"摘要","support":{"湖泊":"高原湖泊","声学":"声呐测深"},"reason":"声呐测量湖泊水深","keep":true}],"queries":{"旧名":["alias:旧藏号5"]}}
```

## 读回和恢复

- inventory.json 含目录与源件清点，catalog.tsv 供筛选，catalog.json 含逐条依据，changes.jsonl 记录源路径、目标、模式和前后摘要，relations.json 给出关系。lookups.json 存实际检索结果。40 项及以下且未指定查询时会实查旧名和标签组合，最多 100 组。命中数、paths、distinct_content 分别对应登记行、可用原路径、不同内容主件。缺件也能查到登记号，应核对 target。verify.json、recovery.json 给出独立校验和恢复记录。
- 在交付根运行 `python -B -X utf8 shelf.py find . id:M`。id、alias、doi、year、tag 为精确匹配，title、path、text 为子串，多条件取同登记项的交集。倒排索引先召回再核实同一行文本。短语含空格需加引号。
- `shelf.py verify .` 复核实体与目录，无法证明清单本身未被篡改。索引丢失可 `shelf.py reindex .`，损坏件先另存。不同解析器可能改变行号。迁移用 `shelf.py migrate . ../copy`，自定义附件另带。增量批次从当前授权输入重建到独立目录，再 `shelf.py diff 旧目录 新目录` 对照新增、失去登记、路径、内容、标签与别名的变化。diff 按 ID 对齐，若 ID 被重新分配须结合来源复核。
- `shelf.py restore . ../restored` 独立恢复原路径，核对 SHA-256，区分 copied、reused、blocked、unavailable。不会覆盖不同内容，不恢复外部账户、ACL、空目录、侧表及时间戳。回退可直接切回原库。旧分步入口 scan INPUT WORK 和 build INPUT WORK OUTPUT 仍支持。保持单写者和输入冻结，遇到失败先保留现场，完整文件按同一命令续跑，发现改写、残片或新增输入时另建干净工作区。
