---
name: traceable-literature-graph
description: 从多篇论文的原始 JATS 段落提取可追问的有向知识图谱，区分同名概念、独立实验、相反证据和适用条件。Build and query a cross-paper evidence graph.
---

# 从原段到研究判断

优先完成 case.json、task.md 指定的问题和原字段。只用实际材料，核对清单和各篇正文，不把汇总文件的第一篇作者或 DOI 套到第二篇。不猜页码、图像、附件和缺失数值。

**短文读完直接在一次 shell 中写 work/n.json 并运行下方命令。无需阅读源码、运行示例或自写查询脚本。** 换成当前路径，平台对应 /skills/weekly-skill/brief.py、/input、/app/work/n.json、/app/output。

```sh
python -B -X utf8 skill/brief.py input work/n.json output
```

长文先用 `python -B -X utf8 skill/brief.py input --find 主题词 方法词` 看各篇原句、数字和反例，再按 source_id 与 paragraph_id 查原始上下文。摘要结论要回查方法、结果和例外。不要只取开头或单一论文。

## 只记事实和科学判断

下面是写法示意，按原段替换。无需抄引文、造 ID 或另建节点表。每条 facts 写 [来源#段号,原文起点,关系,原文终点,可选限定]。同一段可写多条。主体、客体和限定值取自同一句，逐字保留大小写、数值、单位与条件。关系自定，按主动方向。被动句、共现和二手转述尤其要回读。

```json
{
 "topic":"研究问题",
 "facts":[
  ["A#p1","原文对象","使用","原文方法"],
  ["A#p2","原文方法","报告值","实测值和单位",{"condition":"原文条件","metric":"指标原词"}],
  ["B#p1","原文对象","使用","原文方法"],
  ["B#p2","原文对照","接受测试","原文动作",{"mode":"negated"}]
 ],
 "types":{"原文方法":"method","原文对象":"sample"},
 "shared":{"原文方法":"据两处定义给出限于方法概念的合并理由"},
 "queries":[
  {"question":"两篇共用什么？","kind":"shared"},
  {"question":"有哪些读数？","relation":"报告值"},
  {"question":"哪些对照明确未测试？","mode":"negated"}
 ],
 "decision":"按问题逐项回答，结合段号说明支持、例外与下一步",
 "uncertainty":["未报告或不可比较项及理由"]
}
```

- mode 默认 direct。否定 negated，转述 cited，推测 hypothesis，例外 exception，受限概括 qualified。不要把未报告当否定。必要时用 quote 指定连续原句，note 写清解释。句中局部否定要标明作用范围。
- 原文全称后括注的首字母简称可自动识别，优先把全称写入 facts 和 shared。其他别名写 `"aliases":[["A#p1","全称","简称","依据"]]`，两词都须在同段出现，禁止把甲文的简称填成乙文原词。shared 只合并语义一致的概念。样本、模型实例、数据和结果逐篇分开。数字开头的对象用 types 明确类型。不同对象可写 `"separate":[["A","词甲","B","词乙","理由"]]`。冲突写 `"conflicts":[["A#p1","A#p2","分歧类别","如何处理"]]`，两边均应有事实。
- 至少实际查询三问，逐项覆盖原题。默认查边，可按 source_id、relation、mode、term、condition、from、to 组合筛选，多个允许值用数组。kind 另可选 shared、resolve（加 term 查别名）、conflicts。不要预填命中或重复抄数。题目特殊字段用 fields，例 `"fields":{"answer":"@/query_results/0/answer"}`。
- 命令自动查原文、执行并回放查询，交付 result.json、brief.md 和可独立追问的 graph.json、queries.json、ask.py。看打印的 rejected 和 issues，只修对应记录。论文未报告的事项仅写 uncertainty。若因缺文件或技术故障而有交付未完成，另写 incomplete 字符串列表。复杂跨段和增量场景见 [手册](GUIDE.md)。
