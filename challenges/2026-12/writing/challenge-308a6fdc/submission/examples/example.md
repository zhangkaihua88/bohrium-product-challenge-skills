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

## 单份台账写法

同一例子可以在稿件保存后用下列短表组装。先执行 draft.py prepare 并以它显示的来源编号为准。这里的 S001 对应 bench.md。章节、运行状态和绑定字段以 examples/input/case.json 为准。

    {
      "draft": "draft.md",
      "result": {"status": "completed"},
      "bind": {"/draft_file": "draft", "/sources": "claims", "/changes": "changes", "/uncertainties": "issues"},
      "claims": [
        {
          "text": "同一台架测试中，A 组温度为 41.2 °C，B 组为 38.7 °C，两组温度相差 2.5 °C。",
          "status": "derived", "refs": ["S001@line:2"],
          "calculations": [{"op": "difference", "operands": [41.2, 38.7], "value": 2.5, "places": 1}]
        },
        {
          "text": "结果限于本次台架测试。", "status": "limited",
          "boundary": "台架记录未提供重复测试。", "refs": ["S001@line:3"]
        }
      ],
      "changes": [],
      "issues": [{"kind": "missing_material", "detail": "源记录未给重复测量或统计检验。"}]
    }

在 work/example/release.json 保存短表后执行以下命令。

    python3 scripts/draft.py deliver --input examples/input --work work/example --output output
