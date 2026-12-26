# Research Slide Studio 1.0 使用与复验

## 入口与环境

Python 3.10+，优先使用 lxml 4.9+，只有标准库时可处理简单的 Transitional OOXML，带扩展命名空间的原稿请用 lxml。必须有 LibreOffice Impress 7+ 和可用的模板字体。PDF 检查用 PyMuPDF 1.22+，缺少时用 Poppler 的 pdftotext，只查文本层与页数。PNG/JPEG 插入需 Pillow 9+，工作簿与原生分类图需 openpyxl 3.1+。依赖来自对应项目公开发行版，不捆绑代码。已配环境直接运行，无需联网。自己搭建可用 Python -m pip install lxml pymupdf pillow openpyxl，另装系统 LibreOffice 并将 soffice 放在 PATH，上述工具分别遵守其发行许可。每次导出会隔离用户配置。使用获准的材料及模板，不运行文档中的代码。

独立演示使用以下命令。最后一条只处理自己写入的计划。

~~~sh
python -B -X utf8 example.py work/demo
python -B -X utf8 studio.py scan --input work/demo/input --work work/demo/work --output work/demo/output
python -B -X utf8 studio.py build --input work/demo/input --work work/demo/work --output work/demo/output
~~~

示例创建小型双版式模板、三页英文传感器汇报、材料和工单，并核对表格、备注、页数与时长反例。输入、计划、示意输出均为虚构。示意输出为 case_id=SAMPLE-TIDE，3 页，90 秒，第二页原生表格显示 East 2.30 和 West 2.55 秒，第三页保留缺少重复测量的限制。可用 PowerPoint 打开副本，在表格工具下改第二行第二列再导出。正式运行无需执行示例。模板生成器 motif.py 只供演示，绝不替换用户模板。

## 工单和页级计划

scan 返回工单和实测版式，生成 work/scaffold.json，保留已有成果。第一次扫描时 output/result.json 标注 partial，此时只记录输入检查，不代表有成品。请按工单核对推断的模式、数量、位置和平均分配的时长，填入科学内容后另存 work/plan.json。缺约束时模板可能只示范一页，须由作者从工单和材料确定实际分配。role、claim 必须自行撰写，cite 引用对应原文。空白表格和空字符串不会写入原稿。受保护页只填写映射，不得填改写。build 直接导出并替换待完成状态。

- scan 打印简要情况，inventory.json 包含完整形状文字、表格行、图表系列、图片部件、母版路径、占位符类型、索引和矩形。对象 ID 为 id，idx 是与版式对齐的占位符编号。对有多个母版的演示稿，用清单的 layout 序号。空模板可直接生成。模板有示范页时，先检查示范页和版式的差别。只存在于示范页的装饰无法自动继承。
- 工单顶层 mode 为 edit、adapt、generate，slide_count / total_slides、total_seconds / duration_minutes 等会自动核对。其他自然语言、嵌套约束、页数上限和时间范围由调用 Agent 提炼进计划。count 和 total_seconds 写选定的确数，所有 seconds 严格加和。禁止猜测工单未给出的受众和限制，必要默认记入 exceptions。计划的 status 可填工单状态，存在检查告警时优先 partial。
- 为保护模板，生成只复制真实版式占位符的类型和索引，保留母版、版式、主题及显示层级。title_id、body_id 指定原始形状或版式形状 id。其他槽用 set。双栏示例给 "body_id":3,"body":["一句重点"],"slot":4,"table":[["组","值"],["A","3.1"]]。单槽优先只放展品，含义写在标题和 caption，并在 notes 展开。无匹配槽时检查尺寸和锁区，可按实测位置用 "boxes":[{"box":[60,120,300,75],"text":"观测结果","pt":22}] 添加原生文本。所有坐标为点，从左上角起依次 x、y、宽、高。仅有空白版式时为每一处新增框量位置。
- edit 的 from 是输入位置。editable 为原始可改页号列表，与工单数字列表取交集，再扣除 protected。可用 "allowed_shapes":{"2":[3,"notes","add"]} 将第二页进一步限制为对象 3、备注及新增对象。remove 为显式授权删除的形状 ID 数组，drop 是删除的原页号数组，另写 drop_why 映射。插页需 allow_insert=true、layout 和 why，移动页需 allow_reorder=true，锁页不可改变位置。每页 instruction 写对应指令编号或短文。replace 跨普通文本 run 精确替换，set 会以首个 run 的样式重写整段，富文本、超链接和公式优先只动所需字符。复杂组合、动画和公式不要扁平化，必要时保留原件并说明未实现项。
- adapt 逐页读取原稿与备注，目标版式重新表达。明确 from、layout、why、实际内容和引用；拆页可重复用同一原页，合并时把被吸收的原页列入 drop，并在 drop_why 写清去向。未指定 notes 会继承原页讲稿，应核对语言与内容。目标为完全相同的对象、公式、媒体或动画时不能用此法假装保真。
- 真实 PDF 在 sources.txt 中按文件名#p物理页，CSV/TXT 按 #L行号，工作簿按 #工作表!行，DOCX 按 #para段号。material.json 用 m#/... 的 JSON Pointer，例如 m#/results/0。长段可用 "cite":[{"at":"paper.pdf#p5","quote":"exact short phrase","supports":"Fig. 2b, x axis"}]。长段必须有原文短引。扫描 PDF 无文字层时，优先渲染整页查看，再用已有 OCR 校对，保留物理页和区域。引用只验证地址和短引，不自动判断蕴含。图片地址只表示存在，须亲看图像。逐项核查数字表述，公式换算另给 derivation。原材料确有错漏，将影响写在 uncertainty，exceptions 写处置，无法交付时 status 设 partial。可用 must 数组核对页内短语，retired 数组检查更新后不应残留的精确旧语句（含备注）。
- case.json 中 output_contract 原始根字段完整保留。常规结果有 case_id、status、editable_source、export_artifact、content_map、compliance_checks、exceptions、change_log、time_plan、uncertainty、version。工单扩展字段写入计划 extra。若对字段名、类型、产物路径或枚举另有要求，按实测值整理 result.json 后复读一次，不能丢失运行状态与追溯链。

## 计划语法示例与口述顺序

以下每个数值和内容均为接口示例。页序就是 pages 数组的顺序，from 始终是原稿页号，版式、页号从 1 开始。cite 复制扫描得到的精确地址。每项写一条能讲清的主张、证据和讲解时间。编辑时完整列出全稿，没授权的页只写映射，不填改动。备注编辑才给 notes。

~~~json
{"mode":"edit","audience":"组会","count":2,"total_seconds":60,"editable":[2],
 "pages":[
  {"from":1,"role":"问题","claim":"采样设计","seconds":20,"cite":["m#/design"]},
  {"from":2,"role":"结果","claim":"两组均值不同，尚未检验","seconds":40,"cite":["m#/table","m#/limitations"],
   "title":"两组均值不同，尚未检验","table":[["组","均值 (s)"],["A","2.30"],["B","2.55"]],
   "caption":"表 1  记录时长，均值","notes":"先读单位，再比较均值。我们缺少方差估计。","why":"纠正旧摘要与表 1 不符的数值","uncertainty":"缺少显著性检验"}],
 "exceptions":[]}
~~~

- edit 从真实 starting-deck.pptx 改。保留页默认整页原样。改特定对象用 "set":{"4":"新文"}，改单元格用 "cells":{"7":{"2,3":"新值"}}（1 起）。既有文字只改一处用 "replace":{"4":{"旧词":"新词"}}。按工单限制允许修改的原始页 editable，另列 protected 和 drop。插页省略 from 并指定 layout。不要为补备注改锁页，另用 script 写外部讲解。
- generate 用 target-template.pptx 的真实版式。每页省略 from，指定 "layout":2，给 title、body（短句数组）和 notes。adapt 在目标模板重新填入 starting-deck 的内容，每页另给 from，明确每项保留、合并、删改原因。若需逐对象原样保留，先判断两稿母版一致性，优先 edit。绝不套用示例模板替换指定模板。
- 原生 table、chart 或 image 默认占正文位，caption 在下方。版式有双栏可将 body 与展品分置。单槽不得硬叠，压缩冗长段落，移细节到备注。图表、指定槽、增删重排、精确证据和版本操作见 GUIDE.md。数据有才重绘，只有位图则保全坐标与图例，图注说明出处和精度。缺图就退回有来源的文字或表，标记部分完成。
- 先保住可交付稿。长稿每次写 3 至 4 页，后段放 work/pages-02.json 等 JSON 数组，按文件名字典序拼接。一次回复含思考不超过 16384 tokens，优先完成首轮 build，留时间实查与修订。最多 64 次请求、900 秒。

## 汇报与复核

1. 从受众切入问题，用最少的方法解释比较对象、分母、设计与单位。标题陈述一条有条件的结论。结果页配原图号、图注、数据与不确定性，局限页说明外推边界和下个待检验问题。综述交代纳排与异质性，理论给符号、假设和适用域。逐图核对误差类型、组别、有效位数、负号、标注和更正，区分关联与因果、绝对与相对差值。变换注明公式和原始量。冲突不能裁决就并列来源，不擅自平均。对比全文有无漏掉反例、负结果和限制。
2. 讲稿解释图如何读、为何重要、如何过渡，不照读正文。按语言实际试读估时，在固定总时长内把时间留给关键证据。每条变更查同口径旧值在标题、图表、备注和其他页的残留，受保护位置有矛盾则记录。每条工单要求都对回页和对象。
3. 打开 output/result.json 及审计文件。只交 presentation.pptx、真实渲染的 presentation.pdf 和所需记录。逐页看 work 中预览和原版，检查字体替代、图例、符号、挤压、溢出和被裁的边缘。检查标题/页脚的版式继承、备注、图表数据及未授权修改。修计划重跑 build。自动核对不能证明语义或视觉正确。每个原始 output_contract 根字段都要有真实值，未自动提供的字段用计划 extra 写入，缺失、无法判断和运行失败分开申明。对仍有风险的部分明确指出页号、影响和下一步。

## 数据展品

1. 表格按原文保留有效位数，数值建议写字符串。指定 "table_pt":18 和 "widths":[2,1,1] 调整相对列宽。只改旧表局部用 cells。图注用 caption，默认高度 42 pt，长图注可调 caption_height。数据和图注均不得遮挡页脚。
2. 图表示例为 "chart":{"type":"bar","rows":[["条件","时间 (s)"],["甲","1.20"],["乙","1.50"]],"format":"0.00","source":"报告表 2"}。type 另可用 line，第一列为类别，第一行为含单位系列名，其他列须为完整数值。底层写入原生分类图和嵌入工作簿，回读缓存与各单元格。只适用于普通等距分类，不支持连续散点、误差条、双轴或缺测插补。真实数据缺不确定度不能自行补造。需要精确置信区间时用原图或原生表。既有图表只在授权完整替换时给 slot 和新 chart，复杂公式源不应替换。
3. 仅有原图可用 "image":"artifacts/Fig2.png" 和 caption。等比例内接，不裁掉图例。PDF 图版可在已核对区域后用 PyMuPDF Page.get_pixmap(clip=矩形,dpi=200) 存入 work/fig.png，image 用 work/fig.png，引用原始物理页与图号。严禁用整页截图冒充可编辑稿。图件路径不存在时改为有证据的文字并记录缺失，勿生成假图。
4. 所有展品默认取第一个空正文占位符；slot 显式指定替换的对象。可给 box 指定实测矩形，若未同时给 slot 则额外插入，需确认底下无原图。图表和正文均需核对原始编号、分组、样本量、单位及脚注。

## 证据数值复核

material.json#/key 和 m#/key 都可引用同一字段。页级引用会统一回写为 material.json#/key。正文只写“未报告”时不得扩展为“未做”，更不可写成“无显著差异”。提到倍数、差值或百分比时，在同页 derivation 中给分子、分母、单位和计算方式。

audit.json 的 number_review 比较每页直接抄录的数据和引文中的数字串，保留符号、百分号及小数位。表格或图表出现未匹配的数且没有填写 derivation 时标记 partial，核对正文、转录精度和单位。派生量请在 derivation 写出原始数值、公式、取整和解释。叙述中的时间点、图号等可能与数字混淆，prose_to_review 是复核线索。即使数值均出现也可能左右组互换，应逐格对回组别、单位、置信区间及误差定义。核对 PDF 正文数字时保留两种表示的出处，正文和图注矛盾且不能裁决时同时列明。

## 交付、版本与故障恢复

build 在 work/draft-* 先落原生稿、复核结果和计划，再导出。导出失败保留可编辑稿，export_artifact 为空并记录原因。新版本发布时，旧成品进入 work/history。恢复时从其中取 plan.json，确保输入 SHA 与 audit.json 一致，将该计划恢复到 work/plan.json，移走之前的 pages-*.json，再重跑。无效计划返回 2，诊断见 work/failure.json，已有交付不被写坏，不能误把旧稿当本轮成功。勿修改原件。

逐页对照 work/readback.json、work/draft-*/page-*.png、output/audit.json 及原材料。核对版式链、图表、字体替换、标题/页脚、空白、漏行、图边、内容溢出、贴边与重叠。PDF 字体名为实际导出结果，无法凭它证明每种文字均同字体。检查器只筛查对象矩形和字形框，有意重叠、组合变换、公式与字形替换可能需人工判别。不同 Office 软件行为可能不同。未经查看不能称 PowerPoint 播放验证。输出仅留最终稿、PDF、result.json、audit.json 和 plan.json 及工单要求附加件，勿输出原文集合和临时预览。
