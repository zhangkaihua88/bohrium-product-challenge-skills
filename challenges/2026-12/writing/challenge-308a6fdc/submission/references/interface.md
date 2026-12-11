# 调用与交付

从当前工作区启动，脚本装在 skill/ 时可用下面的本地命令。Harbor 已设置 /input、/app/work/paper-write 和 /app/output 的默认值，脚本安装到 /skills/weekly-skill。适用 Python 3.11+。Poppler 优先提取 PDF，PyMuPDF 可回退。jsonschema 可核验完整 JSON Schema，未装时脚本内置一个支持常见类型、必填、组合和本地引用的基础检查器。

    python3 skill/scripts/draft.py prepare --input input --work work/paper-write
    python3 skill/scripts/draft.py show --work work/paper-write --source S004 --page 7 --match uncertainty --around 2
    python3 skill/scripts/draft.py deliver --input input --work work/paper-write --output output

## 只写一份事实台账

先将稿件按任务的实际文件名写入 output，将以下字段写到 work/paper-write/release.json。生成的 result.json 使用当前 case_id 和原契约字段名。已有嵌套对象、列表、枚举或类型按契约填入 result。bind 可以填充对象字段，也能展开嵌套对象。

| 字段 | 用法 |
| --- | --- |
| draft | 相对 output 的可编辑稿件，如 discussion.md。 |
| result | 原契约中按本案填写的其他字段，如 status、section_order 或自定义嵌套对象。case_id 直接取原输入。 |
| bind | 用原契约的 JSON Pointer 作键，值为 draft、draft_text、claims、changes 或 issues。比如 /files/manuscript 可绑定 draft。数组项需要专门形状时直接按契约提供。 |
| claims | 每项包括最终稿句子 text 与 refs。id、target、status 可省略，默认按顺序编号、指向 draft、标成 direct。derived 加可复算的数据或步骤。limited、conflict、missing 应给 boundary。可用 kind=bibliography 核验题录字段。 |
| changes | 用 before、after、reason 记录实质修改，删除时 after 可以为空。refs 可追溯旧句及修正依据，retired 可登记需要从正文移除的旧字面值。 |
| issues | 每项含 kind 和 detail。kind 可为 missing_material、cannot_determine、conflict、execution_error、manual_confirmation。写清影响、处理和待确认问题。 |
| artifacts | task.md 指定、并且需要一同验证的其他已有文件，如 Word 与真实预览。 |
| sections | 可选的原任务必需章节名称数组。逐节核对实际稿件的标题。 |
| ledger_file | 可选的显式 JSON 旁车路径。原生结果已经完整包含同一证据时可以省略。 |

refs 可用 S004@line:5、S005@row:8/col:3、S006@para:4、S006@footnote:2、S007@json:/results/n 或 S008@sheet:Trials/cell:C4。短文本范围用 S003@page:2/line:8 .. page:2/line:10。使用 show 核对实际原文。CSV 行包含表头，行号按逻辑记录计数。PDF 页是物理页。引用真实图面时用对象，给 ref、at、method=visual、region 和 quote。视觉见证留待核对原图。保留文献正文和题录的不同作用，角色为 metadata 的证据可以支持书目信息。双语同稿可用 parallel 登记另一语言的等价句，脚本比较已登记的数字、符号和单位。

定量派生可用 calculations，每项写 op、operands、value 和可选 places。支持 count、sum、mean、product、difference、ratio、percent_change。difference 是首项减次项，percent_change 的次项作基线。同一个观测只计一次。需独立查看过滤和分组时，从明确的列头、筛选条件和行号计算均值。

    python3 skill/scripts/draft.py table --input input --work work/paper-write --source S005 --group Group --value Latency_ms --where Valid=yes

表结果默认在 work/paper-write/table.json，含尝试与纳入数、原行或单元格地址和排除经过。分别计算不同列时，共用准备好的索引，用 `--save-as reference.json` 等文件名保存各次结果。XLSX 用 --sheet 指定索引显示的工作表名，非第一行表头用 --header。表格索引保留原始或已缓存值。百分数、日期、未计算公式及图表以原件与分析说明为准。

deliver 会检查实存文件和源地址，将验证日志写入 work/paper-write/audit.json。失败时结果候选仍保存在 result-candidate.json，已有可用结果可以继续查看。自然语言要求、语义支撑、双语对应和真实图面的结论由作者复核。需要直接写复杂契约时，先对实际结果运行 draft.py check。额外台账可用已经准备好的索引和 paper.py audit --manuscript 复验。

对带明确组名和均值列的 Markdown 表，可按任务命名诸如 Reference mean、Offset mean、Offset mean change vs Reference。脚本从成稿表内直接回算两组均值的有向差，考虑显示舍入。其他比较指标、百分比列、分层及 Word 表格逐项对照实际统计。

    python3 skill/scripts/draft.py check --input input --work work/paper-write --output output --manuscript draft.md --section Results

## Word 与预览

保留任务要求的编辑格式。已有 Word 时从实际文件渲染。环境有 Pandoc 和 LibreOffice 时，paper.py render 可将 Markdown 变为 Word 再生成预览。期刊要求模板时使用 --reference-doc 或按任务直接编辑模板。

    python3 skill/scripts/paper.py render --markdown output/draft.md --docx output/draft.docx --pdf output/draft.pdf

打开渲染件检查图表、页数、字体、双语字符和分页。工具或文件受限时仍尽早交付可编辑已完成部分并明确运行状态。
