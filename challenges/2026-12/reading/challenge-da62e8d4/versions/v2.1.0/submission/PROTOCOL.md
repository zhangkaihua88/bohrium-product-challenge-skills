# 双方法执行手册 · 2.1.0

Python 3.9+，主体仅依赖标准库。方法本身的库按实际材料准备，勿擅自更改有冲突的环境。PDF 文字锚点可用 pdftotext 或 PyMuPDF，正式 JSON Schema 可选 jsonschema。工具记录常用环境变量、硬件、驱动可见性、发行包版本与 NumPy 探测，候选内是否实际调用须看代码和日志。

## 从空目录演练

从本 Skill 目录执行，下面只演示接口，不运行正式案例。

```sh
python -B -X utf8 example/demo.py scratch-demo
python -B -X utf8 caseio.py check example/input/case.json scratch-demo/output/result.json
python -B -X utf8 pair.py verify example/input scratch-demo/output/evidence --recompute scratch-demo/work/again
```

[教学例](example/input/task.md) 依据 Chan、Golub、LeVeque (1983) [论文](https://doi.org/10.1080/00031305.1983.10483115) [第 242 页式 (1.1) 和 (1.2)](https://math.pku.edu.cn/teachers/litj/notes/numer_anal/AmerStat_37_242_Chan_Variance.pdf#page=2)，自编两程序计算离差平方和 S。以有理数计算两两差平方和再除 n 得独立参考。示意输出为整数 [1,2,3,4] 不平移时两法 S 均为 5，加 2^30 后先中心化仍为 5，先求二次矩再减会得到 0，符合近等大数相减的浮点消减。仅限本教学条件，不能据此判定作者的原实验。每次换新路径。

也可在 Skill 根目录按最短调用实跑同一输入，示例只比较一个量，手工分析者已按上述恒等式求出参考值。

```python
from pair import study
values, report = study("example/input","run1","evidence1",
    {"A":["two_pass.py","1073741824"],"B":["one_pass.py","1073741824"]},
    {"S":(5,1e-12)}, conditions={"n":4,"offset":1073741824},
    scope="教学例，两两差平方和除 n，题定绝对容差",seed="无随机项",
    source=("task.md","L3","绝对容差 1e-12"))
print(report["conditioned_claims"])
```

## 目标值和短引如何回到原件

study 的 source 可以是文件和行号二元组，自动保留定位范围内的内容；三元组末项可给短引作字面定位。空白不同会取回实际原文。返回的 audit["sources"] 直接来自冻结的 protocol/sources.json。保留 quote 逐字原文，另用说明字段解释；不要用省略号拼接多段。若契约有 file、locator、quote，命令行 `caseio.py check` 加 `--source-root INPUT` 会在替换文件前逐项核查。该模式下 file 是原始输入根下的相对路径，生成物只有路径与用途，不写成原文引句。

比较规则可另引原件。若某行为“绝对差上限 1.50e-5 m”，给出 `source={"value":("table.csv","L2"),"criterion":("request.txt","L3")}`，对应目标字典设置 `"source":"value","atol_from":"criterion","rtol":0`。atol_cell 会保留 1.50e-5；若用 rtol_from 也同样保留原串。只接受唯一的、已经在比较单位下的十进制数字。多数字如上下界应分开引用唯一短句，百分比与单位换算须另算并记录。不能同时塞入冲突的手填限值。引用位置取自真实文件，不从文件名、数字长短或作者身份猜来源和位数。验收规则、论文参考、程序常量、自选诊断分别记录。

目标来自单行表格时，指定 ref_column 与可选 uncertainty_column（从 0 计）。例如 `"Gain, raw",0.9824,0.0012` 用 `"delimiter":","` 分列后，值列为 1，标准不确定度列为 2。原始行必须唯一且不超过 800 字符。检查原列头和单位，默认仅适合列间隔至少两个空格、数字内采用三位分组的表格。允许显式指定制表符、逗号、分号或竖线。程序在冻结前取整行，拒绝不明确数值、越界列、手填与源表冲突的值。长尾超出 JSON 数字可往返范围、跨行公式、混排表格、需单位转换或重复名时，改用独立量化脚本，保留原始依据和换算式。执行计划保存原始单元格与所用数字，比较结果另列绝对差除以参考标准不确定度（为零时留空）。无测量模型及协方差时，不把这个比值解释为显著性或独立实验验证。所有实际阈值仍须按案例预先给定。

## 有效条件的判断

- 将共同前提只写一次，例如 `conditions={"n":40,"sample/ids":[1,2,3]}`。条件和指标路径相对各方法的**观测对象**。相对路径按斜杠分层，数组从 0 计，字符串区分大小写，取值按 JSON 精确比较，顺序有意义。不要用无序列表、经舍入的数值或未经换算的异单位值作条件，先统一单位或排序。连续变量有允许误差时在独立计量器中按事前规则产生是否符合的布尔观测，保留原值及判定公式。不同指标可指定不同条件，跨方法比较会同时核查两边。
- numeric_decision 是算术判断。decision 是按所需口径的判断。若运行记录不足，记 unknown；明显不一致，记 incomparable。condition_issues 指出哪个方法的什么字段和目标不同。两类均不作通过或未通过，保留原数值的差及数值判断。没有声明条件时只做原有标量比较，不能据此推断方法等价。conditioned_claims 仅汇总有条件的可裁决目标及其阻断项。supported 说明给定范围符合；partially_supported 说明仅部分指标有支持；failed_checks 指有可比项超差且无已通过项；conditions_differ 或 insufficient_evidence 分别指口径不符或证据不足。须结合每行判断，另核原文和方法，不自动给整篇论文评级。
- 例如两个实现都给出了相同斜率，第二个实现却先把每个自变量水平的重复值求平均。带截距的普通最小二乘若每组重复数相同，最小化目标的系数解不变。对任意拟合值，总残差平方和等于各组组内离差平方和，再加各组均值残差平方乘组大小之和。可据此独立核查系数是否等价、残差统计为何不同。重复数不等时，均值回归需按组大小加权才有该保证。此推导不能直接移用到不同损失、随机抽样或正则项。
- 分开列出论文设定、代码默认、实际生效值、推断和诊断性自选。若只见参数声明或仅有摘要，不能以声明证明生效。优先检查实际读入 ID、切分、单位、迭代数、终止时刻或种子，必要时从原始文件再算。有效条件的选择和观测真实性仍要由调用者核对。

## 高级接口，按需要取用

读取原件可先用 `python -B caseio.py scan INPUT work/index.json` 获取哈希、函数和 CLI 参数行。普通 JSON 用 SKILL.md 中的 study。需自定义流程时参考 [可执行计划](example/plan.json) 和 [独立计量器](example/measure.py)。

```sh
python -B pair.py run INPUT work/plan.json output/evidence --work work/jobs --timeout 90 --budget 390
python -B pair.py verify INPUT output/evidence --recompute work/recheck
python -B caseio.py check INPUT/case.json work/draft.json --publish output/result.json
```

1. 长计划含 case_id、scope、seed、sources、parameters、gaps、runs 和 checks。来源 ID 映射到 `[相对文件名,定位,短原文]`。文本 L3 或 L3-8，PDF p2 指物理页，程序核对空白归一后的短引。公式、图、表、OCR 另查原始页并在最终结果写明坐标、读数误差和证据。study 可传同样的字典，每个目标的 source 选 ID，未选时采用第一个。参数逐项标 name、value、kind（paper / appendix / package / code / inferred / chosen）、source 和 note。gaps 是缺失与影响数组。seed 是记录，须把真实种子传入候选。可选 settings 只支持线程数与 PYTHONHASHSEED 的数字字符串，二者不能替代 RNG 设置。
2. runs 恰有两个主方法，ID 用字母开头，只含 ASCII 字母数字、下划线和连字符。每项是 `{"entry":"sub/program.py","args":["--save","{out}/x.json"],"file":"x.json"}` 形式，study 也接受这些字典。cwd 相对输入副本根，args 中 {entry}、{src}、{out} 分别替换为真实脚本副本、输入副本目录、新建 generated 目录。默认解析 stdout 的单个 JSON。固定输出到副本内的新增文件可设 `"collect":["sub/x.json"],"file":"sub/x.json"`。对照组在 runs 追加完整命令并写 base 指向原方法、change 说明变化，保留主结果。
3. 函数模式在运行字典给 function、positional 和 kwargs，或用 kwargs_from 指向输入 JSON，pointer 指向参数子对象。核对生成的 invocation.json 和 return.json。复杂导入可给 bridge 指向计划旁的自编调用器，仅负责实际装载和调用原函数，传入 {entry}、{src}、{out}。禁止用替代实现冒充原件。
4. 非 JSON、异名字段或需要重新计量时，向 study 传 `reducer="work/measure.py"`，或在长计划写同目录的 reducer 名称。它通过 argv 接收两参数，分别为证据的 runs 目录和原始输入根。只读各方法 receipt.json 中 status 为 ok 的 stdout.txt 或 generated 文件，输出以运行 ID 为键的单个 JSON 对象。把可比性依据与独立计算值一同返回，不从参考数倒推。保留缺失信息，不强行补数。复核运行 `verify --recompute` 可重新调用已审阅的计量器。
5. 长计划每项 checks 有 id、left（运行 ID/字段路径）、ref（有限数字或另一位置）、op、unit、source、why。可选 conditions 只对该项有效。令 d 为实测减参考，T 为 atol + rtol × 参考绝对值，两容差必须显式给定。close 检查 |d| ≤ T，le 检查 d ≤ T，ge 检查 d ≥ −T。严格 lt / gt 不加容差。observe 只报实测，incomparable 标记不可比。相对差分母为零时记 null。需要精确长尾时在计量器用整数标度或十进制判定余量，保留原串。不要事后扩大容差。

## 异常和复跑

不修改原件，不同运行使用同源副本。输入、证据、工作目录彼此独立，不含符号链接；运行前确认磁盘足够。外部代码仅在可信隔离环境内运行。工具不提供系统级沙箱。锁保存执行前约定和哈希，不是外部时间认证。

证据目录 protocol/ 保存计划、引文、源哈希和计量器，环境见 environment.json，各 runs/方法名/ 保存真实命令、路径、时间、退出码、原始流和生成文件。observations.json 及 audit.json 记录观测和判定，verify 检查完整性并重算。独立复跑将 protocol/plan.json 与 protocol/adapters 下文件按原相对位置放回同一新工作区，使用相同原件、新证据目录再次 run。CLI 返回 0 只说明完成运行和解析，2 表示部分结果，其他非零查调用或完整性。缺依赖、缺数据、授权受限、算力不足分别保留阻断、已完成证据和最小补件建议。环境不同不等于差异原因已证实。

最终 check 支持字段数组、常见 required_fields / fields / properties 等和本地 JSON Schema。未知契约按原文列出全量路径数组传 --keys 文件，不自行缩减。核实 empty_review、状态、字段类型、附件及引用后交付。
