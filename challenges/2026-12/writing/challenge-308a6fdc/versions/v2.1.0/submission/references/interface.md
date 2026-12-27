# 调用与回读

## 输入和命令

需要 Python 3.11+。索引和基础检查使用标准库。优先用 Poppler 的 pdftotext 读取 PDF，可回退到环境已有的 PyMuPDF。图片和扫描件用运行环境的图像查看、pdftoppm 或 OCR，再回看实际区域。文本抽取失败时其余材料仍可用。已有 jsonschema 时使用原生 JSON Schema 校验，否则检查常用类型、必填、枚举、对象与数组规则。

在安装目录复跑时可以使用以下命令。Windows 也可用 python。平常先按案件约定写稿，在结果里直接引用原始位置，然后运行一次回读。

    python3 scripts/paper.py proof .

点号代表当前案例目录，包含 input、work、output。也可指定这三个目录的独立路径，此时省略点号。脚本一次读回原生文件，终端展示短稿和表格，预览总计最多 4,800 个字符。body_words 汇总 Markdown 标题下的空白分词数，扣除标题和名为 References、Bibliography 或参考文献的章节。复杂标题、附录、图注和无标题稿依照期刊要求再核查。正文的句法和事实仍由写作者审读。

proof 读取输入契约、result.json 和实际交付文件，写 work/audit.json，不修改稿件。section_words 是 Markdown 标题下按空白分隔的词数，仅供复核。其他语言的字数、公式、参考文献排除范围以任务要求为准。它还会读出形如 “8.3 ms for Iris-7” 或 “Iris-7S 为 6.1 ms” 的数值和对象，找出同一型号、同一单位下的不同取值，提示可能的张冠李戴。表格支持首列为相同型号、表头用括号标单位的简单 CSV。清样提示会给出行列位置，多组条件下数值可以不同，回到原件判断。

型号需首字母大写、含数字且连续，不覆盖所有命名、叙述顺序或单位。只自动对读输入根的短文本和表格，以及输出的常见文本、DOCX 正文和表格文件。proof 同时抽查 result.json 内的显式行号是否落在原文范围内，例如 run.md L3、run.md lines 5–8。越界会提示，行号存在不能证明句意得到支持。大于 300 KB 的输入正文或超过 2 万行的表格等应定向核对。没有提示也需要核验对象、图版、语义和引文。具体稿名与附表可用 --manuscript、--artifact 指定。未要求独立台账时，不要为运行脚本额外提交文件。

## 需要定位长材料或详细复算时

prepare 生成索引，按需打开 work/inventory.json 及指定材料的索引文件。若另需详细台账，按下节组装后运行 audit。若只是核查最终稿与文件，用上面的 proof 即可。

    python3 scripts/paper.py prepare --input input --work work
    python3 scripts/paper.py audit --input input --work work --output output --manuscript draft.md

输入根含 case.json、task.md 和原始材料。索引中的 at 是可复制位置，例如 line:3、row:5/col:4、page:2/line:5、para:2、table:1/row:2/col:3 或 json:/events/complete_pairs。CSV 行号包含标题行并按逻辑记录计数，支持以引号括住的跨行字段。PDF 页码从物理页 1 开始，行号属于保留版式的抽取。外部电子表格、DOCX 的图、页眉页脚、文本框和批注以原件阅读为准。输出 JSON 和稿件均使用 UTF-8。

## 绑定最终稿与出处

任务要求的证据结构优先。可选的逐条回放使用 evidence.json，包含 claims、changes、issues 三组数组。默认放输出目录，内部草稿则用 audit --ledger work/evidence.json 指向工作区。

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
