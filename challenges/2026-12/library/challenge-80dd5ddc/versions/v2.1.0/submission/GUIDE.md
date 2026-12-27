# 复验与交接 · 2.1.0

适用于有原件读取权和索引交付许可的小中型科研库。仅可读取而不可交付索引时，在 work 临时运行，仅交付获准字段。无授权、无资料或要求纯开放写作的场景不能产生库内实证。

## 一个可复制的小例子

把本目录放在 skill/，在干净工作区执行下列命令。无需登录或联网。示例不读用户文件。

```sh
python -B -X utf8 skill/demo.py work/try1
python -B -X utf8 skill/kb.py verify work/try1/records work/try1/delivery
python -B -X utf8 skill/kb.py search work/try1/records work/try1/delivery "demo=birefringence"
```

示意输入由 demo.py 创建。note.md 在第 2 行以 birefrin- 结尾，第 3 行以 gence 开头。有历史读数、重校更正、改名副本与禁读件。示例输出为 delivery/result.json 和 delivery/kb。温度问题对应 B 表的 0.72 mV，旧值 0.68 mV 由通知说明已替代。不能确认数周稳定性。verify 应回报三次检索和四处回链。示例还核对恢复文件，篡改成 0.73 mV 应失败并保留原结果。再次演示请换空目录。

第二组示例在 tables/ 与 report/ 中。X9 红膜与 X90 红膜不能混用，X9 绿膜条件也不同。以下查询按列名与去除两端空白的单元格值匹配，区分大小写和前导零。

```sh
python -B -X utf8 skill/kb.py measure work/try1/tables work/try1/report "*.csv" signal_mV sample=X9 film=red
```

示意输出中 state 为 conflict，value 为空，values 有 6.4 和 6.7。区域内包含现行表和独立签字表，旧稿和同字节副本不再投票。若明确追溯旧值，可加 --mode history。改成不存在的样本时返回 no_matching_value。

## 读数与判断边界

将下列对象置于允许保存结构化读数的字段中，finish 自动填充精确筛行结果、查询条件、状态、值、行数、引用和排除原因。

```json
{"$measure":{"files":["current.csv","mirror.csv","past.csv"],"field":"signal_mV","where":{"sample":"X9","film":"red"},"mode":"eligible","expect":"6.4"}}
```

files 可用相对路径、模式或列表。eligible 排除明确废止的记录，current 只考虑显式现行，history 只看已废止，all 并看各期。无候选不填写数值；同条件的不同值冲突时分别保留。未匹配文件、坏表和缺值列入 issues。若提供 expect，必须有唯一一致值且与预期相符，否则拒绝写入。数字只对十进制数比较，条件字段和单位列名须精确；不自动换算单位、平均、推断重复数或统计显著性。长行、注释表头、合并单元格、多行 CSV、公式等复杂情况请用相应原生工具复查。最多展示 12 个不同值，代表性证据最多取约 12 个片段，完整解释按需另附原文坐标。verify 会重新从结果中的 selection 筛表核对。

检索把表头附到数据行，识别样本代码以及明确的书目、管理、旧版标注。只有目录或文献题名命中不能证明测量值。首条候选仍要核正文、对象、条件和版本。对常见 questions 与 answers 映射，check.json 的 answer_checks 提示依据和版本风险。若数字结论只引书目，或直接以已废止记录证明现值，finish 会阻止明显错配。原契约允许时，可用 decision 表明确实属于管理事实的 administrative、暂缓的 abstain 或肯定的 supported。只在实质符合时使用。遇到物理术语 current、别名、双重否定等歧义需回读；不适用自动判断的契约可先在 work 验证来源，再自行核对对应字段。工具不能从自然语言证明结论成立，也不能保证每个错误推断都被发现。

## 输入与执行

Python 3.9+ 标准库，kb.py、readers.py、evidence.py 放同目录。PDF 优先 Poppler 的 pdftotext，本地缺失时尝试已安装的 PyMuPDF 或 pypdf。按环境许可选择系统 poppler-utils 或 python -m pip install pypdf，离线环境用已有工具。跨机重放需要相同原件、授权与解析器版本。正式命令见 SKILL.md。

- batch ROOT OUT 建库，必须是分离目录。ROOT 为真实文件树，OUT/kb 不得覆盖既有资料。--case 指向案例，支持 questions、queries、searches、search_queries、qa_questions 中的字符串、数组或映射。已按原编号排队的查询都记录，只展示前 15 组。没有自动识别时用 search ROOT OUT "id=terms" 批量补查。--only "a/**" 过滤路径，--only "a/*" 仅直接子项。-k 控制展示条数。show ROOT OUT 片段号 -r 邻段数 可回看上下文。
- --registry 仅指向获准的相对路径。支持以 path、relative_path、file_path、路径为键列的 CSV、TSV、JSONL、JSON 数组、路径映射或 files/records 等包装。读取 id/doc_id、version、source、status、access、sha256、supersedes 等常见字段。record 为逻辑条目序号，表格含表头，从 1 计。重复记录先对账。不同字段名、嵌套路径、异构版本关系需按台账显式映射。若只准读白名单，先准备获准文件的隔离目录和原路径对照。不要把任何未经授权的信息放入策略。
- --policy 是 JSON，可含 scope 范围说明、deny、exclude、prefer 路径数组、meta 路径到字段的映射、restore 输出目标到来源的映射。手工字段补充或修正台账时要注明理由，受限规则优先。默认排除根的 case.json、task.md。禁读整目录用目录名，允许列名但不许读内容用如 locked/*。** 可跨零至多层，不跟随链接。权限状态须人工查清且显式指定，自动识别 denied、禁读等常用值仅作补充。
- finish ROOT OUT DRAFT --case CASE 读取依据本案字段写好的 JSON。引用标记须为独立对象，可放在任何层级。引用列表可混用片段号和短引，如 `{"$refs":[1,[2,"原文短句"]]}`。跨行不得粘成一句伪引。quote、locator、path、version、sha256、segment、chars 为内置证据结构，chars 是单行或解析单元内从零起算的半开字符区间，重复短语取首次。版本无权威来源时显示内容指纹，不推测日期。复核覆盖常见顶层契约和明确的 answers 数组 ID，复杂契约需逐项人工检查；若自动字段解释不适配，去掉 --case 即跳过自动契约检查，自行逐项核原契约。
- verify ROOT OUT --case CASE 对比主结果和五件附表指纹，重读原件并恢复查询，逐条核引文和已恢复副本。不能判定科学推论或同时被人为替换的全部源记录。少数无法解析材料需记录失败并用可靠原始位置人工补证。变更版本后保留旧包，在新目录重新执行。

## 交接文件与方法

| 路径 | 如何复核 |
| --- | --- |
| result.json | 按问题和子论断查看证据。附上必要的资料根、风险和待补项 |
| kb/catalog.json | 逐路径登记父目录、格式、授权、哈希、可读状态、字段与来源。first_text、identity_hints 与 DOI 候选只是定位线索 |
| kb/index.json | 可查正本、别名、版本与片段范围。每份选最多 16 个区分度高的词，值是出现次数和首个片段号。全文检索仍遍历获准原件 |
| kb/search.jsonl | 每次原始查询、过滤、覆盖、片段命中数、前列编号及跨行 parts。by_file 汇总含管理资料，metadata_only 是只匹配路径或登记信息的文件，未标明角色的笔记仍需人工分类 |
| kb/policy.json、operations.json | 处理范围与副本恢复。meta 一次存于清单。仅在内容一致时确认复用，发生冲突拒绝覆写。仅对本次新增且哈希仍匹配的副本做回滚 |
| kb/check.json | 复算统计、结果与索引摘要，不再复制引文。出现此文件后的 search 为只读，补充正式检索请新建运行 |

检索时在内存生成混合语言倒排表，使用 NFKC、汉字双字组、词频与长度归一，英语连字符断词和跨行汉字仅在检索视图连接。引号内连续短语加权，标题与元数据只作提示。候选前半优先分散到不同内容来源。显式版本状态按当前、历史、两者对照等意图调整排序，不能代替证据判断。只对相同字节合并索引，归一后相同的文本单独提示。源文件摘要比对失败时不得引用该登记版本。

文本支持 UTF-8、带 BOM 的 UTF-16、GB18030 兜底。普通文本、Markdown、CSV、JSONL、BibTeX 按物理行，约 580 字符切分长行。CSV 跨行字段需另核；转义 JSON 在搜索视图解码，引用保留原文。HTML/XML 是解析文本块，部分学术 meta 项可检索但不能当研究正文。DOCX、PPTX、XLSX 使用 OOXML 段落或单元格缓存，图像、批注、合并单元格、修订和公式须人工确认。PDF 页号从 1 计，附解析行。空白页、加密、损坏、OCR 和版面错乱须标限制，获准时另渲染相应页核实。单文件上限 64 MiB，Office 解包 128 MiB，全文驻内存。大库按权限和项目拆批；不应仅凭无命中推断不存在。
