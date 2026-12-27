---
name: traceable-literature-graph
description: 从多篇科研论文抽取实体、区分同名版本与实验、按条件和方向构建证据图谱，实际执行查询并从每条边跳回原文。Build a queryable literature graph with paragraph evidence.
---

# 让读者从结论查回论文

先读实际 case.json、task.md、清单和原文。只用本次材料。**短工单用第二次工具调用直接写笔记并执行 build，预留一次纠错。无需遍历目录、另读示例、指南或源码。** 下面用相对路径，本机按工单替换。平台的脚本是 /skills/weekly-skill/kg.py，输入 /input，临时文件 /app/work，交付 /app/output。

```sh
python -B -X utf8 skill/kg.py build input work/n.json output
```

长文可先用同入口 `index input work` 看 work/lines.txt 和 inventory.json，再查两篇关键段的上下文。识别各篇 source_id，汇总文件根元数据只属第一篇。不可编造 PDF 页码、图片读数或缺失材料。

## 写 work/n.json

按真实问题改写下列格式。rows 一行一个对象和条件，无需抄引文、建编号或拆出每个数值节点。词面、数值、单位和限定必须是本段原词，**先逐篇保留大小写，再用 same 对齐**。每次交付有完整查询脚本。

```json
{
 "topic":"具体研究问题",
 "rows":[
  ["A#p1","software:原文版本",{"指标甲":"值与单位","指标乙":"值与单位"},{"condition":"原文条件","dataset":"原文测试集"}],
  ["A#p2","原文版本","uses","method:原文方法"],
  ["B#p1","software:原文版本","uses","method:原文方法"]
 ],
 "same":{"原文版本":"同一版本称谓，实验独立","原文方法":"据两篇定义确认同一方法"},
 "queries":[
  {"question":"A 的读数？","source_id":"A","relation":"has_value"},
  {"question":"B 报告了什么？","source_id":"B"},
  {"question":"谁使用了哪种方法？","relation":"uses"}
 ],
 "fields":{"decision":"结合段号回答用户要作的判断，具体说明成立范围及例外。"},
 "uncertainty":["无法判断什么、为何以及可查位置"]
}
```

- 两种行可混写。读数行自动产生对象 → has_value → 每项读数，dataset 若明确给出，还建 evaluated_on 边。每个对象分别写，先用原文逐组核对指标归属、基线与单位。另一种写法是 [来源#段号,起点,谓词,终点,可省限定对象]。类型常用 software、method、model、task、metric、sample、dataset、material、result、claim。每篇首次写 类型:词面，篇内后续可直接写词面。通用谓词有 uses、applied_to、measures、evaluated_on、tests、reports、supports、compared_with。额外谓词用顶层 relations 字典写名称和方向定义。
- 被动句按实际施事定方向。限定默认 direct，否定写 `{"mode":"negated"}`，转述 cited、推测 hypothesis、解释 interpretation。未测试也是证据，可将被否定的原文动作或短语作为 task 或 claim。未报告不能写成否定。共现不建边。复杂长句可在限定中加 quote 指定完整逐字短引。
- same 仅用于两篇都已录入的同名概念，大小写可不同。版本、样品、测试实例或运行条件不同不可混用。局部别名用 `"aka":[["来源#段号","已录全称","简称","依据"]]`。不同词面的同义或明确分歧用 `"pairs":[["merge","来源1","词1","来源2","词2","理由"]]` 或 separate。若确无候选用 alignment_note 说明。样本与数值独立保留。
- 至少实际查三问，逐一覆盖工单。可按 source_id、from、to、relation、mode 或 qualifiers 筛选，from/to 用原词。跨篇共有概念用 kind=shared；共同有向关系加 relation，要求双方节点都已按概念对齐。缩写用 kind=resolve 加 term。答案、命中子图与原文由程序生成，无需手写边号。fields 仅补契约所需内容，例如 decision 或 `"answer":"@/query_results/0/answer"`。不作无依据的总排名或因果推断。列出权衡、反例、可执行的下一步。
- build 自动重跑查询并校验引文与交付。查状态与 contract_errors，按需补全。打开 read.html 从边跳到原句。交付目录中已有独立 query.py，运行 `python -B -X utf8 output/query.py` 可回放，加新的查询 JSON 路径可追问。脚本不能判定所有语义，必须按原文核对结论。跨段证据、增量、源内矛盾及异常见 [手册](GUIDE.md)。
