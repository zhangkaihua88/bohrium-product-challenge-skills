# 统计分析与结果解读 2.0.0

Python 3.10+，用 `python -m pip install -r requirements.txt` 安装支持包。已在 Python 3.13.1、NumPy 2.5.1、SciPy 1.18.1、Matplotlib 3.11.2 下实测。SQLite 使用标准库。本地读取与计算，无网络依赖。

```bash
python -B -X utf8 scripts/stat_case.py --case examples/demo_case.json --out demo --check
```

在空输出目录运行。从 `report.md` 看结论，核实 `result.json` 与分析表、图和原任务。`independent-check.json` 记录回读结果。`--inspect` 只列来源、候选列和计划。`--plan` 指向额外 JSON，保留输入身份与契约。交付内的 `code/options.json` 保存运行覆盖参数，`code/plan.json` 保存识别的设计。复跑时使用原始输入文件及同目录任务说明。

```bash
python -B demo/code/stat_case.py --case examples/demo_case.json --plan demo/code/options.json --out replay --check
```

详见 [最小示例](examples/README.md)、[输入输出](references/output_contract.md)、[统计口径](references/statistical_methods.md)、[易错点](references/pitfalls.md)、[质量核查](references/seven_checks.md)。维护时从 `scripts/sample.py` 核查分析单位，从 `comparison.py` 核查组别比较，从 `contract.py` 排查字段映射。技术重复按单元条件内平均。声明配对只支持长表双条件，默认主比较双侧 α=0.05。暂不自动处理复杂抽样、混合模型、多因素回归、生存分析、因果识别、样本量规划或实验设计。

作品沿用自有统计脚本。设计调研包括 [99mrliu 的同题目录](https://github.com/99mrliu/bohrium-deep-research-skills/tree/main/challenge-c0e1e220/bundle-b-assumption-gated-inference) 的独立审查思路（未见许可）和 [starbilibili 的同题实现](https://github.com/starbilibili/bohr-skill-statistical-analysis) 的参数分离思路（MIT）。未引入其代码、示例或结果。
