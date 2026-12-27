# 复跑与边界

## 先跑一个例子

在作品目录执行，输出选择不存在的目录。材料是自写示例。

```sh
python -B -X utf8 ledger.py build examples/input demo --plan examples/plan.json
python -B -X utf8 demo/lookup.py 冷却 --kind card --tag 采样
python -B -X utf8 demo/lookup.py --kind card --include-review
python -B -X utf8 ledger.py verify demo --root examples/input
```

示意结果中，读者问是否可缩短冷却。m1 的前缀指向东站第 2 行，m2 有两处候选，暂缓引用。两条都不能证明可以缩短。用 `python -B -X utf8 examples/selftest.py WORK` 在已有可写目录复验更多情况，示例的疑点会保留为 partial。

## 先读原件再回答

工单用任意资料目录、不同述语或缺原批注时，优先核实原件、权限和每个问题所需产物。可以在 work 先建一个临时库。

```sh
python -B -X utf8 skill/ledger.py build input work/preview --overview
python -B -X utf8 work/preview/lookup.py "检索词" --kind passage --short
```

读命中页、行和周边原句再走 SKILL.md 的 read 流程。批注类型、颜色、作者和原意见回看 work/book/ledger.json 的 cards，原文片段在 evidence。页码从 1 开始，start 包含、end 不含，按当前文本流 Unicode 码点计数。PDF 使用未旋转页面、左上原点的点坐标。分页不确定时用 segment 和行号。不要将重排的 HTML 或 DOCX 文本流位置直接当作源码索引或排版页码。

## 一次成稿

read 读取输入根、补答文件与输出目录。在补答文件旁建 book 暂存目录。输出中的 book 只包含索引、查询器以及按需恢复件和人读笔记。已有产物时换新工作和输出目录，核验后再切换。若需只交自定义文件或另有严格结构，也可用传统两步法。先运行 ledger.py build input work/prep --handover output/book，再执行 finish.py work/prep input work/reply.json output/result.json --handover output/book。两步法只组装结果，不把事后补答写回索引。两者均需 Python 调用。

- _refs 支持文件路径与行号。长行可写 `{"path":"库/a.txt","line":5,"quote":"逐字片段"}`。默认只取行首 126 字符，clipped 表示有截取，需再确认原句。多页同一行号须明确页码。读者批注按原件或同族同版本且同哈希副本上的字符重合关联，保留原归属，提取到不等于作者认同。
- 回答和引用一起写入可检索的 note。查询会同时返回原问题、回答、支持及反向证据和读者意见。筛选某一版本的笔记时，保留该条笔记引用的其他版本作为对照。无引用的笔记只在 --include-review 下可见。没有规定问答字段时，可在补答里用 _notes 数组，行内自定 id、question、answer、_refs。常规 cards、inventory、edges、operations、handover、status 按契约组装，键名不同用 `"_map":{"files":"inventory"}`。自定义字段从补答传入，避免覆盖自动生成的同名数组。
- 登记可用 JSON、JSONL、CSV 或 TSV，按原行映射到 documents、marks。文档字段为 path、doc_id、version、status、permission、expected_sha256、aliases、title 等。标记提供 path、id、type、quote、prefix、suffix、page、line、author、color、tags、comment 或常见 Web Annotation 文本选择器。位置与引文冲突、多处命中、版本不符、OCR 和缺原件留待核查。原文中的数字、正负号与单位须逐项核对。
- plan 示例为 `{"deny":["限制目录/*"],"sidecars":{"导出.csv":"marks"},"legend":{"黄":"复查"},"documents":[{"path":"a.md","version":"3","status":"current","basis":"管理记录第3行"}],"queries":[{"id":"s1","query":"采样","kind":"passage"}]}`。只有已核实的管理关系才填入。非标准权限先显式 deny。登记可给 auto=false 停用自动映射，批注路径前缀可用 bases 显式提供。附加 reviews 按唯一批注 ID 给 purpose、summary、follow_up。links 需要 left、right 两个明确定位的异源批注 ID 和 type、basis。不凭同一个词连边。
- 实查可带 --tag、--doc、--source、--author、--since、--until。多词空格分隔默认全匹配，--any 放宽。题名查 document，正文查 passage。除人工实查外，read 会复读笔记和登记的 queries 或工单 searches，记录操作。清点输入与输出数量、问题 ID、冲突理由和实际恢复路径，确认交接人按命令能从证据回原文。verify 检查输入哈希、恢复件、索引和原生批注定位。它不判断语义，仍须回读最终答案。

## 依赖与限制

2.2.0 版基于 Python 标准库含 sqlite3，支持纯文本、静态 HTML 和基础 DOCX 标记。PDF 原生标记和四边形定位需已有 [PyMuPDF](https://github.com/pymupdf/PyMuPDF)（AGPL 或商业许可），允许安装时可用 `python -m pip install PyMuPDF==1.26.3`。缺组件时 pdftotext 只能降级读取文字。图像和无文字页可在 build 加 --ocr chi_sim+eng，需 [Tesseract](https://github.com/tesseract-ocr/tesseract) 和语言包，机器识别及手写待核。复杂双栏、断词、跨行、不同坐标系、长行分块与匿名标签可能漏检。全量归档、外部文献检索和科学结论裁定不在工具范围。文档单件上限 128 MiB，不跟踪符号链接。


