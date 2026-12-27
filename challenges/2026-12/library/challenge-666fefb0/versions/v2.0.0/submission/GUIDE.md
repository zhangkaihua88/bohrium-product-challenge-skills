# 科研资料交接 2.0 · 运行手册

## 第一次使用

在技能根执行以下命令。输入、工作区、交付目录互不包含。小例为自造文本，首次使用空目录。

```
python -B -X utf8 desk.py run examples/raw demo-work demo-out
python -B -X utf8 shelf.py find demo-out tag:湖泊 tag:声学
python -B -X utf8 shelf.py find demo-out alias:旧藏号5
python -B -X utf8 shelf.py restore demo-out demo-recovered
```

示例应见 3 条登记、2 个实体、3 条原路径恢复。M 和 N 同内容，N 的旧名仍能找到 N 与主件 M，U 没有足够主题证据，保留待核。可对照 examples/expected.json。安装只需 Python 3.10+ 标准库。PDF 依次尝试已安装的 PyMuPDF、Poppler pdftotext、pypdf 或 PyPDF2，任选其一即可。允许安装时可用 `python -m pip install pypdf`。无读取器、加密、无文字层或文件损坏会分别记录。不做 OCR。仅对获授权文件操作。

## 目录和规则

- 工单和许可优先。默认登记表为输入根同名 registry、metadata、manifest、catalog、register、inventory、files、documents、登记表或清单，扩展名 csv、tsv 或 json。临时映射可复制到独立工作区准备输入副本，保留原路径、哈希与对应表。JSON 用对象数组或 records/documents/files/items 数组。支持 id/doc_id、path/file_path、alias/aliases（数组或竖线分隔）、access/permission。路径统一相对输入根。case.json 与 task.md 不入库。其他行政附件可在工作区 plan.json 用 aux 列明，保留盘点证据。
- 处理显式拒绝、metadata_only、未知非空 access、deny 路径时在读正文和算内容摘要前停止，登记跳过。open/read/allowed/public/只读/可读等表示工单已授权。无权限列时只对工单明确授权的目录使用。文件系统 mode 是扫描快照，不能替代 ACL 和共享许可。链接跳过。遇权限例外，先补 deny 再运行。正文、索引、登记来源与证据都可能含敏感内容，按原授权交接。
- 文本按 UTF-8、带 BOM 的 UTF-16 或 GB18030 试读。后者待核。视图在工作区 views/S编号.txt。L 为源行，p 为 PDF 物理页，HTML/Office 用提取块、段落位置。DOCX/PPTX 只读主文或幻灯段落，表格工作簿、图片和未知二进制需另核。每件最多取约 400 万字符，自动主题规则看靠前 450 个非空行，跳过简单否定、背景与参考文献。无词表时提取显式关键词或主题栏。跨语种、多义词、否定范围和数据集从属需人或 Agent 核语义。
- 明确书目头优先，缺项可从登记表补并带出处。冲突记入 issues，字段无法确认保留 null。主目录优先采用标题/关键词、方法结果、普通正文中的实质命中，同等级按词表顺序。每个主题保留证据。默认 library/主主题/类型/作者-年份-题名.后缀，缺值使用佚名、n.d、原文件名干。消除危险字符，截短，撞名追加摘要。待核件入 library/待核，原件不改动。
- 题名作者与明确刊发阶段支持候选版本关系。只去掉行政注记后正文一致的记录注明馆内差异，原始文件分别保留。同一登记 ID 的多条路径使用“原号@扫描号”区分后续路径，source_id 留原号。若内容不同则一并待核。DOI、同名不能单独证明重复。只有 SHA-256 全同才复用实体，保留每个来源。若引用/选版受影响，应根据原工单的明确版本注记补上有方向的关系和出处。

## 少量例外

用工作区 plan.json 只写例外项，重新 run 即可。旧式分步入口 scan INPUT WORK 与 build INPUT WORK OUTPUT 仍可用。新计划或新输入用空的交付目录，保留原结果。示意配置如下。

```json
{
  "rules":{"声学":["声呐","sonar"],"湖泊":["湖泊","lake"]},
  "levels":["primary","kind"],"template":"{author}-{year}-{title}",
  "items":[{"src":"a.txt","kind":"摘要","primary":"湖泊","support":{"湖泊":"高原湖泊","声学":"声呐测深"},"reason":"对象与方法分开检索","keep":true}],
  "queries":{"交叉":["tag:湖泊","tag:声学"]}
}
```

只写需调整的 src。support 每个标签配原句子串，侧表用 文件名|原句 且同一行含该 ID 或文件名。书目修订用字段和 field_quotes 的原句，争议用 hold，缺件用 missing。relations 中每条为 [来源ID,关系,目标ID,依据]。keep 指定相同字节的主件。若原工单要求相对某一子目录的路径，设 material_root 并把其外非馆藏项列入 aux。其余选项有 vocabulary、answers、extra、逐件 dest（library/ 下完整目标名）。工单未限制主题时再自行归纳共享规则。

## 复核与回退

- inventory.json 包含目录、来源、mode 和摘要。catalog.tsv 供交接查找，catalog.json 给出逐条证据及字段来源，relations.json 留版本依据。changes.jsonl 有变更与前后校验。verify.json、recovery.json 记录实体复核、恢复、不可用项和失败。result.json 生成基础结构，按实际 output_contract 补全后再交付。
- index.json 保存原文行及二元字符倒排。find 参数取同条记录内的交集。id:、alias:、doi:、year:、tag: 精确匹配，text:、title:、path: 支持子串，空格用引号。lookups.json 保存工单给定的结构化查询。无命中时核对索引范围与同义词，记录无法回答的原因。
- 将整个输出复制后，在新根运行 `python -B -X utf8 shelf.py verify .`。只迁移核心库可用 `shelf.py migrate . ../shelf-copy`，自定义附件另带。丢索引时运行 `shelf.py reindex .`，损坏版本先另存。换 PDF 阅读器可能导致行号和索引内容变化。
- `shelf.py restore . ../new-dir` 在独立目录复原原路径与字节，逐条核对 SHA-256，区分 copied、reused、blocked、unavailable。只还原资料路径，不重建外部账户、ACL、时间戳、空目录和侧表。回退可切回原始只读库。输入和计划不变时可重复相同命令；遇到输出被编辑、残片或重名冲突须保留现场，换空目录重建。校验以目录记录为准，不能证明目录本身未被篡改。
