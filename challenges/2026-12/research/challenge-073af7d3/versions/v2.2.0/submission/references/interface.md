# 接口 2.2.0

短摘要可直接 finish --fill，自动清点并回读。include 为 ID 到主测主题或数组，duplicates 为副本到保留 ID，exclude 为 ID 到排除理由。无强关联的副本需另写 rows.version_note。只有一段短于 200 字符的摘要、正文或纯文本可自动取句，信息不足时转待核。多段、长文或 PDF 仍需 rows 给出 decision、reason、quote 和纳入项的 fact、topics。完整行和简写可以并用。非标准口径优先依照案例任务书，通过 fields 映射输出。

用 comparisons 指定同一条件和目标单位后，从已核实引文中提取唯一带显式正负号的长度或时间差。支持 m、cm、mm、μm、nm 和 s、ms、μs、ns，也认常见微单位别名。按十进制换算，保留 measurement_source 原值和位置。多个数、方向不同、量纲不合或无法唯一提取时需要核原件。没有显式符号的对照可逐行填 contrast（setting、method、unit、数值 delta），相同设置内已知可换算量纲以首条单位展示。原句唯一有符号值与手填冲突时列为待核，不作方向证据。仅对已知线性单位处理，不适用于复合单位、相对百分比、温标换算或未说明的误差定义。独立核对相减顺序、原文舍入与系统偏差。其他指标以原文为准。

## 从取材到交付

prepare 后先看 reading.json 与原件。read 每条最多给前三个片段，每段最多 200 字符，编号从 1 开始。quote 可用该整数或原文连续短句，也可用 `{"at":"case.json#/sources/2/abstract","quote":"实际原句"}` 限定位置。片段只负责定位，证据不足时另取原文。清点指纹变化要用新工作目录重新注释。finish 等价于 build 后立即从磁盘重算 verify，独立 verify 可复查成品。保留已核稿时用上一份有效 fill 加上修正，重传 pending-draft.json 前核对其内容。

输入中的 records 与 sources 可分表。后者可按 ID 索引，或置于 sources.json、sources.jsonl、sources.csv 等独立表。定位中的 `#/` 后是 JSON Pointer，数组从 0 起，转义斜杠为 ~1、波浪号为 ~0。CSV/TSV 按解析后的数据行，JSONL 按非空记录，均从 0 起。表关联只补元数据，引用仍回到实际字段。除引文重匹配，还从该路径逐条取值检查 span 和行区间。多源同 ID 不擅选，检查 source_ambiguity。date_warnings 保存歧义日期，冲突不自动定年。若保留版需引用已确认重复记录的日期，写 `"date_from":{"preprint":"初稿ID"}` 和 date_note，初稿须填 decision=duplicate、of=保留版ID。只取初稿原始的对应日期，保留 date_locators。不会借用另一个日期类型。

## 键与限制

proposal.resource_limits 用统一单位逐项填预算上限和开销。每个资源与单位组合只填一条，items 为 [项目名, 数量, 单位消耗] 数组的列表。resource_check 按十进制回算开销与余额，超出则待核。未知开销要单列并说明依赖条件，不按零处理。只核查已填入的算术，不判定实验充分性、并行假设或看不见的成本。多个互斥备选分开测算。

依赖 Python 3.9+ 标准库。脚本目录整体保留，入口 frontier.py；material.py 取材，trends.py 统计，contract.py 做基础校验。PDF 另需系统 pdftotext。准备过程列出目录内文件、指纹、候选表和输出字段，支持 JSON 内嵌记录、独立 JSON、JSONL、CSV、TSV 或纯文件。表名评分仅用于提议候选。实际来源散在多表时以逐条记录表为主，按 source_id 补齐来源；必要时先在 work 的独立 input 副本建 records 索引，明确原文件、字段路径、ID 和改动，复制原 contract，保留原件。单一研究的多条证据放同一行的 quote 数组与自定义比较列。

- 路径相对 input。内嵌材料保留默认 file，例如 case.json#/records/0，定位落在该行的具体字符串字段。外部材料用实际相对路径。句子仅归一 Unicode NFC 和空白，区分大小写，不能拼接。可用 {"quote":"一段连续原文","page":2} 指定 PDF 物理页，或 field 指定内嵌字段。定位 L 起算 1，span 是该页或字段归一化字符区间，左闭右开。重复句要加上下文。保留原文含义的人工核验。无文字层时按可用资源另做渲染、OCR 和页图核对，单列视觉证据和置信度。读不到时不要用题名充当正文。材料错误与无关附件在 file_notes 按文件说明。
- 关键词扫描支持多次 queries，例如 [[["phase","相位"],["humidity","湿态"]],[["counterexample"]]]。逐行扫描正文，组间 AND，组内 OR，按不分大小写的连续子串返回 hits 与 unavailable。hits 只做检索线索，不决定纳排。题面另准外检时记录实际数据库、日期、完整检索式、限制、页数、返回数和去重流向，保留无法取得的记录。计划检索另列。
- rows 允许附加 comparison、risk、version_note、strength 等任意比较字段。basis 可选 online、print、preprint、reported 或自定义 dates 键。只接受确定年份或年开头的明确日期。严格单口径只放一个键。强标识冲突须人工核原件。aliases 直接映射原词到规范词，不链式推断。歧义词按语境先拆名。范围必须覆盖预定时间；短窗、无年或空集保留部分结果。
- build 写出 frontier-audit.json 保存完整分析和 result.json 保存契约视图。fields 中 @/ 指向完整分析，支持 @/stages/0/ids 这样的取值路径。自定义统计视图填写 projection_note 说明转换，复查统计不变。通用校验仅覆盖常见字段表、required、类型、嵌套对象、数组及枚举。遇到复杂 schema 或任务原生表格，在 fields 中显式填充、按原规范独立验收。核查 case_id、所有字段的实际内容、引用和附件存在性。
- verify 从原件和 draft 重算，回读两个磁盘文件。0 表示内部一致，仍需语义检查；2 表示部分、待审或不一致，1 表示输入或执行失败。错误引文不进入已核实 evidence。已有完整结果时，降级草稿改存 work/frontier/pending.json，不轻易覆盖。每案单独目录，不跨案复用草稿。海量材料先按统一规则分批清点，合并去重后再汇总，披露遗漏。单文件超过 100 MB 或 PDF 转换超过 35 秒会记录失败。

- 默认只选一种可用日期，运行前须确认口径。题目明确允许混合日期时用 basis_note 说明回退规则。未知 ID、同题异 DOI 未解释版本、未取得任何引文的纳入行会被标为待核，不能擅自加入总量。首次选错表用 fresh.json 重建草稿。修复时重新传入正确的 rows。降级的修改见 pending-draft.json。influential 列出单篇删除会改变方向的记录，after 为 -1、0、1 或 null。主张定位在 claim_links，脚本只能提示少数显式样本量矛盾和过强断言，最终仍按原文逐句核实。
