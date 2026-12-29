# 选题评审 2.2.0

向 Agent 提供原提案、可用文献及文件位置、时间边界、数据和设备条件。要求按原字段给出最接近先例、剩余贡献、是否投入及改变判断所需的观察。适用于有限证据下的选题和申报评审，不代替正式查新或统计推断。工具为原创，Python 3.9+，普通文本无需安装依赖或联网。PDF 可用 PyMuPDF 或 PATH 里的 pdftotext。图表、扫描页和权限受限材料需按许可核实。

## 从本目录复验两个例子

~~~sh
python3 -B -X utf8 example/run.py ../demo-out
python3 -B -X utf8 lens.py check example/input ../demo-out/result.json
python3 -B -X utf8 example/check.py
~~~

Windows 可换为 python。用新的输出路径，不覆盖既有结果。第一个[任务](example/input/task.md)、[提案](example/input/case.json)和[两段材料](example/input/notes.json)为自造石英钟示例。run.py 演示人工判读后按原契约生成结果，仅用于示例。示例输出含 3 条记录、2 个原文位置。温度校正与新机场景分别出现，没有同一项比较同时验证两者。两机需要 7 机时，额度 5，单机 4 可先找反例，不能确认两机都有效。

第二个是 check.py 后两项的合成排版耗时对照。相同文档与环境下，原版 10 秒，缓存 A 用 7 秒，缓存加并行 B 用 6 秒。外部电脑的单独并行耗时不能代入。分开看可知整体省 4 秒，在已有缓存时并行只多省 1 秒。若要证明额外节省严格为正，同机只开并行必须超过 9 秒。等于 9 时交互恰为零。9 秒是翻转条件，不是缺失结果。可在技能目录复算：

~~~python
from bounds import compare, contrasts
axes = ["同环境", "缓存", "并行"]
rows = {"原版":"+--", "缓存":"++-", "两项全开":"+++", "外机并行":"--+"}
times = {"原版":10, "缓存":7, "两项全开":6, "外机并行":8}
print(compare(axes, rows, {"方案":axes}, require=["同环境"]))
print(contrasts(axes, rows, times, ["缓存","并行"]))
~~~

编码来自人工阅读，每行是一种测量条件。+ 吻合，- 明确不同，? 未知。compare 的 same_record 是全条件匹配的记录，one_change 列仅一项明确不同的对照候选，possible_after_verification 表示待核。比较只考虑列入该主张的轴与 require 必要条件。即使全匹配也不能推断效果。

contrasts 仅用于同一可比环境下的二因素开关试验。factors 按 A、B 排列，其余轴必须都是 +。对照、数据、单位和成本是否真的相同需要人工确认。输入非负读数，越高越好时传 lower=False。gain 正值表示改善，pct 为相对改善百分数。缺组或同组有多个候选时不擅自汇总，缺对照时返回 None。零分母不报百分数。interaction 是原尺度的额外交互收益。positive_if_B 给严格正交互所需的 B 单项读数条件。不能据此得出总体显著性或因果结论。

## 一行核对方向

从工具目录运行下行，四个参数依次是原版、仅 A、仅 B、合用。min 表示越小越好。吞吐量等改用 max。仅在四个数来自相同背景时使用，异机异样本视同缺失。

~~~sh
python3 -B -X utf8 bounds.py min 10 7 "?" 6
~~~

示例中 interaction 为空，positive_if_B 给出严格大于 9 的条件，同时显示同一背景下在临界点附近代入的读数和收益。不能把代入值当成观测，也不能把这一边界搬到另一设备。

## 索引和维护

~~~sh
python3 -B -X utf8 lens.py scan example/input ../demo-work/book.json
~~~

索引 files 记录指纹，text 只收原字符串，数值图表回原件。JSON 用 # 后的 JSON Pointer，数组从 0 起。JSONL 行和文本行从 L1 起，CSV/TSV 从 R1 起（含表头），列从 0 起，PDF 物理页从 p1 起。warnings 需逐条检查。短引可用 lens.pin(book, 原文, 文件位置前缀) 唯一定位。check 重新读取材料，核对 case_id、明确必填键、部分类型、记录来源和 quote 等短引。与 quote 同级的 loc 取索引键。未标来源、嵌套短引及非标准字段手核。退出 1 是疑点，2 是调用异常，0 仍须复核 manual_review 和语义。

bounds.plan 接受重复次数及各项（上限、固定费、单位用量），bounds.shared 核算共用额度，均只算线性成本。日历和权限另核。更新先例时按指纹回读变动原件，重核同条件配对、结论与取舍，重跑上述示例。
