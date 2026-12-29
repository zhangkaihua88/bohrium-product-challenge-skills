---
name: clean-research-tables
description: 按数据字典和工单清洗科研汇总表。逐指标换算和质控，区分缺码、未测、删失与真零，核对重复、版本冲突和质量报告。标准库可复跑。
---

# 科研数据清洗与处理

先合读实际原件、字典、工单和交付要求。Harbor 读 `/input/case.json`、`task.md`，在 `/app/work` 工作，交付到 `/app/output`。看清主键、哪些量必须同源、是否允许按独立指标选优。禁止填补、猜单位或推断总体。

## 宽表只交合格实测值

**符合此口径时，直接用下条命令换入实际路径和授权选项。** 程序已完成选优、写文件、回读核验与复跑打包，无需另写清洗器。删失只说明界限。即使界限落在质控范围内，也不能当作实测值、候选版本或统计样本。比较符与规范界留在审计中。如果工单要求保留问题行，走下方原行入口。

```bash
python -B -X utf8 skill/scripts/wide.py select skill/references/panel.csv skill/references/panel_dict.csv demo panel --prefer release proof --unmeasured ND --numeric-missing -99 --unicode-minus --censor "<"
```

参数依次是原表、字典、输出根、case_id。宿主用 `/skills/weekly-skill/scripts/wide.py`，在作品根试样例去掉 `skill/`。Python 3.10+。

- 字典 CSV 或 JSON 记录按 `field,role` 指定原列与用途。所有 `key` 列组成文本键。`priority` 对应 `--prefer` 从高到低，无等级时都省略。`measure` 行的 `metric,source,target,factor,offset,min,max` 为指标、源单位、目标单位、乘数、加数和目标闭区间。无关列标 `ignore`。
- 仅采用工单确认的标记。未测用 `--unmeasured`，字面缺码用 `--missing`，仅当原数各种写法等价才用 `--numeric-missing`。排版负号需 `--unicode-minus`。先识别缺码再换算，保留真零。支持 `--encoding`、`--delimiter`。不同指标缺码不同或字典列名不同用下方 Python 入口。
- 每键每指标按最高有效等级取值。等值留首格，异值整项待核，不降级。主表按键首次出现、字典指标行序排。输出根含 `result.json`，`cleaning/` 中有 `table.csv`（键、metric、value、unit、source_line、source_column）、`audit.csv`（原值、状态、字典行、去向）、`report.json`、快照与程序。核对打印的采用数、真零、冲突及 selected_censored 应为零。冲突、缺键、未解读数或空结果等返回 partial。用 `python demo/cleaning/wide.py demo` 复核，末尾加新目录可重建。

```python
import sys
sys.path.insert(0, "scripts")  # 在作品根运行，宿主改成实际脚本目录
from wide import deliver
print(deliver("references/panel.csv", "references/panel_dict.csv", "demo2", "panel",
    prefer=["release","proof"],
    numbers={"missing":{"ND":"not_measured"},"unicode_minus":True,"censor":["<"]},
    by_metric={"width":{"numeric_missing":{"-99":"missing"}}}))
```

## 原行、长表或成组统计量

用 `from clean import run_table` 和 `q=run_table("references/summary.csv","bundle","references/summary.json")`。替换[规则](references/summary.json)，也可传字典。按指标用 `select_by` 和 `by` 定单位与 QC。标准差沿用均值单位时加 `difference=True`，不加温标偏移。无去重授权就去掉 `dedupe`。[整行有效代表示例 E2](references/example.md)。检查 `cleaned.csv`、`excluded.csv`、`row_audit.jsonl` 和 `quality.json`。用 `python bundle/clean.py check --out bundle --replay` 复算。[格式与别名](references/rules.md)。

**交付前**从原件抽核换算、零、冲突和分母。按实际 `output_contract` 在输出根写齐 `result.json`，保留原 case_id、指定形状与路径、证据及局限。默认索引与契约不同时整包放子目录，在根另写索引。区分材料不足、无法判断和执行失败。只打印摘要。
