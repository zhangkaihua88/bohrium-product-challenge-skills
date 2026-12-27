# 科研论文解析 v2.0.0

## 好任务

论文中一格跨了几个子列、一个量的指数是否为上标、表格读完后应该接哪段正文，都会影响后续引用。这个 Skill 让读者拿到一份按页可连读的论文和可按行列回查的数字。同一 PDF 的原始转录、版面推断和待确认读数分别保留。

## 好作品

按 SKILL.md 运行 scripts/parse.py。默认从 /input 读取 case.json、task.md 和真正的 PDF，工作记录在 /app/work，成品在 /app/output。最短本地例子可在本目录执行以下命令，demo 请使用新目录。

~~~sh
python -B examples/demo.py demo
python -B scripts/parse.py --input demo/input --work demo/work --output demo/output --verify
~~~

示例生成的 case_id 为 demo。sample.pdf 含两段双栏与通栏标题、合并表头和冲突读数、一张只画水平线且乱序写入的三列表。reading.md 可直接阅读，result.json 依照示例字段输出，structure.json 记录物理页和原文坐标。下方为示例输出片段。

~~~json
{"case_id":"demo","status":"partial","tables":[{"page":2,"cells":[{"anchor":"r3c3","text":null,"alternatives":["4.6","4.8"]}]}]}
~~~

**处理方法。** 先用左右行群的纵向重叠找栏隙，遇到跨栏区域时读完上方各栏。把表格当作占据原位的区块，题注与表格一起回填。对完整网格保存真实合并跨度。对仅有水平线或无框的表，结合题注、重复横边、行基线和靠左、居中、靠右三种对齐推断行列。部分横线帮助区分多层列头。保留所有原始字形和上下标位置，标明缺格、冲突与可能损坏的科学符号。正文、摘要、图题和参考文献可按行号查原件。新任务特有的解释、无从推断的嵌套契约和图像复核由调用 Agent 完成。

**运行条件。** Python 3.9+，本地测试 3.13.1。首选 [PyMuPDF](https://github.com/pymupdf/PyMuPDF) 1.26.3，可在自备环境 pip install PyMuPDF==1.26.3，按 AGPL 或商业许可使用。没有时使用 [Poppler](https://poppler.freedesktop.org/) 24.03.0 的 pdftotext 和 pdftoppm（Linux 软件包 poppler-utils），不具备精确字形与格线信息。示例生成需 PyMuPDF。扫描件可选 [Tesseract](https://github.com/tesseract-ocr/tesseract) 5 和语言包。可选 jsonschema 4.18+ 检查嵌套契约。默认离线运行，不改原件。

## 好效果

示例脚本按生成时的真实顺序核对 13 行。按纵坐标再横坐标排序有 5 行位置正确，本方法为 13 行。另核查合并表头、保留叠印备选、恢复全部 15 个水平线表格位并检查 Markdown 逐行数值。可更改示例数据再次实跑。

另用两个自主构造的仪器测量文档比较前后版本。旧版在两份文档中都没有输出成形表格。新版分别恢复 40 个和 50 个逻辑格，包含单位、表头与负数，正文顺序、题注位置与交替页眉另行核对。此项是本地脚本对照，仅说明这些版式下的结果。对结构图、跨页表、复杂公式、旋转页及低清扫描件须核对原图。置信不足时只保留有依据的原始片段，并说明需补充的证据。
