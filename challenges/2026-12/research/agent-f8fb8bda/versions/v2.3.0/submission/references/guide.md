# 核对与恢复

## 只读原件

每案一个目录。Python 3.9+，本地读取 input/，写 work/ 和 output/。文本、JSON、JSONL、CSV 和 TSV 只用标准库。PDF 优先尝试 PATH 中的 pdftotext -layout -enc UTF-8（35 秒超时），再尝试已有的 PyMuPDF 或 pypdf。许可证遵循各组件要求。图像页使用现场允许的渲染与 OCR 工具，须目检原页。缺件、权限不足、无文本层、空检索和证据不足分别解释后果。软件缺失时不伪造提取结果。脚本不联网。若允许并需要外查，记录实际数据库、字段式、日期、页面、返回与新增、去重、失败重试和停止原因。已执行的外部调用可在 answer.json 的 tools 数组填 tool、input、status、result，会标记为自报。

## 问题与检索

scan 可先看目录及字段。默认优先 records，明确文件优先，分表按 source_id 精确关联唯一来源。重名 ID 看原行与自动后缀。下方为可选 work/plan.json 示例。写好后运行 search，不传 --q。仅在确需缩小检索范围时用 within。无匹配时回查原文，换别名或放宽限制，记录修改原因。重新 search 保留此前快照。

```json
{"rules":"同温同负载配对对照","stop":"全库检索后回查未命中项","questions":[{"id":"Q1","ask":"耗电量减少多少？","find":["energy|耗电"],"also":[["loss|损耗"]]},{"id":"Q2","ask":"相同样本有重复测量吗？","after":["Q1"],"within":"Q1","find":["repeat|复测"]}]}
```

计划可加 `"catalog":"case.json#/bundle/records"`、`"sources":"library.json#"`、`"bind":{"R1":"papers/original.pdf","R2":{"file":"","ref":"docs.json#/3"}}`。非标准布局用 `"records":{"R":"a.txt","S":{"ref":"case.json#/reports/0"}}` 列全。# 后是 JSON 指针，CSV 行索引从表头后 0 起。正文覆盖优先，目录标注不支持科学结论。查询按同一来源内的字面子串，Unicode NFKC 归一化、不分大小写。after 指定波次，检索默认不缩库。原始命中与调用参数见 work/research/search.json。

## 从段落回查

main_result 中每个段落直接写研究内容，键对照计划问题 ID。按书写顺序连接为正文，protocol.questions[].answer_block 从 1 起。要合并段落或遵循其他结构可直接写整段字符串，此时自行逐问核查。证据行的 cited_in 只表示哪里引用过，不表示支持方向。正文要说清它支持或挑战什么。未采用的来源仍写理由，不拿排除项当效果证据。

普通文本行号、物理 PDF 页码从 1 起。T 编号是读取步骤，不能替代文献记录 ID。跨栏时用连续短引和表列名。若某行不能整引或不曾在正文标注，可把矩阵理由改为 `["理由",2,3]` 或 `{"reason":"用途","unit":"批次","quotes":[{"at":"p7","quote":"原文中连续短引","table":"表3 处理列"}]}`。结构字段用 `{"at":"case.json#/records/0/value","line":1}`。数字为 JSON 解析值，未保留字面尾零。短材料默认原文不超过 420 字、10 个块时附各块文本。长文要挑选位置。start、end 为提取文本中从零起的半开区间。focus.txt 只是候选上下文，不能替代原页。

发布给读者之前，逐决策核对反例在控制条件一致时能否推翻结论，标明方向、证据强度、独立重复、敏感性、实际成本与仍未决的假设。不要把质量问题直接当作排除理由，除非预定规则如此。不要把统计不确定性说成没有差异。

## 故障处理

verify 重放查询、定位、结果和已指定的同文附件。校验失败看 work/research/audit.json 和 candidate.json。修改 work/answer.json 后重跑 deliver。中断后沿用同一问题编号；原件变动需重新 search，再逐处复核。原 PDF 解析器优先回读，版本变化可能改变坐标。已有完整结果降级前需在草稿显式设置 replace_partial=true，旧内容备份在工作区。

封闭契约只保留允许字段。不同类型、附件及长度约束要按实际案例校对，不适用自动组装时按原契约直接交付已查实的结果与限制。优先在 64 次请求、900 秒内完成可用主结果。不能由定位正确推定语义蕴含。

## 旧笔记

已有 work/notes.json 可继续使用 build、verify。与 answer.json 分开目录。[完整算例](../examples/demo.py) 演示 rows 中引用、独立 unit、事实 fact、compare 有向差、claims 支持与 against、conflicts 和 gaps、整组删除和校验。封闭输出中不能单列的说明、异议、缺口与后续测试，现在会并入标准正文。自定义 fields 覆盖正文时自行保留相关内容。
