# 使用与维护 1.0.0

## 快速复验

真实输入先运行 `python -B -X utf8 deck.py start`。这一步会尝试按起稿逐页套用模板，原文若另有材料则标记为待核对。原稿缺页、缺标题或不等页时先留计划。start 不覆盖已有结果；如已有计划则新建议写在 suggested.json，修改已确认的版本再用 build。文献匹配提示仅作定位，不自动替换引用。

本地从此包目录运行，指定空的示例目录。

```sh
python -B -X utf8 demo.py demo-run
```

脚本生成一份原创 4∶3 旧稿和一份仅含母版、两个版式的 16∶9 空模板、短文及小型 case，然后实际扫描、改写页计划、构建、重读、导出。示例金标准是观测记录表 1 的北侧 1.4 mm 与南侧 1.7 mm。两者相差 0.3 mm，只有一次读数，不能判断重复性。检查 demo-run/output/talk.pptx 的第 2 页能否编辑最后一格；试改副本、保存、重开。在 PDF 中看两行数字、单位、模板固定页脚和结论。示意输出节选为 `{"case_id":"example-optics","duration_seconds":55,"artifacts":{"pptx":"talk.pptx","pdf":"talk.pdf","recipe":"recipe.json"}}`。真实结果含更多字段，缺字体或导出工具时按实际状态处理。

```sh
python -B -X utf8 deck.py scan --input demo-run/input --work retry/work
python -B -X utf8 deck.py build --input demo-run/input --work retry/work --out retry/output --plan demo-run/output/recipe.json --png
```

- 运行环境为 Python 3.10+，依赖 lxml 4.9+，推荐 Pillow 10+、PyMuPDF 1.24+、openpyxl 3.1+（仅工作簿输入）。有权限的本地环境可用 `python -m pip install "lxml>=4.9" "Pillow>=10" "PyMuPDF>=1.24" "openpyxl>=3.1"`。用各项目在 PyPI 的发行版。PDF 由系统安装的 LibreOffice Impress 7.5+ 导出，应能找到 libreoffice 或 soffice。中文用已安装的授权中文字体。无网络时使用已装环境，不下载论文、字体或未授权软件。本包不带第三方代码或素材。
- 原始文件固定在单个输入根，下层路径写相对名。以 case.json 的 case_id、output_contract、任务正文为准。自建任务至少有 case_id 和目标 template 文件名，建议提供 starter、audience、slide_count、duration_seconds 和原材料。选用无外链、无宏的 OOXML 模板，优先将机构规范放到母版，给封面、正文、双栏、图片版式设独立占位符索引。不要把整页制作成背景图片。起稿可编辑对象应使用标准 PowerPoint 格式，图表推荐嵌入 XLSX。外链图先取得原件，不能替换成臆造数据。
- scan 列出真实演示顺序、版式示例页、文本、表和图表缓存。索引 JSON 中的 master、theme、part 是 PPTX 内部路径，box 顺序为左、上、宽、高，单位 pt。旧 plan.json 保留，再扫描的建议存入 suggested.json。分卷材料逐卷核查，记录未读、图像损坏和条件冲突。

## 计划选项

模板页记录中的 sample_pages 有助区分定制版式与未用的通用母版。模板页数量不约束输出。原有共享母版、版式与主题保留，示例页清除，正文按扫描出的模板占位符写回。文本优先继承字号、字体、颜色和位置。单槽装多种内容时显式注记局部几何覆盖。页级可用以下字段。

| 字段 | 解释 |
| --- | --- |
| layout、require_master | 填扫描序号或唯一版式名。可要求精确的母版 XML 路径。选错版式时看 issues 与 template。 |
| sample、keep | 要保留模板示例页独有的标志、页脚或装饰时，填模板示例页号与其元素数字 ID 数组。不要复制占位提示和样例事实。 |
| body_idx、title_box、body_box | 替换内容槽编号或设置局部矩形。页边、标志周边与脚注要预留空间。缺槽优先换版式，确无时在 change 说明，allow_fallback 仅列缺失角色，如 ["body"]。 |
| assets | 引用真实起稿对象 {"from":2,"id":5,"caption":"图1  曲线"}，from 默认本页起稿号。整图等比居中，保留原有裁切，原生表按原行列比例改尺寸。原生图表连同 XLSX 依赖一起移入。两图以上优先给明确 box 或独立版式槽，核实图例。 |
| file、clip、table | assets 项可另选 PNG、JPEG 等图片路径，或 PDF 文件加 page 与 clip（x0,y0,x1,y1，点）。PDF 仅裁证据图且保留轴、图例，禁止整页截图交稿。可用 {"table":[["组","值"],["A","0.23"]],"pt":16} 建可编辑表。须从原表转写核对全部格，图源不可用保留缺件记录。 |
| chart_cells | 对象内的修订字典。键用实际工作表名加 ! 和单元格，例如 {"Chart Data!B3":1.09}。仅改给定论文可核对、既有图表已经引用的数值常量。不会推测单位、重算公式、自动改文案。数字修改时并改标题、图注、讲稿、来源和 change。图表多次复用可能共享同一工作簿，应对照所有出现页。 |
| extra | 要写第二栏或脚注时，填 [{"idx":3,"text":"附注"}] 或 [{"box":[60,450,760,22],"role":"footnote","text":"来源说明","pt":13}]。不能复用已分配的槽。 |
| fonts、title_color、body_color | 仅按明确要求或确需字体回退时指定。示例 {"latin":"Arial","ea":"Noto Sans CJK SC"}。颜色用 6 位 RGB，不能私改品牌色。由模板决定深浅色。缺字时本地查字体，必要时选已安装字体并记录替换。 |
| title_pt、body_pt、text_share、stack | 明确字号时须同步设置顶层 min_title_pt、min_body_pt。默认下限 24、17 pt，优先清理套话、搬细节入备注或换槽。按可用宽度分栏，或 stack 设 true 切上下。正文版式相同的页尽量同一栏宽。 |

可在顶层指定 number_box，仅当母版未提供页码位置且确实要加时使用，默认封面不编号。已有母版页码字段不重复添加。封面启用 number_cover 需有原约束。作者、页脚、页码、图表、字体和讲稿以实际页面为准。中文引文不混入英文摘要的另一个口径。

## 失败定位与复核

1. 先看结果中的 missing_inputs、unverified、problems 和逐页 issues。缺件保留文件名，不能判断填不确定性，运行出错看 work/failure.json。退出 0 也可能 partial，缺依赖补环境，缺证据保留可用部分。复杂模板、分栏、浅色底和字体缺失需要检查缩略图与原尺寸。错误的版式、母版缺槽、图表依赖损坏或溢出按页定位后改 plan 重跑。
2. 回读检查标题、正文、占位符、备注往返关系和源模板三类部件。图表检查标准 A1 单行或单列关联缓存，公式只读已缓存结果；无嵌入簿、动态引用、合并单元格、复杂科学符号及 SVG/EMF 兼容性都要人工复核。旧稿的普通文字按编辑后的段落重写，混合上下标、公式或组合图需要保留原生对象时可用 assets 指向源形状并明确 box。复杂动画、跨页动作、嵌入对象、外链与批注不能保证迁移。不要将缺项默认为已保留。
3. 图文核验基于保存后再打开的 PPTX 及同一个文件导出的 PDF。版本记录含输入、成品与计划的 SHA-256，演示软件导出 PDF 的时间元数据可能不同。比对 PDF 各页的文本、图表边界、字体清单、可能替代、低对比色与夹断。对比度为文字颜色和文字框中常见背景像素的估计，2.8 以下标记。字形、图内 OCR、真实读感和演讲节奏必须再看。数据与句子能匹配不能证明因果或样本口径正确。
4. 用 --no-render 仅作诊断。导出缺失时保留可编辑 PPTX 并标记 partial。旧文件与新版本分目录，重跑失败先看退出码及 failure.json，不能把旧成果当本次成功。复用同一输入、同一配方时可按文件哈希核对。讲稿草稿在工作目录 notes.md，按任务要求决定是否另交。
