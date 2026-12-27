# 使用与复验 · 2.2

## 一个最小工作例

Python 3.9+，程序与合成材料随包提供，普通文本无外部依赖。处理 PDF 的文字层时可选用 PATH 里的 Poppler pdftotext。示例在 Skill 根运行，使用空的 work 和 output。

```sh
python -B -X utf8 prepare.py example/input work output
python -B -X utf8 example/complete.py output/result.json
python -B -X utf8 prepare.py example/input work output --recount
```

[合成输入](example/input/case.json) 和 [如何就地写入判断](example/complete.py) 仅演示接口。结果节选 `{"records":3,"duplicates":1,"title_excluded":1,"included":1}`。S 在两个库的导出只算一次；样本内观测差 +1 N，但未报离散度，不能宣称稳定提升。实际任务请独立完成判断和正文，不用示例完成脚本。

## 范围、材料与检索

- 输入为 case.json、task.md 及授权附件。先看研究对象、测量、范围、冲突优先级与现场要求。快照已有协议就原样遵守，未给时先依据任务书拟定，不据研究结果放宽。记录谁裁决、日期、方案版本和实质更改及理由。工作目录的 input.json 仅证明登记材料和范围，不证明外部从未阅读原件。单人执行不要声称双人盲审。
- 需要指定路径时，在首次命令加 `--records 'catalog.json#/records' --sources 'texts.json#/by_id'` 或为内嵌数组用 /records、/sources。相对输入根目录，# 后为 JSON Pointer，数组从 0 计数。支持 JSON、CSV、TSV、JSONL。按编号字典也可作来源表。多表、重号、漏收来源、错配版本须查原件。若初稿没有选中正确的表，另用干净工作目录重试或直接按原数据写作。
- 手动指定词组可预先在工作目录放 layout.json。例如 `{"fields":["title","abstract"],"terms":{"材料":["纤维箔","fiber foil"],"加工":["冷压","cold pressing"]}}`。也可指定可辨的 rid、sid、fk、db 列名或 join 关联。程序对目标字段做字面检索，NFKC、小写、空白归一，同概念 OR、不同概念 AND，写出分库命中和未命中记录。缺字段时看 field_coverage。未给词组的 * 表示枚举快照，不能冒充专题检索。补检另记日期、检索式、字段、术语来源与增量，不覆盖原历史。不能把快照当作全库；权限或网络受限要明确影响。
- 初稿是供复核的建议。题名综述、年份范围、同源匹配均可能误判。保留的引文只是一至两个原文窗口，长文要查上下文、原始图表、单位、版本和物理页；OCR 需核原页。字符范围为解码后零基半开区间。题录与摘要、节选和全文不可混称。缺全文时按协议决定待取或可否以摘要代理，不臆造全文判定。原文件标签和真实内容矛盾时以实际材料为准。

## 完成和检查

案例原有字段、类型、枚举和路径优先。预填字段中 title_screen 用 advance、duplicate、exclude，初筛已处理者 full_screen 用 not_reached，同研究补充报告用 companion。保留弥补主报告缺失的信息以及更正依据。用原始行键串起论断、效应、质量和原件。能解释结果的原文须来自相应研究。原文指针可自定，修改原生结构后自行复算；--recount 适用于生成的原始矩阵格式。此选项核实未修改的原件、逐字位置与研究身份线索，不会生成科学结论，也不替代全面的语义审读。研究级质量根据设计适配，实验看独立重复与共同干预，观察资料看混杂，算法比较看基准、数据泄漏和外推。评级使用有保障、存疑、严重风险，并写明判断依据及结论怎样受限。

核算记录数 = 重复导出 + 题录排除 + 送复筛。送复筛 = 全文未获 + 待判 + 全文排除 + 同研究附属报告 + 纳入。不同终点可能来自同一试验，不能重复算样本。若同数据来源仅部分重叠，明确不确定性，分别给独立与重叠假设下的结论，不强行归并。零纳入也报告逐条去向与补证缺口。若原契约要求分离 screening、evidence、quality 和 synthesis，请分开放，原始短引只在一处保留，其余按键引用。数据量大时按原 ID 分批完成。不要把未读批次当排除。

需要恢复已有方案文件的研究者仍可使用兼容入口 review.py。将 example/plan.json 与 example/picks.json 复制到另一空工作目录 old-work，依次执行 `python -B -X utf8 review.py lock example/input old-work` 和 `python -B -X utf8 review.py build example/input old-work old-out`。主入口与兼容入口共用材料处理和契约检测。
