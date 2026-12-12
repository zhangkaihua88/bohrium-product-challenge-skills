# 接口 1.0.0

依赖 Python 3.9+ 标准库。脚本目录整体保留，入口 frontier.py；material.py 取材，trends.py 统计，contract.py 做基础校验。PDF 另需系统 pdftotext。准备过程列出目录内文件、指纹、候选表和输出字段，支持 JSON 内嵌记录、独立 JSON、JSONL、CSV、TSV 或纯文件。表名评分仅用于提议候选。实际来源散在多表时以逐条记录表为主，按 source_id 补齐来源；必要时先在 work 的独立 input 副本建 records 索引，明确原文件、字段路径、ID 和改动，复制原 contract，保留原件。单一研究的多条证据放同一行的 quote 数组与自定义比较列。

- 路径相对 input。内嵌材料保留默认 file，例如 case.json#/records/0，定位落在该行的具体字符串字段。外部材料用实际相对路径。句子仅归一 Unicode NFC 和空白，区分大小写，不能拼接。可用 {"quote":"一段连续原文","page":2} 指定 PDF 物理页，或 field 指定内嵌字段。定位 L 起算 1，span 是该页或字段归一化字符区间，左闭右开。重复句要加上下文。保留原文含义的人工核验。无文字层时按可用资源另做渲染、OCR 和页图核对，单列视觉证据和置信度。读不到时不要用题名充当正文。材料错误与无关附件在 file_notes 按文件说明。
- 关键词扫描支持多次 queries，例如 [[["phase","相位"],["humidity","湿态"]],[["counterexample"]]]。逐行扫描正文，组间 AND，组内 OR，按不分大小写的连续子串返回 hits 与 unavailable。hits 只做检索线索，不决定纳排。题面另准外检时记录实际数据库、日期、完整检索式、限制、页数、返回数和去重流向，保留无法取得的记录。计划检索另列。
- rows 允许附加 comparison、risk、version_note、strength 等任意比较字段。basis 可选 online、print、preprint、reported 或自定义 dates 键。只接受确定年份或年开头的明确日期。严格单口径只放一个键。强标识冲突须人工核原件。aliases 直接映射原词到规范词，不链式推断。歧义词按语境先拆名。范围必须覆盖预定时间；短窗、无年或空集保留部分结果。
- build 写出 frontier-audit.json 保存完整分析和 result.json 保存契约视图。fields 中 @/ 指向完整分析，支持 @/stages/0/ids 这样的取值路径。自定义统计视图填写 projection_note 说明转换，复查统计不变。通用校验仅覆盖常见字段表、required、类型、嵌套对象、数组及枚举。遇到复杂 schema 或任务原生表格，在 fields 中显式填充、按原规范独立验收。核查 case_id、所有字段的实际内容、引用和附件存在性。
- verify 从原件和 draft 重算，回读两个磁盘文件。0 表示内部一致，仍需语义检查；2 表示部分、待审或不一致，1 表示输入或执行失败。错误引文不进入已核实 evidence。已有完整结果时，降级草稿改存 work/frontier/pending.json，不轻易覆盖。每案单独目录，不跨案复用草稿。海量材料先按统一规则分批清点，合并去重后再汇总，披露遗漏。单文件超过 100 MB 或 PDF 转换超过 35 秒会记录失败。

- 默认只选一种可用日期，运行前须确认口径。题目明确允许混合日期时用 basis_note 说明回退规则。未知 ID、同题异 DOI 未解释版本、未取得任何引文的纳入行会被标为待核，不能擅自加入总量。首次选错表用 fresh.json 重建草稿。修复时重新传入正确的 rows。降级的修改见 pending-draft.json。influential 列出单篇删除会改变方向的记录，after 为 -1、0、1 或 null。主张定位在 claim_links，脚本只能提示少数显式样本量矛盾和过强断言，最终仍按原文逐句核实。
