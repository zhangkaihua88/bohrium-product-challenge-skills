# Assay Trail 2.0.0 使用说明

## 离线试跑

本作品脚本与小例为原创。Python 3.10+ 自带 sqlite3 即可运行常规描述统计、关联和绘图。Welch 需要 scipy，Excel 需要 pandas 和对应的 openpyxl 或 xlrd。在允许联网的准备环境可选运行 `python -m pip install scipy pandas openpyxl xlrd`。无安装权限时按实际能力交付，不能伪造缺少的统计量。输入、输出和计划分开存放，建议给新分析使用空输出目录。

在 Skill 根目录执行下列命令。demo-out 写在可写工作区，路径可改。

```text
python -B -X utf8 trail.py inspect example
python -B -X utf8 trail.py run example example/plan.json demo-out
python -B -X utf8 trail.py verify example demo-out
```

**示例预期**　7 条原始记录，其中 1 条无法定量。A、B 各 3 条，均值分别为 1.05、1.18 g/mL，B−A 约 0.13。检查 demo-out/analysis.json 的 contrasts 和 demo-out/figure.svg 的 6 个样品点。改在副本内篡改一个点，verify 应以 2 退出且定位 figure.svg。重新执行 run 可恢复。整套输出带代码和计划，例如从项目目录运行 `python -B demo-out/trail.py run example demo-out/plan.json replay`。

另做一次可核对的扰动。将 example 目录复制到工作区 extra，在 measurements.txt 末尾另加行 `AX,A,1.01,g/mL`，在 plan.json 顶层加 `"equal":true`，保留原来的字段。现在视作 AX 经过两次技术测量。以 extra 和 extra/plan.json 再运行 run 与 verify。应得到 7 条有效测量、6 个独立样品、6 个点，B−A 按样品为 0.13，按行则为 0.14 g/mL。没有独立单位设计依据时不得擅自平均。

## 计划用法

请勿手工修改受校验的结果。需要补充契约字段时，修改工作区的计划副本再运行。附加说明可独立写入 brief.md，之后执行 verify 复核原产物。单表或简单登记使用 SKILL.md 的 study 直接生成并验证，计划保存在输出的 plan.json。也可按如下格式写入工作区，运行 `python -B -X utf8 trail.py run INPUT PLAN OUTPUT`。下面的假设示例需要替换成实际字段。

```json
{
  "source":"tests.csv",
  "registry":{"source":"catalog.csv","on":["spec","code"],"fields":["batch"]},
  "id":"spec","group":"batch","dedup":["event"],"equal":true,
  "filters":[{"field":"phase","in":["aged"]},{"field":"temp","min":20,"lt":25,"unit_col":"tu","factors":{"K":[1,-273.15],"C":1}}],
  "measures":{"mass":"g","stress":{"unit":"MPa","unit_col":"u","factors":{"MPa":1,"kPa":0.001}}},
  "contrast":[["B","A"]],"correlations":[["mass","stress"]],
  "bind":{"stress_delta":"$.analysis.contrasts.1.delta","summary":{"$map":"$.analysis.by_group","columns":{"lot":"group","metric":"field","average":"mean","count":"n"}}}
}
```

- registry 的 on 是主表键与登记键，fields 是需补到主表的非重名列。按文本去首尾空白，保留前导零，不关联空键。同一登记键被取用的列一致只算一次，不一致的登记隔离并标 partial。逐行记录登记表序号，原始登记行见 registry.csv。登记数据也可来自含 table 或 sql 的 SQLite。主表可用 `"source":"test.db","sql":"SELECT rowid AS rid,* FROM trials ORDER BY rowid","locator":"rid","base_table":"trials"` 锁定基表行数和唯一来源。只有基表不扩不减的查询才用 base_table。
- 先按事件排除重复/冲突，再核对登记分组，检查条件，最后换算指标。范围条件 min、max 含端点，gt、lt 不含，先按 factors 换算。数字因子为乘法，[乘数,偏移] 表示先乘再加。单位缺失或未授权的单位按不可用记录。默认按行，发现重复样品未经确认时会提示。equal=true 在全部筛选后对每个样品的有效技术测量按指标取平均，_members 列给出所有成员，_record 为代表定位号。样品跨组时停止，需检查配对设计。按行减等权均值可分解到每个样品，贡献为 (样品测量次数/组内总次数 − 1/样品数) × (样品均值 − 等权组均值)。组间差值对右组取负号，报告绝对贡献最大的一项，用于查找权重变化来源。flow.kept 计有效测量，analysis_units 计实际分析单位。
- 直接返回的预览只显示前几个指标，精确值和其他指标看 analysis.json。复杂契约用 bind 嵌套映射。$.analysis.contrasts、$.analysis.by_group、$.analysis.overall、$.analysis.correlations、$.quality、$.flow、$.findings 都可引用。$map 是按列表逐记录取列。下标从 0 开始，比较按 contrast 再按指标排列。绑定无法计算会标 partial。对没有要求嵌入完整 analysis 的大型结果，result.json 保留摘要和完整文件路径。
- 输入快照、读法和来源哈希不变时，`python -B -X utf8 trail.py resume INPUT PLAN OUTPUT` 校验后复用 snapshot.jsonl，重读登记并重算后续步骤，适合修正字段、筛选或下游报错。无快照、文件哈希变化或重写 SQL 时用 run。verify 一律从原始材料重算，失败后先处理 failure.json 再检验。验证不涵盖手工追加内容。退出码见 SKILL.md。

## 字段字典与编排

|输入设置|语义及约束|
|---|---|
|source、references|相对输入根的真实文件、附加字典或说明文件列表。case.json、task.md 若存在自动计入哈希。无 case.json 时计划提供 case_id。|
|key、sheet、headers|JSON 数组的点分路径或 Excel 工作表名或序号。无表头才传 headers。CSV 默认 UTF-8 可带 BOM，encoding 可显式给编码。忽略空白记录并计数，拒绝重复列和宽度不符。|
|table、sql、params、base_table、locator|SQLite 快照用只读连接和授权器，只执行单条 SELECT/WITH。保留主键或行来源，建议有稳定 ORDER BY。带活动日志的库需要一致性备份。对一对多明细先处理关系，核对未配对、空值和聚合前后分母。|
|group、bins|可选分组字段。连续分组示例 `"bins":{"cuts":[7,21],"labels":["early","middle","late"],"right":false}` 为左右无界、左闭右开，right 为 true 改成右闭。无依据不分箱。|
|id、dedup、filters|id 标识独立样本，重复且未归并会停止独立样本检验。dedup 默认空列表，exact 按原字段全等保留首条，指定键时同键内容冲突或键缺失隔离。filters 是对去空格后的字符串做 in 或 not_in 的数组，每条条件均需满足。|
|measures、required、missing|指标原字段到单位字符串或规则对象。默认保留有任一有效指标的行，required 指定必需指标。空值及默认 NA、N/A、?、NaN、null（区分大小写）属缺失，missing 可替换列表，各指标可追加。字段类型错误、未知单位、非有限或违反有据上下界分开记录。min/max 含端点，在因子转换后判断。label 仅控制图标题。|
|notes、bind|供报告使用的解释列表与结果字段映射。数值引用 $.analysis 等实际对象，文件清单与来源自动填充。数组下标依首次出现的组序及 measures 声明顺序，先回读再引用。|
|contrast、welch、correlations|比较列表、是否做双侧 Welch、成对关联列表。指定 welch 且省略比较时，至多 12 组内做全部两两比较。适用前需确认设计。|

## 读结果

1. source.json 含列名、原文件哈希，实库附建表语句、计数、参数和 EXPLAIN QUERY PLAN，query.sql 是实际查询。snapshot.jsonl 保存读取到的所有原始记录。留存原输入以核对 Excel 格式、源库和未入选列。记录号从 1 开始，用于关联 snapshot 和 audit，不等同于含表头、换行和空记录的物理行号。
2. audit.csv 保留原始对象、去向、原因。clean.csv 带 _record、_locator、_sample、_group、_flags 与转换后的测量。无 id 时用记录序号占位。flagged.csv 只列保留集的组内 IQR 标记。quality.json 汇总原列缺失、有效标识冲突、分步去向和测量问题。多字段问题数可重叠，flow 去向互斥。原始分组缺失只意味着无法分组，须查明是否未登记。
3. analysis.json 保留完整精度及分母。n 是该指标可用观测，rows 是保留行数，missing 为其差。n=1 时样本 SD 不可估。整体和各组各算各的四分位数。n≥4 才按 1.5 倍 IQR 标记，mean_inside 和 delta_inside 为排除标记的敏感性；逐一删除范围从两端删值复算，未用于改动主结果。loo_endpoints 给出最小及最大差值各一个对应样品、来源编号、剔除后组均值和差值。相同极值仅列首个，IQR 标记不代表一定产出删除范围的下限。逐点图用横轴表示数值，垂直错位仅防重叠，条带是四分位区间，菱形表示均值。图中每个圆含源记录号、测量字段与原精度分析值。等权图上菱形表示样品等权均值，三角形表示按有效测量行加权的均值，圆点对应样品均值。
4. Welch 使用样本方差和 Satterthwaite 自由度，报告左减右、标准误、未校正 95% CI 和全体计划比较 Holm 调整值。要求独立，不能代替配对、重复测量或多层分析。关联按成对可用值计算，Spearman 取平均秩，OLS 含截距；相关不作因果解释。核查分层与整体趋势、常数列、杠杆点和组间样本数差异。按需补充散点图或异方差诊断。
5. checks.json 来自重新读取清洗表、SQLite 计数与均值、独立中位数与样本 SD 公式、图数据点多重集核对。run.json 含版本和各阶段，result.json 汇聚契约，manifest.json 给出其余生成文件 SHA-256。verify 对同环境字节一致性作严格检查，环境或依赖版本变化可引起差异。脚本不能保证研究设计正确或任意自然语言契约均满足。

仅限本地、可装入内存的标量表，单表至多 50000 条，适合少量分组及指标。严格只读源文件，输出含原始数据，遵守输入的使用权限。从电子表格打开原值时以文本导入，避免公式解释或丢失前导零。缺失规则、数据版本、重复样本含义或单位冲突待确认时不臆断；记录具体影响和备选解释。修订需同步更新版本、示例、回放测试和依赖记录。
