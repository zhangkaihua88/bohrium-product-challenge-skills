# 最小调用示例 · 合成片段，仅用于练习

在空工作目录将本 Skill 目录置为 skill/。创建 input/，把下一段存成 input/case.json，在 input/task.md 写“审查摘要能否由实测结果推出。给出原话、证据和修订。” 此示例只展示局部核验。

```json
{
  "case_id": "exercise",
  "paper": "摘要：隔热层使每栋楼的电费都下降。\n方法：单栋楼安装前后各测一个晴天，只记录室温。\n结果：正午室温由29°C降至27°C。",
  "output_contract": {"fields":["case_id","status","findings","checks","sources","uncertainty","changes"]}
}
```

运行 `python -B skill/scripts/audit.py index --input input --work work --out output`，读 work/lines.txt 核实 3 行。对照实际记录的量、建筑范围和比较条件。把以下**示例草稿**存成 work/draft.json。

```json
{
  "case_id":"exercise",
  "status":"partial",
  "findings":[{
    "id":"A1","kind":"证据不足","severity":"高","quote":"@1|隔热层使每栋楼的电费都下降。",
    "evidence":["@2","@3"],
    "reason":"核心结论需要电费及跨建筑对照。仅有一栋楼两日的室温，既不能推出电费变化，也无法分离天气影响。",
    "revision":"将摘要改为“在该楼所测的两个晴天，安装后正午室温较安装前低2°C，尚不能推断电费变化。”"
  }],
  "checks":[{"item":"摘要对实测结果的推断","decision":"问题","ref":"A1"}],
  "sources":"@sources","uncertainty":["仅审查片段。未提供能耗、费率及可比气象条件，电费效应待复核。"],
  "changes":["已提出替换句，未改动原稿。"]
}
```

```sh
python -B skill/scripts/audit.py build --input input --work work --out output --strict
python -B skill/scripts/audit.py check --input input --work work --out output --strict
```

**示意输出节选**。output/result.json 中的 A1 带有 `"location":"case.json #/paper L1"` 和 `"quote":"隔热层使每栋楼的电费都下降。"`。两项 evidence 分别回到 L2 与 L3。work/proof.json 应记录 3 处核对。把草稿的“每栋楼”改成“所有楼”再 build 应拒绝此次写入并保留上次结果。真实使用须从新材料重新编号、判断并按新契约起草。
