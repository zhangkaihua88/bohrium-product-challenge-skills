# 操作手册

## 快速填写

普通短文本可用行号代替复制原句，如 `"quotes":[2,3,4]`。PDF 用 `"quotes":[{"at":"p7","line":26,"table":"表3，模型行"}]`。可加 end_line，首尾均包含，规范化后最多 500 字。行号取自 excerpts.txt 每段左边的数字，避开空行、双栏交错或无关内容；不适合整行时改填连续短引。计算输入填原文数值，换单位写 scale，例如千分数改为百分点，left、right 填原千分数，scale 用 0.1。不要提前换算再和原文比。每个子问题都要用 claim 或 gap 回答。

中断时查看 output/result.json。search 完成后会将自己创建的初始占位更新为实际日志和待筛记录，仍标 partial。已有人工结果不会被 search 改写。行号和检索日志只能证明原文定位与检索行为；若原文对研究问题支持有限，明确写入事实边界和下一步。

## 来源和回退

对路径和文件哈希均未变化的 PDF，后续回读优先使用该文件第一次成功的解析器，实际重新解析并核对文本指纹、位置、命中和结果。原始失败按 search_log 留存，复核尝试见 audit.json 的 replay_reads。若原解析器不可用或文本改变，停止写入，保留现有结果；重跑 search 后按新原文重新定位。不同平台或解析器版本可能改变排版。双栏跨行句须切为多条连续片段，不能把视觉上相邻但文本层不连贯的词硬接成一条引文。

focus.txt 只帮助导航。每份文档按查询词在行内的命中种数、出现的小数和表题信号选至多十个位置，展示各自相邻行，每行预览前 360 字。用 excerpts.txt 逐页回核关键词未覆盖的行、跨栏、表题与脚注。所有正式命中只看 search_log，空检索与局部命中可同时出现。

scan 列出本地候选 JSON 数组。核对记录 ID、正式问题和实际材料清单，勿用标签、案例说明或检索词本身作证。plan 可加 `"catalog":"case.json#/bundle/records"`，外部 JSON/JSONL、CSV、TSV 表用 `"catalog":"dir/papers.csv#"`，ID 默认依次取 record_id、recordId、rid、id、doc_id、paper_id、source_id 等。核对重名行的 original_id 和实际索引。未声明文件时读记录的字符串叶字段，按 JSON 指针定位。若文件和记录分表，在 plan 加 `"bind":{"R":"papers/x.pdf","S":{"ref":"data.json#/sources/2","file":""}}` 明确逐条关联。无规则结构则用 `"records":{"R":"a.txt","S":{"ref":"case.json#/input/1"}}` 完整列出；只指向 input 内原件。一个记录多件材料可建子 ID，在 fields 按原记录合并，写清父子关系。选错数组时重跑 search。

PDF 优先 pdftotext -layout，失败尝试 PyMuPDF、pypdf。逐页位置 p1 起，指物理页。校对多栏、负号、上标、单位和合并表头。若排版破坏连续性，分录短引并标表、列、脚注；多个命中加 at 和整数 line，按 excerpts.txt 的行号。普通文件 at 为 text。短引按 Unicode NFKC 与空白匹配，位置是规范化文本内从零开始的半开字符范围，行号从 1 起。数字或事实还须语义回读。纯图像可用现场 pdftoppm 渲染相关页、tesseract OCR 并目检，记录命令、页、区域和误差。手工观察用 review，原句未验证不要伪装自动命中，必要时按原契约直接补定位。缺材料、无文本、无权限、缺软件、确实无命中和证据不充分分别记载，列出对判断的影响。

## 检索和判断

多轮检索请在同一工作目录逐轮改 plan 后执行 search。保留的协议与快照由哈希标识，build 时把先前检索式及其命中合入 search_log 的 prior_searches，避免与当前轮的新增数混算。在 changes 逐项写明为何修订，尤其注明了解结果后改动的规则与它们对判断的影响。不同案例使用独立根目录。

不同排除条件应分别查。例如 `"find":["simulation"],"also":[["protocol|planned"],["missing"]]` 会查三次。把三项并列写进 find 会要求同一材料同时命中三项。只给 also 时执行其中每一组。兼容 `"find":[["sensor","detector"],["noise"]]` 和顶层 inclusion_exclusion 规则。检索到词不代表支持效应，尤其注意 no、without、planned、不同词共享子串、缺对照和条件不一致。发现漂移时应保留反向结果并降低置信度；不得据此断言反例无效。

- 保留 plan 的查询、范围、起止日期、语言、版本、索引、去重粒度、指标、纳排顺序、停止条件和预算。依赖写 after，只有确需在先前命中集内再查时才设同级 `"within":"Q1"`；记录缩小范围漏掉的可能反例。also 是多个不同的 find 数组。脚本穷举本地已绑定来源。search.json 写实际提取与查询日志，记录每组首次命中和所有命中的记录，new_records 只表示首次检出。未命中须回查，零命中补异名或扩大范围后说明余缺。
- 需外部检索且获允许时，用可用检索工具实际执行。精确写库名、日期、字段式、页码、排序、返回总数与保存数、去重及新增、停止原因。已实际执行的脚本外调用可在 notes 顶层 tools 数组逐项写 tool、input、status、result、重试参数，合并到 search_log 时标为 agent 自报。超时、429 按允许等待和剩余预算有限重试；无权限不要绕过。检索范围只限题给语料时不得外推到全领域。
- 纳入判据先于证据强弱；筛选按记录 ID 每条一个去向和主理由。相同 DOI/版本、重复人群和转引须核查，独立性不明时保守合并并说明。可比字段建议在 fact 内写研究对象、设计、基线/对照、样本数、单位、条件、时间点、估计值与精度、偏倚来源。逐句查主动对照和反例，区分效应方向冲突、统计不确定、口径差异、抄录差异。不得用多数票代替可比性判定。
- 可比差值在行内加 `"compare":{"left":5,"right":4,"scale":1,"unit":"pp","stratum":"同一条件","meaning":"试验减对照"}`。两个操作数须出现在该行短引，脚本按 (left−right)×scale 算，分组键为 stratum、单位、方向定义，同层异号要列冲突。人工核对哪列是哪组和换算系数。不同统计量、非独立数据不能直接合并。dependence 是按 unit 去重的支持与反向来源、删去后丢失全部直接支撑的单位。删一组后要重新解释判断；不等于自动偏倚评级。
- 趋势按统一年份口径，列窗口、唯一研究数、分子/分母、缺年和敏感性，区分发表数量与性能进展。选题先查最相近工作会否否定空白，分检索未覆盖、证据不足和机制未决，提出能改变判断的最低成本测试。不写全局新颖性或计划已完成。

## 输出和恢复

audit.json 的 flow 对应完整结果的 screening。result_sha256 是 output/result.json 的原始文件字节哈希。canonical_result_sha256 是候选结果按 UTF-8、键排序、保留 Unicode、无多余空格序列化后的哈希，protocol_sha256 和 notes_sha256 同样按规范化对象计算。已有结果受保护且新候选未写入时，result_matches_candidate 为 false。dependence 分列失去全部直接支持和全部直接反证所涉及的单元。仅列必填项的契约允许保留其他分析字段；明确封闭的契约按原要求裁剪。

对同口径、已填写 compare 的直接比较，查看 audit.json 的 leave_one_unit_out。它按层依次删掉一个独立单位的全部记录，重算剩余记录、方向集合和是否失去直接比较。例中删 Y 后只余 X 的正向结果，删 X 后相反。这只反映方向对单一单位的依赖，不能证明统计显著性。不同层分开判断；若多个高风险单位可能同时影响判断，再单列同时排除的情境与代价。

对同队列随访、相同来源标识和相同文件的多条纳入记录，先核对是否同一批对象。相同对象用同一 unit；补充分析可列 context、重复导出标 duplicate。若有共同样本线索且需独立纳入，在行内用 unit_basis 写来自方法、编号或流程图的归组理由；未解释的信号会进入 possible_overlap，标为 partial。检测按原文的有限词组和标识进行，无法排除隐匿重叠。对多表结果须同时核对预处理、表号、脚注、行列和最佳值、均值、中位数。单个表格数字不能推出只做过一次实验。

build 产出 work/research/full.json 和 candidate.json，未通过校验保留已有交付。完整结果切换到 partial 前先确认实际降级原因，在 notes 加 replace_partial=true，备份保存在 work/research。默认主字段见 SKILL 示例，另有 main_result、protocol、search_log、evidence_matrix、screening、coverage、dependence、discordance、limits、status。标准别名如 plan、matrix、findings、log 自动匹配。用 fields 映射 `@/字段` 或嵌入原题所需文本、数组和对象，脚本保留 case_id；自订字段须检查语义。脚本支持常见字段表和基础类型约束，复杂 schema、额外文件和字数须另验。输出只允许给定字段时，不遗漏日志、强度和限制，将关键信息置于允许的嵌套字段。脚本失败时先看 errors，修正源数据绑定或摘录后重建。verify 重新读取原件、重算检索和数值、比较写出结果。手动定制超出脚本结构的交付需另行独立回读。
