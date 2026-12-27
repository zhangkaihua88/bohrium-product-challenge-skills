# 调用与回读

## 输入和命令

需要 Python 3.11+。索引和基础检查使用标准库。优先用 Poppler 的 pdftotext 读取 PDF，可回退到环境已有的 PyMuPDF。图片和扫描件用运行环境的图像查看、pdftoppm 或 OCR，再回看实际区域。文本抽取失败时其余材料仍可用。已有 jsonschema 时使用原生 JSON Schema 校验，否则检查常用类型、必填、枚举、对象与数组规则。

从安装目录执行本地命令。Windows 中也可用 python。

    python3 scripts/paper.py prepare --input input --work work
    python3 scripts/paper.py audit --input input --work work --output output --manuscript draft.md

输入根含 case.json、task.md 和原始材料。索引中的 at 是可复制位置，例如 line:3、row:5/col:4、page:2/line:5、para:2、table:1/row:2/col:3 或 json:/events/complete_pairs。CSV 行号包含标题行并按逻辑记录计数，支持以引号括住的跨行字段。PDF 页码从物理页 1 开始，行号属于保留版式的抽取。外部电子表格、DOCX 的图、页眉页脚、文本框和批注以原件阅读为准。输出 JSON 和稿件均使用 UTF-8。

## 直接使用原生结果

将 prepare 改为 `prepare --brief`，一并预览原始任务与可引用内容。脚本为 Python 3.11+，无需安装本包。遇到长文、截断、扫描页或多列表格，回查原件和 inventory.json 指向的完整索引。优先按个案约定写自然的稿件和 result.json。若契约允许，直接利用原生映射，如 `{"sentence":"两组温度相差 2.5 °C。","where":"bench.md@line:2，41.2 − 38.7 = 2.5 °C"}`。多处各写完整的 文件名@位置，以空格分开。

    python3 scripts/paper.py audit --native --input input --work work --output output --manuscript draft.md

该命令读取原始契约、最终稿和 result.json，不写入交付目录。审计工作文件写入 work/audit.json。自动回放接受 sentence、claim 或 text 中的正文原句以及同条中的文件名@索引位置，比较少量常见单位、成对的均值±误差及误差定义。另给出 Markdown 各标题下空白分词数与汉字数，提示单个数字式 [1] 引用与 [1] 条目的不一致。仅 JSON 交付可把 result.json 指为稿件，篇幅和语义单独复查。其他映射格式、成组引文、视觉证据和计算过程由作者复核。位置和原句命中不能证明来源足以支撑该句，passed 也不能代替校读。不可为了通过脚本修改任务要求的格式。

在两种模式里，若已绑定位置包含非随机或观察性研究信息，脚本还对照正稿与原始记录中的随访时间和未测因素，提示时间窗缺失、分配方式不清及可能的因果越界。复看具体研究、统计口径和上下句后决定如何处理。此检查依赖已映射的原始位置，只支持部分中英文常用形式。多项研究合写、同义改写或跨语种时可能误报，内嵌 JSON 稿件需按其原字段手动核对。

## 需要独立证据表时

任务另要独立台账或需要自动检查逐条算式时，用以下详细模式。此时省略 --native。在输出目录的 evidence.json 写 claims、changes、issues 三组数组。若只作内部复核，用 --ledger work/evidence.json 指定工作文件，避免将额外文件混入交付。

| 字段 | 用法 |
| --- | --- |
| claims[] | id 唯一。target 指向 output 内的 Markdown、DOCX 等可编辑文本。text 复制最终稿里的具体句子或表项。status 可为 direct、derived、limited、conflict 或 missing。后三种用 boundary 写清范围或复核问题。 |
| claims[].evidence[] | file 为相对 input 的文件路径，at 复制索引锚点，quote 复制该处的一个连续摘录。跨段用 to，跨度保持短而具体。书目来源的 role 用 metadata。纯书目声明的 kind 用 bibliography。普通正文证据默认 role=content。旧稿作为唯一可用材料时用 prior_draft 和 limited，说明口径。视觉原件用 method=visual，at 写页/图，region 与 quote 写实际观察位置及内容。 |
| claims[].quantities | 可选，在 text 出现且由同条证据或复算支撑的有符号数值。对于同数不同量，证据同时包含列名、单位、条件或图标签。在 evidence 中给到实际用到的观测，避免只列位置很宽的文档。 |
| claims[].calculations[] | 可选，op 为 count、sum、mean、difference、ratio 或 percent_change，operands 和 value 为数值，places 是可选舍入小数位。difference 按第一项减第二项，percent_change 的第二项为基线。从可回读摘录或前次复算获取操作数。同一数值用于多次观测时分别给实际源记录，避免把同一记录用作多次样本。筛选、分母和误差类型可写在 basis 中。 |
| changes[] | before、after、reason 必填，删除时 after 可以是空字符串。推荐带证据位置或关联 claim id。可用 retired 数组登记应从正稿清除的具体旧表述，如未经核实的百分比或错误 DOI，末次检查会提示残留。全新写作可以为空。 |
| issues[] | kind 为 missing_material、cannot_determine、conflict、execution_error 或 manual_confirmation，detail 写具体问题。附影响的段落、材料位置、处理及复核问题。 |

原生 result.json 根据 case.json 的 output_contract 写，包含真实 case_id、主结果、可追溯证据、状态与不确定性。按契约将 claims、changes、issues 投影到对应字段。要求对象、数组或路径时分别按原结构落盘。脚本检查契约列明的常见文件和结果中的主产物链接，推荐使用相对输出根的路径。自然语言指定的文件继续通过 --artifact 列出。包内例子是一套最小输入与示意结果。定稿前读取 audit.json。needs_revision 表示有回读错误。needs_review 要逐条处理视觉见证、旧稿口径或数值覆盖提示。语义是否直接支持结论，以及单位、指标、数据选择和输出契约的自然语言要求，按原件复核。

## Word 和预览

Markdown 可以直接交付给接受 Markdown 的调用者。要求 Word 时，用题设模板或原始 DOCX，以实际文档工具编辑。已有 Pandoc 和 LibreOffice 的环境可从 Markdown 建一个新的 DOCX 并渲染同一文件。模板用于 Pandoc 样式时可加 --reference-doc。已有最终 DOCX 时省略 --markdown。

    python3 scripts/paper.py render --markdown output/draft.md --docx output/draft.docx --pdf output/draft.pdf
    python3 scripts/paper.py audit --input input --work work --output output --manuscript draft.md --artifact draft.docx --artifact draft.pdf

打开渲染件核对页数、字体、图注、表格、换页和双语字符，检查 PDF 对应实际最终版本。双语各自保持完整章节，与规定篇幅及换页要求一致。遇到工具缺失、渲染失败或不可读页，保存可编辑稿，并在原生状态和 issues 中记录影响。
