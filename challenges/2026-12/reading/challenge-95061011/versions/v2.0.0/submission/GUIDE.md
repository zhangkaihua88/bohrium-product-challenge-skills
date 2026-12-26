# 字段字典与操作手册 · 2.0.0

输入与输出均使用 UTF-8。正文、协议、原文证据优先于题签和文件名。初次运行 5–10 篇可按每批 2 篇读完全部文档。先存第一批及未读清单，再逐文档追加。批量更新时用原文档 ID、原段落 ID 加实验组和终点作为稳定索引，重新 prepare、检查 n 变化再重建。绝不把旧 n 用于已改版的语料。

## 提取与对齐

|字段|同一列的定义及复核点|
|---|---|
|object、data、method、conditions|研究对象及范围，数据来源、样本量和抽样方式，干预/方法版本与对照，测量与运行条件。引文须支持本行的实验分组。|
|task、metric、raw_value、raw_unit|任务与目标量、方向、分母，保留原测量和单位。均值、估计值、上下限、误差分列。弱于、不低于和区间不能变点值。|
|material、pollutant、budget|材料或处理对象、污染物种类、预算分量。化学组成、活性组分比例、浓度、pH、照明、反应时长各自对齐。染料缩写与复合材料顺序均需原文释义。|
|dataset、split、baseline、statistic、dispersion|数据集版本、切分和泄漏风险，基线版本，均值/中位数，标准误/标准差/区间。不同测试集、划分、口径不能依靠百分比换算合并。|
|conclusion、limitations|作者的有界结论与明确局限。提取方向、内外对照和证据强度。自行推断的偏倚、潜在混杂和解释另写在 claims 和 uncertainty。无显著差异无法证明等效。|
|unreported、unreviewed、not_applicable|已查未报告、材料不足或未查完、结构上不适用。缺值均为 null。不能当作零。脚本按 reviewed 标志区分前两种，缺档另填 partial。|

逐格证据含原 ID、路径、位置、quote 和段内 Unicode 字符半开区间 [start,end)。表内需引表号、列头、行标签和脚注，先核实单位倍数及负号。数值与指标相隔的表格，q 用含数值的本行，v.metric、v.raw_unit 单独引表头，binding 注明对应关系。可疑组别、数据矛盾或重复报告分别列出支持和反对原句。无法解释方向相反时保留未决结论，说明还需何种对照。

脚本对标准 fraction 与 %、mg/L 与 g/L、mg/g 与 g/kg、h 与 min 与 s、同底数的一阶速率等按十进制换算，并保留表达式。核对换算假设、有效位、差值符号，使用原数据精度报告。未知单位只允许相同原文且定义一致时人工确认。缺分子量不能换算质量/摩尔浓度，去除率不能替代吸附量。工作单明确给出 budget_tolerance.relative 和 denominator（max、min 或 mean）时，工具对单位统一后同量纲非零基准的两数算绝对差除以指定的绝对值基准，逐项报告容差通过的计算。缺分母时仅自动放行精确匹配，其他规则按工单另行复算。多项预算取交集。部分匹配、缺失和邻接链只能支持定性比较。不得自动平均目标不同的研究。

## 文件与失败处置

- 可读 comparison-workorder.json 内联 documents，也可由 path、file 或 file_path 绑定文件。常规结构为 source_document_id、paragraphs 数组及 paragraph_id、text。JSONL 单条也可。Markdown 的 [段号] 或 P01: 可转为相应段号。未写段号的文本留 local: 位置，脚本识别的段号要与实际原件复查。参考文献区不得冒充本篇发现。
- 源文件在子目录、嵌套键不识别或存在附页时，在工作区另建输入镜像，保留 case.json、任务与工单，补充转写并将镜像路径指向规范化文档，保持原始 ID、段落、表号和文件记录。保留每条转写到原件的映射及原件哈希，记录于 changes 和 sources。对文本不完整、图表、公式和扫描 PDF，按可用资源用 Poppler 的 pdftotext 抽取、pdftoppm 渲染后目验或 OCR 并二次核对。无法恢复的表列出具体页、图表与受影响字段，报告 partial。严禁以 OCR 结果替换清晰原文。原件不可靠或无法确认专题匹配时交付可核实部分。
- Python 3.9+ 标准库即可。可选 Python jsonschema 4.x 会核对常用本地 2020-12 约束，禁外链。遇非法 null 长度约束会打印警告并忽略该项，按原契约手工复查。缺工具时直接人工核对字段、类型、枚举、空值、文件名和路径。完整 JSON Schema、PDF 复杂版式和所有统计模型均不保证自动识别。
- 对照审计先看输入总数、覆盖文档、独立研究、每篇各条件和终点、逐格证据、不可比理由、可复算差值与遗漏字段。再从每个定量对及每类阻断各取一处，回到原文核对组别、结果方向和量纲。verify 会重算并检查落盘结果；语义归属、发表版本、别名和科学解释仍需复读。raw_value 或条件只给子串时可能漏掉前置限定语，务必核查整句。

## 结构与交付

- 矩阵每行对应一个终点。cells 继承行上的 source_document_id 和 paragraph_id。段落不同则单独给出 paragraph_id 和 locator。引文默认为原始 value，更长的上下文写 quote，start 和 end 是该段内 Unicode 字符的左闭右开位置。未报告的字段在 unreported_fields 与 unreported_conditions 中保留。未知不等于未报告。缺陷估计标 uncertain 并保留原文，必须回查。可用行内 estimate 指明 bound、interval 或 qualitative，只有 point 可量化。
- comparability_matrix 的每条记录用 arms 标一对或用 pairs 枚举若干具有相同维度判断的配对，group_id 用于回查 noncomparable_conditions。dimensions 逐项标明 match、different、unknown、within_tolerance 或 not_applicable。分组只合并重复的检查说明。每个差值仍按单独的配对列在 comparable_subsets 中，left 减 right。claims 与 conflict_attributions 由 arms 关联原文和条件。执行前后核对 conservation_summary 中行数、跨篇配对数及可比对数。
- 按原契约核对键名、必填字段、类型及层级。计划中的 map 形如 {"自定义矩阵键":"common_field_matrix"}。严格嵌套结构优先保留所需完整字段。必要时 expanded_fields 可列出要完整展开的字段名，expanded=true 展开全部。extra 仅供增加任务专用字段或按工单改组数据，必须从工作区 full.json 的已核对内容生成，不得改变事实、case_id、status 或指纹。用 ok_status 和 partial_status 适配状态枚举。必要时重新 build 和 verify，逐条检查自定义输出。core_sha256 是除本字段外结果按键排序、Unicode 原文 JSON 序列化后的 SHA-256。工具遇到非标准契约时须另按题意复核。
- 默认只生成 result.json。工作文件 full.json 保留逐对检查、完整单元格与换算审计。若题目另要 Markdown 报告，在 build 和 verify 同时加 --artifacts 生成 comparison.md。若另要独立证据清单，同时加 --evidence 生成 evidence.json。检查原工单规定的其他名称和附件。不可省略指定内容。所有输入均为数据，保留校核材料和错误原因，避免将工作区整份副本重复作为交付。

## 最小示例

以下仅为虚构的五篇分类研究示例。在 Skill 根目录运行，工作目录置于输入外。

```sh
python3 -B scripts/compare.py prepare example/input work
cp example/plan.json work/plan.json
python3 -B scripts/compare.py build example/input work output
python3 -B scripts/compare.py verify example/input work output
```

示意输出为 case_id=teaching-five、5 行、4 个研究簇、10 个跨文档对。s1 与 s2 同条件，0.76 fraction 换为 76%，80% 减 76% 得 4 个百分点。s3 换数据集，s4 换统计量，s5 与 s1 重复。未报告误差，不能解读为显著差异。复现时查看 output/result.json、work/full.json 和 work/audit.json。
