# Assay Trail 2.2.0 使用说明

## 离线试跑

本作品脚本与小例为原创。Python 3.10+ 自带 sqlite3 即可运行常规描述统计、关联和绘图。Welch 需要 scipy，Excel 需要 pandas 和对应的 openpyxl 或 xlrd。在允许联网的准备环境可选运行 `python -m pip install scipy pandas openpyxl xlrd`。无安装权限时按实际能力交付，不能伪造缺少的统计量。输入、输出和计划分开存放，建议给新分析使用空输出目录。

在 Skill 根目录执行下列命令。demo-out 写在可写工作区，路径可改。

```text
python -B -X utf8 trail.py inspect example
python -B -X utf8 trail.py run example example/plan.json demo-out
python -B -X utf8 trail.py verify example demo-out
```

**示例预期**　7 条原始记录，其中 1 条无法定量。A、B 各 3 条，均值分别为 1.05、1.18 g/mL，B−A 约 0.13。检查 demo-out/analysis.json 的 contrasts 和 demo-out/figure.svg 的 6 个样品点。改在副本内篡改一个点，verify 应以 2 退出且定位 figure.svg。重新执行 run 可恢复。整套输出带代码和计划，例如从项目目录运行 `python -B demo-out/trail.py run example demo-out/plan.json replay`。

## 同一批读数的两份导出

```text
python -B -X utf8 trail.py run example example/recheck.json bounds
python -B -X utf8 trail.py verify example bounds
```

**示例预期**　主表的 6 个有效样品都有副本。两份均值同为 1.115 g/mL。可达范围 [1.105, 1.125]，覆盖假设上限 1.12 的两侧。只把 AX 的读数换为副本值，均值便是 1.125。把 example 复制到工作区，暂时挪开副本 recheck.csv 后在该副本目录重跑，观察主表仍有 6 个有效样品、判定为证据不足。放回原文件后重跑并验证，应恢复完整结论。

- 这一步只在计划有 replica 时运行。主表先按字典选定有效记录和分组。指定主表 id 和目标指标，副本用 source、id、field 指定位置、键和数值列。多个主指标时用 replica.measure 指定其中之一，默认第一列。允许给副本单独设置 table、sql、params、key、delimiter、encoding 等读取选项。factor 是副本转到主表单位的正乘数。副本必须已有统一的源量纲；有偏移的温标先按已知公式转换，保留转换脚本。
- 文本键保留前导零、去首尾空白，不用行序对齐。重复只有在明确指定时折叠。replica.dedup=true 按完整行折叠，默认仅在主表 dedup 为 exact 时启用。主表仍重复或副本同键多值时不猜，副本额外对象不加入总体。只为可一对一核对的完整分组给界限。副本查询失败时保留主表，source.json 和 run.json 说明原因。comparison.csv 保留每个副本原值、主表定位、统一单位值、处理类型和差距。副本定位按读取顺序从 1 计，未匹配记录也有明确去向。lower_from、upper_from 标明极端组合每行取哪一侧。mean_if_switched 给出仅换该行的总体均值，changes_decision 表示与原主表阈值判断是否不同。图中紫三角与主表圆点以线段相连，均为同一对象的两份读数。
- 限值 limit 对总体均值生效。direction=max 要求不超过，min 要求不低于。没有给定 limit 只报范围。按每行二选一的口径，等权均值下界取逐行较小值的均值，上界取较大值的均值。上限情形只要上界不超过限值就能确认达标，若下界严格超出就确认不达标，其他完整情形无法确认。下限情形对称。换算前后不对显示位数取整再决策。flip 按有利于翻转的改变量从大到小累计，任意更少替换的变化不超过该数量最大改变量之和。因此在等权且可逐条选择时找到最少替换数，列出一种可复算的选择。review 按差距降序列前八项，定位复核优先级。上限下限描述的是读数冲突，不估计抽样误差。
- 更换数据或修正规则后用相同入口再运行。主表、读取选项和脚本指纹一致时校验并复用主表文本/SQLite 的已解析快照，重新清洗并重读副本。Excel 始终从原件读取。提交输出时只替换内容改变的文件，旧副本核对表失效时移除，状态见 run.json。verify 总是从原件独立重算。输入目录和输出目录分开，使用可信的独立工作区。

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
