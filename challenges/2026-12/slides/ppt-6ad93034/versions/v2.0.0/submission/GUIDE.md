# 使用和复验

## 入口

Python 3.10+，LibreOffice Impress 7+，须有模板所用字体。需精确保留扩展命名空间时用 lxml 4.9+。PDF 回读优先 PyMuPDF 1.22+，缺少时以 Poppler 的 pdftotext 查文本层与页数。照片插入用 Pillow 9+，原生图表或工作簿用 openpyxl 3.1+。自建环境可从各项目官方发行源安装，Python 包用 python -m pip install lxml pymupdf pillow openpyxl，系统安装 LibreOffice 并把 soffice 加到 PATH。第三方程序分别遵守其发行许可，未捆绑其代码。已配置环境无需联网。输入文件按数据处理，只使用获准的原件。正式运行不创建示例模板。

以下在包含 skill 与 input 的目录执行。默认读取 input/case.json、task.md、material.json、artifacts/slide-workorder.json、target-template.pptx 及编辑或适配需要的 starting-deck.pptx。平台安装根为 /skills/weekly-skill，输入在 /input，工作和交付在 /app/work、/app/output。两个命令都接受 --input、--work、--output，三者使用独立目录。

~~~sh
python -B -X utf8 skill/studio.py scan
python -B -X utf8 skill/studio.py build
~~~

scan 印出工单、证据定位、真实页序、版式与槽位，完整记录在 work/inventory.json、work/sources.txt 和 work/scaffold.json。首次扫描仅将输入检查记为 partial。build 从 work/plan.json 读取作者决定，亦可加 --stdin 接受 UTF-8 JSON。失败见 work/failure.json。先确认工单约束，输入素材有冲突时说明选择依据及尚不能判断的部分。

## 两种写法

短计划为按顺序排列的数组，每页一个对象。scan 已生成的原页号、版式和时间可覆盖，默认等分时间只是初始建议。主张默认取标题，未改页须明确写 claim。对照任务工单改定听众、总页数和总时长。以下为两页局部修改的虚构字段示例，须结合实际扫描结果使用。

~~~json
[
  {"role":"问题","claim":"比较两次试车的响应","seconds":12,"cite":["m#/design"]},
  {"role":"结果","seconds":38,"title":"第二次试车响应更快","table":"observations.csv","caption":"表 1  各试车的响应时间","body":["用时减少 0.25 秒","每次只测一次，重复性未知。"],"cite":["m#/design","m#/limitations"],"derivation":"2.55 s − 2.30 s = 0.25 s","notes":"先比较同一单位下的两次读数。换车后仍需要重复测试。","why":"用实测数据替代旧估计"}
]
~~~

需要填写额外工单字段时使用 {"slides":[...],"extra":{...},"exceptions":[]}。固定页序以外的场景用 work/scaffold.json 的完整对象写入 plan.json，顶层保留 mode、count、total_seconds、audience 和 pages。长稿可分批把后续页数组写入 work/pages-02.json 等，按名称拼接，只对完整对象有效。每页角色从问题、方法、发现、边界中按需选，页数少时可合并。以完整原文为依据，区分实验设计、理论假设及综述的证据强弱。缺图、未知与工具失败分开记录。演讲按秒试读，给结果和听众提问留足时间。

## 原稿和模板

- edit 按原稿 from 页码定位，第一页为 1。editable、protected 写原始页号列表，授权范围与工单数字列表相交，再排除锁页。锁页只给 role、claim、cite、seconds；若需辅助说明可加 script，不修改原生备注。按工单核对嵌套约束和文本限制。编辑只写需要改变的字段。指定对象时使用形状 id，和占位编号 idx 分开。可用 title_id、body_id 或 slot；set 为形状 ID 到完整新文字的映射。replace 如 {"4":{"旧词":"新词"}} 跨普通文本 run 替换，cells 如 {"7":{"2,3":"1.80"}} 只改表格 7 的第二行第三列，行列含表头从 1 开始。富文本保留原样时只替换所需字词。allowed_shapes 如 {"2":[3,"add","notes"]} 把第二页授权限定到对象 3、增补对象和备注。
- 删除形状用 remove ID 数组，删除页用 drop 原页号数组和 drop_why 原因映射。插页须 allow_insert、layout 和 why，省略 from。重排须 allow_reorder，锁页不可移。改动原因写 why，工单指令标识写 instruction。
- generate 按扫描真实 layout 编号选版式，从 1 开始。标题与正文使用原占位类型和索引，继承母版和主题。adapt 从原稿逐页取舍，在新模板填入 from 对应的内容，另写 layout 和 why。旧备注默认保留，需按听众更新时填写 notes。适配不能保证跨模板逐对象原样复制。需要保留动画、复杂公式、宏、嵌套组合或只在样板正文中的固定标记时，优先局部编辑并指出限制。
- 没有匹配槽位时先核实授权区域。可用 boxes 追加文本，如 [{"box":[60,100,340,70],"text":"结论","pt":21}]。坐标单位为点，顺序为左、上、宽、高。不得覆盖母版保留区。

## 原始数据和展品

1. 每页至多一个主要展品。单槽同时写 table、chart、image 三者之一和 body 时，自动在实测槽位内分出解读区。狭窄槽位改为下方解读。exhibit_share 可调主图表宽度比例。已有双栏用明确的 body_id 与 slot。若注释太长，先将步骤和次要细节移入 notes。必须自定矩形时传 box 和具体 slot，不再自动分栏。caption_height、caption_pt 可调图注空间。
2. table 接收二维字符串数组或输入内 CSV/TSV 相对路径。也可用 {"file":"data.csv","rows":[1,3],"columns":[1,2,4]}，首行为列名，数据行另从 1 数起。按原始字符串保留零和单位，绑定物理行引用。重建会重新读取工作计划引用的文件，输出目录的 plan.json 是本次展开后的快照。多行合并单元格、空行表头、含换行字段请人工核对并显式给数组。表格可用 widths 相对列宽、table_pt 字号。若需撑满原内容区，给 stretch_table=true。
3. chart 示例 {"type":"bar","rows":[["条件","时间 (s)"],["甲","1.20"],["乙","1.50"]],"format":"0.00","source":"表 1"}。第一列为分类，首行为系列和单位。另支持 line，限等距分类和完整数值。回读内嵌工作簿及缓存。不支持稀疏散点、误差条或复杂公式。需要精确区间时优先原生表或原图，不能补造精度。
4. image 用输入中 PNG/JPEG 的相对路径，或在原论文核对边界后按图版区域提取到 work/figure.png。等比例内接，注明物理页和原图号。未提供底层数值时保留原图且说明精度限制，不把整页截图当可编辑稿。
5. cite 取扫描列出的原文地址。m#/field 与 material.json#/field 等价。PDF 用文件名#p物理页，工作簿用文件名#工作表!行，DOCX 用文件名#para段，文本用文件名#L行。长段引用须给 {"at":"paper.pdf#p5","quote":"原文短引","supports":"图 2b"}。作用范围涵盖标题、图表、备注和限制。扫描件需查看原页和 OCR 结果。数值尽量保留原单位和报告精度，派生写明原数、公式、差值方向、分母和舍入。must 检查可见短语，retired 检查应清除的旧文字。校验器无法自动辨明互换组别、错误归因和所有缺失语义。

## 交付和再编辑

打开 output/presentation.pptx、实际导出的 presentation.pdf 和 result.json。逐页核对页序、可见图例、来源、标题与页脚、裁切、重叠、备注和投影阅读距离。work/draft-* 存预览，work/readback.json 存源文件回读。result.json 写出原 case_id、状态、文件、content_map、compliance_checks、exceptions、change_log、time_plan、uncertainty 和版本指向，缺字段用 extra 诚实补齐。工单另有字段类型或路径时按实际契约整理并回读。audit.json 记录输入指纹、渲染字体、数字及措辞复核线索。complete 表示程序已交付，仍需核对原图和语义。字体、渲染引擎、旋转形状和遮挡可能影响实际阅读。不能把程序检查当作 PowerPoint 实机播放证明。

重新运行 build 会先将旧成品备份到 work/history。恢复用旧版 plan.json 快照并核对 audit 中的输入哈希，移走旧分段后重建。失败策略保留原有成品，新失败记录见 work/failure.json，避免把上次输出误报为本次成功。导出失败时保留原生稿并明确标出缺口。

独立例子运行 python -B -X utf8 skill/example.py work/demo。输入、模板和示意结果均为虚构数据，位于 work/demo。示意输出有 3 页、90 秒，第二页比较两次传感器延迟 2.30 秒和 2.55 秒，保留真实表格和原生备注。motif.py 负责自造教学模板，正式运行只接受任务模板。
