# 标量复算与证据回读

audit 加 --work 时会逐条回读可解析的 quote 与 reported_quote。使用完整证据 id 或文件和 XPath。若引用有省略、公式占位符或经过改写，改为一段连续原文。未能唯一解析的引用记为警告，逐条核实其归属。严格的逐式对应可另外指定台账。

**快速路径。** brief 合并 index 和目标式查询，选择器为原节点 ID、标签或完整 key。原文段落中的 ⟦formula:…⟧ 是索引占位符。按 inline 中的 ID 或路径核对内联符号，引用原文时避开占位符。短引按空白压合匹配，保留原标点。每条输入可简写成 [数值, 单位, 证据 id, 短引]。第三项直接填 task 时，短引须唯一对应 task.md 的一行。引用 case.json 时填写如 case.json#/task_instruction 的完整定位。原始读数、单位证据和假设请勿混用。show 和 replay 使用同一工作目录。

**有限求和。** 支持从 1 到正整数上界（至多 500）的一重求和，求和号后有唯一分组项，可前乘分式。逐项输入按原式中的下标符号与序号绑定。举例，若右端是 1/n 乘以从 i=1 到 n 的 x_i 之和，题设给出两项，则 inputs 可以写成下面的结构。

~~~text
{"n":[2,"count","task","n=2"],"x_{i}":{"1":[4,"1","task","x_1=4"],"2":[6,"1","task","x_2=6"]}}
~~~

这个演示均值为 5。缺序号、缺单位、下标范围不符或分母为零时停止该项复算。summation.terms 与 sum_si_exact 记录逐项贡献和总和。逐项核对序号与原文的行列归属，特别注意同值的不同条件。按题设检查作者选用的权重和零分母处理。复杂求和、隐含乘积、无明确上界或非整数范围需独立解释。

**终稿。** audit 加 --work 可按常用 ID 核对来源和转写，遇到不同写法会提示检查等价性。加 --plan 时重算并读取 --at 指向的实际计算对象，要求 value、unit 与计划展示单位下的结果一致。保留完整精度或精确分数。存在 exact、value_si_exact、reported_value、reported_unit 和规范化 comparison 时一并比较。无量纲求和的可选 terms、sum 按 SI 数值核对。intermediates 中同时有 value、unit、exact_si 的条目核对其换算关系。若题设要求另行舍入或不同字段，按原契约输出，再独立复核末位与依据。该检查不替代对原始读数归属和每步解释的判断。

**索引。** 从案例目录下的实际材料读入。summary.json 展示用到的契约和文件状态。index.json 保留树、符号候选、来源节点、指纹和关联记录。show 的 selector 是完整公式 key、节点 ID、MathML ID 或标签，--tree 展开结构。重复标签可能匹配多条，查看文件名、原始节点和作用域再选。XML 路径按同名子节点的一基序号记录。evidence.jsonl 的文本压合了布局空白，内联公式用定位标记。引用跨内联公式时，分别引用原 XML 节点或独立的文字片段。PDF 行号按提取后的物理页计，公式需要回原页。visual_review 是待查看，no_structured_candidates 只描述工具盘点结果。可用 pdftoppm 的 -f N -l N -r 200 -singlefile -png 生成第 N 页预览，打开并核对式号与目标区域。

**复算。** 下面是演示计划。用 show 选出的真实 formula_key 和 evidence.jsonl 的真实 id 替换示例值。让每条引文读出对应符号、数值和单位。原文值使用 reported，题设给定的假定值使用 case_assumption。未知单位留待核查。计数或无量纲量用 count 或 1，百分数可直接用 %。result_unit 决定输出单位和绝对误差的单位。默认比较用零容差，使用报告精度时按题设解释适用的容差。

~~~json
{
  "formula_key": "artifacts/demo.xml#/article[1]/body[1]/disp-formula[1]",
  "inputs": {
    "d": {"basis":"case_assumption","value":"10","unit":"m","evidence":{"id":"case.json#/task_instruction","quote":"d=10 m"}},
    "t": {"basis":"case_assumption","value":"2","unit":"s","evidence":{"id":"case.json#/task_instruction","quote":"t=2 s"}}
  },
  "result_unit":"m/s"
}
~~~

~~~sh
python3 /skills/weekly-skill/scripts/equations.py replay --work /app/work/formulas --plan /app/work/plan.json --out /app/work/replay.json
~~~

输入符号键使用编译表达式里的准确拼写。普通 mi 用原文字面，带下标项用转写，如 `v_{\mathrm{ref}}`。缺绑定时读返回的 expression。支持单一顶层等式的标量右端、明确的加减乘除、分式、括号、整数幂和可精确表示的平方根。遇到不明并列项、多等号、函数或不支持的布局，回到原文确定算术后再用可用科学工具。可用 mode manual、expression 和 mapping_note 复跑人工转写的标量式，checked_expression_scope 会记录其核验范围。手工式中的变量使用 Python 标识符，乘号显式写出，幂写成 **。

可选 reported 与输入使用同样的值、单位、依据和引文格式。两值准确相等返回 matched，有差但落在声明容差内返回 within_stated_tolerance，超出返回 deviation。误差限取绝对容差与相对容差尺度的较大值。非零容差附 tolerance_basis 和 tolerance_evidence。若依据报告值的末位舍入，说明舍入规则，例如单位为 kPa 且读数按最近 0.001 kPa 舍入时，半个末位为 0.0005 kPa。人工转写返回 arithmetic_only，若提供报告值则另列 comparison_verdict。intermediates 保留 SI 下精确有理数及量纲。常用 SI 单位支持词头、括号、乘除和整数幂，摄氏与华氏温标、超越函数与不确定度传播需要另行建模。

数值引文优先使用同一个短句中的符号、数值和单位。表中数字与表头单位分开时，用单独的数字引文并填写 unit_evidence，字段同 evidence。若同一句有多个赋值，剪成仅覆盖目标量的短引，或提供 source_label 让工具检查符号顺序。结合表头、行标和所在句复核变量的语义归属。

**回读台账。** 可在 work 下手写 ledger.json。formulas 每项填写索引的 key、fingerprint、latex。按实际结果给 result_pointer，例如 `/equations/0/latex` 或 `/formula`。工具也能按公式 ID 和常见的 latex 字段找回最终公式。涉及等价变换的表达保留原转写和变换后的式子各自的位置。claims 每项填写 claim、basis、evidence。标 reported 的 claim 至少有一条 evidence，格式是 `{"id":"实际证据行ID","quote":"可精确回读的短句"}`。指定引文的 result_pointer 时会回读最终结果中的引文。语义是否由引文支持仍需核对。遇到仅能视觉定位的内容，使用原生结果中的页码和图号，并人工回读图片。

~~~sh
python3 /skills/weekly-skill/scripts/equations.py audit --case /input/case.json --result /app/output/result.json --work /app/work/formulas --ledger /app/work/ledger.json
~~~
