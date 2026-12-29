# 2.2 使用说明

## 运行

Python 3.10+。推荐 lxml 4.9+ 保留 Office 的扩展命名空间，简单模板可用标准库。编辑图表或工作簿需要 openpyxl 3.1+，插入位图需要 Pillow 9+。导出采用 LibreOffice Impress 7+ 独立 profile，字体取自模板与系统；回读 PDF 优先用 PyMuPDF 1.22+，缺少时回退到 Poppler 的 pdftotext，缺少预览图和字形检查。自建环境用 python -m pip install lxml openpyxl pillow pymupdf，另装 LibreOffice 并把 soffice 放在 PATH。这些程序分别遵循其发行许可，包内不含第三方代码。配置完成后全程本地执行。只用获准材料，不执行素材中的命令和宏。

从含 input 和 skill 的目录按 SKILL.md 执行。输入包括 case.json、task.md、material.json、artifacts/slide-workorder.json、target-template.pptx，编辑和适配另需 starting-deck.pptx。scan 和 build 均可给 --input、--work、--output 三个独立目录。平台安装根为 /skills/weekly-skill。工单优先于默认推断。扫描后先校对受众、语言、页数是否含封面、原稿页序、可动范围和总时长。work/inventory.json 是完整对象和版式清单，work/sources.txt 是材料索引。

## 从原始材料到页数组

保留页面顺序时，输入仅需每页一个对象，从 1 排到末页。原始页码和槽位由 work/scaffold.json 继承。以下为虚构示例，第二页只有一个变化的读数。时间与内容均以实际工单为准。

~~~json
[
  {"role":"question","claim":"Compare pulse lags","cite":["m#/question","m#/design"],"seconds":20},
  {"role":"finding","title":"The west sensor took 0.15 s longer","points":{"West":"2.45"},"why":"Use the corrected lag","cite":["m#/initial","m#/final","m#/limit"],"seconds":45,"notes":"Read both lags in seconds. One pulse per sensor does not establish repeatability.","derivation":"2.45 s − 2.30 s = 0.15 s","uncertainty":"No repeat trials"}
]
~~~

所有主张包括图注和讲稿里的条件都应有出处。材料引用 m#/section 和 material.json#/section 等价，嵌套路径按 JSON Pointer。PDF 用文档名#p物理页，CSV 或文本用文件名#L物理行，DOCX 用文件名#para段号，工作簿用文件名#表名!行号。长段须给 {"at":"paper.pdf#p4","quote":"短原文","supports":"图号或主张"}。扫描件要核对页面和 OCR，不能凭标签推测。说明图表原始单位、样本、基准、误差范围和冲突处理。换算写公式，分开呈现估计与实测、相对变化与绝对差。只在材料支持时讲因果。

实验报告围绕问题、设计、关键比较和适用范围。理论报告先讲假设与符号，明确适用域。综述注明纳排与分歧。短稿合并相邻角色，先安排最关键的证据，再分配时长。讲稿需给出读图顺序、含义及转场。按听众试读；程序只核对分配时间，不推断实际语速。

时间先按工单内明确给出的 slide_seconds 或 seconds_per_slide 分配。缺少单页时长时，给开场、普通页和展品页分配约 1、2、3 份时间作为草稿，实际节奏请按受众调整。若讲稿按每秒 4 个汉字、2.2 个英文词或数字粗估超过分配时间，time_plan 给试讲提示。这个经验假设不计停顿，绝不据此自动剪掉限定语或把结果判为失败。

## 让报告可以现场追溯

改写已有整段标题、表格文字或备注时，若文字的所有非空 run 都绑定同一链接，工具保留绑定和目标。文中只有部分词带链接、各段跳到不同页面时，用 replace 精确改词，避免将链接铺到别的文字上。更新同一页内部的普通文本不会触及其他页。适配模式可按 from 映射原来整段标题的内部跳转，目标页须唯一保留。不能推断混合跳转、外部网页或自定义动作的迁移意图。

新写入的原生备注会添加本页时长，以及对应引文中直接出现的图表号，缺少时用来源地址。讲稿只需撰写口述部分，不用把长出处、逐行计算都塞进备注。若明确要求逐字保留新备注，设 verbatim=true。想保留技术说明同时短讲，可把短稿写进 script，详细备查写进 notes。两者一起提供时，备注先放短稿，再放备查；只写 script 不会改原备注。未授权的原稿备注保留。明确规定的逐页秒数逐项核对，不用总时长相同掩盖错配。

在演示稿上实际检查跳转，尤其是重排后。content_map 中的 links 给出对应形状和目标页。PyMuPDF 可用时，audit.json 的 render 记录导出件书签及内部链接目标。LibreOffice 有时漏掉标题形状的点击动作。若页数一致、整框文字吻合、标题只有一个明确内部动作且不覆盖现有链接，程序可在 PDF 原标题框上补回原目的页，记录在 title_annotations，并重新打开核对。目标缺失时会提示。仍需分别试播 PDF 与 PowerPoint，尤其是同页有多处跳转时。

## 复杂计划

若需插页、改序或新增契约键，直接复制并修改完整 scaffold 对象。顶层有 mode、count、total_seconds、audience、pages，另可给 extra 逐个填入新增根字段，exceptions 记录缺件与冲突。长稿可把后续页数组分批放入 work/pages-02.json 等文件，按文件名顺序拼接，仅用于全对象计划。检查原始字段名、类型、任务规定的文件名和语言。手工校正未自动识别的嵌套约束。seconds 之和必须等于选定的实际预算，计数包含全部交付页。

- generate 使用目标模板真实的 layout 序号；第一项为 1，指定 title、body 简短句数组和 notes。标题可兼作 claim。模板示例页上的临时图形并非版式元素，勿假设它们会随母版继承。
- edit 给原稿 from 页号和 editable 页号数组，与工单中的授权列表取交集。protected 保护锁页。锁页可以填写 script 提供外部讲解。allowed_shapes 如 {"2":[3,"notes"]} 可再约束允许编辑的对象及备注。允许增补对象时加 "add"。改词用 replace 如 {"4":{"旧词":"新词"}}；set 为 ID 到整段新文字的映射。删除形状用 remove 数组，删除整页给 drop 原始页码及 drop_why 理由映射。插页须 allow_insert、layout 和 why；重排须 allow_reorder，不移动锁页。局部替换优先保留现有样式，不用整段替换改富文本中的一个字符。
- adapt 指定原稿 from 页号及目标 layout，明确取舍和 why，需改讲稿时给 notes。复制原有对象用 reuse 指定原页上单个图片、表格或内嵌图表的 ID，slot 指目标占位符。图注是独立文字，请单独提供 caption。表格按目标矩形调整行列，图片等比内接。不要把完整幻灯片截图贴进稿件。复杂动画、外链、合并图组、SmartArt、宏和旋转对象不承诺跨模板无损迁移。锁定整页时应保留原稿。
- 指定槽位用 title_id、body_id 或 slot，取清单中的形状 id，区别于占位索引 idx。每页一个主要展品。双栏可分别指定两个槽。单槽把次要细节留在备注。没有匹配槽时可用 boxes 追加已测量文本框，如 [{"box":[60,120,360,64],"text":"说明","pt":20}]，坐标按点从左上角起为 x、y、宽、高。先核对授权和页脚保留区。

## 图表数据和编辑边界

已有普通分类柱图或折线图，points 的键是类别，值为带原始小数精度的数字字符串，无单位。多系列使用 {"系列名":{"类别":"值"}}。只有一个图时可省略 slot。程序按原始系列公式定位同一行或同一列的数据区域，核对图表缓存、类别和内嵌表。只写数值单元格及其缓存，不替换其他工作表。变更后的相关公式由 Excel 打开时重新计算，程序不计算外部链接或派生公式。发现目标是公式、原表和缓存矛盾、类别重复、图或工作簿被多图共用时停止；先核对原件，不能凭图柱高度填数。修正后核对手写标签、相同口径旧值、坐标轴范围、图注及备注。图风格优先继承。负值柱图会在新建或已授权修改的图中明确关闭负值反转，将贴轴类别移至下方，调整会记录在 data_edits。

新图给 chart，如 {"type":"bar","rows":[["工况","时长 (s)"],["甲","2.50"],["乙","2.25"]],"format":"0.00","source":"表 1"}，支持 bar 和 line，首行为系列与单位，第一列为分类，后续均为完整数值。对已有图传同结构的 rows 默认仍按原地址修改；只有获得重建授权才设 rebuild_chart=true，更换图会换掉绑定文件。原表格改指定单元格用 cells，行列从 1 起且含表头。table 可按二维字符串数组新建表格，以 widths 比例调列宽。无底层数据用 image 插入获准 PNG 或 JPEG 的输入相对路径，或从论文原页按实际区域提取后用 work/fig.png，原图号、页码和边界要保留。不能恢复数值时要说明。

## 交付和复跑

交付 presentation.pptx、真实 presentation.pdf 和 result.json，同时保存 plan.json 与 audit.json。content_map 给页级主张、原文定位、图注、讲稿、秒数和不确定性；change_log 中记录数据点前后值及工作表地址。查看 work/draft-*/page-*.png 或 PDF，检查负号、单位、图例、结果标题、字体、裁切和重叠。must 可指定可见短语，retired 检索应清除的旧词。自动筛查有漏报和误报，不能证明学术语义或 PowerPoint 播放兼容性。

重复 build 将旧交付保存在 work/history 中，恢复时先核对 audit 的输入指纹，用旧计划覆盖 work/plan.json 并移走后续片段再重建。错误见 work/failure.json，已有成果不会被构建失败替换。导出失败时保留可编辑稿及部分结果，说明缺口。只有扫描记录的 partial 不是成品。

独立演示运行 python -B -X utf8 skill/example.py work/demo。它先用自造模板建两页英文传感器示例，再用第二版测量改原图。示意输出为重新打开的两页演示稿和 PDF，第二页保留 2.30 秒，西侧改为 2.45 秒，差 0.15 秒。motif.py 仅生成虚构演示模板，正式输入绝不替换。
