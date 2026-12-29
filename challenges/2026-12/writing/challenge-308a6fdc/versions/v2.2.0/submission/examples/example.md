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

## 只写一次的短稿示例

另取一个空的测试目录，假设期刊需要 article.md 和 result.json 内的 article 字段逐字相同。输入与输出示意如下。示例只用于演示交付步骤。

```text
input/task.md       根据 bench.txt 写一句可编辑结果，保留出处及边界。
input/bench.txt     台架一，单次读数 8.3 ms。
input/case.json     {"case_id":"timer-demo","output_contract":{"article":"string","sources":"array","status":"string","changes":"array","limits":"array"}}
output/article.md   台架一的单次读数为 8.3 ms。
output/result.json  {"sources":["bench.txt L1"],"status":"complete","changes":[],"limits":["只有一次测量"]}
```

将 Skill 文件夹放到此目录的 skill/，在测试目录运行下列命令。

    python3 skill/scripts/paper.py finish . --text article article.md

脚本从输入读取原始 case_id，在原生 JSON 里补全 article，回读两个载体。预期两个版本各处字符及换行完全相同。如果只在 JSON 把 8.3 改成 3.8，再运行，程序会指出差异并保留双方内容。
