# 标量复算与证据回读

## v1.1.0 的短流程

从有 input/case.json 的项目目录运行 `python -B skill/scripts/equations.py scan --start`。平台上使用 /skills/weekly-skill/scripts/equations.py。若未检测到匹配的行间公式数组、允许的 partial 状态与说明字段，脚本会跳过部分结果，按契约自行保存。已有文件保留。正式输出须把尚未完成的部分补齐或说明真实缺失原因。用 save 读取当前查询生成的 sheet.json，可以在任意字段的完整字符串中用 @F1.latex、@F1.formula_id、@F1.label、@F1.key、@F1.source、@F1.locator，或 @E1.id、@E1.line、@E1.locator、@E1.source 引用真实值。替换只发生在完整字段，正文中引用要写实际位置。

**两式相接。** 下方的 steps 按依赖顺序运行。将公式和引文定位改成手头数据。示意第一式 v=d/t，第二式 s=v×u。第二式中 v 直接引用第一步经过量纲核对的精确 SI 结果，无需编造中间量的原文引文。需要原文同一文件、完全相同的符号、先算后用，先确认该符号在两式中的语义和条件相同。前置量缺失时下游保留缺失。若任一上游用了题设假设，后续结果的 conditional 延续为 true。deviations 列出有差异的步骤，evaluated 仅表示各式求值成功。

~~~text
{"steps":[
  {"id":"speed","formula_key":"@F1.key","result_unit":"m/s","inputs":{
    "d":{"basis":"reported","value":8,"unit":"m","evidence":{"id":"@E1.id","quote":"d=8 m"}},
    "t":{"basis":"reported","value":2,"unit":"s","evidence":{"id":"@E1.id","quote":"t=2 s"}}}},
  {"id":"length","formula_key":"@F2.key","result_unit":"m","inputs":{
    "v":{"from":"speed"},
    "u":{"basis":"reported","value":3,"unit":"s","evidence":{"id":"@E2.id","quote":"u=3 s"}}}}
]}
~~~

运行 `python -B skill/scripts/equations.py replay --case input/case.json --plan work/plan.json --out work/proof.json`。示意结果是 4 m/s 和 12 m。exact 以所选展示单位计，value_si_exact 以 SI 计。比较时 reported_in_result_unit 是同单位报告值，reported_over_computed 为报告值与复算值之比，复算值为零则比值为空。单位不一致不等于已证明差错原因。

## 完整标量计划与可选严格核对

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

输入符号键使用编译表达式里的准确拼写。普通 mi 用原文字面，带下标项用转写，如 `v_{\mathrm{ref}}`。缺绑定时读返回的 expression。支持单一顶层等式的标量右端、明确的加减乘除、分式、括号、整数幂和可精确表示的平方根。遇到不明并列项、求和、多等号、函数或不支持的布局，回到原文确定算术后再用可用科学工具。可用 mode manual、expression 和 mapping_note 复跑人工转写的标量式，checked_expression_scope 会记录其核验范围。手工式中的变量使用 Python 标识符，乘号显式写出，幂写成 **。

可选 reported 与输入使用同样的值、单位、依据和引文格式。两值准确相等返回 matched，有差但落在声明容差内返回 within_stated_tolerance，超出返回 deviation。误差限取绝对容差与相对容差尺度的较大值。非零容差附 tolerance_basis 和 tolerance_evidence。若依据报告值的末位舍入，说明舍入规则，例如单位为 kPa 且读数按最近 0.001 kPa 舍入时，半个末位为 0.0005 kPa。人工转写返回 arithmetic_only，若提供报告值则另列 comparison_verdict。intermediates 保留 SI 下精确有理数及量纲。常用 SI 单位支持词头、括号、乘除和整数幂，摄氏与华氏温标、超越函数与不确定度传播需要另行建模。

数值引文优先使用同一个短句中的符号、数值和单位。表中数字与表头单位分开时，用单独的数字引文并填写 unit_evidence，字段同 evidence。若同一句有多个赋值，剪成仅覆盖目标量的短引，或提供 source_label 让工具检查符号顺序。结合表头、行标和所在句复核变量的语义归属。

**回读台账。** 可在 work 下手写 ledger.json。formulas 每项填写索引的 key、fingerprint、latex。按实际结果给 result_pointer，例如 `/equations/0/latex` 或 `/formula`。工具也能按公式 ID 和常见的 latex 字段找回最终公式。涉及等价变换的表达保留原转写和变换后的式子各自的位置。claims 每项填写 claim、basis、evidence。标 reported 的 claim 至少有一条 evidence，格式是 `{"id":"实际证据行ID","quote":"可精确回读的短句"}`。指定引文的 result_pointer 时会回读最终结果中的引文。语义是否由引文支持仍需核对。遇到仅能视觉定位的内容，使用原生结果中的页码和图号，并人工回读图片。

~~~sh
python3 /skills/weekly-skill/scripts/equations.py audit --case /input/case.json --result /app/output/result.json --work /app/work/formulas --ledger /app/work/ledger.json
~~~
