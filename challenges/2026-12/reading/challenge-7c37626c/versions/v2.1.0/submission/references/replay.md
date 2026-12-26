# 标量复算与证据回读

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
 
## v2.1.0 的首读与复查

在含 input 的工作目录运行时，将以下示例中的 F2 和 F3 换成实际 ID，或省略这两个参数。指定式号时用引号保留括号。

~~~sh
python3 -B /skills/weekly-skill/scripts/equations.py index F2 F3
~~~

第一次索引写入 summary.json、catalog.json、reading.json、index.json 和 evidence.jsonl。reading.json 包括本次选中的原式、派生结构核对与原文附近段落。默认优先展示能对上目录的出版商原件，最多十二式。终端只展示能完整放入预览的记录，more 字段提示尚有未显示内容。全文查阅可根据实际原式 ID、文件名和 xref 定位，附近候选和式号相同都不能单独证明语义关系。

runs 按原顺序串起原文与行内式。字符串是压合排版空白后的连续文字。对象中的 id 是原节点，缺失时 at 是一基 XML 路径，latex 是行内转写。printed_parts 中保留排版式的普通文字和 sub、sup，避免把上下标与正文合并。各段文字需按语法判断指代，省略 ID 的行内式按位置区分。inspect_original 中的 path 从 MathML 根节点 1 逐层按子节点序号定位。区间、分段或复杂排版可能使用单边括号，标记仅提示回看，核对后区分原写法与推断。不要将用于导航的占位符放入引文。

结果含 file 与节点 id 或 formula_id，并有 latex 时，audit --work 可做原转写比对。明确给 file、locator 和 quote 时可核验连续短引，例为 {"file":"measurements.txt","locator":"line=4","quote":"sensor output 5 mV"}。图像、跨节点组合片段、等价改写或无法唯一定位的记录要单独复查。若有给定精确字段映射，可按上节提供 --ledger。

复算计划支持库仑 C 及带词头的电荷量，1 C = 1 A s。不要把温度记号代入电荷单位。量纲与乘幂要完整引用。自动复算核对等式右侧，左端为复合量时须按整个左侧比较。另解其中一个变量时先说明移项及合法性，再代回原式。

