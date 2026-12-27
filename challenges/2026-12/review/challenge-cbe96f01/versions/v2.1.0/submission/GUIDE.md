# 手册 · 2.1.0

Python 3.9+。文本和随包示例只需标准库。工具不联网，不判论文真伪。Agent 或审查人阅读材料，选择原文并决定支持程度、影响与改法。

## 跑通示例

从本目录执行。工作区与输出区可改到任意可写位置，三个目录互不包含。示例是自造的页岩稿和记录，未使用评测材料。

~~~sh
python -B -X utf8 audit.py index --preview -i example/input -w demo-work -o demo-out
python -B -X utf8 audit.py finish --preview --strict -i example/input -w demo-work -o demo-out --draft example/sample.json
python -B -X utf8 selftest.py demo-work
~~~

示意输出 demo-out/result.json 含两项判断、六处绑定。A 的稿件第 2 行指向第 5 行的书目 SR-2，来源首两行只支持潮湿组，修订删去对干燥组的外推。B 指向 TS-8，只有题名，暂删五年断言并索取记录。自测检查上述定位、错误草稿回退、过期索引、跨段拒绝和同一长行分片后的连续短引。换材料时创建新的工作目录，自行给出原生格式的 draft.json，省略 --draft。

## 如何回查

- index 生成 lines.txt、材料指纹及解析情况 map.json 和内部索引 book.json。task.md 与 case.json 的输出要求不作论文证据。--preview 只在短稿时显示完整索引。请在授权环境内处理私稿。
- D2.17 指第 2 份材料的第 17 个非空片段。p. 从 PDF 第一个物理页数起，L 是该提取方式的原行号，计空行。JSON 用字段路径与字段内行，JSONL 另记行号，DOCX 主文档用段落号，长行的 char 指空白归一后的字符范围。换设备回查时同时看题名、版本、节或表号。
- pairs.txt 将每次数字引用对应到本稿书目，并按 DOI 或大写字母加连字符和数字的标识查记录。如 SR-2 | 表 1，或 JSON 记录中的 id、doi、code 字段。纯文本从标题起最多取九行，表格、多栏、复杂脚注务必回查原件。重复书目保留歧义，不代选。作者年仅提示候选，不自动认同一研究。长范围、上标、跨行书目和无标识的来源要人工配对。links.txt、focus.txt 仅辅助查找。
- 普通标记 {{D2.17}} 在短引之后附可识别的书目或材料标题位置。编号匹配不证明支持结论。纯位置、纯引文、截短模式保留原字段语义，必要时手写书目行和来源版本。单次短引最多 360 字符。禁止跨页、跨字段或跨空段。PDF 合引遇大行距显示 […]，跨栏或图像须分引核实。
- finish 按输入指纹和案例号检查，回读 result.json，在 verify.json 留下字段与定位。默认提示结构疑点；--strict 仅在无提示时导出，失败不覆盖先前成品。脚本覆盖字段列表、类型及部分 JSON Schema 的必填、数组及枚举等约束。业务语义、手写引文和复杂契约另核。--record 可增加 run.json，严格限制文件名时不使用。按需用同批结论生成其他指定附件。

## 失败和恢复

Poppler 的 pdftotext 优先，备选 PyMuPDF 或 pypdf。自有环境可安装 poppler-utils 或用 pip install pypdf。受限环境只用已有工具。--pdf auto 会在疑似双栏页切换顺序，也可试 flow 和 layout。表格和脚注回看渲染页，例如 pdftoppm -f 3 -l 3 -singlefile -scale-to 2000 -png paper.pdf work/p3。DOCX 未涵盖全部图片、批注及修订。

具备 pdftoppm、Tesseract 和语言包时，index --ocr chi_sim+eng 可试稀疏页或图片，--ocr-budget 默认 4。对照原图确认符号与数值。无法读取时说明材料、页、已试方法和需要的合法清晰原件，继续可查部分。重做索引后重新选行。维护时先跑自测，再核新学科正反例。工具和样例原创，可选软件依其各自许可使用。
