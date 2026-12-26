# 系统性综述 · 2.0 使用与维护

## 五分钟复跑

在 Skill 根目录运行 `python -B -X utf8 example/run.py my-first-review --negative`。需要一个未用的新目录。Python 3.9+ 标准库，读取 PDF 文本时可选 PATH 中的 Poppler pdftotext。示例和代码均为本作品自带，不联网。

合成示例见 [题录](example/input/case.json)、[登记方案](example/plan.json)、[初筛表](example/round1.json) 和 [复筛、证据、质量与综合表](example/picks.json)。命令依次登记、展示题录、锁定初筛、开放候选正文、复算并验证。示意输出节选为 `{"records":3,"duplicate":1,"title_excluded":1,"included":1,"included_keys":["p1"]}`。一项试验观测差为 1 N，区间下限未知，不能据此认定达到工艺要求。--negative 会在工作副本中添加一对未经报告的区间端点，检查拒绝原因并验证原交付未变。

## 资料有新布局时

1. 确认工作区与输出目录不在输入内。先用 `python -B -X utf8 review.py brief input` 仅看任务控制信息和材料形状，不预览题录结果。登记以题面预给协议优先，完整说明适用日期与语言、对照和结局、可接受证据层级、测量单位、主要判据、版本及重叠关系处理。未锁前若题面本身泄露结局，请在 changes 记录。自动登记限字段完备的结构化协议，表述复杂、嵌套或缺项时先手写 plan.json，运行 start。已有 plan 时路径、全文开关和门槛都写在其中，命令行参数仅构建新方案。
2. plan.records 与 plan.sources 可用 `/payload/items` 或 `export.csv#` 或 `archive.json#/by_id`，相对输入根目录。# 后用 JSON Pointer，数组从 0 起，~0 表示 ~，~1 表示斜杠。支持 JSON 数组、字典、JSONL、CSV、TSV。手写方案可用 rid、sid、fk、db 指定记录编号、来源编号、来源外键、索引列名，join 给逐条显式关联。查孤立来源和缺字段；来源表缺失时能按题录内原文处理，不得假定见过全文。路径引用错误需更正版，保留前一版失败记录。
3. 每个 terms 键写明检索意图，同组 OR、跨组 AND。实际本地引擎逐字段 NFKC 规范化、忽略大小写、折叠空白、英文词边界匹配。补别名、术语、连字符与已核实主题词，消歧缩写。日期语言在筛选时核对。protocol.search 记录实际日期、原式、返回和字段覆盖。检索零命中仍核对原集合。任务若要求外库方案，另写相应数据库的可执行字段式、词表和过滤器，区分实际执行和拟补检。如拟查 Web of Science 可用 `TS=("cold pressing" OR "cold compaction") AND TS=(foil OR sheet)` 并按适用库与日期调整。超时、权限不足分别记受影响库、时间段、重试和剩余缺口，不捏造命中数。
4. 未见结局时登记到 pre.json，再创建检索锁 lock.json 和仅题录的 titles.json。复筛前核验 round1.json，锁定判定到 round1-lock.json，开放 bodies.json。必需附件另读输入原件。工作区的两次登记只记录经本工具的释放顺序，无法证明 Agent 未经其它途径见过材料。材料、条款、第一轮改判应保留原工作目录，新版本重筛，changes 写时间、人员、差异、影响与理由。完整交付前用 partial 保存进度。若中断，留已核项、未处理 ID 和恢复位置，不把未读报告作排除。
5. 重复报告 D 需原标识或明确同源证据。若 DOI/PMID 或试验号冲突先调查，不按同名合并。另有同源证据可在 picks 的 duplicate_basis 中按行键说明。V 是同研究的辅助报告，需复筛、给原句、明确版本差异和主报告键，贡献独有条件或结果时在理由中指出。主分析只计独立研究；部分重叠不明或多结局共用对照，要分别讨论，多项结论不冒称独立重复。自定义规则可在 plan.rule_stage 写 `{"E1":["T","F"]}` 限定判定码。D/T/F/U/P/V/I 同名规则默认仅限同码。提请独立复核时列判断分歧，未做双人审查就说明单一 Agent。
6. picks.attach 如 `{"r3":["a.pdf#","extras.txt#"]}`，只允许实际核对身份的独立附件。PDF page1 是物理第一页，核对图表标题、行列、单位和脚注，扫描件需实际渲染或 OCR 后看图，文字层为空则说明局限。连续短引用解码字符零基半开区间定位，也可传 `{"quote":"原句","at":"case.json#/sources/2/result"}` 消歧。出现 matches>1 时核实具体位置。数字核查覆盖直接给出的 JSON 数值，不证明方向、对象、单位或推论正确。

## 比较与综合

按设计评价研究。实验核查独立重复、对照与环境，观察研究查选择与混杂，算法比较查数据泄漏与外部验证。质量三级是本工具的风险提示，非正式认证量表。总体再评直接性、一致性、精度和可能的缺失证据。缺数据不等于无偏倚，点估计同向也可能达标情况不同。

可选 gate 只适合预设了“处理与对照原始差值的 95% 置信区间下限 ≥ 阈值，至少若干项独立研究”的任务。side 为 T-C 或 C-T。区间方向须同原设方向，不能用任何一组的区间或其它版本的精度替代。contrast 顺序固定为 [分层名,原单位,处理值,对照值,误差类型,下界,上界,是否随机]。同一层必须同对象、对照、指标、时间、环境及效应尺度。CI95 需有原文直接相邻的显式 95% CI 及两个界限；SD、SE、SEM、IQR、NA、OTHER、UNKNOWN 一律填两个 null。换算支持 m、cm、mm、μm、nm，s、ms、μs 和 kg、g、mg、μg，其他单位仅同单位比较。不将百分数变为百分点。差值计算使用十进制，按原精度比较。调整后效应、相对量、配对推断、不同区间水平、非同尺度或一研究多结局请分别做叙述性比较或另作适用分析，不硬套 gate。

synthesis.strata 的 all 复算原判据，without_H 检查剔除高风险后可能的改变。positive、negative 反映观测方向，sensitive 描述决策是否翻转，direction_change 描述方向分歧是否消失。两者都不证明统计学异质性或因果关系。不能把无区间当阴性、按多数票总结或跨层凑数。明确矛盾是否可能由方法、条件、样本重用、偏倚或测量口径解释，注明无法区分之处及最能改变决策的补证。

## 契约与异常

- 运行 `review.py build input work output` 后，最终文件为 output/result.json，工作底稿为 work/review.json。默认字段为 case_id、status、protocol、flow、screening、evidence、quality、synthesis、uncertainty、changes。流程遵守记录数 = D + T + 进入复筛；进入复筛 = U + P + F + V + I。工作底稿中原文定位跟随真实记录键。若题面要求其它附件，另在输出目录实作后核验。
- 常见别名如 research_product、evidence_matrix、uncertainties、screening_records、quality_assessment 可自动投影。特殊契约在 picks 增加 map 如 `{"main":"/synthesis","sources":"/evidence","state":"/status"}`，只保留映射字段与 case_id，extra 补其他原生字段。多层转换可在工作目录用短脚本从 review.json 生成，再运行 `review.py check input work output`。检查覆盖常见字段、必需项、类型、列表和枚举，不能代替完整模式及语义审核。
- 零纳入也交付明确的去向、未覆盖范围、空白和补证方式，studies 用 {}，claims 用 []。证据无法判断、材料不可得和计算失败分层说明。构建失败会保留上次有效结果，务必核对当前 case_id 及版本。保留兼容的 lock / build 入口给旧式联合筛选表，但该入口不提供前瞻分阶段记录。
