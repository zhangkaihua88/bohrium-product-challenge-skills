# 从原始观测到可核对的判断 · 2.3.0

Python 3.10+。安装 `python -m pip install -r requirements.txt`。已用 Python 3.13.1、SciPy 1.18.1、NumPy 2.5.1、Matplotlib 3.11.2 运行。SQLite 使用标准库。无网络依赖。

```bash
python -B run.py --case examples/case.json --out demo
python -B demo/code/stat_case.py --case examples/case.json --plan demo/code/options.json --out replay --check
```

[教学例](examples/README.md) 只有原始表、字典、任务和所需字段。默认 `run.py` 在当前目录找 `input/case.json`，写 `output/`。平台使用绝对路径。数据路径相对 case 所在目录。复跑请使用独立空目录。`--inspect` 可只列来源、表头和要求。

## 不改变原输入

- 读取文件清单，支持 CSV、TSV、JSON/JSONL、内联记录和只读 SQLite。`data_dictionary` 可提供字段映射或路径。识别常见 dictionary、fields、codebook 文件与字段说明。数据文件没有表头时核实列序，必要时用 `--data source.data --no-header --columns x y group`。数据库可给 `--query`，未指定表且只有一张表覆盖全部字典列时会优先选它。镜像只核对，不叠加。
- 任务中的明确列名、有向组序、配对依据和字段缺失码可从表、字典与正文识别。默认独立行；配对要求可靠标识。`--value y` 选一个结局，`--outcomes y z` 选多个。`--estimand mean` 指定均值，`--estimand rank` 适用于独立组分布比较。单列、数值相关或列联表可显式给 `--kind describe`、`--kind correlation --value x --second y` 或 `--kind categorical --group a --value b`。
- 各结局分别建立样本。常用“指标名 区间上限低于 数值 单位”或“指标名 区间下限高于 数值 单位”可自动核对，以同一方向、同一单位、明确且同时成立的要求为限。检查 `analysis.json` 的 plan。列名歧义、不同逻辑、不同置信度、特定缺失策略或误差模型时按真实任务校核修正，不能仅凭自动选择作决定。
- 仅与指定基准比较时可用 `--reference stock`。单结局、要求同时区间超过最小改善时加 `--margin 4 --better higher` 或 `lower`。独立组层使用共同固定比例时可给 `--by size --mix S=0.4 L=0.6`。实际单位必须查证，`--unit` 只标示单位，不执行换算。
- 复杂筛选或契约映射可选 `--plan work/options.json`，例如 `{"cleaning":{"where":[{"column":"day","op":"in","value":[7,28]}]},"field_map":{"headline":"interpretation.text"}}`。覆盖指定配置，保留原身份与输出契约。

## 查阅和复现

`result.json` 按原字段输出。`analysis.json` 保留完整精度、配置、假设和字段匹配情况。检查 `output_contract_echo.missing_required` 和 `best_effort`，手工核实特殊嵌套和类型。`partial` 说明仍需确认或补算，`insufficient_input` 表示没有可用样本，`failed` 查看具体执行异常。

`source_snapshot.csv` 是筛选前的主表或查询结果。`row_audit.csv` 用从 1 开始的源行号对应 `cleaned.csv`。多指标时按指标和行号一起定位。`pairs.csv` 列出完整配对及双方均值。`report.md`、图注、PNG、PDF 和 SVG 用于核对方向与表现。运行脚本和参数见 `code/`，版本、输入哈希与输出摘要见 `run-manifest.json`。`independent-check.json` 对主要数值从清洗结果重新计算，相关和分类仅做基础回读。源码维护从 scripts/work_order.py 的输入识别、stat_analysis.py 的组比较和 contract.py 的字段匹配入手。
