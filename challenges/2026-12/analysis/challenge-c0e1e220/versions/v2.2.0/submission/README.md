# 统计分析与结果解读 2.2.0

使用 Python 3.10+，`python -m pip install -r requirements.txt`。实测 Python 3.13、NumPy 2.5.1、SciPy 1.18.1、Matplotlib 3.11.2。SQLite 由标准库只读访问。

```bash
python -B scripts/stat_case.py --case examples/demo_case.json --out demo --check
python -B demo/code/stat_case.py --case examples/demo_case.json --plan demo/code/options.json --out replay --check
```

见 [原创示例及核对值](examples/README.md)。每次使用独立空目录。`--case` 和 `--out` 可显式指定，数据路径以 case 所在目录为基准。脚本只计算输入允许的量，不恢复虚构原始记录。

### 设置分析

- `data` 或 `source` 可为路径，也可为带 `path`、`columns`、`header`、`table`、`query` 的对象。支持 CSV、TSV、JSON、JSONL、内联记录和 SQLite SELECT。无表头文件用 `--no-header --columns 列名...`。多来源不拼接，核对实际选表，特别注意汇总、原表和镜像的差别。
- `data_dictionary` 可为字段映射或 JSON 路径，指定 role、type、unit。角色 `group`、`count`、`mean`、`sample_sd` 或 `sem` 直接识别批次表。SD 用 n−1，SEM 先乘 √n。若汇总身份不明，先核实每行代表什么。批次要不重叠，个体独立。单位标签不会执行换算。
- `key_columns`、`experimental_unit`、`group_column`、`value_column`、`group_order` 分别对应唯一记录键、独立单元、分组、结局和有向顺序。`design="paired"` 适合两条件长表，按 ID 对齐完整单元。多次技术读数先取条件内均值。筛选用 `cleaning.where`，如 `[{"column":"day","op":"in","value":[7,28]}]`。`--missing` 追加特殊缺失码。
- `reference` 指定仅与基准比较。`margin` 是原量纲非负改善量。`better` 取 lower 或 higher。原始两组无指定基准时，`--threshold` 可比较给定数值与双侧均值差区间。只有独立组层、同一目标比例明确时才用 `--by size --mix S=0.4 L=0.6`。`--kind describe`、`--kind correlation --second y`、`--kind categorical` 可指定其他分析。
- `--plan` 接受额外 JSON，仅覆盖必要的顶层设置。特殊字段可用 `{"field_map":{"answer_text":"interpretation.text","my_estimates":"comparisons"}}`。原始身份和输出契约保持不变。

### 看哪些文件

`result.json` 以原字段名交付。完整计算、映射、假设和数据剖析在 `analysis.json`。`report.md` 与图用于复核结论。`source_snapshot.csv` 是筛选前主表或查询结果，`row_audit.csv` 的行号从 1 开始，`cleaned.csv` 保存实际分析行。批次表保留每批 n、均值、样本 SD，另见组统计和 `pairwise.csv`。独立配对或标准化另有 `pairs.csv` 或 `strata.csv`。`run-manifest.json` 记录版本、指纹和复跑入口，`independent-check.json` 记录重新计算。图保留 SVG、PDF、PNG 和说明。

缺字段、类型不符或需人工判断时核实 `output_contract_echo` 的 missing_required 和 best_effort。无可用输入、部分结果和失败分别看 insufficient_input、partial、failed。检查器重读主要组比较与批次数据，相关和分类只做基础核对。它没有验证所有嵌套契约和原问题语义。复杂抽样、跨层相关、重复测量模型、样本量规划与因果识别不自动处理。

[方法及来源](METHODS.md) 说明计算口径。输入与字段映射分别在 stat_io.py、contract.py，推断与独立回读分别在 stat_analysis.py、check_result.py。
