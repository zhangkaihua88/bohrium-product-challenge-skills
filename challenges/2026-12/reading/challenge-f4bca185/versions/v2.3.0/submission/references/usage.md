# 运行与改规则

Python 3.10 或更高版本。全部脚本用标准库，无额外安装。以下命令从 Skill 目录运行。

```bash
python3 scripts/clean.py inspect --case /input/case.json
python3 scripts/clean.py run --case /input/case.json --profile profile.json --out output
python3 scripts/clean.py verify --case /input/case.json --profile profile.json --out output
```

## 直接处理原表

原始列名为标准字段或已有别名时无需配置。该示例在 case.json 中说明文件角色。

```json
{
  "case_id": "demo-sheets",
  "materials": [{"role":"records","path":"data.csv"},{"role":"row_identities","path":"sources.csv"}],
  "target_units": {"mass":"mg"}
}
```

来源表以 row_id 对应一条实际抽取。给出 paper_id、table、source_row 和 condition，或更具体的单元格、观测号等。也可以使用内联 row_identities 数组或按原 ID 为键的对象。身份冲突、缺失、多重匹配一律暂停统计，孤立身份单列。输入中的值或误差不会从身份表补写。

宽表可直接用已知指标加括号单位，如 Mass [g]、Mass SD [mg]、Temperature (°C)。每个指标只有一列中心值和至多一列同名 SD 或 SE，单位可不同。核对自动识别的 expanded_columns。若列名是实验室缩写，运行时加 `--map "row_id=Lot" --map "mass=Qx"` 即可识别 Qx [g] 与 Qx SD [mg]。长表也可以加 `--map "value=Reading"`。这些参数补充原有映射。只需修改少数设置时，profile.json 中仅放变化部分，未指定的顶层项和同层字典条目沿用案例。多行表头、同一指标多组条件或命名不成对时，请用下面的 wide 明确指定，并保留实验条件。

## 输入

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

## 原报告口径

数值、误差和单位分别放 value、uncertainty、unit。误差另有单位时填 uncertainty_unit，另有数字区域时填 uncertainty_locale。SD、SE 可直接作为列名，或用 uncertainty_type 说明口径。宽表每项也可设置 uncertainty_column 和 uncertainty_unit。支持原行中独立的 qualifier 比较符或 lower 与 upper 两列。若上下界为中心估计的置信区间，不要当观测范围。未约定的相对误差不能擅自乘以中心值。原始列留在 row_audit 中。

例如 25 °C、0.9 °F 的标准差，目标为 K，中心值加 273.15 得 298.15 K，标准差乘 5/9 得 0.50 K。若独立误差无法核实，保留已确认的中心值并暂停该行的直接统计。

清洗规则可放 cleaning_profile。target_units、entity_aliases、locale_rules 也可放案例顶层，例如 `{"target_units":{"mass":"g"},"locale_rules":{"site-A":{"decimal":",","group":"."}}}`。数字格式按行、表、配置顺序选择。来源表通过 identity_ref 关联至原始输入位置。自定义转换系数用文本表示。

## 输出、合同与回读

`records` 是保留行，`statistical_records` 是通过数值、来源与冲突检查的点估计。聚合标量时选择适当的指标、单位、条件和 `value_kind`。区间用 `lower/upper`，阈值用 `qualifier`，避免把阈值当作观测。原值在 `row_audit.raw` 和 `records.raw_value`。原始小数还在 `raw_decimal_literals` 按 JSON pointer 保留完整十进制。JSON 数字用于通用交换，精度敏感的计算使用 `decimal` 或 `exact`。CSV 的公式前缀文本加单引号，JSON 保留原样。审计内部 ID 区分同名输入行，`input_members` 将合并成员关联回原输入和文献出处。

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
