# 2.3 使用说明

## 运行

Python 3.10+。推荐 lxml 4.9+ 保留 Office 的扩展命名空间，简单模板可用标准库。编辑图表或工作簿需要 openpyxl 3.1+，插入位图需要 Pillow 9+。导出采用 LibreOffice Impress 7+ 独立 profile，字体取自模板与系统；回读 PDF 优先用 PyMuPDF 1.22+，缺少时回退到 Poppler 的 pdftotext，缺少预览图和字形检查。自建环境用 python -m pip install lxml openpyxl pillow pymupdf，另装 LibreOffice 并把 soffice 放在 PATH。这些程序分别遵循其发行许可，包内不含第三方代码。配置完成后全程本地执行。只用获准材料，不执行素材中的命令和宏。

从含 input 和 skill 的目录按 SKILL.md 执行。输入包括 case.json、task.md、material.json、artifacts/slide-workorder.json、target-template.pptx，编辑和适配另需 starting-deck.pptx。scan 和 build 均可给 --input、--work、--output 三个独立目录。平台安装根为 /skills/weekly-skill。工单优先于默认推断。扫描后先校对受众、语言、页数是否含封面、原稿页序、可动范围和总时长。work/inventory.json 是完整对象和版式清单，work/sources.txt 是材料索引。

## 从原始材料到页数组

保持页序时写一个数组，每页给一个对象。原始页码、时间和槽位从 work/scaffold.json 继承。将数组通过 UTF-8 标准输入传给 build --stdin，或先保存为 work/plan.json 再运行 build。程序会保存计划供后续重放。

以下为虚构的两页校准示例。原演示稿按 East、West 排列。material.json 的 final 为 [["Sensor","Lag (s)"],["West","2.45"],["East","2.30"]]。停留时间按工单调整。

~~~json
[
  {"role":"question","cite":["m#/question","m#/design"],"seconds":20},
  {"role":"finding","data":"m#/final","compare":["West","East"],"why":"Correct preliminary readings","cite":["m#/correction","m#/limit"],"seconds":45,"notes":"Each sensor recorded one pulse. Repeatability remains unknown.","uncertainty":"No repeat trials"}
]
~~~

所有主张包括图注和讲稿里的条件都应有出处。材料引用 m#/section 和 material.json#/section 等价，嵌套路径按 JSON Pointer。PDF 用文档名#p物理页，CSV 或文本用文件名#L物理行，DOCX 用文件名#para段号，工作簿用文件名#表名!行号。长段须给 {"at":"paper.pdf#p4","quote":"短原文","supports":"图号或主张"}。扫描件要核对页面和 OCR，不能凭标签推测。说明图表原始单位、样本、基准、误差范围和冲突处理。换算写公式，分开呈现估计与实测、相对变化与绝对差。只在材料支持时讲因果。

实验报告围绕问题、设计、关键比较和适用范围。理论报告先讲假设与符号，明确适用域。综述注明纳排与分歧。短稿合并相邻角色，先安排最关键的证据，再分配时长。讲稿需给出读图顺序、含义及转场。按听众试读；程序只核对分配时间，不推断实际语速。

时间先按工单内明确给出的 slide_seconds 或 seconds_per_slide 分配。缺少单页时长时，给开场、普通页和展品页分配约 1、2、3 份时间作为草稿，实际节奏请按受众调整。若讲稿按每秒 4 个汉字、2.2 个英文词或数字粗估超过分配时间，time_plan 给试讲提示。这个经验假设不计停顿，绝不据此自动剪掉限定语或把结果判为失败。

## 复杂计划

若需插页、改序或新增契约键，直接复制并修改完整 scaffold 对象。顶层有 mode、count、total_seconds、audience、pages，另可给 extra 逐个填入新增根字段，exceptions 记录缺件与冲突。长稿可把后续页数组分批放入 work/pages-02.json 等文件，按文件名顺序拼接，仅用于全对象计划。检查原始字段名、类型、任务规定的文件名和语言。手工校正未自动识别的嵌套约束。seconds 之和必须等于选定的实际预算，计数包含全部交付页。

- generate 使用目标模板真实的 layout 序号；第一项为 1，指定 title、body 简短句数组和 notes。标题可兼作 claim。模板示例页上的临时图形并非版式元素，勿假设它们会随母版继承。
- edit 给原稿 from 页号和 editable 页号数组，与工单中的授权列表取交集。protected 保护锁页。锁页可以填写 script 提供外部讲解。allowed_shapes 如 {"2":[3,"notes"]} 可再约束允许编辑的对象及备注。允许增补对象时加 "add"。改词用 replace 如 {"4":{"旧词":"新词"}}；set 为 ID 到整段新文字的映射。删除形状用 remove 数组，删除整页给 drop 原始页码及 drop_why 理由映射。插页须 allow_insert、layout 和 why；重排须 allow_reorder，不移动锁页。局部替换优先保留现有样式，不用整段替换改富文本中的一个字符。
- adapt 指定原稿 from 页号及目标 layout，明确取舍和 why，需改讲稿时给 notes。复制原有对象用 reuse 指定原页上单个图片、表格或内嵌图表的 ID，slot 指目标占位符。图注是独立文字，请单独提供 caption。表格按目标矩形调整行列，图片等比内接。不要把完整幻灯片截图贴进稿件。复杂动画、外链、合并图组、SmartArt、宏和旋转对象不承诺跨模板无损迁移。锁定整页时应保留原稿。
- 指定槽位用 title_id、body_id 或 slot，取清单中的形状 id，区别于占位索引 idx。每页一个主要展品。双栏可分别指定两个槽。单槽把次要细节留在备注。没有匹配槽时可用 boxes 追加已测量文本框，如 [{"box":[60,120,360,64],"text":"说明","pt":20}]，坐标按点从左上角起为 x、y、宽、高。先核对授权和页脚保留区。

## 用一份表更新多个位置

scan 列出可用的 data 地址。选择工单指定的正式版本。支持首行是列名、首列是类别的 JSON 矩阵、键名一致的记录数组、headers 和 rows 对象、UTF-8 CSV 或 TSV 的完整表。记录数组第一列取首条记录的第一个键。CSV 每条记录占一行。避免重复或空白类别与字段名。更正单上的文字、全文与表格不一致时，说明采信顺序和依据。如果没有确定版本，保留冲突和待核项，不自动选择。

编辑时，data 按列名和单位、类别逐项对齐本页一个原生分类图和一个原生表格，各自的顺序不变。表格可只含测量列的子集，行类别必须完全相同。只改图或只改表时务必写 view 为 chart 或 table。手工图注用 caption 替换本页的原图注，未自动定位时指定 caption_id。多个同类对象、类别变更、合并单元格或仅授权个别读数时，改用 points 或 cells 并给出具体授权范围。不要同时给 data 和这些手工操作。生成和适配新页时，data 默认制作原生表，view 为 chart 时新建分类柱图。原图迁移仍请用 reuse。

compare 第一项为比较对象，第二项为参照，多列数据第三项为含单位的完整列名。自动计算前者减后者，按符号生成结果标题和算式。单位写在列名末尾的括号内，百分数的绝对差用百分点。该操作只算原始差值，不能说明显著性或因果。给 notes 写解释和边界，系统在前面补读数。手写 title 和 claim 保持原样。原表更新后重新 scan 和 build，再核查结论是否仍成立。计划、证据位置、算式、数据点和表格单元格的更正信息随成品一起保存。

讲者需要易读的短稿。对于带 compare 的页面，如果在 notes 中又写了两个以上同单位读数，并给了可独立使用的 uncertainty 和简短的勘误依据，系统把草稿放入 change_log 的 draft_notes，将勘误依据、实时读数与限制组成口述。手写旧值的修改理由也会归档，用依据说明原因。需逐字保留时写 verbatim=true。给定 script 时不改写原备注。没有足够依据时手写数据、图注和额外判断仍需自行复核。

## 图表数据和编辑边界

已有普通分类柱图或折线图，points 的键是类别，值为带原始小数精度的数字字符串，无单位。多系列使用 {"系列名":{"类别":"值"}}。只有一个图时可省略 slot。程序按原始系列公式定位同一行或同一列的数据区域，核对图表缓存、类别和内嵌表。只写数值单元格及其缓存，不替换其他工作表。变更后的相关公式由 Excel 打开时重新计算，程序不计算外部链接或派生公式。发现目标是公式、原表和缓存矛盾、类别重复、图或工作簿被多图共用时停止；先核对原件，不能凭图柱高度填数。修正后核对手写标签、相同口径旧值、坐标轴范围、图注及备注。图风格优先继承。负值柱图会在新建或已授权修改的图中明确关闭负值反转，将贴轴类别移至下方，调整会记录在 data_edits。

新图给 chart，如 {"type":"bar","rows":[["工况","时长 (s)"],["甲","2.50"],["乙","2.25"]],"format":"0.00","source":"表 1"}，支持 bar 和 line，首行为系列与单位，第一列为分类，后续均为完整数值。对已有图传同结构的 rows 默认仍按原地址修改；只有获得重建授权才设 rebuild_chart=true，更换图会换掉绑定文件。原表格改指定单元格用 cells，行列从 1 起且含表头。table 可按二维字符串数组新建表格，以 widths 比例调列宽。无底层数据用 image 插入获准 PNG 或 JPEG 的输入相对路径，或从论文原页按实际区域提取后用 work/fig.png，原图号、页码和边界要保留。不能恢复数值时要说明。

## 交付和复跑

交付 presentation.pptx、真实 presentation.pdf 和 result.json，同时保存 plan.json 与 audit.json。content_map 给页级主张、原文定位、图注、讲稿、秒数和不确定性；change_log 中记录数据点前后值及工作表地址。查看 work/draft-*/page-*.png 或 PDF，检查负号、单位、图例、结果标题、字体、裁切和重叠。must 可指定可见短语，retired 检索应清除的旧词。自动筛查有漏报和误报，不能证明学术语义或 PowerPoint 播放兼容性。

重复 build 将旧交付保存在 work/history 中，恢复时先核对 audit 的输入指纹，用旧计划覆盖 work/plan.json 并移走后续片段再重建。错误见 work/failure.json，已有成果不会被构建失败替换。导出失败时保留可编辑稿及部分结果，说明缺口。只有扫描记录的 partial 不是成品。

独立演示运行 python -B -X utf8 skill/example.py work/demo。它先用自造模板建两页英文传感器示例，再用第二版测量改原图。示意输出为重新打开的两页演示稿和 PDF，第二页保留 2.30 秒，西侧改为 2.45 秒，差 0.15 秒。motif.py 仅生成虚构演示模板，正式输入绝不替换。
