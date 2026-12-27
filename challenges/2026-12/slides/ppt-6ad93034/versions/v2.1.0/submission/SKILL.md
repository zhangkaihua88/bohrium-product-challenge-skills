---
name: research-slide-studio
description: 生成、局部修改或适配学术 PPT。保留母版和锁页，原位订正图表数据并同步工作簿，交付可编辑的演示稿、讲者备注、证据和实际 PDF。
---

# 先把报告做出来

1. 直接运行 `python -B -X utf8 skill/studio.py scan`。它合读工单、模板、起始页和材料，印出可用原生对象及出处。只补读截断资料和原图。无故障时不要翻代码、文档或遍历目录。
2. 用 **write** 直接写 `work/plan.json`。页数和顺序不变时只写 JSON 页数组，扫描已补原始页号与槽位。每页写 role、claim、cite 地址数组、seconds，锁页到此为止。只改授权字段。改页写 why，单页讲解用 notes。
3. 运行 `python -B -X utf8 skill/studio.py build`。程序已用独立配置导出并回读，核对摘要、实际 PDF 和 result.json，发现问题再改计划重跑。

平台将上述 skill 路径换成 /skills/weekly-skill，工作目录为 /app，读取 /input 并交付 /app/output。

**改已有图**，用 slot 指原图 ID，points 只填有变化的类别与新值，如 `"points":{"类别":"0.35"}`。不要重建图或另添图注。多系列外加系列名。改表格用 `"cells":{"对象ID":{"行,列":"新值"}}`。换模板保留原展品用 from 指原页、reuse 指原对象 ID。新建页给 title 和 body 短句或 table 二维数组。

标题说清条件、指标全名和比较方向。区分达到稳定所需的时间与维持稳定的时长。图注给图号和单位。正文、图表、备注以全文和勘误为准，冲突解释取舍。讲稿按读图、差值和限制展开，30 秒可先写 70–90 个汉字，别复读表格。推导单列 derivation，保留正负号、分母和精度。未报告检验不能推为没有差异，限制写 uncertainty。最后区分原始测量与差值。复杂操作和故障见 GUIDE.md。
