# 文件和字段

保留原始 `case.json` 的 `case_id` 与 `output_contract`。接受字段名列表、`required_fields`、`fields`、`schema.properties` 等包装。检查常见类型、必填项、长度与文件后缀。特殊嵌套、枚举和禁止额外字段的严格模式须由使用者按原要求复核。无法匹配时用 `--plan` 中的 `field_map` 指向真实计算，例如 `{"field_map":{"response_stats":"descriptive.groups","primary_p":"tests.p_value","decision":"interpretation.text"}}`。缺项、类型不符或仅保留尽力匹配的值时，请看 `output_contract_echo`，解决后重跑。未知字段不填伪值。

## 读入

- `data` 或 `source` 可为路径或描述对象。`{"data":{"path":"values.csv","header":false,"columns":["batch","depth"]}}` 适合无表头 CSV。TSV 默认制表符。JSON、JSONL 可用对象记录，内联可用 `{"data":{"records":[{"x":1,"y":3}]}}`。
- 字典为 `data_dictionary` 字段映射或 JSON 路径，支持字段 `role`、`type`、`unit`、`label`。`group_column` 和 `value_column` 显式指定分组与结局，另一数值列用 `value2_column`。`kind` 可设 `compare`、`correlation`、`describe` 或 `categorical`。`cleaning.missing_tokens` 指定额外缺失码，`cleaning.where` 例如 `[{"column":"age","op":"in","value":[7,28]}]`。字符串保持前导零，数值目标按数值筛选。
- `{"source":{"path":"line.sqlite","table":"runs","query":"SELECT id,mode,loss FROM runs ORDER BY id"}}`。SQLite 使用只读连接。多表请给表名或只读 SELECT。`primary_source` 指定主文件名，其他源附 `role:"mirror"` 时在主键与分析字段上核对值和重复次数。核对只覆盖同名字段，文本 ID 区分前导零，不自动变换单位。
- 原材料为多层嵌套时，可在外部计划指定实际 `data` 路径、列和字典。相对路径以 `case.json` 所在目录为基准。`--plan` 是顶层覆盖，嵌套对象需完整保留必要键。

## 结果

`result.json` 以原请求名输出。`canonical` 给出完整分析。`retained_n` 是筛选及键核查后的行数，`sample_size` 是进入分析的单元数，配对按完整对计。`cleaning`、`source_check`、`outliers` 和 `duplicates` 是质量信息。`assumptions`、`tests`、`effect_sizes`、`confidence_intervals`、`posthoc` 与 `interpretation` 可追到同一分析表。SQL 执行成功时见 `query`、`database_fields` 和 `query_result`。`partial` 请检查 `uncertainty`、`anomalies`、`plan` 和未满足的字段，`insufficient_input` 补齐数据或数据库设置，`failed` 先排查读入、运行或文件写入错误。
