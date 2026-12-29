# 字段与复核手册 · 2.4.0

本工具以 Python 3.9+ 标准库运行。常规输入为内联 documents，或工作单用 path 连接的 JSON、JSONL、Markdown、纯文本、CSV、TSV 和带文字层的 PDF。PDF 提取依赖系统 pdftotext。可选 jsonschema 4.x 检查常见本地 2020-12 结构，禁用外链。遇到无效 null 长度约束会提示并只忽略该项。无依赖时仍要核对全部键名、类型、枚举及附件。

## 直接引用与二手转述

run 从实际工作单指定的文档中提取数值，独立处理每一条测量。source_role 为 primary 表示原始测量有明确线索，secondary 表示引用、转述或仅综述，uncertain 表示多来源共段，reported 表示独立性还需核实。引用可来自明确文本 Quoted from P7[t3]、转引自 P7[t3] 或段落的 quoted_from 对象。标签只提示出处，不能代替实验批次的独立性核查。单凭数字相等不能认定重复。

沿 reported_from 和 origin_path 回到原始段落，核查是否同一终点、同一条件和同一量纲。换算相符的记录仍只计原测一次。数值不同保留两条原值，不替原作者修订。出处缺失、引用循环或原测不唯一时标注待核。直测材料和文献回顾混在同一段时，先按原始表头、句子和引文边界分开，再按文档号及段号手工核对。文献中没有明确来源标记的二手内容仍可能漏检。

--test 仅适合原文明确的单个绝对阈值和最低独立达标数。参照片段必须是符合目标条件的唯一一条原始测量。以其条件界定子集，再检查组内是否两两可比。换算同一指标的原读数后逐项判断阈值，点值未达标的实测保留，转述和适用范围外结果不进入判断。涉及配对差区间、统计显著性、混合判据或目标范围不唯一时按原任务解释，不能以数次数代替。与原始资料不符的自动候选必须人工修订。

## 五篇虚构教学示例

在 Skill 目录中，使用新的工作目录。下面的审阅结论只适用于教学输入。

```sh
python3 -B scripts/compare.py scan example/input work
python3 -B -c "import json,pathlib; p=pathlib.Path('work/plan.json'); x=json.loads(p.read_bytes()); x.update(reviewed=True,summary='同口径两项测试的准确率相差 4 个百分点。',answers={'q':'s1 与 s2。s3 更换数据集，s4 是中位数，s5 为同一研究。'},uncertainty=['无误差或样本量，不能判断显著性。']); p.write_text(json.dumps(x,ensure_ascii=False),'utf8')"
python3 -B scripts/compare.py finish example/input work output
```

示意结果为 5 行、4 个研究簇和 10 个跨篇配对。R1 减 R2 为 80% 减 0.76 fraction，即 4 个百分点。保留同一研究的 s5，但不重复用于独立对照。再次 scan 会写 new-plan.json 供核查，不覆盖已有计划。核对原文和候选后才可确认。文档增删或重排要重新扫描，旧 n 不能沿用。

## 原文、比较表和决定

简短工单优先 run。需要额外配置时用 python scripts/compare.py apply INPUT WORK OUTPUT --review FILE，FILE 为包含 reviewed、summary、answers、uncertainty 等实际读后意见的 JSON 文件。它读取原件和审阅者的简短说明，生成候选后合并为 work/applied.json。只在查过实际材料后设 reviewed。使用全新工作目录，检查候选的适用范围。若命令提示歧义或未覆盖重要证据，请按段落补提。需要修订时把 applied.json 复制为 plan.json，按下节修改后调用 finish。verify 独立复算时沿用同一套输出参数。

同篇比较使用主值减去同篇 control。control_name 记录对照名称或版本，需一并核实。paired_interval 只接受明确指向配对差的原句，例如 Paired difference 90% CI [-0.6, 0.2] ms。原句、起止位置、水平、端点和方向保存在矩阵中。支持端点用相同物理单位或可可靠换算的时间单位，准确率差用 pp 或 percentage points。普通百分比、相对变化、单独组均值的区间不能拆算成配对差区间。区间和点值不自洽时回查方向、定义和原文。多终点同段或配对区间在另一页时须手动确认归属。禁止把报告中未提供的区间当作已知。

可选 decision 仅适用题目明确给定的规则。例如在 --review 文件给出 decision 对象，包含 target 字段值映射、better、level、minimum、veto。按 target 中的字段和值限定研究范围，核验同一研究身份、条件和所有配对。better 为 higher 时区间下限严格大于零计为支持，上限严格小于零计为反向。lower 对调。接触零或跨零保留未决，不计作明确支持或反向。minimum 是所需独立支持数，veto 为 true 时任何有效反向证据都否决。不同水平或未报告的区间不计入支持或反向，并明确标为未知。非此类规则只按工单实际含义作答。不能以案例整体的正负替代目标条件的证据。中文工单可设 derive_text 为实际决策问题 ID 来生成统一摘要与行动建议。此时工具按已确认的独立支持数计算差额，保留未决、反向与缺失项目，旧稿箭头指向更正。附加问题由 answers 另答。原任务若规定摘要字数或不同写作对象，按原条件检查并精简，逐项复算，不得改变事实。核对摘要中的每个计数、原文定位和配对差。表中的证据状态属于研究用途判断，status 表示交付完成度。

## 只修订需要的字段

- 一行对应一个文档、实验组和终点。例如 `{"id":"A","n":1,"doc":"S","q":"accuracy 80 %","v":{"metric":"accuracy","raw_value":"80","raw_unit":"%"}}`。n 是本轮索引号，doc 为原始文档 ID。q 保留结果的连续短引文。v 值用原文字符串，跨段或有上下文写成 `[2,"原值","含原值的连续引文"]`，限于同一篇的同一实验。表头异段需另写 binding 说明表号、行列及脚注。shared 按 n 字符串共享同段字段。缺少数值的真实定性结果仍可引用原文入行。
- task、object、data、method、conditions 对应任务、对象、数据来源、方法和条件。metric、raw_value、raw_unit 标明终点定义、原始量与单位。conclusion 和 limitations 仅录原作者说法。control 仅在同组相同终点且单位可核时计算差值。列入 budget_fields 的条件逐项核对，align 可追加协议、设备、温度或分组。额外列沿用工作单原名。
- 保留不等号、正负号、末尾零、误差和区间。estimate 填 bound、interval 或 qualitative 时不作点值合并。遗漏的字段在 reviewed 后视为未报告，行内 missing 可标查找范围。未查完的行设 reviewed=false。确实不适用的全局维度才用 na 声明理由。例外文档用 excluded 按原 ID 列明原因及位置，未能读到的材料另写 partial。
- 属于同一试验的多个版本用 studies 关联。supersedes 或明确反向关系优先。身份相同而读数冲突且无明确替代关系时搁置定量比较。经原始协议核实可用 primary 指定研究簇对应的主文档 ID，在 changes 解释。别名用 `"aliases":{"字段":{"原文":["同义键","依据与定位"]}}`，不得凭名称相似归并材料、剂量或染料。
- confirm 项格式为 `["甲行ID","乙行ID","已核对的依据"]`。对未自动提出的组合，必须核对后再显式添加。工作单 budget_tolerance 给出 relative 及 denominator 为 max、min 或 mean 时，以两绝对量的相应基准计算相对差，缺依据只接受精确相等。支持常见百分数与 fraction、时间和速率、质量及浓度。延迟等时间终点以 ms 比较。质量浓度与摩尔浓度不可直接互换。未知单位只在字面及定义都一致时使用。
- claims 列表的项如 `{"arms":["A","B"],"kind":"conflict","text":"双方条件、证据和未决因素"}`。自动叙述只选每类终点的代表对，矩阵保留每一对。自行补齐其他主要结论、避免重复。sources、uncertainty、changes 分别保留来源、不确定性和修改依据。

## 交付与回退

result.json 保留原始 case_id。单元格继承行上原文档与段号，跨段另标。start、end 是 Unicode 字符半开区间，切出 quote，未另列 quote 时切出 value。每一对在 comparability_matrix 的 arms 或分组的 pairs 中，group_id 连接不相容条件，合并重复描述不推断传递性。comparable_subsets 保留各组实际有向差值，within_study 仅在有可比对照时出现。完整复算在工作区 full.json 和 audit.json。

自定义输出可在计划中用 map 指定目标键到已有键，expanded_fields 要求逐项展开，extra 增补按题意另算的结构，ok_status 和 partial_status 适配枚举。必要时直接投影至原模板并独立核对。只在任务另要 Markdown 报告或证据附件时分别加 --artifacts 或 --evidence。遇未知版式、孤立表头、扫描 PDF 时，目验渲染页或 OCR 并核对行列和单位，缺证据保留原页及限制。不要机械沿用候选。

兼容手工流程为 prepare、build、verify。沿用相同输入、工作和输出参数，prepare 省略输出路径。可将教学用 example/plan.json 复制为 work/plan.json 代替自动候选。字段缺失、复杂段落或多组混排时由阅读者决定证据归属。
