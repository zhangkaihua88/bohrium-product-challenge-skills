---
name: traceable-literature-graph
description: 从多篇学术论文的 JATS 段落提取可追溯的有向知识图谱，消歧缩写、对齐方法、隔离样本和实验条件，执行证据查询并交付可复核的 JSON、GraphML 与报告。Use for cross-paper entity resolution, relation extraction and evidence-backed questions.
---

# 从阅读直接交付图谱

**无需跑示例或读源码。** 一次读工单、清单和实际段落，写一次精简事实，构建时自动查回原件和结果。先按当次任务确定路径。下文 K 为本文件同目录的 kg.py，I 为输入目录，W 为工作目录，O 为指定输出目录。平台使用 /skills/weekly-skill/kg.py、/input、/app/work、/app/output；若工单使用相对目录，直接替换为如 skill/kg.py、input、work、output。Python 3.9+ 标准库。

1. `python -B -X utf8 K read I W` 一次显示 case、任务、论文身份和带锚原文。长文仅显示选句，沿 W/lines.txt 搜两篇方法、结果、表注、限定及相反证据，检查相邻语境。读者指定的每一问和每一必交字段优先。
2. 在 W/n.json 写下列结构的实际事实和查询，换成真实材料。**不用另抄引文或节点表。** 
3. `python -B -X utf8 K build I W/n.json O` 直接交付 O/result.json、graph.json、queries.json、graph.graphml、report.md、audit.json，并重跑查询、回读结果和原文。每问的 answer 已从结果生成，hit_summary 给出结果数、去重边数与边号。**不要再手写命中说明或另加 answers。** 需要引用时在 fields 用 `"@/query_results/0/answer"` 取第一问，或 `"@/answer_index"` 取全组。只另写科学解释与限制。检查 review 与 contract_errors，按需补漏，简报主要结论及位置。

```json
{
 "topic":"实际科学问题",
 "facts":[
   ["A#p1@1","method:原文方法","measures","result:原文读数",{"sample":"原文样品","condition":"原文条件","metric":"原文指标"}],
   ["B#p3@2","method:另一方法","applied_to","sample:试件名",{"mode":"negated"}]
 ],
 "queries":[
   {"question":"哪些直接读数及对应条件？","source_id":"A","relation":"measures","mode":"direct"},
   {"question":"缩写的各篇定义与实际使用？","kind":"resolve","term":"原文缩写"},
   {"question":"哪些概念有跨篇依据？","kind":"shared"}
 ],
 "uncertainty":["填写无法从材料判定的事项、原因与核查位置"]
}
```

## 做好交接

- 每条 facts 是 [锚点,起点,谓词,终点,可选限定]。锚点直接用 read 输出的 来源#段号@句序。每篇按原文写 `类型:词面`，同篇首次定义后可以用原词或局部缩写。常用类型 method、material、sample、task、metric、result、model、dataset、claim。常用方向为方法 measures 读数、方法 applied_to 样品、对象 uses 工具、指标 measured_by 方法、指标 has_value 数值、证据 supports 主张。自定义谓词在顶层 relations 给出方向定义。谓词及极性须由原文支持，不能仅凭共现。
- 直接测量写 measures 和限定 sample 时会产生方法→样品边，勿重复写。限定值是原句内逐字短语，不随意换算、缩减单位或补造条件。保留对照、时点、误差及必要上下文。mode 默认 direct；否定 negated、转述 cited、推测 hypothesis、作者解释 interpretation 要显式写入限定。对照关系不推成优势，不根据关联断言因果。另一篇若只是否定使用，仍要保留独立的否定边。
- 同一方法在两篇用**各自出现的词面**标注。确认全称同义后加顶层 `"same":{"共同全称":"两篇定义一致的具体理由"}`。全称不同用 `"pairs":[["merge","来源1","词1","来源2","词2","理由"]]`，明确分开用 separate。自动绑定与全称首字母吻合的括注缩写；其他局部别名用 `"aka":[["锚点","本篇已录全称","别名","依据"]]`。不同样品、数据、条件、读数和同名异义缩写分别保留。无对应候选在 alignment_note 说明。源内冲突录两条边，再写 `"conflicts":[["conflict","e1","e2","理由"]]`，e1、e2 为事实顺序号。不能跨条件直接排名。
- 至少执行三个不同且有用的查询，优先回答原题。按来源和限定精确筛选可用 `{"question":"试件的读数？","relation":"measures","source_id":"来源","qualifiers":{"sample":"原文试件名"}}`。追路径用 `{"question":"试件经何方法测得什么？","kind":"path","from":"试件名","source_id":"来源","steps":["^applied_to","measures"]}`，反向带 ^。resolve 同时查到各义项关联的实际边及证据性质。空命中须回查，不等同未发生。
- 任务特有答案、解释或结构用顶层 fields 指定，例如 `"fields":{"answer":"附来源与段号的科学判断","subgraph":{"nodes":"@/nodes","edges":"@/edges"}}`。缺件或未完成事项写 limits 字符串列表。追加交付、长句补引、特殊布局和严格字段见 [手册](GUIDE.md)。页码留空，复核线性化公式可查原 XML。材料、图像与附件不可见就说明边界。每篇只认其实际来源，不复制第一篇元数据。工具输出的一致性不能替代科学判断。
