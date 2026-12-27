# 运行与改规则

Python 3.10 或更高版本。全部脚本用标准库，无额外安装。以下命令从 Skill 目录运行。

```bash
python3 scripts/clean.py inspect --case /input/case.json
python3 scripts/clean.py run --case /input/case.json --profile profile.json --out output
python3 scripts/clean.py verify --case /input/case.json --profile profile.json --out output
```

## 直接使用材料清单

生产者可用 JSON、CSV、TSV、JSONL。案例中例如下列材料。实际路径以 case.json 所在目录为准。已有内联记录时无需另造文件。

```json
{"materials":[
  {"role":"extracted_records","path":"readings.csv"},
  {"role":"identity","path":"ids.tsv"},
  {"role":"rules","path":"rules.json"}
]}
```

- 数据也可由 inputs 下的 data_file、row_identity_file、unit_rules_file、locale_rules_file 分别指定。独立单位表和区域表可用 CSV。单独的 JSON 数据文件可内嵌 row_identities 和规则。同一材料角色不明确时改用显式参数。
- 身份表通过 row_id 关联，原始行与身份表位置分别保存在 input_ref 和 identity_ref。每行给出 paper_id、表号和单元格或明确的 observation_id，以及条件与来源语境。身份表中的数值不能用于补值。多条匹配、未匹配、字段冲突均需复核。
- 在案例中直接声明或在 rules.json 里给下列规则。field_aliases、entity_aliases 是原名到规范名，column_aliases 绑定列名。明确目标采用 target_units，独立单位表用 rule_id、source_unit、target_unit、factor、可选 offset 与 metric。区域表用 locale、decimal_separator、thousands_separator。行内的 locale 或 number_locale 引用其名称。

```json
{"target_units":{"mass":"mg"},
 "field_aliases":{"weighed mass":"mass"},
 "entity_aliases":{"control-A":"A"},
 "locale_rules":{"west":{"decimal_separator":",","thousands_separator":"."}},
 "unit_rules":[{"rule_id":"mass-g","source_unit":"g","target_unit":"mg","factor":1000}]}
```

## 特殊输入与覆盖

显式 --profile 取代案例自带规则，需包含本次全部非默认约定。--identities 可指定外部身份表，--input 只指定实际抽取表。

- JSON 接受数组或带 `rows`、`records`、`measurements` 等可识别的对象数组。用 JSON pointer 定位陌生嵌套数组。CSV、TSV、JSONL 用 `--input` 传入，可重复传多个原始表。CSV 默认识别逗号、分号和制表符，可在 profile 明确指定一个字符。默认严格解码 UTF‑8（接受 BOM），已核实的其他编码用 `encoding` 配置。
- 长表建议字段为 `row_id, metric, entity, value, unit, locale, condition`。来源可用同级字段或 `source` 对象，典型字段为 `paper_id, page, table, source_row, source_column, observation_id, locator, url`。建议保留明确的 `duplicate_of`，或在已知同一观测时传实际观测 ID。仅文件名、输入行号和 DOI 无法构成论文单元格锚点。
- 结构化值可以是 `{"lower":"1.2","upper":"2.3"}` 或 `{"value":"1.2","uncertainty":"0.2"}`。独立的 `uncertainty_type` 保留 SD、SE 或其他原口径。检测上界、下界和约等于按限定符保存。无法识别的列留在原行与未映射清单，并纳入保守判定。
- `rules/default.json` 定义列和指标字典。优先使用案例提供的目标和数字规则。配置示例如下。文献给出统一列表单位时，可加 `assumed_input_unit` 及必需的来源说明 `unit_basis`。科学上有意义的条件留在 `condition` 或原列，不用忽略清单移除。

```json
{
  "locale": "de-DE",
  "fields": {"entity": ["Probe"], "condition": ["Prüfbedingung"]},
  "entity_aliases": {"PMMA-A": "PMMA sample A"},
  "metrics": {
    "density": {"aliases": ["rho bulk"], "unit": "kg/m^3", "min": "0", "decimal_places": 1}
  },
  "wide": {
    "bulk density [g/cm3]": {"metric": "density", "unit": "g/cm^3", "uncertainty_column": "density SD", "uncertainty_type": "SD"}
  }
}
```

`fields` 或 `metrics` 的一个同名条目会替换默认条目。领域专用单位规则在 `unit_rules` 中声明 `id, from, to, factor`，可附 `metric` 和 `offset`。系数写十进制或分数文本。显式规则优先于单位表。在加入规则前查源定义和计算口径。

## 输出、合同与回读

`records` 是保留行，`statistical_records` 是通过数值与冲突检查的子集。聚合标量时选择适当的指标、单位、条件和 `value_kind`。区间用 `lower/upper`，阈值用 `qualifier`，避免把阈值当作观测。原值在 `row_audit.raw` 和 `records.raw_value`。原始小数还在 `raw_decimal_literals` 按 JSON pointer 保留完整十进制。JSON 数字用于通用交换，精度敏感的计算使用 `decimal` 或 `exact`。CSV 的公式前缀文本加单引号，JSON 保留原样。审计内部 ID 区分同名输入行，`input_members` 将合并成员关联回原输入和文献出处。

`--draft` 写全量账本，适合首次诊断。正式写出的键以案例 `output_contract` 为准。支持字段数组、名称与描述的映射、常见 JSON Schema。已知的嵌套键可按 `properties` 投影，再校验必填字段和类型。用 `--binding` 映射额外字段，以下键名只是例子。每个 `items` 指针相对该条记录。必要时用 `{"object":{...}}` 组合子字段，用 `{"literal":...}` 提供核实过的说明性元数据。对于合同中的非机器可读要求，回读并检查最终产物。

```json
{
  "fields": {
    "standardized_records": {
      "from": "/records",
      "items": {"row_id": "/id", "result_value": "/value", "paper_location": "/source"}
    },
    "report_path": "/artifacts/cleaned_table",
    "status": {"from": "/status", "map": {"success": "complete"}}
  }
}
```

输出先落盘证据，随后发布 `result.json`。用 `verify` 从相同输入和规则重算，核对主结果与所有生成文件。已有可读结果时，失败重跑或输入覆盖缩小会保留旧结果。确需缩小范围，先向新目录写出并复算，再为重跑加上 `--replace-narrower`。结果为部分完成时，先看 `review` 中的输入位置、代码和阻塞原因，核查后修改 profile 或输入副本并重跑。
