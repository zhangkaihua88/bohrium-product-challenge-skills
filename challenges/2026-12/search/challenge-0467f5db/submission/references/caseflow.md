# 运行原始案例与核对结果

`scripts/caseflow.py run` 优先从 `case.json` 的显式材料角色绑定数据，也支持输入目录随附的 `coverage-audit/v1` 清单。输入目录含嵌套案例时，检查 `case`、`task`、`input`、`inputs` 或 `coverage_audit` 中与本次检索有关的字段。路径均指向实际本地材料。

| 案例声明 | 接入内容 |
| --- | --- |
| `case_id`、`output_contract`、`scope` 或 `research_question` | 原案例标识、输出契约和研究问题 |
| `reference_set` 或 `known_reference_set` | 独立已知集的文件或 `rows`、`records`，默认资格由案例或逐行数据指定 |
| `source_catalogs` 和 `query_runs` | 指定来源、字段和查询。也支持分列 `baseline_queries` 与 `supplementary_queries`，保留明确的 `phase`、`mode` 和源 ID。 |
| `citation_graph` | 有方向的引文边、原始 Crossref 字段或带证据的图范围 |
| `local_import_snapshots` | 带明确 `collection` 的 `before`、`after` 留存状态，完整性按双方实际证据声明 |
| `local_repair` | 案例明确授权的本地变体范围，仅对留存目录过滤和已证实的阻碍生成查询 |

列表项或文件描述沿用 [清单接口](interface.md)。例如 `{"file":"responses.json","json_pointer":"/data/works"}`。CSV 列别名可用 `fields`，例如 `{"doi":"/Identifier","title":"/Label"}`。参考角色与检索角色可来自同一个 JSON 的不同位置。重复指向同一条独立参考原始坐标会在检索台账中标记为角色冲突。

如果材料只在自然语言题面或 PDF 中声明，按实际页、表、行内容建立 `coverage-audit/v1` 清单。在 `run --manifest <清单路径>` 继续。`needs_binding` 附的 `input-inventory.json` 提示实际文件、表头和 JSON 数组路径。用供应方文件坐标或实际页码验证角色。查询响应页与可供筛选的本地全集各有独立的完整性标志。以默认标注的 `pending` 保留无法证实的资格。

## 投影与回读

原案例的 `output_contract` 决定 `result.json` 的字段和类型。常见可直接回读的字段包括 `case_id`、`eligible_reference_count`、`baseline_hit_refs`、`final_hit_refs`、`baseline_confirmed_fraction`、`final_confirmed_fraction`、`baseline_omissions`、`residual_omissions`、`candidate_evidence`、`query_log`、`supplementary_queries`、`import_changes`、`status` 和 `uncertainty`。输入更改会在完整回放核对中体现。可查看 `case-status.json` 的绑定字段和缺失字段，确认原案例另外要求的输出。

对同一证据的自定义命名可用显式 JSON 指针映射。以下示意把已证实的比例放入案例要求的 `searched_fraction`。

```json
{"searched_fraction":"/coverage/final/confirmed_fraction"}
```

`caseflow.py project --root /input --out /app/output --map /app/work/result-map.json` 重写投影。顶层和嵌套对象可按本地 `$ref`、合取与备选字段投影，数组支持通用条目契约和按位置声明的条目，允许扩展的标识字段保留。自动投影最多试 24 个备选组合，遇到更复杂的契约时读回执及原始规则复核。`caseflow.py check` 读取现有原案例、参考锁、已保存的审计以及 `result.json`，复跑并核对矩阵与绑定字段的值。`match-matrix.csv` 对公式样式文本加前缀以便安全打开，原标识和值见 JSON。复杂或自定义字段须有实际来源，校验回执列出手工复核字段。`audit_status=partial` 保留事实边界，`status=projected` 表示输出字段已经按契约写齐。

案例内的角色声明与随附清单有分歧时，`binding_notes` 记录另一个清单的路径和哈希。若需按题面手工澄清，提供 `--manifest` 并检查锁定分母及案例预算。`replay_failed` 与 `projection_failed` 分别保留回放和结果构造阶段的错误，可利用早期结果及已生成的台账定位。

同比参考集时，用先前固定的版本、研究问题和纳排证据。点估计在已证实的条件允许时才生成。观察不足时用命中下界、条件区间与待定状态描述证据。保留结果位置和引文边方向，真实补检增量以逐轮确认集合为准。
