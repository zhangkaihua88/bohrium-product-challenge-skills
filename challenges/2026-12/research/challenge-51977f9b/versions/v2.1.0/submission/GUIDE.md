# 证据综合与边界 · 2.1

## 从空工作区复验

Python 3.9 以上，标准库。起始目录为本 Skill 根，使用新的工作目录。脚本与示例均为原创，离线处理已获授权的快照。可选 PDF 文字层依赖 PATH 中的 Poppler pdftotext。

```sh
python -B -X utf8 digest.py example/input work output
python -B -X utf8 digest.py example/input work output --notes example/notes.json
```

合成材料 [输入](example/input/case.json) 和 [一次判定](example/notes.json)。示意输出节选为 `{"records":5,"duplicates":1,"title_excluded":1,"included":3}`。干燥条件的两项试验方向相反。排除厚度混杂的高风险研究后，只剩一项可核下限的阳性试验。潮湿条件只报告标准差，不能判断差值区间下限。两层暂不推荐，理由不同。

## 真实来稿

首次运行前先看任务书。以它和 case.json 给定的原方案为准。digest.py 默认为 /input、/app/work、/app/output，前两次命令共用目录。使用非平台环境时传三个位置参数。PowerShell 内置读文本若乱码，可用 `python -B -X utf8 -c "from pathlib import Path; print(Path('SKILL.md').read_text('utf8'))"`，读入脚本也会显示简明格式。

- 第一条命令先登记输入协议和材料哈希，再读入全体原件。它同时展示题录与关联原文，节省操作；仍分别作题录判定与复筛，不能声称实现了盲态或独立双人筛选。原有条款缺失时，先在工作目录新建 layout.json，写入预设 scope、rules、terms、fields 和 synthesis 等说明。缺资料做窄结论，规则修改写入 changes。材料改变时另开一版工作目录，旧输出保留。
- 自动发现常见题录、来源表和嵌套对象。核对题录总数，多个候选表时用 `--records '文件.json#/原始题录' --sources '附件.json#/来源表'` 明确指定，case.json 内可用 /records 和 /sources。支持 JSON、按 ID 索引对象、CSV、TSV、JSONL。独立表路径加 #，数组按 0 计数，~0 与 ~1 对应波浪号和斜杠。layout.json 可写 rid、sid、fk、db 指定题录号、来源号、外键和检索库列名，join 明确逐行链接。检查孤立来源、题录重号和缺链接。不能核实独立性时待定并注明可能重叠，不凭同名或摘要相似自动合并。
- 可用 `{"fields":["title","abstract"],"terms":{"对象":["foil","纤维箔"],"处理":["冷压","cold pressing"]}}` 指定检索。按数据库保留分母、命中和漏项。组内 OR、跨组 AND，忽略英文字母大小写，NFKC 和空白归一，英文数字词边界。区分同义词、受控词、术语歧义，说明各概念用途；语言和年限逐条判定。任务需要外库时给原生字段式及适用范围，区分建议与已执行，不能把离线命中当成网搜。检索为空也核对全体题录，说明未覆盖的术语和条件。
- 阅读完整 work/read.txt。附件以真实 file、path 或 pdf_path 等相对路径关联，正文按 270 字符以内切片。片段号仅在当前行有效，可同时给多个号，或给该行唯一连续短引。核对原表头、物理页、单位和版本；片段不代表一定有全文。PDF 无文字层、超时或权限不足时按授权条件看原页、渲染或 OCR，不能判断的单列。只有元数据的原料不用于断言效应。若约定允许摘要代理，明确标注层级，按原契约手动补入，不能冒称全文。
- 一份 notes 写完初筛、复筛和全部判断。I 表示研究级纳入，V 指向另一报告的主分析行，记录版本更正与独有信息；D 仅同报告重复，T 初筛排除，F 全文不符，U 未取到，P 待裁决。确有交叉库的异名同源依据可在 duplicate_basis 按行给出。每个去向写来源理由，原规则有编号就用 `I:I1` 等。核算记录数=D+T+进入复筛，进入复筛=F+V+U+P+I。真正空集或零纳入时也保留范围、全部去向、原因和补证需求。
- I 的质量按设计、测量与缺失、精度与报告依次判断。实验看分配、重复和对照；观察资料查混杂、选择；算法看基线公平性、泄漏和外推。未报为 U，分配数不能代替完成或分析数。H 进入敏感性讨论。该规则用于透明表达风险，并非正式 GRADE。
- 同尺度分条件比较效应大小。原始值和推算值分开，单位转换写出倍数；组内 SD、SE 与效应 CI 分开，未报告不能反推上下界。条件内同向、反向与判据达标分别回答，区间跨零不等于同效。synthesis.strata 按所填方向复算每层去除 H 前后支持集，0 表示观测零差，? 表示无法判断；程序不替用户决定可比性、效应方向或门槛达标，不作加权合并。不能由方向数推断统计显著性或异质性检验。说明矛盾是否可能由偏倚、样本或测量差异造成，以及什么证据足以改判。

## 输出与恢复

默认输出 case_id、status、flow、protocol、evidence_matrix、synthesis、uncertainty、changes。只在给定契约需要时拆成 screening、evidence、quality 或识别 research_product、main_result 等别名。完整底稿在 work/review.json。特殊契约可在 notes 写 `"map":{"main":"/synthesis","records":"/evidence_matrix","state":"/status"}`，只保留 case_id 和映射字段，extra 补原任务的剩余字段。复杂类型可用工作小脚本自定义投影，必要时运行 `python -B -X utf8 review.py check input work output`。该辅助检查覆盖常见类型、必需项和枚举，最终须回看全部字段和交付附件。

首轮输出标 partial。缺少可比层的旧笔记仅能保留有唯一片段的原判断，明确待核，不虚推方向。字段不匹配时保留综述底稿，按原契约改完重跑。批量输入可分段写判定，使用原键汇合，不能以未处理代替排除。接口故障、原料缺失、无法判定分开披露。未获授权不补搜、不发原文。
