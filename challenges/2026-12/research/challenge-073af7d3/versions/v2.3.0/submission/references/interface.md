# 接口 2.3.0

## 短摘要决策

短简报有明确的必填输出且只要求描述统计时，省略 change 可用实测工作 ID 和分期份额形成描述。它不推断原因。若问到趋势、演化或原因，请写 change，程序只能从部分明确用语和契约字段识别必填需求。完整行模式仍需独立的演化判断。核验结果见命令回显，审计数据见 output/frontier-audit.json 的 analysis。

读完原件即可直接 finish --fill。topics 为方法到记录 ID 数组的映射。copies 由副本指向保留项，缺强标识时请在 rows 给出 version_note。exclude 从记录 ID 指向理由。每条短正文按空行切成非空段，按文内顺序从 1 开始。只有唯一的文本栏或纯文本原件可简写选段，栏名可用 text、abstract、body、summary、excerpt、content、snippet、source_text。短正文的总长以 480 字符为自动填表上限，主结论每个选段 4 到 240 个字符。

support、counter、boundary 填 ID#段号字符串或其数组。仅限制适用范围的材料单列为 boundary，不能当作同条件反证。一段只能赋予一种角色。decision_evidence 给出角色、记录、段号、原文、行和字符范围。decision 写结论，next 写复核行动，change 和 gap 写有依据的判断并用 [ID] 标注证据。若同一工作中有多种条件，保留全文脉络，主结论只引匹配的一段。仅核查原文身份与位置，不能替代作者判断。

原文观察方向不一时，先核对是否实测同一条件下的不同组，有无明确组别、共同对照、样本量与精度。来自不同工作的正负观察不足以识别获益子组。若只有待检验的解释，把它写入 next，主句保留未知范围。简写中 support 与 counter 同时出现时，程序仅提示 decision 中部分含糊的子组断言，不判断科学含义。待核或磁盘不一致时 final_text 为空，按 review 修改后再交付。

limit 限定合成结论的 Unicode 字符总数。超长时缩短手写部分或使用下一节的逐行流程，以连续原句和实际位置为准，不能裁去否定词。修改过原料时应另建工作根。契约闭合时把必要证据放入允许字段。所需附件按原任务输出。完整流程可在 synthesis 使用 [ID#段号]「整段原句」触发精确段落核对，引用必须也在本记录证据中。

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
