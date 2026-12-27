# 使用与维护 · 2.0.0

## 从一个例子开始

在本目录执行以下命令。Python 3.9+，文本示例只需标准库。审核人员或执行任务的 Agent 负责阅读材料及判定，命令只索引、连接、检测与导出，不请求外部服务。

~~~sh
python -B -X utf8 audit.py index --preview -i example/input -w demo-work -o demo-out
python -B -X utf8 audit.py finish --preview -i example/input -w demo-work -o demo-out --draft example/sample.json --record --strict
python -B -X utf8 selftest.py demo-work
~~~

示意输出为 demo-out/result.json。合成页岩稿内的两项判断合计绑定 6 处位置。例 A 中 draft.txt L2 将潮湿组的 8% 改善外推到干燥组，records.txt L1-2 明确未纳入干燥试样，应保留原条件。例 B 的五年效果只有题录，暂删并索取随访记录。自测另含错误原句、重复键、案例变更、跨空段、错误归组、无依据的修订和三种合格处理。

正式使用时指定真实 -i 输入、-w 工作、-o 交付目录，三者互不嵌套。只读输入。在 -w 写本案 draft.json，省略 --draft。使用者只需先后执行 index 和 finish。长稿先按要求交付已查范围，标明 partial 和缺口，再更新同一草稿。若任务需要额外报告、修改轨迹或评分表，按同一组判定生成并校验，不自拟平台分。只允许单文件时不加 --record。

## 导航与回查

| 文件 | 如何复核 |
|---|---|
| map.json、book.json | 输入 SHA-256、实际读取方式、警告和工作索引。对图像、损坏页、显示不全的表另查原件。 |
| lines.txt | 非空行单独编号。PDF p. 是从 1 起算的物理页，L 是提取页内行号。文本 L 计空行，分页符分 part。DOCX 主体段落含表格单元格。JSON 用 Pointer 及字段内行，JSONL 另给记录行。char 为归一空白后长行字符位置。 |
| cites.txt、joins.json | 数字标记 → 可能的书目 → DOI 对应的材料位置。先查本稿，再列跨文件候选。合并同记录的字段，便于核对更正、旧版和正文。作者年同名、编号冲突、DOI 相同都需要核验。候选没有可信度排序。 |
| focus.txt、links.txt | 章节、数值和引文导航。可能漏跨行、上标、作者年、断词、长范围和复杂书目，或误收编号列表。用全文和图表确认。 |
| verify.json | 结果字段、标记、定位、指纹和需核对的风险。--record 将精简运行摘要另存到交付侧 run.json。 |

--preview 显示任务开头、契约及小于 11000 字节的索引全文。若材料敏感可去掉此参数，在授权环境内查看索引。task.md 是任务说明，case.json 的 output_contract 不进入证据；其余元数据需要人工区分任务和原文。

## 提示如何处理

仅在草稿中用 {{c:D2.2}} 引待审句，用 {{D3.1-2}} 引支持或限制。标记展开后不改变字段结构。短引归一空白，单处最多 360 字符，行内用竖线取连续片段。PDF 有空行时合引以 […] 隔开，纯引文模式不跨间隙。跨页、跨对象、跨栏请分别引用。

- review.py 从 revision、replacement、fix、修改建议等字符串字段找替换句，按本条所绑定的证据行检查。c 和 cq 是被审文字，p 只给位置，不能充当实质证据。完整行提供上下文。支持判断若只有待审句，或只见题名、撤回线索，会提示核查。
- scope、quantity 提示回看数字、维度及归属。分数可与按相应小数位舍入的百分率核对。比较证据必须同条件。comparison 提示回查未直接证实的比较。method 区分报告缺口与明确肯否。conflict 检查同一来源行、同一 P 值是否同时被要求保留和删除。
- 上述仅是复核线索，不能推断所有同义转述、分母或施事。无原文标记、长距离指代、混合多条研究、复杂列名、脚注、派生指标可能漏检或误报。把有意义的提示逐条查回原页。若派生结果正确，补证据、说明推导。手写引文自行核对。
- finish 默认生成供回读的结果并报告警告。--strict 仅在无警告时生成新结果。可识别常用字段模板、required_fields 及部分 JSON Schema 的必填项、枚举、类型、数组长度和简单模式。条件、依赖、自然语言约束和具体科学含义均需人工核。无效定位或案例号不会覆盖旧结果。核对退出码与结果内容，避免误交旧文件。

## 依赖与恢复

优先调用 Poppler pdftotext，备选 PyMuPDF 或 pypdf。可在自有环境安装 poppler-utils 或用 pip install pypdf。受限环境只用已有工具。--pdf auto 在疑似并排页切换阅读顺序，可用 --pdf flow 和 --pdf layout 分别核文字和表格。DOCX 主体不含全部批注、图片和修订。XML、HTML、CSV 为源码行。

图像与扫描页可使用 Tesseract、语言包及 pdftoppm。例 index --ocr chi_sim+eng 最多尝试四张稀疏 PDF 页或图片，--ocr-budget 可调整。用 pdftoppm -f 3 -l 3 -singlefile -scale-to 2000 -png paper.pdf work/p3 核查第 3 页的栏界、单位和数值。无法辨读则注明页和缺口，索取高清图或合法原件。摘要未述不能断定原文漏报。

更换材料、提取器、OCR 或版本后另开工作目录重新索引并重新选标记。不要编辑 book.json。维护时复跑自测并加入新领域的无缺陷、歧义、缺来源和反向修订例。记录保留在授权范围。工具与样例原创，可选依赖按其各自许可使用，未随附第三方代码或论文。
