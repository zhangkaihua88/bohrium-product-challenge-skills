# Assay Trail 2.3.0 使用说明

## 离线试跑

本作品脚本与小例为原创。Python 3.10+ 自带 sqlite3 即可运行常规描述统计、关联和绘图。Welch 需要 scipy，Excel 需要 pandas 和对应的 openpyxl 或 xlrd。在允许联网的准备环境可选运行 `python -m pip install scipy pandas openpyxl xlrd`。无安装权限时按实际能力交付，不能伪造缺少的统计量。输入、输出和计划分开存放，建议给新分析使用空输出目录。

在 Skill 根目录执行下列命令。demo-out 写在可写工作区，路径可改。

```text
python -B -X utf8 trail.py inspect example
python -B -X utf8 trail.py deliver example example/plan.json demo-out
python -B -X utf8 trail.py verify example demo-out
```

**示例预期**　主表 6 个任务。10 条明细去掉 1 条重复和 1 条未登记，8 条明细进入总量。主键 2 按零计入。A、B 两组任务均值分别为 2 和 3 秒，B−A 为 1 秒。若直接看明细均值，B−A 为 −1.5 秒。若只看有明细的任务，任务合计均值差为零。检查 demo-out/analysis.json 的 contrasts 和 demo-out/figure.svg 的 6 个任务点。改在副本内篡改一个点，verify 应以 2 退出且定位 figure.svg。重新执行 run 可恢复。整套输出带代码和计划，例如从项目目录运行 `python -B demo-out/trail.py run example demo-out/plan.json replay`。

## 在计划里改报告和图

deliver 命令在 run 生成且状态正常后自动调用 verify，复算相同才返回完整回执。仅 run 可用于排查中间结果。材料或计划有误应改源文件，保留旧版后重跑。退出码非零或没有取得 ok 与 identical 就不能报告已完成。结果目录自带脚本、原计划与源摘要。

配置字段 deliver 可选，各字段独立。report 和 figure 指定 Markdown 与 SVG 的文件名，内部引用、清单和重跑同步更新。result 可指定一份与 result.json 字节相同的附加 JSON。只用本目录内简单文件名。改名时使用新目录以保留旧成果。title、figure_title、lead 和 subtitle 分别是报告标题、图标题、报告首句和图副标题。静态标题可以直接写。单个可估计比较可在四处引用实时计算字段，示意见 SKILL.md。

- {left}、{right} 为 contrast 组名，{field}、{unit} 为指标和单位。{delta} 为带符号的左减右差，{abs_delta} 为绝对差，{direction} 自动选择增加、减少或持平。{mean_left}、{median_right} 等按组给数，左右两组 n 也是实际分母。无自定义副标题时，单个比较默认标出方向、均值差和两组记录数。
- 有明细时可用 {median_delta}、{detail_delta}、{covered_delta}，方向已给定时可用 {decision}。未估出的字段或多项比较不能套用单差值文案。可省略 lead 和 subtitle，直接使用自动报告里的多项结果。notes 是固定解释文字列表，适合写计量定义与适用范围。文字与常数不会被自动纠错。
- bind 只负责结果契约映射。如自定义 JSON 需要报告差值，可用 `"bind":{"gap":"$.analysis.contrasts.0.delta"}`。不要把实测量写为常数。指定分组下标前先核实真实组序。输出目录外另做排版时，保留渲染脚本，所有数字从本次已核验的数据读取。verify 回执的 outside_manifest 列出目录内未覆盖的附加文件，不能据此声明附加稿通过。修改已有清单中的任一文件将令 verify 失败。

## 主表与明细表

当每条明细是可加总分量，例如任务下的 CPU 使用秒数，可在主计划增加 detail。主表必须有唯一 id，group 和 filters 都指主表列。不要把本来有自己的测量单位的重复试验、平均比率或并行任务的墙钟时间直接求和。每个主键是一个观察单位。不同任务出现相同读数时照常保留。

- detail.source 是真实明细文件。默认同名外键，不同则写 foreign。明细在同一 SQLite 库时重复指定该库路径及明细表名即可，主表和明细各有独立的 table 或 sql。允许明细指定 key、delimiter 等读取规则。主表若还有过滤，先核对所有关联，再以主表保留集为准。
- event 是整个明细表中全局唯一的事件键。完全重复导入只保留首条，除 locator 外其他内容都要相同。不同内容却共用事件键、缺少事件 ID、任一指标非数值或不符合规则，相关主键整体隔离，标 partial。未提供 event 时不去重。未登记的明细不参与统计。主表若有同一 ID 的完全相同导出行，可声明 dedup 为 exact；有冲突的主键须先确认。不要直接用分组名充当事件或对象键。
- measures 指明细字段和单位。若需分单位换算，使用 `"cost":{"unit":"s","unit_col":"unit","factors":{"ms":0.001,"s":1}}`。min、max 作用在换算后的明细上，不截断总和。仅当业务规定没有任何明细的对象为结构性零时使用 `"empty":0`。明细有问题时不得按“没有明细”处理。未声明空值含义时报告缺口。better 依业务指定 lower 或 higher，未知时省略。指标方向与主键去留由任务给定。
- 读回 detail.csv 按 record 回查原始明细、事件键、主键与处置，clean.csv 的 _detail_records 对应参与合计的记录号。audit.csv 保留全部主记录的去向和 blocked_by，snapshot.jsonl 是主表原始记录。主表和明细分别记录来源散列及 SQL。checks.json 另行核对纳入行的归属、总和和分组，未把一个分片同时分给两个主键。
- by_group 的 n、mean、median、sd 针对主键合计，detail_n、detail_mean 针对有效明细。contrasts 中 delta 对应左减右的合计均值差，median_delta 比较合计中位数，detail_delta 比较明细均值，covered_delta 只比较有明细的对象，drop_one 给出删去一个对象后两端的实例。均属观测性描述。判断存疑应解释数据缺口、个体影响或选择条件。

## 字段字典与编排

|输入设置|语义及约束|
|---|---|
|source、references|相对输入根的真实文件、附加字典或说明文件列表。case.json、task.md 若存在自动计入哈希。无 case.json 时计划提供 case_id。|
|key、sheet、headers|JSON 数组的点分路径或 Excel 工作表名或序号。无表头才传 headers。CSV 默认 UTF-8 可带 BOM，encoding 可显式给编码。忽略空白记录并计数，拒绝重复列和宽度不符。|
|table、sql、params、base_table、locator|SQLite 快照用只读连接和授权器，只执行单条 SELECT/WITH。保留主键或行来源，建议有稳定 ORDER BY。带活动日志的库需要一致性备份。只在预期保留主表粒度时给 base_table 和唯一 locator。若还给 id，则须返回同名主表键列，程序独立核对完整的 ID 出现次数，避免缺项与多计碰巧抵消。|
|group、bins|可选分组字段。连续分组示例 `"bins":{"cuts":[7,21],"labels":["early","middle","late"],"right":false}` 为左右无界、左闭右开，right 为 true 改成右闭。无依据不分箱。|
|id、dedup、filters|id 标识独立样本，可重复但重复会停止独立样本检验。dedup 默认空列表，exact 按原字段全等保留首条，指定键时同键内容冲突或键缺失隔离。filters 是对去空格后的字符串做 in 或 not_in 的数组，每条条件均需满足。|
|measures、required、missing|指标原字段到单位字符串或规则对象。默认保留有任一有效指标的行，required 指定必需指标。空值及默认 NA、N/A、?、NaN、null（区分大小写）属缺失，missing 可替换列表，各指标可追加。字段类型错误、未知单位、非有限或违反有据上下界分开记录。min/max 含端点，在因子转换后判断。label 仅控制图标题。|
|notes、bind|供报告使用的解释列表与结果字段映射。数值引用 $.analysis 等实际对象，文件清单与来源自动填充。数组下标从 0 开始，依首次出现的组序及 measures 声明顺序，先回读再引用。重命名示例 `"bind":{"summary":{"$map":"$.analysis.by_group","columns":{"arm":"group","count":"n","avg":"mean"}}}`。|
|contrast、welch、correlations|比较列表、是否做双侧 Welch、成对关联列表。指定 welch 且省略比较时，至多 12 组内做全部两两比较。适用前需确认设计。|

## 读结果

1. source.json 含列名、原文件哈希，实库附建表语句、计数、参数和 EXPLAIN QUERY PLAN，query.sql 是实际查询。snapshot.jsonl 保存读取到的所有原始记录。留存原输入以核对 Excel 格式、源库和未入选列。记录号从 1 开始，用于关联 snapshot 和 audit，不等同于含表头、换行和空记录的物理行号。
2. audit.csv 保留原始对象、去向、原因。clean.csv 带 _record、_locator、_sample、_group、_flags 与转换后的测量。无 id 时用记录序号占位。flagged.csv 只列保留集的组内 IQR 标记。quality.json 汇总原列缺失、有效标识冲突、分步去向和测量问题。多字段问题数可重叠，flow 去向互斥。原始分组缺失只意味着无法分组，须查明是否未登记。
3. analysis.json 保留完整精度及分母。n 是该指标可用观测，rows 是保留行数，missing 为其差。n=1 时样本 SD 不可估。整体和各组各算各的四分位数。n≥4 才按 1.5 倍 IQR 标记，mean_inside 和 delta_inside 为排除标记的敏感性；逐一删除范围从两端删值复算，未用于改动主结果。逐点图用横轴表示数值，垂直错位仅防重叠，条带是四分位区间，菱形表示均值。图中每个圆含源记录号、测量字段与原精度分析值。
4. Welch 使用样本方差和 Satterthwaite 自由度，报告左减右、标准误、未校正 95% CI 和全体计划比较 Holm 调整值。要求独立，不能代替配对、重复测量或多层分析。关联按成对可用值计算，Spearman 取平均秩，OLS 含截距；相关不作因果解释。核查分层与整体趋势、常数列、杠杆点和组间样本数差异。按需补充散点图或异方差诊断。
5. checks.json 来自重新读取清洗表、SQLite 计数与均值、独立中位数与样本 SD 公式、图数据点多重集核对。run.json 含版本和各阶段，result.json 汇聚契约，manifest.json 给出其余生成文件 SHA-256。verify 对同环境字节一致性作严格检查，环境或依赖版本变化可引起差异。脚本不能保证研究设计正确或任意自然语言契约均满足。

重跑相同计划时只替换内容改变的文件。修正数据要重跑 run，再 verify，失败时请看 failure.json，不能把原先的正确结果当新数据的答案。仅限本地、可装入内存的标量表，单表至多 50000 条，适合少量分组及指标。严格只读源文件，输出含原始数据，遵守输入的使用权限。从电子表格打开原值时以文本导入，避免公式解释或丢失前导零。缺失规则、数据版本、重复样本含义或单位冲突待确认时不臆断；记录具体影响和备选解释。修订需同步更新版本、示例、回放测试和依赖记录。
