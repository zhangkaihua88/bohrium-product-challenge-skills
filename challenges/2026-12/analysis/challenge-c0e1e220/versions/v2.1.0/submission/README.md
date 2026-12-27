# 可复算的统计分析与结果解读 2.1.0

从本目录执行 `python -m pip install -r requirements.txt`。Python 3.10+，实测 Python 3.13.1、NumPy 2.5.1、SciPy 1.18.1、Matplotlib 3.11.2。SQLite 使用标准库，运行不依赖网络。缺包时保留错误说明并在有依赖的环境重跑。

```bash
python -B scripts/stat_case.py --case examples/demo_case.json --out demo --check
python -B demo/code/stat_case.py --case examples/demo_case.json --plan demo/code/options.json --out replay --check
```

输入输出示例见 [编码任务](examples/README.md)。每次用独立输出目录。运行时的 `/input/case.json`、`/input/task.md` 和材料原件是事实依据。参数中的相对数据路径以 case 所在目录解析。

## 选取数据和估计量

`data` 或 `source` 接受路径或描述对象。支持 CSV、TSV、JSON、JSONL、SQLite 和内联记录。`data_dictionary` 可以是字段映射、JSON 路径或字段说明列表，使用 `role`、`type`、`label`、`unit`。未自动识别的字段用实际表头传入命令。`--query` 支持只读 SELECT。表和查询优先用明确的 `--data`。多源不自动叠加，`source_check` 在同名分析列上检查取值与重复次数。

| 任务 | 参数或 case 字段 |
|---|---|
| 选择结局和分组 | `--value`、`--group`、`--order` 对应 `value_column`、`group_column`、`group_order`。顺序是前减后，不能代替筛选。 |
| 唯一键和重复读数 | `--key` 对应 `key_columns`，`--uid` 对应 `experimental_unit`。同键冲突隔离，完全同值但未声明键时保留并标记。`--missing` 添加缺失码。 |
| 两条件配对 | 长表加 `--paired` 或 `design="paired"`。条件内平均后按 ID 匹配。明确组内独立编号才设 `design="independent"`。 |
| 构成不同 | `stratum_column` 和 `target_mix` 为分层列和两组共同的固定目标比例。只支持独立组层，两组都必须覆盖所有目标层。 |
| 单列、相关和分类 | `--kind describe`、`--kind correlation --value x --second y`、`--kind categorical --group a --value b`。 |
| 比较目标 | `--estimand mean` 或 `--estimand rank`。`--threshold` 只用于核对同单位均值差的实际界限。 |

更复杂的字段选择可用 `--plan work/selection.json`。例如 `{"cleaning":{"where":[{"column":"duration","op":">=","value":5}]},"field_map":{"primary_p":"tests.p_value","headline":"interpretation.text"}}`。顶层覆盖只写需要修改的分析配置，嵌套对象保留所需的全部键。不要改动原始身份与契约。单位混杂时先根据字典明确换算，另交转换代码和换算前后值，单纯更换单位标签没有换算作用。

## 看结果与复核

- `result.json` 按原字段名交付。`analysis.json` 保存完整估计和 `output_contract_echo`。映射支持字段列表、常用包装和部分 JSON Schema 条件。缺必填值或必填类型不匹配记 `partial`，人工复核 `best_effort`。严格限制额外字段时，辅助信息保存在分析文件中。
- `source_snapshot.csv` 是筛选前主表或查询结果。`row_audit.csv` 以从 1 开始的数据行号连接原表和 `cleaned.csv`。配对、固定构成或事后比较分别产生 `pairs.csv`、`strata.csv` 或 `pairwise.csv`。`sample_size` 按独立单元或完整配对计，`retained_n` 记录筛选与键处理后的行数。
- `report.md`、`figures/` 的图注和 PNG、PDF、SVG 用同一批分析行生成。`--check` 对照附件指纹，重读来源与分析表，对组比较复算统计量、概率及适用的均值差区间。相关与分类分支的回读仅覆盖基础文件与行数核对。`independent-check.json` 记录核查；`run-manifest.json` 给版本、输入与运行参数。
- 无有效来源或样本时查 `insufficient_input`，读入或计算失败看 `failed` 的错误。不能据文件存在判定任务成功。输入分隔符、文本数值、表头、字段选择和单位需要复核。

[方法、适用边界与来源](METHODS.md)。维护时输入解析看 `stat_io.py`，推断看 `stat_analysis.py`，原契约匹配看 `contract.py`。
