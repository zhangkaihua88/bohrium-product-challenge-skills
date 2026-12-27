# 文献怎么用

申报范围为多孔材料气体吸附与孔结构表征。读者可从 [摘录索引](../public/materials/sources.json) 的 source_id 查到作者、文献标识、URL、实际阅读范围、摘录位置与许可说明。只据离线片段整理，未将网络检索计作本次执行。题面参考输入未附带材料，本文使用作者另行准备并[冻结](../public/manifest.json)的材料。自拟旧表与便笺仅供练习审校。

### 以孔容为例

[维护表](../records/C03/terms.json)中的 L30 是孔容。沿 usage_pairs 的中、英文证据号在 [依据表](../records/C03/evidence.json) 查 CF 表 1 的平均孔容和 WOOD 摘要中指定尺寸段的孔体积。二者都能支持中心词 pore volume，却不能证明“平均值”和“总量”同义。S05804 给出质量基准与总内部空隙两个条件，表头的单位单独不能给出这两个条件。PAC §2 则把孔体积放在分子、颗粒或团聚体体积放在分母。因此 porosity 不能用作孔容的英文。

### 证据用途和权利

| 入口 | 查看位置 | 用法与限制 |
|---|---|---|
| [PAC](https://doi.org/10.1515/pac-2014-1117) | 2015 IUPAC 技术报告 §2，第 1054 页 | 按孔宽分级及体积比。保留近似语气。 |
| [SH](https://doi.org/10.12108/yxyqc.20220504) | 双语摘要、关键词、§3.2–3.3 | 使用情境及分档。样品横跨两档的范围不作新阈值。关键词只证明名称。 |
| [CLASS](https://doi.org/10.13225/j.cnki.jccs.Z022.1889) | 引言引用的历史分级 | 只在同分级下使用“中孔”。 |
| [CF](https://doi.org/10.11868/j.issn.1001-4381.2017.001400) | 双语表 1、单位栏、图 3(a) | 平均量、分布曲线、面积基准。ENTRY 为同一论文第二入口，未再读取。 |
| [WOOD](https://html.rhhz.net/linyekexue/html/20111021.htm) | 双语摘要与 §1.2.3 | 孔径段、温度、平衡量。没有将该实验的条件泛化。 |
| [SW](https://doi.org/10.7498/aps.71.20220765) | 双语摘要结果句 | 氮气吸附等温线的用法，峰形不是一般规律。 |
| [S05806](https://goldbook.iupac.org/terms/view/S05806/plain)、[P04760](https://goldbook.iupac.org/terms/view/P04760/plain)、[S05804](https://goldbook.iupac.org/terms/view/S05804/plain)、[A00161](https://goldbook.iupac.org/terms/view/A00161/plain) | IUPAC《化学术语汇编》第 5 版，在线 v5.0.0，2025，分别保留原定义的必要片段 | 单条词条按 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) 引用。原文短摘未改写。每项各有 DOI，来自同一汇编。A00161 限于现象，环状图形还需要 SH 的形成描述。 |
| [ISO](https://media.iupac.org/reports/2001/colloid_2001/manual_of_s_and_t/node21.html) | IUPAC 手册单组分等温线定义的三个短片段 | 同源合读，不将分开的片段冒充连续原句。ISO 是内部代号。 |
| [GA](https://doi.org/10.3969/j.issn.1003-9015.2018.00.007) | 表 1 题注及单位 | 孔隙率的双语用法，不外推材料数值。 |
| [NANO](https://doi.org/10.3390/molecules28062639) | Głowniak 等，Molecules 2023，§2 参数列举 (i)、(iii) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)，取两个原文短语说明 SSA 与 PSD。 |
| [POWDER](https://www.nist.gov/publications/comparison-particle-size-distribution-and-morphology-data-acquired-using-lab-based-and) | Whiting 等，NIST 摘要第一句 | 粉末粒径的 PSD，仅作缩写歧义的反证。 |
| [LI](https://doi.org/10.13225/j.cnki.jccs.2018.1374) | 准备时访问失败 | 只登记书目，不采证。 |

MIT 许可证适用于本项目原创程序和文档。第三方文献的必要短引保留原权利与出处，未打包原论文、图件或订阅资料。引文中的上标和 HTML 文本节点按初次摘录保存。来源 origin.basis 区分原页面或 PDF 指纹与摘录集指纹；以 manifest 中实际输入字节为复跑基准。写作搭配为编者示例，不是新增文献证据。

### 方法参考

参考 [liang-92 的语料定位](https://github.com/liang-92/bohrium-2026-12-academic-skills/blob/3a1582058c3fde7f66ef033f39cc665f36481c70/skills/12-bilingual-termbase/scripts/corpus.py)（MIT）、[promaty231 的字符与引文核对](https://github.com/promaty231/boer-4ca18f1d/blob/16f6e1ae3c3e2abb56a79519cca6007ed52da7f0/scripts/validate_terminology.py)（MIT）与 [tm2tb 的双语句对提取](https://github.com/luismond/tm2tb/blob/d368036f778a62d9a559a9211d21c85ebb68d75c/tm2tb/core/biterm_extractor.py)（GPL-3.0）。这里依赖公开位置、语境匹配和唯一可配性，未复制上述代码或引入词表。