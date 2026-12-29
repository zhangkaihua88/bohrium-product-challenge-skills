---
name: traceable-literature-graph
description: 从科研论文抽取实体和有向关系，绑定 JATS 段落原引，消解跨文同名，执行有证据的图谱问题与追问。Build and query a grounded literature knowledge graph.
---

# 两篇论文，一张可复查的图

读 task.md、case.json 的问题、原 output_contract 和真实文件。直接用 Python 3.9+ 标准库完成。不需要写中间表、另编查询程序或试跑示例。

**已读完短文，可在一次 Python 中完成下段。** 长文先运行 `python3 -B /skills/weekly-skill/papers.py /input 主题词 方法词` 查看两篇的编号原句、限制和候选关系。用 `--show 来源#段号` 查上下文。必须回读两篇，补齐题目指定问题和科学证据。

```python
import sys
from pathlib import Path
S,I,O = ("skill","input","output") if Path("skill/papers.py").exists() else ("/skills/weekly-skill","/input","/app/output")
sys.path.insert(0,S)
from papers import Papers
g = Papers(I, "换成本题科学问题")
g.auto()  # 清晰短句可直接抽取。长文可只选读过的段，如 g.auto("A#p1","B#p4")
print(g.items)  # 来源、起点、关系、终点、原引、模式、条件、说明
# 核对后只补缺项，如 g.edge("A#p2","原词","measures","读数原词",condition="条件原词")
g.share("两文都明示的同一技术全称","写清仅对齐技术的依据")
g.ask("该技术的不同称谓？",kind="resolve",term="原词")
g.ask("共用什么方法？",kind="shared",type="method")
g.ask("哪些观测有证据？",relation=["measures","reports","measured_on"])
result=g.save(O,conclusion="逐问作答，附段号、反例与适用条件",uncertainty=["说明实质缺口"])
```

- 全部换成当前材料，按原题至少三问。auto 只认短英文的使用、施测、报告值、训练等简单句，跳过疑似转述。对复杂段或有误命中可不用 auto，直接逐条 `g.edge("来源#段号","原文主体","谓词","原文客体",mode="direct",metric="指标",sample="样本",condition="条件")`。限定均可省，填入须逐字。有多句匹配才补 quote。关系按主动方向，区分 direct、negated、cited、hypothesis、interpretation。不要从共现补因果。
- 全称括注首字母、同名异物可自动登记。非标准简称用 `g.alias("来源#段号","全称","简称","理由")`，两词须同段。仅 share 定义一致的概念，不合并样本、模型实例或观测。不同全称用 `g.align("甲来源","词甲","乙来源","词乙","理由")`。对照冲突用 `g.contrast("e1","e2","conflict","理由")`。根作者与 DOI 只属于第一篇，段号不换算页码。
- 边查询支持 source_id、term、relation、mode、sample、condition，shared 可加 relation 与 mode 核对两篇是否都实测。空命中须回原文补查，区分未报告、未收录与明确否定。
- save 自动运行并重放查询，逐引回查，输出 result.json、report.md、graph.json、graph.graphml、queries.json、query.py、audit.json。检查实物与打印的 contract_errors、review、两篇覆盖。用 save 的 `fields={"原字段":内容}` 补题目特殊要求，缺件另填 incomplete 列表。接收人运行 `python -B -X utf8 output/query.py --term 原词` 追问。复杂跨句、增量和示例见 [手册](GUIDE.md)。
