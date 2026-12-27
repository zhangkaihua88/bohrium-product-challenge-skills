# Assay Trail 2.1.0 使用说明

## 配对分析

在技能根目录运行，输出目录可换成任意独立可写目录。原始材料保持只读。

```text
python -B -X utf8 paired.py run pair-demo demo-pairs timing.csv --id item --condition release --levels two one --value seconds --unit s --registry catalog.csv --group family --positive --better lower
python -B -X utf8 paired.py verify pair-demo demo-pairs
```

示例有 p、q、r 三个共同任务，各自耗时减少 3、2、1 秒。只出现在 one 的 s 用时 5 秒，只出现在 two 的 t 用时 23 秒。两侧总体均值差为 +3 秒，配对平均差为 −2 秒。test 类只有一对，不能单凭这一次观察推广。将 pair-demo 复制到工作区，改动一个有效值后，执行 `python -B paired.py refresh INPUT demo-pairs`，再执行 verify。重新指定列、换表或改变规则用 run。

|参数|解释|
|---|---|
|--id、--condition、--levels、--value|对象键、条件字段、左与右两个值、数值字段，精确匹配；如遇空键、无效数或同键同条件有多个有效记录都注明原因。只有符合设计的一对一对象可用该入口。|
|--unit、--scale|单位标签；混合单位加 `--scale 单位列 s=1 ms=0.001`，只接收已声明的正乘数，目标单位 s。没有换算表时要求原字段已同量纲。|
|--keep、--positive、--dedup|等值条件如 `--keep stage=final` 可重复；positive 仅取正值，dedup 折叠整行完全相同记录。仅在字典支持时选择。|
|--group、--registry、--registry-id|分层字段可来自主表或指定登记文件，异名登记键用 registry-id。同一键分层赋值一致时只取一次，不扩行。空键不关联。冲突排除并提示 partial，明确要求排除冲突时加 --exclude-conflicts。|
|--table、--registry-table、--key|查询主表或登记表的 SQLite 实表名，读取整表并留存 SQL 与查询计划。key 可指定主 JSON 中的数组路径。复杂 SQL 可先在工作区生成真实平表，保留查询代码。|
|--better|指标值越低或越高越好才指定 lower 或 higher；否则只解释数值方向。|

- 每个条件最多取一个有效测量。多个不同读数不自动平均，整组该键该条件隔离，另一侧合格记录仍可进入各自全量。技术重复、时间序列或存在关联的层次抽样需按设计另行分析。无配对时保留缺失说明和独立口径，不能以此补造配对结果。
- audit.csv 对应每条原始记录，登记时用 registry.csv 反查匹配记录号。pairs.csv 仅含共同有效键，按左减右计算。result.json 的 unmatched_delta 表示两侧分别对所有有效键求均值再相减，包含共同键。all_valid 记录两侧分母、单侧键及各自对总体差与配对差之差的贡献。贡献定义为同侧总体均值减配对均值，右侧反号。对外解释时区分构成差与因果影响。
- 每个 part 文件保存某分层配对数据、结果和输入指纹。refresh 输入未变且清单完好时不重算；有更新时重扫输入、校验关联，复用未变分层，更新总结果。若配对对象和渲染规则未变则复用图。只有字节变化的文件被替换。原始行顺序会影响定位，行序变化时受影响的分层也需更新。每次 verify 均独立从输入重算，不借缓存。清单损坏、输入丢失或执行失败时查看 failure.json，修复输入后再 run；不会将旧结果视作新结果。所有缓存均要求可信本地工作区。
- 图中一行一个对象，宜小到中等配对集。长 ID 或特别多的配对请另作分面或摘要图，原始数据仍应完整交付。pair 模式已含主脚本及读取器，默认仅 Python 标准库。

## 常规分析离线试跑

常规 run 也会保留未变文件的时间戳。对纯文本、无 Welch 的任务，来源、计划、代码、产物指纹和环境版本一致时跳过重复计算。有数据变更时重算常规分析，仅替换内容有变化的产物。Excel、SQLite 和 Welch 默认全算。大规模分析若契约未要求 analysis 内嵌全部内容，会指向 analysis.json 并保留部分概览，实际字段可用 bind 引用完整结果。

本作品脚本与小例为原创。Python 3.10+ 自带 sqlite3 即可运行常规描述统计、关联和绘图。Welch 需要 scipy，Excel 需要 pandas 和对应的 openpyxl 或 xlrd。在允许联网的准备环境可选运行 `python -m pip install scipy pandas openpyxl xlrd`。无安装权限时按实际能力交付，不能伪造缺少的统计量。输入、输出和计划分开存放，建议给新分析使用空输出目录。

在 Skill 根目录执行下列命令。demo-out 写在可写工作区，路径可改。

```text
python -B -X utf8 trail.py inspect example
python -B -X utf8 trail.py run example example/plan.json demo-out
python -B -X utf8 trail.py verify example demo-out
```

**示例预期**　7 条原始记录，其中 1 条无法定量。A、B 各 3 条，均值分别为 1.05、1.18 g/mL，B−A 约 0.13。检查 demo-out/analysis.json 的 contrasts 和 demo-out/figure.svg 的 6 个样品点。改在副本内篡改一个点，verify 应以 2 退出且定位 figure.svg。重新执行 run 可恢复。整套输出带代码和计划，例如从项目目录运行 `python -B demo-out/trail.py run example demo-out/plan.json replay`。

## 字段字典与编排

|输入设置|语义及约束|
|---|---|
|source、references|相对输入根的真实文件、附加字典或说明文件列表。case.json、task.md 若存在自动计入哈希。无 case.json 时计划提供 case_id。|
|key、sheet、headers|JSON 数组的点分路径或 Excel 工作表名或序号。无表头才传 headers。CSV 默认 UTF-8 可带 BOM，encoding 可显式给编码。忽略空白记录并计数，拒绝重复列和宽度不符。|
|table、sql、params、base_table、locator|SQLite 快照用只读连接和授权器，只执行单条 SELECT/WITH。保留主键或行来源，建议有稳定 ORDER BY。带活动日志的库需要一致性备份。对一对多明细先处理关系，核对未配对、空值和聚合前后分母。|
|group、bins|可选分组字段。连续分组示例 `"bins":{"cuts":[7,21],"labels":["early","middle","late"],"right":false}` 为左右无界、左闭右开，right 为 true 改成右闭。无依据不分箱。|
|id、dedup、filters|id 标识独立样本，可重复但重复会停止独立样本检验。dedup 默认空列表，exact 按原字段全等保留首条，指定键时同键内容冲突或键缺失隔离。filters 是对去空格后的字符串做 in 或 not_in 的数组，每条条件均需满足。|
|measures、required、missing|指标原字段到单位字符串或规则对象。默认保留有任一有效指标的行，required 指定必需指标。空值及默认 NA、N/A、?、NaN、null（区分大小写）属缺失，missing 可替换列表，各指标可追加。字段类型错误、未知单位、非有限或违反有据上下界分开记录。min/max 含端点，在因子转换后判断。label 仅控制图标题。|
|notes、bind|供报告使用的解释列表与结果字段映射。数值引用 $.analysis 等实际对象，文件清单与来源自动填充。数组下标依首次出现的组序及 measures 声明顺序，先回读再引用。|
|contrast、welch、correlations|比较列表、是否做双侧 Welch、成对关联列表。指定 welch 且省略比较时，至多 12 组内做全部两两比较。适用前需确认设计。|

## 读结果

1. source.json 含列名、原文件哈希，实库附建表语句、计数、参数和 EXPLAIN QUERY PLAN，query.sql 是实际查询。snapshot.jsonl 保存读取到的所有原始记录。留存原输入以核对 Excel 格式、源库和未入选列。记录号从 1 开始，用于关联 snapshot 和 audit，不等同于含表头、换行和空记录的物理行号。
2. audit.csv 保留原始对象、去向、原因。clean.csv 带 _record、_locator、_sample、_group、_flags 与转换后的测量。无 id 时用记录序号占位。flagged.csv 只列保留集的组内 IQR 标记。quality.json 汇总原列缺失、有效标识冲突、分步去向和测量问题。多字段问题数可重叠，flow 去向互斥。原始分组缺失只意味着无法分组，须查明是否未登记。
3. analysis.json 保留完整精度及分母。n 是该指标可用观测，rows 是保留行数，missing 为其差。n=1 时样本 SD 不可估。整体和各组各算各的四分位数。n≥4 才按 1.5 倍 IQR 标记，mean_inside 和 delta_inside 为排除标记的敏感性；逐一删除范围从两端删值复算，未用于改动主结果。逐点图用横轴表示数值，垂直错位仅防重叠，条带是四分位区间，菱形表示均值。图中每个圆含源记录号、测量字段与原精度分析值。
4. Welch 使用样本方差和 Satterthwaite 自由度，报告左减右、标准误、未校正 95% CI 和全体计划比较 Holm 调整值。要求独立，不能代替配对、重复测量或多层分析。关联按成对可用值计算，Spearman 取平均秩，OLS 含截距；相关不作因果解释。核查分层与整体趋势、常数列、杠杆点和组间样本数差异。按需补充散点图或异方差诊断。
5. checks.json 来自重新读取清洗表、SQLite 计数与均值、独立中位数与样本 SD 公式、图数据点多重集核对。run.json 含版本和各阶段，result.json 汇聚契约，manifest.json 给出其余生成文件 SHA-256。verify 对同环境字节一致性作严格检查，环境或依赖版本变化可引起差异。脚本不能保证研究设计正确或任意自然语言契约均满足。

仅限本地、可装入内存的标量表，单表至多 50000 条，适合少量分组及指标。严格只读源文件，输出含原始数据，遵守输入的使用权限。从电子表格打开原值时以文本导入，避免公式解释或丢失前导零。缺失规则、数据版本、重复样本含义或单位冲突待确认时不臆断；记录具体影响和备选解释。修订需同步更新版本、示例、回放测试和依赖记录。
