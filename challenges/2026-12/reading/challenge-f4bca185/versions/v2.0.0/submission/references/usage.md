# 运行与改规则

Python 3.10 或更高版本。全部脚本用标准库，无额外安装。以下命令从 Skill 目录运行。

```bash
python3 scripts/clean.py inspect --case /input/case.json
python3 scripts/clean.py run --case /input/case.json --profile profile.json --out output
python3 scripts/clean.py verify --case /input/case.json --profile profile.json --out output
```

## v2.0.0 快速配置

按需从下例选字段。保存成 profile.json 并传入 --profile。配置文件显式替代案例内配置，保留需要的全部案例声明。未传 profile 时，先读 cleaning_profile，再补入案例同名的顶层规则。显式列映射、单位表和输入格式只采用有来源的定义。

~~~json
{
  "fields": {"row_id": ["export_code"], "metric": ["property_label"], "condition": ["heat_treatment"]},
  "target_units": {"mass": "mg", "length": "mm"},
  "locale_rules": {"lab-A": {"decimal": ",", "group": [".", " "]}},
  "entity_aliases": {"Specimen 3-A": "A3"},
  "metrics": {"transport_rate": {"aliases": ["rate of transport"], "unit": "mg/h", "min": "0"}},
  "unit_rules": [{"id":"U-L1","metric":"transport_rate","from":"mg per 30 min","to":"mg/h","factor":"2","evidence":"demo table header"}]
}
~~~

数值区域优先取原行，其次表头、配置。行上的 locale 或 locale_id 可引用命名规则，decimal_separator、group_separator 可直接声明分隔符。原始 JSON 数字以 JSON 语义读取。数字字符串先按区域解读，再换算。target_units 以规范指标名为键，可调整目标而保留别名和原有阈值。若阈值也随单位变化，务必在 metrics 内按新单位给出阈值。实体词表是精确映射，注意样品亚型、同名不同物质和大小写。

独立身份表用 --identities 指定 JSON、JSONL、CSV 或 TSV。JSON 可写行数组、以 row_id 为键的对象，或在 case 中写 row_identities。身份表以抽取 ID 单独关联，宽表按父行绑定。保留独立文件定位及原始身份内容。支持文献号、原文位置、条件、来源语境、重复指向、实体及数字区域。不会从身份表填入数值或单位。冲突、漏配、重号和多余的身份条目会进入 review。若身份表无统一行 ID，应先据材料在工作目录整理。

可用 --paper-cells 指定独立转录的原文数值表。采用同一字段字典，逐条给出 paper_id、表号和 cell，或明确的 observation_id，或表内 source_row 与 source_column，另加 entity、metric、condition、value、unit 和相应误差字段。使用与抽取表相同的条件口径和定位粒度，务必从实际来源读数，保留原文页码与行列。工具比较同文献、同锚点、同指标下唯一的原始单元格与抽取。未匹配或原文无法解析时保留人工复核项。单位、误差或实验语境冲突时关闭该抽取的统计标记，绝不以原文值替换。无该参数时没有原文比对，来源计数仅反映定位是否齐全。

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

## 输出、合同与回读

用 run --check 一次完成写出和从原输入重算。结果包含 artifacts 相对路径。严格合同没有路径字段时，查看输出目录中 evidence/publications 下以 result.json 的 SHA-256 命名的清单。cleaned.csv 是去重后的可编辑表。row-audit.json 保留包括被合并成员在内的全部输入，含绑定后的条件、精确值、公式、身份表和可选原文核查状态。changes.jsonl 是按行变更，review.json 是异常项，report.json 汇总规则命中行数、异常、来源和保留情况。论文原文与抽取对齐的数量查看 paper_checks。trace --out output --id 原行ID 按 ID、输入位置或父行查整组合并成员，读取账本时检查其文件指纹。内容完整性仍需使用 verify 从原文件复算。

records 适合交付保留记录。合同需要所有输入行时绑定 /row_audit，统计子集用 /statistical_records。review 也含非阻塞提醒。单个标量分析至少需要 analysis_ready 为真且 value_kind 为 scalar 或 uncertainty，并核对 qualifier、指标、条件和单位，不能把区间和限值作为点估计。改规则前后对比 report.json 的行数与决策，逐条核查新增合并与冲突。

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
