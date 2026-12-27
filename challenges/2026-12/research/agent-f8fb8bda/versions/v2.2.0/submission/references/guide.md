# 核对证据与恢复

每案新目录，Python 3.9+，本地只读 input/，写 work/ 和 output/。文本、JSON、JSONL、CSV、TSV 只用标准库。PDF 依次尝试 PATH 中的 pdftotext -layout -enc UTF-8（超时 35 秒）、已装的 PyMuPDF 或 pypdf。缺少文本层时用可用的渲染与 OCR 工具，人工核图，标明页、区域、置信边界。依赖各按本身许可使用，不自动联网或安装。不得用目录标注代替原文。

### 查证与来源

brief.py 按 --q、--then 实查本地资料。每一组检索词是不分大小写、Unicode NFKC 规范化后的字面匹配。表格按字段名和值查，文档按原文查。命中不代表蕴含，特别留心反义、否定与拟议研究。work/retrieval.json 记录来源、首次匹配、命中、失败与复用。候选短句仅用于导航。复查空结果和未命中行，换别名重查时保存初版与修订原因。平台 64 次请求、900 秒上限内尽早交可用结果。工具失败时从原件直接完成可做部分，保留限制。外部检索须题目允许，另列库、日期、字段式、页码、排序、返回与新纳入、限流重试和停止原因。授权不足不绕过。

默认优先 records，分表可按 source_id 唯一对应 sources。--catalog 'list.csv#' 和 --sources 'data.json#/sources' 可指定目录与原件表。# 后为 JSON 指针，CSV 按表头后的逻辑行从 0 起计。例 data.csv#/2 是第三条数据行。页码 p1 是物理第一页，行号从 1 起。短结构记录保留标量原值，数值记录为解析值。长资料只给候选片段，补上确实支持对应结论的页码、行、表列和连续短引。若材料分表或 ID 有歧义，先读原件再修订。

必要时写 work/plan.json 后不传 --q。示例结构如下。bind 和 within 可省，后者将下游范围限定为前置命中，会漏掉部分反例。

```json
{"bind":{"R1":"doc/A.pdf","R2":{"file":"","ref":"source.json#/1"}},"rules":"同温的成对测量","stop":"查完给定记录，补查未命中","questions":[{"id":"Q1","ask":"负载下功率如何？","find":["power|功率","load|负载"]},{"id":"Q2","ask":"是否可能有漂移？","after":["Q1"],"within":"Q1","find":["drift|漂移"]}]}
```

### 判断与复算

review.json 的 disposition 是根据明确元数据作的初分。primary 是原始观测候选，还须逐项核实适用性。secondary、indirect、superseded 分别为二次材料、间接证据与已替代记录。review 和 missing 要明确后续处理。更正关系只采用明确的 supersedes、corrects、replaces、superseded_by 及原记录 ID。链断、分叉、循环或有效更正缺失须查原件，不能自行挑选最有利版本。勘误只改特定终点时，其余终点回溯原件，分别引用。保留旧值与新值对决定的影响。识别相同试验跨报告复用并说明依据。文献数、读取次数、独立单位数分别报告。

结构化材料可加 --delta 第一列 第二列，按第一列减第二列计算，默认仅识别列名后缀一致且唯一的一对对照与处理。--by 字段1 字段2 指定分层，--unit 字段 指定独立单位，--only 字段 值 作精确文本限制。默认尝试报告设计、终点、条件等字段及样本批次标识。无明确单位不估独立数。--minimum 为本题指定的差值闭下限。只有同层 primary 记录参与 comparisons，重复单位全部满足才归为满足，有好有坏列 mixed。range_without 在层内整组删除，空集表示无比较。确认统计量、单位、分母、条件、来源身份和更正范围后再用。脚本不能证明独立、语义或代表性。不可直接合并不同任务或最佳值与均值。删去有疑点单位后仍需注明保留的反证。

### 既有工作兼容

旧研究可独立继续使用 scripts/research.py 的 scan、search、build、verify 命令。与 brief.py 分开工作目录。按[可运行示例](../examples/demo.py)准备 plan.json 和 notes.json。每条 rows 含 decision、why，纳入或背景再写 fact、unit、quotes。文本可直接填行号，PDF 用 `{"at":"p3","line":12,"table":"表2"}`。可选 compare 的有向差是 (left−right)×scale。claims 每项填写 q、kind、refs、text，推断写 limit，反方向写 against。冲突和缺口写 conflicts、gaps。build 失败看 work/research/audit.json 和 candidate.json。verify 回读原件、重放计算并比对实际结果。自定义字段在 fields 组合 `@/main_result` 及 `@/evidence_matrix`。不要将被更正的旧值当当前直接证据。
