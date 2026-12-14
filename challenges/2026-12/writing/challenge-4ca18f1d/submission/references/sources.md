# 资料来源与适用口径

[申报任务清单](../public/manifest.json) 在首次离线建表前固定。[摘录索引](../public/materials/sources.json) 是唯一文献输入。准备阶段由整理者选取公开短摘录、标记相邻的中英文位置。程序只读取冻结材料。源站可能更新，原文版权归各自权利人。未打包全文、图件或外部词库。

## 查一条译名

例如在 C03 的 [词表](../records/C03/terms.json) 查 L30，按 evidence_ids 找 [证据](../records/C03/evidence.json) 并对照 source_id 和 excerpt_id。CF 表1以“平均”修饰孔容，WOOD 两种语言都在描述 4–7 nm 区间。两组用例支持中心词。S05804 另给单位质量基准的总内部空隙体积定义。不能用这个英文定义声称作者给过对应中文译名。

| 标识 | 核读范围 | 支持内容与限制 |
|---|---|---|
| [PAC](https://doi.org/10.1515/pac-2014-1117) | [报告第 1054 页](https://www.3pinstruments.com/wp-content/uploads/2017/04/2015-IUPAC-Technical-Report.pdf#page=4) §2 | 微孔和介孔按孔宽分类。保留近似边界。 |
| [SH](https://html.rhhz.net/YXYQC/html/1662430552486-1326850764.htm) | 双语摘要、关键词、§3.2 和 §3.3 | 样品所跨范围不能当分类限值。关键词只支持用法，另有成环描述。 |
| [CLASS](https://www.mtxb.com.cn/fileMTXB/journal/article/mtxb/html/2023/1/465717.html) | 引言，1972 年口径 | “中孔”只在本文所引同尺度分档下作别名。 |
| [CF](https://html.rhhz.net/CLGC/html/20181108.htm) | 双语表 1、图 3(a) | 比表面积、平均孔容及孔径分布。ENTRY 与此文 DOI 相同，未再计证。 |
| [WOOD](https://html.rhhz.net/linyekexue/html/20111021.htm) | 双语摘要与 §1.2.3 | 分段孔体积、测量温度及平衡量。书目以期刊卷期、页码和永久路径定位。 |
| [SW](https://wulixb.iphy.ac.cn/article/doi/10.7498/aps.71.20220765) | 双语摘要 | 氮气吸附等温线的名称，个别模拟体系的峰形不定义整类曲线。 |
| [S05806](https://goldbook.iupac.org/terms/view/S05806)、[P04760](https://goldbook.iupac.org/terms/view/P04760)、[S05804](https://goldbook.iupac.org/terms/view/S05804)、[A00161](https://goldbook.iupac.org/terms/view/A00161) | IUPAC Gold Book 第 5 版四个独立词条的定义片段 | 各有 DOI，来源同属一个汇编。按作品标识计数不代表四项独立研究。 |
| [ISO](https://media.iupac.org/reports/2001/colloid_2001/manual_of_s_and_t/node21.html) | IUPAC 手册，单组分等温线定义 | ISO 是本地摘录代号。三段合读，分别回查，不拼接冒充连续引文。 |
| [LI](https://doi.org/10.13225/j.cnki.jccs.2018.1374) | 原文入口加载验证页 | 没有用搜索摘要代替正文。 |

定义是对短摘录的归纳。单位换写、不要混用半径、避免按环形唯一判定孔形等是编者给作者的写作提醒。证据的 quote 字段只保留摘录。HTML 提取时文本节点间补空格，表头的上标按文本顺序保存。期刊 HTML 和报告的指纹指准备阶段下载副本，词典和手册指纹只对应所选摘录串，见 origin.basis。

## 方法参考

程序独立编写，没有复制其他参赛包的代码、术语表或运行输出。参考 [liang-92 的原文回查](https://github.com/liang-92/bohrium-2026-12-academic-skills/blob/3a1582058c3fde7f66ef033f39cc665f36481c70/skills/12-bilingual-termbase/scripts/corpus.py#L285)（MIT）、[Termate 的概念标识](https://github.com/DeNederlandscheBank/termate/blob/cf909d5fe3950ede59a037481c83cdfbde779be8/termate/convert2lemon.py#L338)（MIT/X）和 [Terminator 的术语结构](https://github.com/translate/terminator/blob/206f57fadfa3b207e367206c655d46be7b0d2c14/docs/tbx_conformance.rst)（GPL v3）。本作品按精确坐标复核短引文，同时保留旧 ID、证据类型和语境。公共说明和输入结构来自 [写作 25 题面](https://play.bohrium.com/challenge/challenge-4ca18f1d/guide) 的 ARMI:2612.000035v8。
