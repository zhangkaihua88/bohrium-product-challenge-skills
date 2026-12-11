# Synthetic example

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
