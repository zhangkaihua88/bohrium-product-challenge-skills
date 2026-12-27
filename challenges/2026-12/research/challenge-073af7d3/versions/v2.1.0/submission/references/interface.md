# 接口 2.1.0

## 从取材到交付

已读原件的短材料可以直接用 finish --fill，首次自动完成 prepare。填写 include（ID 到已核实主题的映射）和 duplicates（副本 ID 到保留 ID），不从关键词自动推断纳入。仅一段短于 200 字符的 text、abstract、excerpt、body、content、summary、source_text、snippet、description 或纯文本片段可自动回填原句。多段、长文、PDF 仍要用 rows 填 quote 和 fact。未分配记录保留待审。使用简写默认精简主结果，仍保留原契约字段；compact=false 可以展开全部统计。完整分析及定位保存在 frontier-audit.json。

首次读取案例中的 windows 自动定范围，basis 认单日期键。coverage.start/end 接受 ISO 日期或完整年份，coverage.incomplete_years 为额外的不完整年列表。按收录边界识别可比较年份，不会依据最后一篇的年份猜测截止日。分组自动寻找重复出现的 archive、database、source_group、channel，按记录或链接来源读取。stratum 指定要使用的原始列名，设为 null 关闭。focus 只控制主结论呈现的规范主题。

prepare 后先看 reading.json 与原件。read 每条最多给前三个片段，每段最多 200 字符，编号从 1 开始。quote 可用该整数或原文连续短句，也可用 `{"at":"case.json#/sources/2/abstract","quote":"实际原句"}` 限定位置。片段只负责定位，证据不足时另取原文。清点指纹变化要用新工作目录重新注释。finish 等价于 build 后立即从磁盘重算 verify，独立 verify 可复查成品。保留已核稿时用上一份有效 fill 加上修正，重传 pending-draft.json 前核对其内容。

输入中的 records 与 sources 可分表。后者可按 ID 索引，或置于 sources.json、sources.jsonl、sources.csv 等独立表。定位中的 `#/` 后是 JSON Pointer，数组从 0 起，转义斜杠为 ~1、波浪号为 ~0。CSV/TSV 按解析后的数据行，JSONL 按非空记录，均从 0 起。表关联只补元数据，引用仍回到实际字段。除引文重匹配，还从该路径逐条取值检查 span 和行区间。多源同 ID 不擅选，检查 source_ambiguity。date_warnings 保存歧义日期，冲突不自动定年。若保留版需引用已确认重复记录的日期，写 `"date_from":{"preprint":"初稿ID"}` 和 date_note，初稿须填 decision=duplicate、of=保留版ID。只取初稿原始的对应日期，保留 date_locators。不会借用另一个日期类型。

## 键与限制

简写（compact=true）会在 gaps 未填 scope 时按实际候选、去重和纳入数量生成批次范围。若空白适用另一个子集，明写该子集和检索限制。候选条数只包含实际解析到的记录，不能视为数据库总量。全量标注方式需自行填 scope。

作者的可复核解释和统计分开填写。使用 include 时允许省略 changes，自动记录编码、核对与复算。保留副本判据、手动补年和具体改动时自行填 changes。若有外部提案，proposal 说明对照、指标、判据、工作量、停止条件和替代方案。附加字段用 fields 映射，比如 `{"fields":{"main_result":{"answer":"@/synthesis","trend":"@/balance","years":"@/annual"},"evidence":"@/evidence_matrix"}}`。

量化比较项在 rows 写 `"contrast":{"setting":"对象|时长|对照|终点","method":"路线","unit":"单位","delta":-1.5}`，同条件才统一 setting，方法名称单列。空白可加 `"criteria":["实测","满足时长"],"checks":{"文献甲":"++","文献乙":"-?"}`，各非重复项依次编码满足 +、不符 -、未知 ?。按范围查排除记录、未定年和负结果。若实际断言无匹配项，设 assert_absence=true 可把反例转待核。

proposal.resource_limits 用统一单位逐项填预算上限和开销。每个资源与单位组合只填一条，items 为 [项目名, 数量, 单位消耗] 数组的列表。resource_check 按十进制回算开销与余额，超出则待核。未知开销要单列并说明依赖条件，不按零处理。只核查已填入的算术，不判定实验充分性、并行假设或看不见的成本。多个互斥备选分开测算。

依赖 Python 3.9+ 标准库。脚本目录整体保留，入口 frontier.py；material.py 取材，trends.py 统计，contract.py 做基础校验。PDF 另需系统 pdftotext。准备过程列出目录内文件、指纹、候选表和输出字段，支持 JSON 内嵌记录、独立 JSON、JSONL、CSV、TSV 或纯文件。表名评分仅用于提议候选。实际来源散在多表时以逐条记录表为主，按 source_id 补齐来源；必要时先在 work 的独立 input 副本建 records 索引，明确原文件、字段路径、ID 和改动，复制原 contract，保留原件。单一研究的多条证据放同一行的 quote 数组与自定义比较列。

- 路径相对 input。内嵌材料保留默认 file，例如 case.json#/records/0，定位落在该行的具体字符串字段。外部材料用实际相对路径。句子仅归一 Unicode NFC 和空白，区分大小写，不能拼接。可用 {"quote":"一段连续原文","page":2} 指定 PDF 物理页，或 field 指定内嵌字段。定位 L 起算 1，span 是该页或字段归一化字符区间，左闭右开。重复句要加上下文。保留原文含义的人工核验。无文字层时按可用资源另做渲染、OCR 和页图核对，单列视觉证据和置信度。读不到时不要用题名充当正文。材料错误与无关附件在 file_notes 按文件说明。
- 关键词扫描支持多次 queries，例如 [[["phase","相位"],["humidity","湿态"]],[["counterexample"]]]。逐行扫描正文，组间 AND，组内 OR，按不分大小写的连续子串返回 hits 与 unavailable。hits 只做检索线索，不决定纳排。题面另准外检时记录实际数据库、日期、完整检索式、限制、页数、返回数和去重流向，保留无法取得的记录。计划检索另列。
- rows 允许附加 comparison、risk、version_note、strength 等任意比较字段。basis 可选 online、print、preprint、reported 或自定义 dates 键。只接受确定年份或年开头的明确日期。严格单口径只放一个键。强标识冲突须人工核原件。aliases 直接映射原词到规范词，不链式推断。歧义词按语境先拆名。范围必须覆盖预定时间；短窗、无年或空集保留部分结果。
- build 写出 frontier-audit.json 保存完整分析和 result.json 保存契约视图。fields 中 @/ 指向完整分析，支持 @/stages/0/ids 这样的取值路径。自定义统计视图填写 projection_note 说明转换，复查统计不变。通用校验仅覆盖常见字段表、required、类型、嵌套对象、数组及枚举。遇到复杂 schema 或任务原生表格，在 fields 中显式填充、按原规范独立验收。核查 case_id、所有字段的实际内容、引用和附件存在性。
- verify 从原件和 draft 重算，回读两个磁盘文件。0 表示内部一致，仍需语义检查；2 表示部分、待审或不一致，1 表示输入或执行失败。错误引文不进入已核实 evidence。已有完整结果时，降级草稿改存 work/frontier/pending.json，不轻易覆盖。每案单独目录，不跨案复用草稿。海量材料先按统一规则分批清点，合并去重后再汇总，披露遗漏。单文件超过 100 MB 或 PDF 转换超过 35 秒会记录失败。

- 默认只选一种可用日期，运行前须确认口径。题目明确允许混合日期时用 basis_note 说明回退规则。未知 ID、同题异 DOI 未解释版本、未取得任何引文的纳入行会被标为待核，不能擅自加入总量。首次选错表用 fresh.json 重建草稿。修复时重新传入正确的 rows。降级的修改见 pending-draft.json。influential 列出单篇删除会改变方向的记录，after 为 -1、0、1 或 null。主张定位在 claim_links，脚本只能提示少数显式样本量矛盾和过强断言，最终仍按原文逐句核实。
