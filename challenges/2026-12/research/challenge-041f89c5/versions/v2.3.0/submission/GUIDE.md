# 选题评估工具 2.3.0

把本目录交给 Agent，告诉它“读任务、提案、文献和现实限制，判断哪些主张站得住，是否值得投入，按原契约交付”。适用于给定范围内的立项、申报和论文贡献审查。只做证据评估，无法代替外部检索、实际实验或正式查新。脚本均为自写。Python 3.9 以上，无需安装包。PDF 另需 PyMuPDF 或 PATH 中的 pdftotext。遵守所用原件的访问与引用条件。

## 先在新目录跑示例

从本文件所在目录执行，Windows 可换用 python。再次运行请换输出路径，避免覆盖。

~~~sh
python3 -B -X utf8 example/run.py ../clock-demo
python3 -B -X utf8 lens.py check example/input ../clock-demo/result.json
python3 -B -X utf8 example/check.py
~~~

**示例输入与示例输出。** [任务](example/input/task.md)和[提案](example/input/case.json)问能否用 5 机时完成两台钟的校正验证。[摘录](example/input/notes.json)为虚构材料。示例程序演示人工判读后调用工具并按契约组装结果。预期记录 one 和 two 的短引都能定位，three 指回 one。方法已见，新机高温差下的逐日对照待查。两机需 7 机时，差 2 机时。一机需 4 机时，可寻找反例，无法确认两台都有效。终检应显示 `bound_to_loc=2` 和空 `issues`。示例脚本只用于示例。

## 让短引直接回到原处

仅在交付格式允许增加 loc 时选用。从工作稿生成带定位的**新文件**，无需在两份文件之间手抄页码。工作稿仍按用户的原字段写，只把待补的 loc 键省掉。已有位置不会被替换。

~~~sh
python3 -B -X utf8 lens.py check input work/draft.json --linked output/result.json
~~~

连续原文放在 quote，来源 ID 放在同一项或上级对象的 source、source_id、sid。工具在输入的结构化原文中查该来源后代段落，或核对 case.json 对该来源唯一指定的相对文件。只给有明确归属且唯一匹配到的字段或页面加上 loc。若同一句在同一来源多处出现，或只有题名、没有明确归属，保留 pending。需回看上下文后补更长短引或人工给位置。输入已有 loc 则仅核对，发现冲突不写副本。不允许额外字段时直接执行普通 check。页表、转述归属和适用边界须人工再核。

观察 added、pending、issues、written。允许部分定位且无明确错误时，程序会写出部分补全的副本。若缺的是契约明定的必填字段而不能定位，则不生成副本。不得据此丢弃已完成的内容，回读工作稿并单独标明该处缺失。路径不能指向已有文件或输入目录。自造短引对照见 example/check.py 最后两项。

## 用自己的材料

带上任务、含 case_id 与 output_contract 的 case.json、原文和真实资源边界。缺失时明示未知。扫描实际输入目录，在输入之外指定新的工作索引路径。检查命令直接重读输入和最终文件。

~~~sh
python3 -B -X utf8 lens.py scan example/input ../clock-work/book.json
~~~

工作索引 `files` 记录文件指纹与文字块数，`text` 用位置作键，`warnings` 提醒逐个复核。JSON 用 # 后的 JSON Pointer，数组从 0 起。JSONL 行和纯文本行用 L1 起，CSV/TSV 用 R1 起（含表头），列从 0 起，PDF 用 p1 起的物理页。索引只存字符串，数值、表格和图像必须读原件。损坏行、权限、扫描件、异常编码及不支持格式需另行查看，不把索引行数当研究数。

将 Skill 根目录放进脚本的 sys.path 后可直接调用：

~~~python
from lens import load, pin
from bounds import compare, plan
book = load("../clock-work/book.json")
print(pin(book, "未试温度校正。", "notes.json#/y"))
axes = ["温度校正", "未调新机"]
print(compare(axes, {"x":"+-", "y":"-+"}, {"方法":axes[:1], "组合":axes}))
print(plan(2, {"机时":(5, 1, 3), "人员":None}))
~~~

- 短引必须是连续原文。限定文件及字段前缀后仍多义或无匹配，pin 会报错，应补上下文或直接读页核准。check 核对明确列出的必填键、部分 JSON Schema 的 type、enum、properties、items 和 enums 字典，以及 quote、exact_quote、excerpt、verbatim、source_quote、evidence_quote、原文、引文等字符串。配同一对象内的 loc 才能核到特定位置。若原始记录和结果都明确提供 rid 或 record_id 与 source 或 source_id，也会检查可识别的配对。引文与原文有同名来源字段时检查最近上级的标识。若 sources 或 records 列表中明确给出来源 ID 及已读文件相对路径 file、path、file_path 或 source_path，也会比对文件。其他引用要按位置手核，PDF 断行和 OCR 差异要看原页。退出 1 表示发现疑点，2 表示输入或调用异常。退出 0 仍须看 manual_review 和原契约。
- 先按每篇的一次实际比较编码。+ 表示明确吻合，- 表示明确不同，? 表示原文未能确定。只把有资格比较的工作送入 compare。same_record 是全部必要轴吻合的记录，possible_after_verification 尚缺核实。maximal_shared_axes 保留已知吻合集不被另一项严格包含的候选，可并列。components_only 表示各轴分散出现、没有单行全中。若对象是必要前提，可传 require=["对象"]（先在 axes 声明它）只保留该项为 + 的行，其余进入 outside_or_unverified。各轴的优先级、材料强弱、反向结果和贡献意义仍由人判断。不能把未报告的条件写成已排除。
- plan 输入次数及各项（上限，项目固定用量，单次用量），量纲要相同，缺数据传 None。仅适用于线性用量，日历、权限、并行、角色重叠及非线性费用另核。对共用同一额度且不重复的用量，用 bounds.shared(5, [4, 4]) 可见至少差 3，未定用量传 None。返回数值用十进制字符串。

## 复用与维护

每个拟议贡献最少保留一行“原句 → 成立必需条件 → 最接近的支持与反例及定位 → 仍可能成立的差异 → 能改变决定的观察”。更新文献时按 ID、版本和文件指纹定位变动，重读受影响的事实和归类，重算差额，更新决定与改动记录。替换解析器时重跑示例，并实测同句多源、错误定位、缺件和超限。
