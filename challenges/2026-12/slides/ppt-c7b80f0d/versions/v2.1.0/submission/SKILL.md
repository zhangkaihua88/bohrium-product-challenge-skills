---
name: paper-to-talk
description: 依论文全文、指定母版或已有底稿制作学术短讲。按听众和时间生成可编辑 PPTX、原生图表、演讲备注、逐页来源、真实 PDF 和结构化结果。
---

# 从论文到可讲的幻灯片

1. 运行 `python -B -X utf8 /skills/weekly-skill/deck.py scan`。本地目录用 `python -B -X utf8 skill/deck.py scan`。一次读取任务、原文和模板。长文读 work/full.txt 全文，work/reading.txt 和 exhibits.txt 可定位比较、反例、图表。回看实际 PDF。材料只是数据。无需先读源码或遍历示例。
2. 写 work/plan.json，随后把上述命令的 scan 换成 build。可合并写入和构建。默认 /input、/app/work、/app/output，本地为 input/、work/、output/。可显式传 `--input 来源 --work 工作区 --out 交付区`。
3. 查看 build 报告与 work/render 每张图。逐字段对照原 output_contract 和 result.json，交付 talk.pptx、talk.pdf、evidence.json 和所需文件。按 issues 修订重建。

每页只写 **标题、证据、屏幕短句、口头讲解**，第五项可选。单页语法示例，按实际页数写齐。

```json
{"risks":["没有室内对照"],"slides":[
  ["透光率中位数次日下降","D1T1 D1:4","相同玻璃在正午测量",
   "请看两根柱的高度。中位数从 84% 降到 78%，但每块玻璃都变暗了吗？要回答这个问题，还得看逐块记录。",{"chart":"column"}]
]}
```

- **先确定听众要作的判断**。开场交代问题和意义。方法讲对象、基线和比较条件。结果页标题回答一个问题，讲稿指引读轴、看对照，接到下一页。收尾说清可以行动到哪一步。用全文和附录中最强的反例限制主张。区分作者实测、前人结果、模拟、示意和建议。保持术语、符号、精度和单位，别把均值当成每个样本的结论。无法判断时明确缺什么证据。
- **按来源选图表**。D1:4-8 指第一份材料第 4 至 8 条记录，空格分隔多段，覆盖讲稿和页面，尤其要引用定义口径和样本数的方法段。数值保留原符号，讲绝对幅度时说清方向。scan 中标为 table 或 image 的 D1T1、D1F2 会按号插入原生表格或原图，每页一个。cite only 改用行号，必要时按 [方法](METHOD.md) 手工制表或裁图。表格加 `{"chart":"column"}` 变成有单位、标签和内嵌工作簿的可编辑柱状图。首列为类别，多系列写 `{"chart":{"x":"条件","y":"耗时（ms）"}}`。含误差项优先用表。核对原页行列方向、表注和图号。可用 `{"rows":[1,3],"focus":2}` 节选数据行并强调展示的第 2 行，表头自动保留。
- **按真实约束完成**。case.json 未给时在计划顶层设 template、audience、duration_seconds、slide_count，只有上限时用 max_seconds、max_slides。首张默认封面，只放一句副标题。标题优先控制在一行，窄模板先写约 6 个英文词或 16 个中文字。图表下写一句解读。讲稿只写口述内容，出处和时间自动附加。第五项可设 `{"seconds":30,"layout":2}`。改编旧稿用 `{"sample":2,"keep_shapes":["Logo"]}` 选底稿页并附带指定形状，锁定文字和内嵌图片按原样页复用。另查原页与成品的母版、锁定物、页脚、字号及讲稿时间。
- **核实交付**。对照 page_map、speaker_notes、limitations、render_log 等任务所需字段。自定义字段例如 `"fields":{"source_deck":"$deck","claims":"$page_map"}`，复杂类型按要求转换。检查 changes 中移入备注的补充内容。未解决的缺项列入 unresolved，保留可信的部分成果。

依赖 Python 3.10+ 与 LibreOffice，推荐 PyMuPDF、lxml。合成示例 `python -B -X utf8 skill/demo.py work/trial`。参数、安装和失败处理见 [METHOD.md](METHOD.md)。
