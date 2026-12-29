# 使用说明 2.3

Python 3.10+，普通文本只需标准库。输入、输出、还原目录各自独立。技能根中运行下列自造小例。

```
python -B -X utf8 desk.py examples/raw demo
python -B -X utf8 demo/shelf.py find alias:旧藏号
python -B -X utf8 demo/shelf.py find tag:机械 tag:声学
python -B -X utf8 demo/shelf.py restore restored
```

示意结果见 examples/expected.json。M 和 N 旧名相同但登记独立，N 复用 M 的副本，S 是 M 的附表。4 条登记中有 3 个不同实体。恢复按原始路径核对，其中没有主题证据的一件保留待核。

## 适配实际材料

- 输入根的 case.json、task.md 为工单。支持 case 中 documents/records/files/materials 记录数组，或根部 registry、register、manifest、metadata、inventory、catalog、登记表、清单等 CSV、TSV、JSON 文件。每行用 id、path、alias 或 aliases、parent_id，必要时带 version_of、access 和书目字段。path 相对输入根。外部导出列不同时，可在工作区准备保持路径及 ID 的授权副本，保留映射和原摘要。
- 自动识别显式受限或 metadata_only 记录，禁读先于正文和摘要。仅在授权范围使用。非标准表事先设 deny 路径；aux 列明只作证据的侧表。mode 是文件属性快照，不等于完整访问控制。链接、不明权限和损坏件需回查。正文、引文及索引按原授权交接。
- 优先采纳文件给出的关键词。无关键词时可传全库 rules 或个别 assign。按相对行号 L4、PDF 物理页行 p2:L3 或原文子串定位。没有依据时待核。关键词列最多检查前 80 个提取行，正文匹配看前 400 行，简单排除否定及引用。语义、比较范围、同名作者和版本沿革仍须看原件。正文书目头优先，登记冲突保留双方，未知为 null。登记版次有误时应核实而非自动合并。
- 附件无独立主题且主件明确时沿用主件主题，证据保留 via。若工单要求独立判主题，设置 inherit 为 false。附件不借用作者、刊名或 DOI。重复摘要复用一份副本，仍按不同原号检索，恢复每条实际路径。阶段性版本只作候选关系，不同字节保留。重用旧号但路径不同的登记会加扫描号并保留原编号。
- 入口可选的第三个参数为 JSON 文件，另可设 levels（默认 primary、kind）、template（默认 {author}-{year}-{title}）、queries（名称到检索条件数组）、answers、extra（额外顶层结果）。缺作者、年份和标题分别用佚名、n.d、原文件名干。名称清除危险字符、按 UTF-8 长度截短，同名不同内容加摘要后缀。
- 受支持的普通文本编码有 UTF-8、带 BOM 的 UTF-16 和尝试 GB18030。Office 仅提取 DOCX 主文或 PPTX 幻灯片文字，表格、图形及影像需专门复核。PDF 依次使用已装的 PyMuPDF、Poppler pdftotext、pypdf 或 PyPDF2，可选安装 pypdf。无 OCR，不将无解析器、无文字层、加密和损坏混为一谈。每件抽取约 400 万字符上限。

## 查询和回退

- 复制整个交付目录。index.md 有相对链接，catalog.csv 同时用作操作日志和机器检索依据。find 按空格分隔的条件取交集，空格短语加引号。id、alias、tag、parent 和 doi 精确匹配，普通词搜登记内容，text: 仅查归档的 UTF-8 纯文本前段。reindex 从核验后的 CSV 重建丢失的阅读目录。一次恢复测试会逐件比较 SHA-256，区分 copied、same、unavailable 和 blocked。独立副本无法还原权限、时间戳或远程系统状态。
- 保留源库可直接切回。相同输入重跑会复用已验证副本并保留修订过的 result.json。计划、问题、材料、登记或命名有变化时请另建输出目录。已有目标不同、写入中断或目录不完整时保留现场，重跑同批或另建空目录，勿覆盖未核实材料。新旧 catalog.csv 可按 ID 核对源路径、目标、主题与摘要。
