# 规则与复算

规则是 UTF-8 JSON 对象，`version` 为 1，`source` 写实际来源表、字典和工单位置。字段规则放在 `fields`。每项说明 `type` 和依据 `basis`。换算系数、阈值和锚点建议用十进制字符串。命令中的路径可用绝对路径或相对当前目录的路径。

```bash
python scripts/clean.py inspect --data table.csv --input-options plan.json --limit 3
python scripts/clean.py run --data table.csv --plan plan.json --out bundle
python bundle/clean.py check --out bundle --replay
```

首条仅在不确定记录形状时使用。第二条也可用 `--plan -` 从标准输入读取或在 Python 中调用 `run_table(data, out, plan)`，plan 可以是字典、文件路径或 JSON 字节。程序先写暂存目录，回读和复算成功才交付。退出 0 表示完成对账，仍需看 `status`。退出 2 表示命令失败。空表有表头时能产出 partial，分母为零的比率无定义。原件缺失、工单无解和程序失败分开说明，优先保存已核部分。

## 独立宽表

`wide.deliver` 用内置的有效代表逻辑逐格选优，按来源行序及字典行序同值留首格，`keep="last"` 则留末格。仅适合每列固定单位、各指标可独立决定去向且只交合格实测值的工单。不同列共用一个指标名时，目标单位和目标 QC 须相同。不同分层、端点、重复测次不能凭数值接近而合并。无编码依据时先保留原件和待核清单。

`input` 和 `dictionary_input` 分别接收下节的读取选项。字典也可用稀疏 JSON 记录数组。例如原字典使用列名、实测等术语，可传 `names={"field":"列名"}, roles={"实测":"measure"}`。原表键名与结果列重名可在 `input` 中用 `header_aliases` 映射，字典相应使用新名。原表错列须先解决，不能强行展开。被略过的空行见 `empty_lines`。命令行示例假设所有测量列都把原数 −99 视为缺码。Python 示例演示仅宽度有此规则。可按授权设 `key_rules={"编号":{"trim":True}}`。`numbers` 定义共用的数值解析和缺码规则。按指标覆盖用 `by_metric`，同名选项整项替换。只在数值带有已知同单位后缀时设 `embedded=True`。无等级时所有合格记录同级。

`audit.csv` 的 source_row 为数据记录序号，source_line 为原文件物理行、行段或 JSON 指针。rule_row 指向字典，output_row 只标最终采用格，selected_line 与 selected_column 指向该项代表格。state 说明读数，reason 说明是否采用。bound 是转换后的删失界。未入主表的超界实测值仍保留在审计中。质量报告按指标复算，并分列已采用格中的原数零与结果零。只计完整键时，采用项、冲突项和无有效版本项之和应为键与指标的组合数。源文件、字典与选择参数随包保存。若须另做表间关联，保留来源位置和投影程序。

## 原行入口的输入

`input` 默认严格 UTF-8，容许 BOM。分隔文件用 `encoding`、`delimiter`、`quotechar`、`skip_lines`。扩展名 .tsv 默认制表符。无表头时 `header:false` 并按顺序列 `columns`。单射 `header_aliases` 做有据的字段改名。可显式指定 `format` 为 csv、delimited、tsv、json、jsonl。JSON 支持平记录数组及 `records_key` 指定的数组，记录字段须一致。编号保留为文本。

原始材料有孤立坏字节时，显式启用 `encoding_errors:"replace"`，损坏单元格会标出并保留原件字节。能确认行界的错列可用 `ragged_rows:"quarantine"`，错列的完整列表在排除表和审计中。未闭合引号、重复表头或不可确定的布局不能猜测对齐。独立表单、PDF、组合均值与误差、跨表连接等请按工单另存提取或投影代码、原件与逐格定位，检查合并基数和未配对项。

## 字段

- `text` 按需指定 `trim`、`collapse_whitespace`、`case`（lower、upper、casefold），再使用 `aliases` 映射、`allowed` 校验。未声明的列按原样传递。
- `number` 或 `integer` 支持科学计数法。设 `decimal` 为点或逗号，`group` 为合规的千分位字符。排版负号、全角数字、乘十幂写法分别开启 `unicode_minus`、`fullwidth`、`scientific_x10`。数值使用有限十进制，保留源字串。超出支持精度的值不能静默截断。
- `missing` 匹配去两端空格后的文字，含空白、missing、not_measured、not_applicable、censored 等语义，例如 `{"ND":"not_measured"}`。工单允许忽略大小写时启用 `missing_casefold`。有具体界限时用 `censor:["<","<="]`，清洗值留空，记录原界、比较符与可换算的目标界限。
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

- `original.*` 保存原件字节，`rules.json` 保存本次规则，`manifest.json` 记录版本与指纹。交付内的 `clean.py` 可独立复算。复算不会核实字典释义或单位方向，仍应回看原件。
- `cleaned.csv` 与 `excluded.csv` 按源记录划分。后者保留原字段，source_row 是不含表头的输入记录序号，source_line 是物理行、行区间或 JSON 指针。kept_source_row 与 kept_source_line 指向可确定的代表。元数据列重名时自动加下划线。详见覆盖每条源记录的 `row_audit.jsonl` 与 `duplicates.json`。
- `quality.json` 的 input_rows 含错列，structured_input_rows 排除错列。输入事件、规则后状态和留用状态分别统计。removed_rows 是所有排除行数。主表空格率按实际留用行数计算。可用 `report_by` 指定分组。顶层 `checks` 是要复核的数值列，best_valid 默认核对 required 中的数值列。`numeric_checks` 按字段、指标、单位和分组汇总有效条数、真零和精确校验和，零个有效值时和为 null。校验和仅用于核对清洗结果。
- 同一版本、原件名与字节、规则字节和引擎重跑到原目录时，验证原有文件并返回。任一条件变化时应使用新目录。再次将本版本完整交付中的 `cleaned.csv` 与相同规则交给入口，会验证整包后改从原件快照运行，避免对已换算值套用源缺码。单独拷出的 CSV 没有来源信息，不能保证这种保护。旧包请用原版本脚本复核。

方法参考 [Frictionless Table Schema](https://specs.frictionlessdata.io/table-schema/) 的物理表示与逻辑约束以及 [Frictionless Python](https://github.com/frictionlessdata/frictionless-py)（MIT）、[OpenRefine](https://github.com/OpenRefine/OpenRefine)（BSD-3-Clause）、[Pint](https://github.com/hgrecco/pint)（BSD-3-Clause）。独立实现，不要求安装这些项目。
