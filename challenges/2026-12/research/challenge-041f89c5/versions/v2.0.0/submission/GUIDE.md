# 使用与复核 · 2.0.0

给 Agent 任务说明、原提案、允许使用的文献和资源上下限，要求按原字段给出选题判断及下一步。适用于立项与申报前的有限范围评估，不代替正式查新、数据库访问或实测。脚本自写，Python 3.9+ 标准库即可。读 PDF 另需 PyMuPDF 或可执行的 pdftotext。核对原图和扫描件需自行查看页面。以下从技能目录运行，Windows 可用 python。无需联网。

## 一次可复验的示例

[任务](example/input/task.md)和[提案](example/input/case.json)问两台钟的校正是否值得做。[材料](example/input/notes.json)全部虚构。

~~~sh
python3 -B -X utf8 lens.py scan example/input ../example-work/book.json
python3 -B -X utf8 example/run.py ../example-out
python3 -B -X utf8 lens.py check example/input ../example-out/result.json
python3 -B -X utf8 example/check.py
~~~

第二条演示如何把人工判断写成可核验的完整结果，只适用于本示例。首次使用请选空路径，已有输出不会被覆盖。示例预期有两段原文定位、三条记录。方法和新机场景分别出现，尚无同一工作覆盖完整条件。两机需要 7 机时，上限 5。单机需 4 机时，能寻找反例，不能证明两机都有效。最后一条演示错段、分散先例、预算共用、时间不连续和跨来源错引。

## 如何读回证据

scan 接受含 task.md、case.json 和原文的目录，第二个参数为输入外的新索引路径。索引 files 保存指纹，text 保留原始字符串，numbers 为解析出的数值与布尔值，不能充作逐字引文。完整短材料直接在终端列出。长文截取时带 partial_view，按来源轮流展示。此时可运行：

~~~sh
python3 -B -X utf8 lens.py find ../example-work/book.json 校正 新机
~~~

find 按字面词或短语检索，任一命中就显示，词项覆盖多的片段优先。片段不足以独立定性。JSON 用文件名加 # 和 JSON Pointer，索引从 0 起。JSONL 或文本用 #L1 起，CSV/TSV 用 #R1 起（含表头），列从 0 起，PDF 物理页 #p1 起。缩写引文中的省略号、PDF 换行和 OCR 可能影响匹配，必须回原文确认。无法读取、稀疏页或数据损坏时查看 warnings。

check 重新读取原始输入。显式的必填列表、部分类型与枚举、可识别的 rid/record_id 和 source/source_id 配对、quote/excerpt 等连续短引会被核查。loc 使用索引键。若仅给行号或上层字段，短引须在该位置下唯一命中。嵌套段落或证据沿所属记录向上找最近的来源标识，子项若显式声明独立来源则优先采用。无可靠来源标识时需另核。退出 1 表示发现疑点，2 表示输入或执行异常。退出 0 仍须查看 manual_review 和原契约。更新时按文件指纹找到变化的证据，重核引用、结论和投入决定。

## 可选复算

在 Python 中将本目录加入导入路径。每篇一次比较单独编码，+ 表示吻合，- 表示明确不同，? 表示未知。

~~~python
from bounds import compare, plan, shared, window
axes = ["温度校正", "未调新机"]
print(compare(axes, {"x":"+-","y":"-+"}, {"联合":axes}))
print(plan(2, {"机时":(5, 1, 3), "人员":None}))
print(shared(5, [1, 3, 3]))
print(window(1, 3, [2, 2], 5))
~~~

compare 的 same_record 为单行覆盖全部条件的记录。possible_after_verification 仍需核查，components_only 表示只有分散证据。可指定 require 过滤未确认的必要条件。判读依据和结果方向由研究者负责。

plan 输入次数与每项的上限、固定用量、单次用量，缺失传 None。shared 核算不重计的共同开销。window 依次输入次数、等长单次耗时、已取得许可且扣除其他工作的各连续空档、剩余额度。返回可做次数、缺口和最早完成的时段序号。仅适用于同一资源串行、每次不可拆的情况。无法推断授权时间或复杂排程。
