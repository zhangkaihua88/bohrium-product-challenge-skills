# 示例调用和示意输出

此处输入与输出是自建的温度台架示例。

    python3 scripts/paper.py prepare --input examples/input --work work/example

读取台架记录，用本 Skill 写出 output/draft.md，例如以下两句。

> 同一台架测试中，A 组温度为 41.2 °C，B 组为 38.7 °C，两组温度相差 2.5 °C。结果限于本次台架测试。

相应的示例 output/evidence.json 如下。

    {
      "claims": [
        {
          "id": "C1", "target": "draft.md", "status": "derived",
          "text": "同一台架测试中，A 组温度为 41.2 °C，B 组为 38.7 °C，两组温度相差 2.5 °C。",
          "quantities": [41.2, 38.7, 2.5],
          "evidence": [{
            "file": "bench.md", "at": "line:2",
            "quote": "同一台架同一测试时段，A 组温度为 41.2 °C，B 组温度为 38.7 °C。"
          }],
          "calculations": [{"op": "difference", "operands": [41.2, 38.7], "value": 2.5, "places": 1}]
        },
        {
          "id": "C2", "target": "draft.md", "status": "limited", "text": "结果限于本次台架测试。",
          "boundary": "可用材料没有重复试验。",
          "evidence": [{"file": "bench.md", "at": "line:3", "quote": "只有本次台架记录"}]
        }
      ],
      "changes": [],
      "issues": [{"kind": "missing_material", "detail": "源记录未给重复测量或统计检验，保留描述性结论。"}]
    }

在 output/result.json 保留 case_id 为 demo-temperature、draft_file 为 draft.md、status 为 completed，将台账的三个数组分别填入 sources、changes、uncertainties。最后执行回读。

    python3 scripts/paper.py audit --input examples/input --work work/example --output output --manuscript draft.md
