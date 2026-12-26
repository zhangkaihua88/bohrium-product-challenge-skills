# 制作细节与复验

## 输入和环境

版本 1.0.0。Python ≥3.10，读写演示用 zipfile 与 XML。推荐 lxml 保留复杂前缀。PDF 提取和可见区域回读优先用 PyMuPDF，备用 Poppler 的 pdftotext、pdftoppm、pdffonts。真实导出用 LibreOffice Impress。运行环境已有软件时直接使用。在允许安装的环境可运行 `python -m pip install lxml pymupdf pillow`，另按系统安装 LibreOffice、Poppler、中文字体与 fontconfig，例如 Debian 下 `apt install libreoffice-impress poppler-utils fonts-noto-cjk fontconfig`。程序不联网。运行时依赖由环境提供，遵守各自许可，不随包分发。

每案用独立工作和输出目录，源目录至少有 case.json（case_id、output_contract）、约束、论文和普通 PPTX/POTX 母版。若实际材料嵌在 JSON，先在工作目录建立输入副本，把材料字段按原路径转存为单独 UTF-8 文本，记录 JSON 指针与来源后传 --input。不要凭案例标签替代原文。扫描递归读取 PDF、DOCX、Markdown、文本、CSV、JSON、HTML、TeX 等，文档索引不是章节或印刷页。DOCX 提取正文段落，不含图内字。多页定位 p 是文件物理页，L 是该页提取行。PDF 版面或字体编码复杂时用 `pdftoppm -f 3 -l 3 -r 160 -png paper.pdf work/source` 查看实际页，核对跨栏、负号、角标。仅在允许时 OCR 并保存原页和人工复核记录，单独标明衍生文本。无权读取的加密文件报告缺失，不猜密码。

## 原生版式与证据

- scan 将每套版式的位置（点）、占位符编号、主题字体和原始样页摘要写入 work/模板名.json。按用途选 layout，必要时设首张 cover 为 false。母版、主题、版式 XML 沿原关系保留。固定在母版的标志和页脚沿用，ftr、dt、sldNum 占位符可分别设置 footer、date、numbers。已固定页码勿重复设置。标题保留槽位和几何，正文区域在预留引文和图表后细分。仅对新汇报重新生成页，移除旧样页及其备注。动画、演示节、自定义放映、旧稿改写、宏和外链媒体不在支持范围。
- 当样页上另有必须保持的普通文字装饰，可指定 sample（样页序号从 1 起）和 keep_shapes（样页形状名数组）。关联外部部件的形状会报需复核。预先检查原样页的名称和图层。若必须无损原位改稿，保留原件并说明需另行处理的内容。模板缺失或没有可用母版时不要冒充匹配。先交结构、讲稿和证据，获准替代时可用 `python skill/demo/template.py work/inputs/fallback.pptx` 生成通用英文教学版式，并记为替代。
- 每页可覆盖 title_pt、body_pt、table_pt、cite_pt、font、body_rect 或 cite_rect（左、上、宽、高，单位点）。优先版式字号和颜色，正文通常至少 17 pt。不足先压缩正文或让次要解释进入备注。缺字体先用 fc-match 查询，指定受众语言可用的替代字族，例如 Noto Sans CJK SC，并记下实际导出字族。普通版式一个标题一个正文最稳，两正文位配两段各放一栏。有多个图表时按问题取舍，必要时拆页并重新平衡预算。原生表展示确切数值，不把图片里的误差线数字化为精确值。
- 单页 table 和 figure 二选一。图像示例 `"figure":{"file":"main.pdf","page":3,"crop":[40,80,490,370],"alt":"图 2b，横轴为波长，纵轴为透光率"}`。裁剪坐标为 PDF 左上起的点，先查看页面，包含单位、轴和图例。也可给 PNG/JPG 的 file、alt。只插入有权使用且已核对的原图，等比放置，图注、条件和来源另用可编辑文字。原图像素不可编辑。公式为图片时同样处理，不能确认的符号不转录。无图时可报告正文明确给出的量并注明无法核实图。
- 每一页的 notes 写给听众，工具在原生演讲备注附上秒数和来源。建议先按大约每分钟 180 至 240 个中文字或 100 至 130 个英文词估算，给图表和提问留时间，最终需排练。用 risks 写论文局限，用 unresolved 写制作中尚不能核实的项目。按原契约用 deck_name、preview_name 改文件名。每个 fields 自定义字段可引用默认结果，但应避免覆盖真实状态与路径。

## 验收和故障

正常情况下 output/ 有 talk.pptx、talk.pdf、evidence.json 和 result.json。详细映射含源文件及片段 SHA-256、摘录、物理位置、可见内容、图表、备注与版式。提供给原文有权访问者。导出检查包括 XML 回读、版式关系、文本框交叠及边界、PDF 页数、文本与字族。带 PyMuPDF 时还按框裁读、检查标题折行和图像存在。Poppler 备用路径需另看区域。PNG 仅在工作目录，任务如需另交则按要求复制。查验首尾表格单元格和图号。结合审稿意见修改后重建，提供生成方式与变化记录。可把计划、版本和输入指纹保存在工作区供复跑。若任务要求交可复现工程则一并导出合法的计划文件。

号码、单位、文本长度是保守筛查，可能误报或漏报，例如单元格交换、同值不同含义、矢量图标签、换行和连字符。按原文逐页校核。partial 指有未解风险，包括无导出软件、扫描页少字、缺图、未知契约字段等。保留可信的可编辑成果和明确的失败范围。missing_input 表示缺文件，failed 表示无法按计划执行，例如引用越界、总时长不匹配或模板损坏。若原件存在而结论无法判断，写入该页 uncertainty 并说明不能判断的原因，勿外推。重跑失败查看 work/error.json，旧结果不能当作新产物。自动检查不能代替目标软件播放、跨机字体和科学复核。

## 示例输出与维护

运行 `python -B -X utf8 skill/demo.py work/optics`。合成案例在 demo/，输入由本地脚本产生 4 比 3 母版，demo/plan.json 是可改写的页级大纲。示意输出节选如下，仅演示接口。

```json
{"case_id":"optics-demo","editable_file":"talk.pptx","preview":"talk.pdf","total_seconds":120,"evidence":"evidence.json"}
```

逐页自查标准为封面提出过夜透光率问题，第二页表 1 的两行中位数 84% 和 78% 保留百分号、6 块玻璃与 520 nm 条件，末页交代对照与湿度缺失。三张演讲备注应均有证据。将副本计划里的 D1:5-8 改成 D1:500 再 build 应拒绝。升级解析或渲染软件后重复正反例，记录版本、异常页码及复现步骤。
