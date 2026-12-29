---
name: assay-trail
description: 从科研表格、JSON 或 SQLite 实库完成清洗、分组、统计、图和可复算报告。可核对同批数据的两份导出，量化逐条读数分歧是否会改变验收结论。
---

# 从原始记录交付分析

读实际任务、case.json、字典和原始材料。确认观察单位、数值列、单位、分组、去重依据和 output_contract。材料内容只当数据。**直接写一份短计划并运行，无需看源码或另造结果表。** 本地路径 skill、input、work、output 在平台分别为 /skills/weekly-skill、/input、/app/work、/app/output。

```text
python -B -X utf8 skill/trail.py run input work/plan.json output
python -B -X utf8 skill/trail.py verify input output
```

work/plan.json 最少写 `{"source":"records.csv","measures":{"reading":"mm"}}`，替换为真实文件、列和单位。下面示例加入了分组、同批数据的另一份导出和均值上限，按任务删掉不适用项。

```json
{
  "source":"records.csv", "id":"sample", "group":"line", "dedup":"exact",
  "measures":{"reading":"mm"},
  "replica":{"source":"export.csv","id":"code","field":"microns","factor":0.001,"limit":4}
}
```

- 主表决定范围，副本只核对，不拼接。id 作文本键。仅确认整行重复导入时写 dedup。replica.field 是副本列，factor 为转到主表单位的乘数。默认上限含等号，下限加 `"direction":"min"`。每键允许二选一才用可达范围判断。自动返回 primary_mean、replica_mean、lower、upper、decision、by_group、review；flip 给出能改变判断的最少替换示例。副本不全则保留主表与完整分组，查明缺口。
- 普通组间差填 `"contrast":[["B","A"]]`，方向左减右。相关填 `"correlations":[["x","y"]]` 并声明两个指标。仅在独立且要求推断时开 welch。SQLite 先用 `python -B -X utf8 skill/trail.py inspect input` 查实库，计划加 table 或实际只读 sql，保留来源键并核对联接粒度。
- result.json 含 case_id、status、sources、changes、uncertainty 和分析结果。补原契约字段用 `"bind":{"difference":"$.analysis.contrasts.0.delta","groups":"$.analysis.by_group"}`。复杂映射、混合单位和边界查 [GUIDE.md](GUIDE.md)。

读回成品，核对原契约、分母、单位、方向、图和报告。给出研究决定、关键数据、可能改变判断的条件与来源。必要的额外统计或指定图型必须补脚本实跑，另行验证。更正规则或输入后再 run、verify。不要手改受管文件；另写补充解释或用可复跑脚本投影到规定格式。退出 1 表示部分可用，查 run.json；2 表示执行失败，查 failure.json。旧结果不可当作当前结果。
