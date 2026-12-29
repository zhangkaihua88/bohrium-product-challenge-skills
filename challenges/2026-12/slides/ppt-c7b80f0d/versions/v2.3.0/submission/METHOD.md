# 制作和复核　2.3.0

## 开始

Python 3.10 以上，建议 `python -m pip install pymupdf lxml pillow`，另安装 LibreOffice Impress 和所需字体。无 PyMuPDF 时需 Poppler 的 pdftotext、pdftoppm、pdffonts，自动 PDF 图表定位会受限。读取 PPTX 和生成工作簿只用本地程序。依赖按各自许可另行安装。无需网络和额外模型。

每例独立建目录。输入含 case.json、task.md、实际 PPTX 或 POTX 以及论文。三目录可用 `--input 输入 --work 工作 --out 输出` 指定。case 顶层或 constraints 常用 audience、slide_count、duration_seconds，也可给 max_slides 和 max_seconds。模板和论文多于一份时检查自动选择的文件，必要时在计划中指定 template，按来源编号分别引用。无法辨别模板时先 scan 查看目录与占位符。JSON 内嵌长材料可在本地建立工作副本，按原字段路径单独转存为文本，记录其来源。

```bash
python -B -X utf8 skill/deck.py
python -B -X utf8 skill/deck.py revise <<'JSON'
{"1":{"title":"玻璃透光率会变吗？"},"risks":["缺少室内对照"]}
JSON
```

PowerShell 可用 `Get-Content -Raw -Encoding utf8 edits.json | python -B -X utf8 skill/deck.py revise`。首次不需要 edits.json。无参数会重建初稿，修改后使用 build 以免覆盖已做的编辑。

## 选择和引用

程序从全文中按篇章位置、句子完整性和比较条件筛选问题、做法、结果、相反方向的观察与限制。它没有完整的语义理解能力。先看哪项结论影响听众的决定，检查原文是否直接支持，尤其是摘要说成功、正文只在一部分场景成功的情况。首稿保存原文语言。跨语言演讲需主动翻译，方法名、物理量和精度按原文。不得把训练表现当测试表现、把中位数当最差值、把运算次数当实测时间，或把缺失误差范围解释为显著。用备答说明替代解释和还缺什么信息。

work/full.txt 按材料、物理页和提取行编号。work/reading.txt 供定位，work/tables.txt 提供原始行号。D1:6-9 是第一份材料的第 6 至 9 条记录，D1F2 和 D1T3 自动插入图 2 与表 3，D2DATA 表示独立 CSV。只有一份材料时可省略 D1: 或图表前缀 D1。证据用空格分隔，一页一个图表，可附多段引用。选择图表前核对原件，尤其是多栏、跨页、脚注和复合表。无法确认标为 cite only。不要从照片估读精确结果。

- 页面计划包含 title、refs、body、notes。可选 qa 为答疑时补充的证据，单独写入原生备注。用 seconds 设置特定页的秒数。自动分配依据为每秒约 3.4 个中文字或 2 个英文单词，另留读图时间。此估计需要真人试讲。
- 保留 scan、build 和 build --stdin 入口。已准备好自写计划时可用 `{"slides":[["标题","D1:2-4","屏幕短句","这段话口头解释证据和局限。"]]}`，每页可加第五个选项对象。revise 面向自动生成的对象计划，直接修改逐页文件后也可用 build。
- 展示表的部分行用 `"rows":[1,3]`，从第一条数据起计，页下注明节选。focus 按展示顺序强调一行。明确要求柱图时在表格页加 `"chart":"column"`。多系列用 `"chart":{"x":"负载","y":"耗时（ms）"}`。混合单位和误差列优先保留表格。复核工作簿、横纵轴与零线，勿交换类别或把原表说成原图。
- 手工表用 `"table":[["条件","用时（s）"],["基线","6.0"],["方案","4.5"]]`。原图可用 `"figure":{"file":"paper.pdf","page":3,"crop":[60,100,320,280],"alt":"图 1，原图示意"}`。区域为物理页左上角起的点，须保留轴、单位和图例。此时 refs 仅填记录号。等比裁取保留像素，不能逐项编辑图内曲线。只用获准使用的材料。
- 变更 refs 会清除旧的图表选项，需在同一次编辑中提供新选项。保持原底稿顺序时沿用匹配的版式与锁定形状。改变页序时选 sample 样页序号或 layout 版式序号。keep_shapes 可额外列出指定形状名。无法无损保留任意动画、外链、复杂图层或宏。模板缺失须先说明，仅获准时使用替代模板。

## 验收

output/ 的 result.json 记录 case_id、状态、页级主张和来源、秒数、修改与版本。详细摘录及位置在 evidence.json。自定义输出字段可用 `"fields":{"source_deck":"$deck","claims":"$page_map"}`，原契约要求复杂类型时按原文处理。deck_name 和 preview_name 可改变交付文件名。核对 talk.pptx、talk.pdf 与 work/render 的实际页面，复核标题、页脚、单位、遮挡、缺字、表格裁剪及讲稿可听性。研究本身的局限写 risks，尚缺图片或仍待解决的交付项写 unresolved。partial 保留可信成品，缺材料为 missing_input，脚本失败为 failed。失败重建查看 work/error.json，切勿将旧文件当作新结果。

## 可复用合成示例

运行 `python -B -X utf8 skill/demo.py work/demo` 生成原创光学教学例和人工讲者稿，再运行 `python -B -X utf8 skill/deck.py --input work/demo/input --work work/automatic --out work/automatic-output` 对比自动初稿。示意结果为 `{"case_id":"optics-demo","editable_file":"talk.pptx","preview":"talk.pdf","total_seconds":120}`。核对同一批 6 块玻璃、520 nm、84% 与 78% 两次中位数、缺少室内对照。将记录号改成不存在的编号后 build 应拒绝。更新字体和渲染器后重做导出检查。
