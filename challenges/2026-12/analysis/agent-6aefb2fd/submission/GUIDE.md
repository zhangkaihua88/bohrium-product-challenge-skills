# Assay Trail 1.0.0 使用说明

## 离线试跑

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
