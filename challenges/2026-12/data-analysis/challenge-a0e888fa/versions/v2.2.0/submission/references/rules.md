# 规则与复算

规则是 UTF-8 JSON 对象，`version` 为 1，`source` 写实际来源表、字典和工单位置。字段规则放在 `fields`。每项说明 `type` 和依据 `basis`。换算系数、阈值和锚点建议用十进制字符串。命令中的路径可用绝对路径或相对当前目录的路径。

```bash
python scripts/clean.py inspect --data table.csv --input-options plan.json --limit 3
python scripts/clean.py run --data table.csv --plan plan.json --out bundle
python bundle/clean.py check --out bundle --replay
```

首条仅在不确定记录形状时使用。第二条也可用 `--plan -` 从标准输入读取或在 Python 中调用 `run_table(data, out, plan)`，plan 可以是字典、文件路径或 JSON 字节。程序先写暂存目录，回读和复算成功才交付。退出 0 表示完成对账，仍需看 `status`。退出 2 表示命令失败。空表有表头时能产出 partial，分母为零的比率无定义。原件缺失、工单无解和程序失败分开说明，优先保存已核部分。

存在机器契约时可用 `python scripts/contract.py check --case case.json --result output/result.json` 检查常见形状，用 `--artifact` 指定引用文件的字段。仍须直接核对工单和文字约定。

## 交付结果

`deliver(data, out, plan, case_id=..., dictionary=...)` 只用于 case_id、status 和文件路径组成的扁平结果。自动调用同一清洗引擎，将完整证据放到 out/cleaning。默认相对路径字段为 table、audit、report。可用 paths 自定义路径键，从 main.csv、cleaned.csv、excluded.csv、row_audit.jsonl、duplicates.json、report.md、quality.json、rules.json、manifest.json 和 clean.py 中按要求选择。文件必须存在，行数须与实际报告吻合，已有不同清单时拒绝覆盖。

未决冲突、未知单位、解码修复或空表等使状态为 partial。正常转录的明确缺测与带有规范界限的删失不会单独触发 partial。执行失败须报告原因，不能把状态写作 ok。复杂结果请自行按工单映射，不能用默认清单取代原定义。

## 输入

`input` 默认严格 UTF-8，容许 BOM。分隔文件用 `encoding`、`delimiter`、`quotechar`、`skip_lines`。扩展名 .tsv 默认制表符。无表头时 `header:false` 并按顺序列 `columns`。单射 `header_aliases` 做有据的字段改名。可显式指定 `format` 为 csv、delimited、tsv、json、jsonl。JSON 支持平记录数组及 `records_key` 指定的数组，记录字段须一致。编号保留为文本。

原始材料有孤立坏字节时，显式启用 `encoding_errors:"replace"`，损坏单元格会标出并保留原件字节。能确认行界的错列可用 `ragged_rows:"quarantine"`，错列的完整列表在排除表和审计中。未闭合引号、重复表头或不可确定的布局不能猜测对齐。独立表单、PDF、组合均值与误差、跨表连接等请按工单另存提取或投影代码、原件与逐格定位，检查合并基数和未配对项。

## 多个原件与真实字典

```bash
python scripts/clean.py run --data first.csv --data second.csv --dictionary units.csv --plan plan.json --out delivery
```

先按任务明确输入顺序、真实样本粒度和允许的合并。同义且字段一一对应的平表可以堆叠。每份原件的基本文件名须唯一。用 `sources` 的文件名键覆盖 input 设置，`decimal` 和 `group` 是该文件的数值格式，指标显式覆盖优先。若表之间需要键连接、宽长变换或不同批次不可去重，须保留各表独立身份，另做显式适配和基数核验。切勿凭相同列数拼接。

`dictionary` 是实际单位与 QC 表路径。只处理每个指标和源单位唯一一行的明确字典。表头通过 `catalog.columns` 映射，第一层键是 metric、unit、target、factor、offset、min、max、action，值是实际字典表头。前三项必需，非目标单位须有比例或偏移。只接受字典列出的源单位，请连同允许的目标单位原样输入行一起提供。action 仅认 flag 或 null，缺省沿用 catalog.action 或 flag，同指标各行的目标、范围和处置必须一致。字典内的数字用标准十进制，`catalog.input` 可指定编码、分隔符等。实际数据表的读数、指标、单位列名分别用 catalog.field、catalog.metric 和 catalog.unit 指定。单位后缀可用 catalog.embedded 开启。能换算的删失值默认使用目标标签。空值单位仅在 catalog.normalize_absent 为真且原标签已登记时换算。

主表 `main.csv` 默认在原列后给每个数值字段加状态、界限与来源。精确列序可设置 `view` 字典，键为成品列名，值可为清洗列名或下列选择器，x 代表实际字段名。
- `x.state`、`x.op`、`x.bound`、`x.bound_unit` 给出状态、原比较符、规范界限及界限单位。无法确定的界限不冒充目标值。自定义 view 若显示 x.bound 和共用单位列而没有独立 x.bound_unit，main.csv 的单位列及等价判断自动采用规范界限的目标单位，行审计中记录 display_units。若两种单位需要并列展示，应明确输出 x.raw_unit 和 x.bound_unit。cleaned.csv 的删失原标签仍受 normalize_censored_label 控制。被标记保留的超限值显示 flagged。原状态统计另列质控标记。
- `x.raw`、`x.raw_unit`、`x.qc` 是原字段、原单位和超限代码。特殊选择器 `@file`、`@line`、`@row`、`@position`、`@group` 对应原文件、物理行或 JSON 指针、全局输入记录序号、留用序号和重复组。行区间包含完整多行单元格。审计保留原始表头。
- 只给有证据的字段命名，不把已换算的删失上界填成测量。若需要特殊状态码、合成字段或额外分组，则按实际契约另做映射并保留代码。

## 字段

- `text` 按需指定 `trim`、`collapse_whitespace`、`case`（lower、upper、casefold），再使用 `aliases` 映射、`allowed` 校验。未声明的列按原样传递。
- `number` 或 `integer` 支持科学计数法。设 `decimal` 为点或逗号，`group` 为合规的千分位字符。排版负号、全角数字、乘十幂写法分别开启 `unicode_minus`、`fullwidth`、`scientific_x10`。数值使用有限十进制，保留源字串。超出支持精度的值不能静默截断。
- `missing` 匹配去两端空格后的文字，含空白、missing、not_measured、not_applicable、censored 等语义，例如 `{"ND":"not_measured"}`。unicode_minus 只允许解析排版负数，不扩大字面缺码。仅工单明确授权等同负号时，加 missing_minus_variants:true，此时 −999 与 -999 匹配同一字面码，−999.0 仍需另行授权。若所有等值原数均为缺码，改用 numeric_missing。真实负数不在缺码表里登记。工单允许忽略大小写时启用 `missing_casefold`。有具体界限时用 `censor:["<","<="]`，清洗值留空，记录原界、比较符与可换算的目标界限。
- `numeric_missing` 将十进制原数码映射到 missing、not_measured 或 not_applicable。在解析约定的排版和单位后、换算前精确比较。只在所有适用源单位都遵守该码时开启，若是字面特例用 `missing`。未列为缺码的零仍是观测值。不从删失值或无效值推断测量。
- `date`、`datetime` 用 `formats` 列出 iso 或 strptime 模式。多义日期留核。`require_offset` 要求时区，`assume_offset` 仅用于已知固定偏移，`utc:true` 输出 UTC。精度上限为微秒。
- 一列多指标用 `select_by` 选规范化的文本指标，`by` 为各指标覆盖项。除合并的 missing、aliases 外，同名项整体覆盖。未知指标保留原值证据，依赖的读数待核。

## 单位和 QC

`unit` 里的 `column` 是行单位列，`target` 为目标单位。`from` 逐个区分大小写列出非目标单位，转换为原数乘 factor 再加 offset，默认系数 1、偏移 0，每条写明 basis。可加 `anchor:{"source":"1000","target":"1"}` 核验一个已知等价对。`default` 只在字典给出默认单位时使用。`embedded:true` 识别已声明的数值后缀并与单位列核对。规范化删失界限的单位标签需 `normalize_censored_label:true`。

多列共用单位时，从同一原始标签分别换算，必须达成一致的目标单位。单位列不能同时有独立规则。`unit_of` 从指定数值字段继承指标选择与单位规则。差值或标准差加 `difference:true` 只乘比例，绝对端点仍需加偏移。各列的数字格式、缺失、删失与 QC 独立指定。方差、对数和未知量纲需要另立有据规则。

`qc` 采用目标单位的含端点 min、max 及 basis，默认 `action:"flag"` 标记超限，要求置空才选 null。删失界限的检查另用 `qc.censor_bound`。解析失败默认留空，单独保留原值需 `on_invalid:"retain"`，共用单位时禁止保留可能错配标签的无效读数。

## 主键与主表资格

`dedupe` 的 key 为完整联合键，compare 为定义等值的字段，keep 可选 first、last、all。默认同键冲突留整组，缺键也保留并标记。所有非默认的 on_conflict 都要给 conflict_basis。

| on_conflict | 适用情形 |
|---|---|
| retain | 保留整组冲突供复核。 |
| distinct | 等价副本按 keep 选择，同键不同版本均保留。 |
| first、last、ranked | 工单要求按记录位置或来源优先级解决冲突，不判断代表是否适合统计。ranked 的 rank 指定 field 和由高到低的 order，遇并列或全未登记时保留整组。 |
| best_valid | 只交合格代表。required 指定已声明规则的必需列，须纳入 compare。先排除缺键、必需列非有效值或越界、未登记等级，再按可选的 rank 选优。最高有效等级数值相同按 first 或 last 留一条，不同则整键待核。此模式冲突计数仅指最高有效等级的未决分歧。 |

## 文件与口径

- `original.*` 单表保存原件字节。对多表或字典输入，original.json 列出原名和指纹，table-* 和 dictionary-* 逐份保存原件字节，resolved.json 留存展开的指标规则和字典来源位置。`rules.json` 保存本次规则，`manifest.json` 记录版本与指纹。交付内的 `clean.py` 可独立复算。复算不会核实字典释义或单位方向，仍应回看原件。
- `cleaned.csv` 与 `excluded.csv` 按源记录划分。后者保留原字段，source_row 是不含表头的输入记录序号，source_line 是物理行、行区间或 JSON 指针。kept_source_row 与 kept_source_line 指向可确定的代表。元数据列重名时自动加下划线。详见覆盖每条源记录的 `row_audit.jsonl` 与 `duplicates.json`。
- `quality.json` 的 input_rows 含错列，structured_input_rows 排除错列。输入事件、规则后状态和留用状态分别统计。removed_rows 是所有排除行数。主表空格率按实际留用行数计算。可用 `report_by` 指定分组。顶层 `checks` 是要复核的数值列，best_valid 默认核对 required 中的数值列。`numeric_checks` 按字段、指标、单位和分组汇总有效条数、真零和精确校验和，零个有效值时和为 null。校验和仅用于核对清洗结果。
- 同一版本、原件名与字节、规则字节和引擎重跑到原目录时，验证原有文件并返回。任一条件变化时应使用新目录。再次将本版本完整交付中的 `cleaned.csv` 或 `main.csv` 单独与相同规则交给入口，会验证整包后改从原件快照运行，避免对已换算值套用源缺码。单独拷出的 CSV 没有来源信息，不能保证这种保护。旧包请用原版本脚本复核。

方法参考 [Frictionless Table Schema](https://specs.frictionlessdata.io/table-schema/) 的物理表示与逻辑约束以及 [Frictionless Python](https://github.com/frictionlessdata/frictionless-py)（MIT）、[OpenRefine](https://github.com/OpenRefine/OpenRefine)（BSD-3-Clause）、[Pint](https://github.com/hgrecco/pint)（BSD-3-Clause）。独立实现，不要求安装这些项目。
