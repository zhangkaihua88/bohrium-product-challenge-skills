# 资料库交接手册 2.2

## 试用

在技能根目录，Python 3.10+ 标准库。输入、工作区、输出、恢复目录互不包含，首次使用空目录。

```
python -B -X utf8 desk.py run examples/raw demo-work demo-out
python -B -X utf8 demo-out/shelf.py find demo-out alias:标定表
python -B -X utf8 demo-out/shelf.py find demo-out parent:P
python -B -X utf8 demo-out/shelf.py restore demo-out demo-restored
```

打开 demo-out/index.html 搜“标定表”，两份同名表可按主文旧名和编号区分，点“主文”跳转，展开来源核对，点“取回原件”保存。按主题筛选可同时看到主文和附件。示例为自造资料，预期见 examples/expected.json。

## 输入、授权和判断

- 只处理确认有权读取和复制的路径。自动识别 case.json 内 documents、files、materials、records 和根部 registry、register、metadata、manifest、catalog、inventory、files、documents、清单、登记表 等 CSV、TSV 或 JSON。每条常用字段 id、path、alias/aliases、parent_id、access。路径默认相对输入根，旧名可为数组。主件关系必须指向明确编号，孤儿或不唯一的父项待核。复杂附件树、多重归属或非标准表由操作者核对原始记录。
- 明确拒绝、metadata_only 和未识别的非空权限值排除正文。未附权限列时只在工单明确授权范围使用。文件系统 mode 不代表完整 ACL 或传播许可。异常输入先将禁读相对路径写入 deny；非馆藏附件用 aux。禁读和不明确授权必须先排除。输入及交付材料均可能有敏感内容，不要擅自公开。
- plan.json 可省略。通用规则可写 rules，键为标签，值为同义短语数组。以内容定位前 450 个非空行，排除简单否定、类比、背景和参考文献。无词表时识别明确关键词栏。多义句请用 focus 指明每个主张的支持行或原文片段。批次规则不应从错误领域标签倒推出原文。只在明确要求时使用 inherit。若子件有自己的标签则保留子件判断。
- 需要人工例外时，items 只写变动记录，例如 `{"items":[{"id":"P","src":"optics.txt","aliases":["早稿"],"kind":"预印本","keep":true}]}`。也可写 hold、support、field_quotes、dest。relations 每条依次为来源 ID、关系、目标 ID、依据。queries 每项为查找条件数组，extra 可补额外顶层字段。改变规则或输入后在新目录重建。工单要求固定布局时用 levels、template 指定目录和文件名。
- 默认目录按主主题和类型，文件名按作者、年份和题名。缺失字段保留 null，文件名降级为佚名、n.d 和文件名干。无题名附件加入父编号。保留原扩展名，清理路径禁用字符、截短长名，冲突追加内容摘要。相同字节共享实体，保留原始 ID、路径与别名。书目相似或 DOI 碰撞只提示复核。增量批次使用同一稳定 ID 并保留旧库，不会改动输入。

## 核对与恢复

- index.html 是自包含、离线可筛选的目录，链接使用相对路径。搜索范围为卡片中文字、旧名、路径和证据。全文查找用 `python -B -X utf8 shelf.py find . text:词`，支持 id:、parent:、alias:、tag:、year:、doi: 和 path: 等条件，多个条件取同条记录的交集。标签检索保留原号，按字节统计时再看 canonical_id。原材料内容可能不可信，确认后再打开，二进制文件用对应本地软件读取。
- catalog.json 和 catalog.tsv 保留登记与证据，inventory.json 记录目录和权限，changes.jsonl 留来源、目标与摘要，relations.json 表示方向，lookups.json 保存实查。verify.json 校验实体，recovery.json 恢复并比较每条原路径的 SHA-256，result.json 给出主结果。状态为 filed、duplicate、review、skipped、missing。程序只生成通用结构，额外字段和开放问答须按工单复查。
- 在交付根运行 `python -B -X utf8 shelf.py verify .`。相同输入和规则可重跑。迁移核心库用 `shelf.py migrate . ../copy`，额外附件另带。若丢失机器索引，先保存损坏版，再 `shelf.py reindex .`。比较两次交接用 `shelf.py diff 旧库 新库`，核对来源、标签和附件指向。重新分配 ID 时另核。
- `shelf.py restore . ../restored` 复原独立路径和内容，区分复制、复用、不可用与冲突，不覆盖已有异文。无权、缺件、残片或上次写入中断时保留现场，复用完整副本，必要时切回原库，在新目录重建。不能还原账户、时间戳、空目录和 ACL。
- 支持 UTF-8、有 BOM 的 UTF-16，试读 GB18030 需复核。PDF 可选 PyMuPDF、Poppler pdftotext、pypdf 或 PyPDF2，允许时可安装 pypdf。无读取器、加密、损坏或无文字层分别报告，不做 OCR。PDF 用物理页与提取行，HTML、DOCX/PPTX 仅取部分文字块，表格工作簿和图片需另外检查。每项约 400 万字符上限。
