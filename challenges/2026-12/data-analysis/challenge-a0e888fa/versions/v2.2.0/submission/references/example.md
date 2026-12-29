# 自造汇总表样例

## 跨表汇总 D

在作品根目录执行 SKILL.md 的 Python 例子，无需安装包。输入是 plate.csv、supplement.csv 和 scales.csv，均为自造材料。

- D1 指标与样号为联合键，先主表再附表，按字典映射。两份数据的四列是样号、指标、读数、单位。样号保留前导零。
- D2 仅认字典的单位。位移 L 统一 m，力 F 统一 N，范围在字典给出，越界标记保留。排版负号与普通负号等价。原数 −99 为缺失，ND 为未测，删失保留比较符及界限，读数留空。这些状态使用已知目标单位。
- D3 每个等价版本保留首条。不同版本保留待核，不能当作独立测量。

SKILL.md 首屏的 deliver 写出 demo/result.json。它指向 demo/cleaning/main.csv，主表有 7 条，demo/cleaning/excluded.csv 有 3 条。01 的上界为 0.002 m，读数为空。02 是真零。03 为未测。04 保留 1.8 N 与 1.9 N 两个版本。05 超界保留，06 缺失。用 `python demo/cleaning/clean.py check --out demo/cleaning --replay` 可从两份原件和单位字典复核。

### 只生成清洗包的原入口

在作品根目录执行。以下例将交付表写到 direct-run/main.csv。若使用新版 deliver，默认生成 demo/cleaning/main.csv 及 demo/result.json。

```python
import sys
sys.path.insert(0, "scripts")
from clean import run_table
plan = {"version":1, "source":"示例 D，换成真实工单与原表位置",
 "sources":{"supplement.csv":{"header_aliases":{"label":"sample","type":"property"}}},
 "fields":{"reading":{"type":"number","basis":"D2","unicode_minus":True,
           "missing":{"ND":"not_measured"},"numeric_missing":{"-99":"missing"},"censor":["<","<="]}},
 "catalog":{"field":"reading","metric":"property","unit":"units","normalize_absent":True,
            "columns":{"metric":"property","unit":"from","target":"to"}},
 "dedupe":{"key":["sample","property"],"compare":["reading","units"],"keep":"first",
           "basis":"D1","on_conflict":"distinct","conflict_basis":"D3"},
 "view":{"sample":"sample","property":"property","reading":"reading","units":"units",
         "state":"reading.state","op":"reading.op","bound":"reading.bound",
         "file":"@file","line":"@line"}}
q = run_table(["references/plate.csv","references/supplement.csv"], "direct-run", plan,
              dictionary="references/scales.csv")
print(q["status"],q["output_rows"],q["removed_equivalent_rows"],q["pending_keys"][:5])
```

## 有效版本筛选 E2

打开 selection.csv，在作品根目录运行下例。E2.1 规定 id 为文本主键。E2.2 规定 x 为位移，统一 mm，m 乘 1000。原数 −99 为缺码，ND 未测，小于号为删失。E2.3 仅留 −120 到 120 mm 的实测值，final 优先于 draft，同等值留首个，最高有效等级有冲突的键不入主表。

示例输入 10 行，输出依次为 01 的 0、02 的 −99.000、03 的 20.00，三者单位都是 mm。真零 1 条，校验和 −79 mm。另 7 条在 excluded.csv，其中 04 两行待复核。

```python
import sys
sys.path.insert(0, "scripts")
from clean import run_table
plan = {"version":1, "source":"示例工单 E2", "fields":{
 "id":{"type":"text","basis":"E2.1"},
 "x":{"type":"number","basis":"E2.2","unicode_minus":True,
      "missing":{"ND":"not_measured"},"numeric_missing":{"-99":"missing"},"censor":["<"],
      "unit":{"column":"u","target":"mm","embedded":True,
              "from":{"m":{"factor":"1000","basis":"E2.2"}}},
      "qc":{"min":"-120","max":"120","basis":"E2.3"}}},
 "dedupe":{"key":["id"],"compare":["x","u"],"keep":"first","basis":"E2.1",
           "on_conflict":"best_valid","required":["x"],"conflict_basis":"E2.3",
           "rank":{"field":"source","order":["final","draft"]}}}
q = run_table("references/selection.csv", "example-run", plan)
print(q["status"], q["output_rows"], q["numeric_checks"][:10], q["pending_keys"][:5])
```

## 共用单位 S

在 Skill 根目录执行。文件均为示例。新输入请使用未占用的输出路径。

```bash
python scripts/clean.py run --data references/summary.csv --plan references/summary.json --out example-run
python example-run/clean.py check --out example-run --replay
```

| 工单 | 字段和处理约定 |
|---|---|
| S1 | id 为文本，test 去两端空格并转大写。二者为联合键。 |
| S2 | mean 是已报均值。BEND 仅认 mm 与 cm，1 cm 等于 10 mm。统一 mm 后超出 0 到 50 仅标记。小于号代表删失，保留规范上界和单位，结果留空。HEAT 仅认 °C 与 K，统一为 K，摄氏均值加 273.15。未列的单位保持原标签，数值留空待查。 |
| S3 | sd 是同单位的标准差，只乘比例。负值无效，ND 未测，均留空。 |
| S4 | 在同一键内比较量值、标准差和单位。等价副本只保留最早记录，冲突的各版本都保留核查。 |

示例有 9 条输入，等价删除 2 条，保留 7 条。两组有冲突，状态为 partial。首条源数据换算为 25.00 mm 和 0.20 mm。第 3 条的均值相同，标准差为 0.3 mm，须另留。第 4 条是 273.15 K 和 1.20 K。第 6 条上界为 10 mm，未填入均值。末两条的 m、dm 均超出允许字典，尽管原始读数相同，不能合并。输出 mean、sd 各空 3/7。核对 report.md 的字段表和 duplicates.json 的 members 与 survivors。

## Single reading illustration

Save the following UTF-8 CSV as `demo.csv`. Work order E1 declares station and metric as the key, keeps the first equivalent export, preserves conflicts, records missing/censored states, converts concentration to mg/L and temperature to K, and flags out-of-range values. The entries are invented for this walkthrough.

```csv
station,metric,value,unit
 a ,mass,2000,µg/L
A,mass,2.00,mg/L
B,mass,<0.1,mg/L
C,mass,0,mg/L
C,temperature,0,°C
D,mass,ND,mg/L
```

From the Skill root, use a fresh output path for the example.

```bash
python3 scripts/clean.py run --data demo.csv --plan references/rules.example.json --out demo-output
python3 scripts/clean.py check --out demo-output --replay
```

The example has six input rows, five cleaned rows and one equivalent duplicate group. `A` and `mass` retain the first row after the exact `0.001` conversion, equivalent to `2.00` mg/L. `B` has a blank cleaned value and a recorded `<0.1 mg/L` bound. `C` retains its measured zero in mg/L and its separate temperature is `273.15 K`. `D` has a blank cleaned value with state `not_measured`. In the output scope, `value` has two blanks over five rows.

For a case whose actual `output_contract` lists `status`, `table` and `quality`, an illustrative mapping is shown below. Put the real bundle under the case's output root and substitute the actual contract fields and case ID.

```json
{
  "case_id": "synthetic-demo",
  "status": "ok",
  "table": "demo-output/cleaned.csv",
  "quality": "demo-output/quality.json"
}
```
