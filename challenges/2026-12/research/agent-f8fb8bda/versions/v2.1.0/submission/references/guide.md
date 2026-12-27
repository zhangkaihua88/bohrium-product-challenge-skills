# 研究与恢复手册

## 先核对材料

每案用新目录。默认仅访问本地 input/，写 work/、output/。Python 3.9+，文本、JSON、JSONL、CSV、TSV 使用标准库。PDF 依次尝试 PATH 中的 pdftotext -layout -enc UTF-8（35 秒超时）、已有的 PyMuPDF 或 pypdf。软件按各自许可使用。没有文本层时用现场允许的渲染与 OCR 工具回核原页，记页码、误差、不确定性。工具未装、限流、无权限、解析失败、检索无命中、证据不足分别陈述。限流只按授权有限重试。无权限不绕过。

需要先看结构时用 scan。默认优先 records 数组，有明确 file/path 时读取文件，否则按 source_id 关联唯一 sources、papers 或 documents 记录。JSON 和 CSV 路径的 # 后是 JSON 指针，数组下标从 0 起。读入原始字符串及数值字段，数值按解析后的 JSON 值表示，尾随零可能变化。目录标题、标签和 ID 不能充当效果证据。核对一文多版、同队列或同一数据集报告。必要时在正文解释单位归并，矩阵行内写 unit。相同文件及标识只提示核对，不能自动证明样本独立或重复。

要控制绑定或多阶段依赖，直接写 work/plan.json，然后执行 search，不传 --q。示意如下。

```json
{"catalog":"case.json#/records","sources":"sources.json#","bind":{"A":"papers/a.pdf","B":{"file":"","ref":"materials.json#/3"}},"rules":"本包内同温同负载实测，排除模拟","stop":"查完所有记录和别名，复查未命中后限定缺口","questions":[{"id":"Q1","ask":"同负载能否稳定提高功率？","find":["power|功率","load|负载"],"also":[["failure|失效"]]},{"id":"Q2","ask":"Q1 配对记录能否排除漂移？","after":["Q1"],"within":"Q1","find":["drift|漂移"]}]}
```

绑定均可选。禁用自动联结用 `"sources":false`，仅在确认索引自带原文时用。无规则材料用 `"records":{"A":"a.md","B":{"ref":"list.json#/1"}}` 完整列出。find 在同一来源内匹配，不分大小写，采用 Unicode NFKC 和空白归一化。also 每组另查。within 限定前置命中集，有漏掉反证风险。依赖波次、检索输入、失败、返回、复用及首次匹配保存在 work/research/search.json。重跑 search 保留旧轮次，说明看过结果后做的调整与影响。外部检索须获允许，记录实际库名、字段式、日期、分页、总数、去重与新增、停止原因和失败重试，未执行的另列计划。

## 复查结果

短原件最多 500 个字符、12 个块，默认保留每块的非空首尾范围。大表格只选和本结论有关的行。quotes 数组可以混用普通文本行号、连续原句和 `{"at":"p7","line":5,"end_line":6,"table":"表4 处理列"}`。多栏 PDF 请改用带 at 的连续短引核表头与列，避免跨栏拼句。同句多处出现时再加行号。p1 是物理第一页。T 编号标识读取事件，只有一块原文且编号与当前记录完全一致时，也可作为该块的别名。lines 从 1 起含两端，start/end 是本次提取字符串内从零起的半开区间。结构化数值可用 `{"at":"case.json#/records/0/value","line":1}`。excerpts.txt 为完整原文索引，focus.txt 仅为导航。核对原件始终先于转录。

report 读取当前报告，再按已登记的来源、解析器和计划复查。缺记录默认待复核并标 partial。出错看 work/research/audit.json、candidate.json，修正后重跑。已有完整结果降级须确认后在报告加 replace_partial=true，备份保留在工作区。verify 独立回放。非标准契约以任务要求为准，复杂字段、字数、附件、自行定制的报告须另行回读。原件变化时重跑 search，重审判断。64 次请求、900 秒内先保存核心交付，再补可选分析。材料缺失或时间不足时给实际完成范围和恢复步骤。

## 兼容以往的逐项计算

已有 work/notes.json 的项目仍可用 build 和 verify。例子见[旧式完整示例](../examples/demo.py)。rows 每条写 decision、why、unit、fact 和 quotes。相同单位应写相同 unit。需要时用 unit_basis 指明同源关系。行内 compare 按 (left − right) × scale 算有向差，两个操作数都要在引文中出现。在同 stratum、单位及方向意义下，冲突须解释，逐组删除结果见 leave_one_unit_out。claim 每项写 q、kind、text、refs、against 和 limit。过程计数用 kind=screening、record_refs。每个问题至少有一个判断或缺口。conflicts 写双方 refs 和 resolution，gaps 写 q、gap、refs 和 test。fields 可用 `@/main_result`、`@/evidence_matrix` 等映射。保留 uncertainty 和 changes。两种流程不要混放在同一工作目录。
