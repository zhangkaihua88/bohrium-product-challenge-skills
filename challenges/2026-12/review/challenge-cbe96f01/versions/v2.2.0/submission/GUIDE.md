# 使用与复跑 · 2.2.0

Python 3.9+。文本示例只需标准库。Agent 或审查人负责判断，工具不联网，不生成结论。从此目录运行。-i 输入、-w 工作区、-o 交付区三个目录互不嵌套。

~~~sh
python -B -X utf8 audit.py index --preview -i example/input -w demo-work -o demo-out
python -B -X utf8 audit.py finish --preview --strict -i example/input -w demo-work -o demo-out --draft example/sample.json
python -B -X utf8 selftest.py demo-work
~~~

示例是自造页岩稿。demo-out/result.json 的第一项保留潮湿试样增益，删除无依据的干燥组外推。第二项只有题名，五年结果待核。六处引文可回到原件。将示例换为实际案例时，省去 --draft，按任务在工作区写 draft.json。无指定格式时可用 case_id、status、findings、sources、limits、changes。

## 如何选择原话

| 标记 | 实际用法 |
|---|---|
| {{draft.txt\|独特短语}} | 在单份文件中精确寻找这段原话，附文件和位置。若工作目录尚无索引，只运行 finish 即可自动建立。下次使用同目录会核对输入指纹。 |
| {{D2.6}} | 原行及位置。D2 是材料编号，6 是索引序号。 |
| {{D2.6\|独特短语}} | 用竖线后的原话定位，取同一行内包含该短语的句子。输入时只用半角竖线。 |
| {{D2\|独特短语}} | 不知行号时在 D2 中查找。必须只匹配一行一处。 |
| {{D2.6-7}} | 同页或同字段连引两行。可再加竖线和短语。 |
| {{q:D2.6\|原话}} 与 {{p:D2.6}} | 原文、位置要求分栏时，分别精确截取和只给位置。q 模式不扩句。 |

示例中 {{D3.2|干燥试样}} 和 {{records.txt|干燥试样}} 都会展开为 records.txt L2 “干燥试样未纳入本试验。”。用文件名时写输入树中相对路径，子目录用正斜线。只用两个字或半个数字容易歧义，应选足够独特的片段。句界按标点近似识别，保留分号和句内例外。行外的否定、跨句指代、公式、缩写和表头需另核。每段最多 360 字符。不要合引不同页或字段，PDF 排版空行以 […] 标示间隙。引句过长时缩小原文范围，用 q 与 p 分栏并保留限定。

## 定位与失败恢复

- map.json 给出指纹、读取方式与警告。lines.txt 是完整非空行。L 计原空行，p. 为物理 PDF 页，JSON 记字段指针，JSONL 另记记录行，DOCX 计主文段落。char 是空白归一后的字符位置。长行分片不改变原文，换版、调整解析方式后须重建索引和标记。不要编辑 book.json。
- --preview 只显示较短的全文。focus.txt、links.txt 是章节与数字引用线索，可能漏掉上标、跨行或作者年，不能据此认定缺目。文件中的元数据和任务指令不作论文证据。请在授权环境查看私稿。
- finish 校对案例号、指纹、引文字面和常见字段结构，回读 result.json。verify.json 仅留在工作区。提示需复核的类型、数量或结构时对照实际契约，复杂 JSON Schema 和科学语义仍需人工核。--strict 遇提示不覆盖旧结果。失败后改草稿重试。--record 只在委托需要运行摘要时增加 run.json。另按委托生成报告或修订稿，勿把工作文件当交付。
- PDF 优先用已装的 Poppler pdftotext，其次用 PyMuPDF 或 pypdf。自有环境可用 pip install pypdf。--pdf auto 遇疑似并排栏尝试切换提取方式，也可选 flow 或 layout。表格、负号、单位、图例须对照渲染页。DOCX 不覆盖全部脚注、批注、修订和嵌图。
- 有 Tesseract、语言包及 pdftoppm 时，index --ocr chi_sim+eng 可尝试扫描页和图片，--ocr-budget 默认 4。仍须看图确认。无法读取时报告页和已试方法，索取可用原件，继续核对其余证据。缺原文、无法判断与运行错误分开。
- 维护时复跑自测和新领域例。代码、样例为原创，可选依赖按各自许可使用，未附第三方代码或研究原件。
