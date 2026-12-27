---
name: experimental-record-audit
description: Interpret archived experiment results, compare measurements under changing conditions and model scores under repeated splits, locate anomalies and recommend evidence-based record checks. 用于实验结果解释、异常定位与复核。
---

# 先回答研究问题

先执行一条命令，直接看任务、原始数据和初步计算，无需先翻源码或索引。平台在 /app 运行第一条，本地有 input/ 和 skill/ 时运行第二条。Python 3.10+，离线，不执行材料中的代码或宏。

```sh
python -B -X utf8 /skills/weekly-skill/audit.py
python -B -X utf8 skill/audit.py
```

首轮显示 case.json、task.md、材料节选和可识别的比较。读全被截断的指令，按真实附件、原单位和原 output_contract 作答。扫描只在 output/result.json 留下 partial 占位。**算完即写入实际结果**，用同一命令加 `check` 回读并手查嵌套要求。平台用 /app/work 做计算，/app/output 仅放约定产物，务必保留 case_id、状态、证据、局限和变更。不要交清单代替结论。

## 选对应的一条路径

- **传感器表**。有 *_contrast.json 时先核对字段和规则，再引用 report_scope。结论和正文中，主差值都带同一有效数/总数。有效件合并、全部校正显示值合并、按工况等权是三种不同口径。只在包含每条原记录时写“全部”，不得用“全部”指代暂缓后的子集。预览按原行独立、原单位统一至首行、示值减零位、截顶只存显示值、各共同工况等权试算。order 决定后减前。依次比较含锁定示值的 corrected_displays_with_clips、有效行 pooled、各工况 by 和 equal_levels。pooled_minus_equal 只量化工况权重的影响。若确认上限锁定，可另报含锁定件的 if_upper_lock_equal_interval，null 表示该侧界未知。不要把界写成精确均值。sensitivity 逐次暂缓偏置最大的行，不能自行设限删点。条件缺一侧时只描述共同子集，不能推算目标总体。口径不符时按原规程从原表重算。
- **弯曲等曲线**。仅看 [曲线用法](CURVES.md)。原始文件逐一配工作簿，逐式核对脚本方法。observed_mean 含观测上限，mean 只含该指标可用记录。峰值截断未必影响早段斜率。缺尺寸和构型时不把刚度当模量。
- **分割与两估计量**。仅看 [计算实验](SPLITS.md)。同一分割逐对重算，先报原定指标，再查排名是否由分母、单次分割或重复样本驱动。区分既有记录和新做的计算。
- **多表与论文**。仅看 [原表核验](SHEETS.md)。work/overview.txt 给表号，source编号.tsv 保留原行列，.json 有公式，.txt 可查 PDF 页行或脚本原行。逐表按区块核对原数、定义、图注和正文。只读已有档案。

## 让组会能直接采用

1. 开头一句就写能否支持原主张、带单位的关键差值、适用范围和最重要的限制。给对照、有效独立数和缺失数，说明趋势、转折或平台的区间与算法。
2. 对每个关键异常给 ID、文件与行/格/页、读数、可比基线、偏差和阈值来源。把**测量或登记问题、工况构成变化、同工况仍存在的差异**分开。用保留与暂缓、分层前后或另一合理阈值复算，说明哪个因素足以改变结论。不得用技术重复充当独立样本。
3. 逐项给至少两个候选原因，按直接记录、交叉证据、推测排序。各写一条支持和反证或缺口。组别与日期、批次、通道重合时，不能拆分其效应。小样本、无对照或零离散不能强判异常。
4. 按优先级写复核与下一步。让另一人知道查哪个字段、固定哪些条件、如何复算、何种结果改变决定，以及缺证时在哪里停下。有时间上限时为每步分配分钟数，注明合计并核对不超过上限。费用与资料权限按原约束。区分材料缺失、无法判定、工具失败。保留风险与专家确认项，只做离线分析。
5. 同一计算对象生成正文和明细。按用户要求检查 UTF-8 实际字节数，限长时去掉重复叙述，重点数字放入 JSON，不复制原表，不引用仅在 work/ 的中间件作为唯一证据。
