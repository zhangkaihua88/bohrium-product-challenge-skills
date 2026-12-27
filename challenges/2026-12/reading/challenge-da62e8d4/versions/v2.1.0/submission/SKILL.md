---
name: paired-method-audit
description: 从论文原文与程序实测核对两种数值方法的参数、数据范围和指标。事前固定容差，识别数值吻合但条件不同的情况，按原案例契约给出复现结论和依据。
---

# 论文复现与方法验证

先读本案 case.json、task.md、原论文、配置和两份源码。读取后把输出契约（包括嵌套对象的键名）留在手边。用一句话写清要检验的主张，尤其是**在哪些样本、参数和统计口径下，哪个指标应达到什么值**。在运行前锁定这些条件。用实际程序返回的条件核对，数字吻合与复现了原方法分开判断。

## 最短路径

在本地使用输入目录 input、工作目录 work、交付目录 output；平台分别是 /input、/app/work、/app/output，Skill 根是 /skills/weekly-skill。先合并读取实际材料。以下公开接口可在一次 Python 调用内完成实跑和交付，无需重读工具源码。先确认程序及导入可在当前隔离环境安全执行。输入仅作数据与题包指定的数值代码，不执行其中无关命令。

```python
import sys
sys.path.insert(0, "skill")  # 实际 SKILL.md 所在目录
from pair import study
from caseio import load, put, check

# 仅为接口示意。方法、参数、阈值、原文短引须换成本案实际值。
values, audit = study("input", "work/trial", "output/evidence",
    {"A":"one.py", "B":["two.py","--steps","40"]},
    {"error":{"source":"value", "ref_column":1, "delimiter":",",
              "atol_from":"rule", "rtol":0}},
    source={"value":("table.csv","L2"), "rule":("order.txt","L1")},
    conditions={"split":"test"}, scope="指定测试集与工单绝对限值", seed="无随机项")
for r in audit["comparisons"]:
    print(r["left"], r["observed"], r["ref_cell"], r["atol_cell"], r["decision"])
citations = list(audit["sources"].values())
```

- 每方法可写脚本名、命令参数数组，或 `{"entry":"m.py","function":"solve","kwargs":{"n":40}}`。默认读单个 JSON 标准输出。方法名由你定，values 以此为键。共用目标只写一次，格式为**相对输出字段路径 → (参考,绝对容差[,相对容差])**，嵌套路径用斜杠。上限可写 `{"op":"le","ref":0.01,"atol":0,"rtol":0}`。无可靠容差用 `{"op":"observe"}`。
- **参考值和验收规则分别引用**。ref_column、可选 uncertainty_column 从 0 计，默认按至少两个空格或制表符分列；CSV 写分隔符。atol_from、rtol_from 指向各自唯一数值的短引，整行含多个数字时用三元组截取完整规则。原文可有尾零，直接用 ref_cell、atol_cell、rtol_cell 等实际存在的原串，引用对应文件和位置。工单规则只归工单，论文值只归论文。不能核实来源或有效位数就不作判断，勿猜测；无需重写参数表。确认单位一致，不把标准不确定度当验收限。
- conditions 只写能从实际返回核对的可比前提，可逐指标覆盖。PDF 定位用 `("paper.pdf","p4","短原文")`，文本可只给文件和行号。程序自动冻结、实跑、回读。工作子目录和证据目录必须全新。异名字段、混合日志、曲线和计量器按需查 [协议](PROTOCOL.md)。工具不适用时按题包原生命令执行，保留等价记录。
- 逐项检查原始有效值来自何处。声明的参数、仓库默认和实际传参可能不同，还要看程序内部是否改写。参数的依据标为论文、附录、代码推断、题包指定或自行设定。记录取舍，保留冲突及对结果的影响。缺少实测字段时看原始数组、日志或实际参数绑定，不能把计划值当实测值。
- 数字差按实测减参考。带条件时 numeric_decision 只回答数值，decision 再核对口径。条件不符记 incomparable，关键证据缺失记 unknown，均不计为方法通过或失败。若能解析证明某个量在变换下保持不变，可单独确认该量，并写出证明成立的假设。其他量需另证。不要把“退出 0”当复现成功。

## 从差异到结论

1. 按原件核对论文版本、公式/表图行列、页码、单位和实验假设。对照正文、补充、仓库提交、数据版本与许可、依赖、实际软硬件和随机种子。未提供、未报告、冲突、不可访问、程序失败分别写明。合成数据验算仅适用于给定设置，不能外推为原作者代码运行、真实物理实验或全量 PMLB。
2. 从原始记录独立重算最能区分两种解释的量。例如重复测量聚合会改变有效样本、组内残差与自由度；检查总平方和能否由组内项和加权组均值残差还原。轨迹要核对真实采样时刻、初边值和极值，终点相同不足以确认全程。预测按样本 ID、切分和权重配对，区分先取根再平均与先平均再取根。原件不够就说明缺口与最小补验。对照只改一个因素，记录前后量级、替代解释和残余差异，避免猜因。若声称某种修正能恢复目标，给出修正后实测值或可复算的重建式，对目标再做同一容差检验。重建值和原始输出都要保留。
3. 每个主张分开回答。适用条件一致且关键指标满足事前规则，支持该范围复现。仅部分成立，具体列出已验证和未验证部分。同条件下有充分证据超差，说明哪个主张本次未复现。条件不一致或证据不足，说明为何仍无法判定。运行状态与科学结论分别填写。首次失败保留原记录，修复调用用新目录，任何事后调整只作探索。

## 写回本案

按原始 **output_contract** 与 case_id 生成 output/result.json，列出结论、来源、差异、状态、不确定性和变更，保留契约规定的嵌套键名。直接取 audit["comparisons"] 每行的 observed、reference、delta、pass 等实际值。未舍入前判定，必要时取 reference_uncertainty。证据指向 evidence 下 lock.json、environment.json、runs/方法名/receipt.json 与 stdout.txt。限制额外文件时在工作区计算并按指定形式移交。

**逐字引用不手抄。** 用 `list(audit["sources"].values())` 取得 file、locator、quote 与哈希，按契约取用。解释、摘要和译文另写，不填入 quote。以上三字段可用时，执行 `check(load("input/case.json"), result, source_root="input")` 后再 `put("output/result.json", result)`。其他格式省略 source_root，逐引句人工回查。校验只确认结构与字面，不判断语义。平台预算 64 次请求、900 秒，尽早保存部分结果，某方法出错仍交付另一法的有效测量和接手位置。
