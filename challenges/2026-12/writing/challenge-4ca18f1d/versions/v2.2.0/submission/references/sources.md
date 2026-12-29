# 用词和出处

[来源索引](../public/materials/sources.json)记录文献标识、实际阅读范围、定位、原句及许可说明。以下是本作品的取材边界。程序运行仅使用本案指定的离线材料。引用的只是必要短片段，未附论文原件和图表。

## 两个容易用错的概念

**孔容。** [USGS 报告](https://pubs.usgs.gov/wri/1984/4369/report.pdf#page=34)第 19 页首段把空隙所占体积称为 pore volume。这里仅取一般体积含义，未采纳该报告的地下水模型。气体吸附论文的平均孔容、指定孔径段孔体积还各有限定。[IUPAC 的 S05804](https://goldbook.iupac.org/terms/view/S05804/plain) 为 specific pore volume 给出“总内部空隙”和“每单位质量”两个条件。比孔容为编者拟译。仅见 cm³/g 不能反推它必为总量。孔隙率 porosity 还需除以相应总体积，量纲也不同。

**吸附等温线。** [IUPAC 手册](https://media.iupac.org/reports/2001/colloid_2001/manual_of_s_and_t/node21.html)的单组分气体定义分存三个片段，保留单一吸附质、给定量固体的吸附量与平衡压力、恒温三个限定。ISO 只是本地简称。[AT06934](https://goldbook.iupac.org/terms/view/AT06934) 为色谱中的同名词，固定相与流动相对应的是另一种情境。C01 与 C03 的 L60 旧引文能回到真实词条，但不能直接证明此处的气体关系。因此只在旧稿检查和出处表保留该引文，不把它列为新定义的依据。

## 哪些材料支持名称

| 入口 | 阅读位置和取舍 |
|---|---|
| [PAC](https://doi.org/10.1515/pac-2014-1117) | 2015 年 IUPAC 技术报告第 1054 页 §2，孔宽分类与体积分数口径。保留约数，勿用样品范围替换阈值。 |
| [SH](https://doi.org/10.12108/yxyqc.20220504) | 摘要Ⅱ类样品与关键词第三项用于中英名称。§3.2 描述曲线分离、§3.3 给出实际分档。 |
| [CLASS](https://doi.org/10.13225/j.cnki.jccs.Z022.1889) | 引言回顾的 1972 年分类。“中孔”仅在相同分档下作为别名。 |
| [CF](https://doi.org/10.11868/j.issn.1001-4381.2017.001400) | 表 1 双语表题、单位与图 3(a) 双语图题。ENTRY 是另一个未读入口，不再计数。 |
| [WOOD](https://html.rhhz.net/linyekexue/html/20111021.htm) | 摘要中的 4–7 nm 孔体积及 §1.2.3 的温度和平衡量。测量温度不代替概念定义。 |
| [SW](https://doi.org/10.7498/aps.71.20220765) | 双语摘要中的氮气等温线。峰形只描述该体系。 |
| [LI](https://doi.org/10.13225/j.cnki.jccs.2018.1374) | 首次准备时入口访问失败，只留书目，不采证。 |

## 定义与材料权利

[IUPAC Gold Book](https://goldbook.iupac.org/) 第 5 版，在线 v5.0.0（2025）。各词条的原定义必要片段按 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) 保留署名、DOI、原文与适用领域。除上面两条外，还使用 [S05806 比表面积](https://goldbook.iupac.org/terms/view/S05806/plain)、[P04760 孔径分布](https://goldbook.iupac.org/terms/view/P04760/plain) 和 [A00161 吸附滞后](https://goldbook.iupac.org/terms/view/A00161/plain)。滞后是现象，回滞环的图形含义由 SH 的描述整理。不同词条不是不同独立实验。

Voss（1984），美国地质调查局 [Water-Resources Investigations Report 84-4369](https://doi.org/10.3133/wri844369)，纸页 19，PDF 第 34 页。WRI-1 按原句合并空格与换行。其他来源的网页文本保留准备时的上标顺序和节点空格。origin.basis 区分原页面或文件与所引文字的指纹。索引中的短摘属于各原权利人，项目 MIT 许可仅覆盖本项目原创部分。旧表和错误的旧定位是作者自拟审校练习。

## 方法参考

参考 [liang-92 的语料回查](https://github.com/liang-92/bohrium-2026-12-academic-skills/blob/3a1582058c3fde7f66ef033f39cc665f36481c70/skills/12-bilingual-termbase/scripts/corpus.py)（MIT）、[promaty231 的位置和字形核验](https://github.com/promaty231/boer-4ca18f1d/blob/16f6e1ae3c3e2abb56a79519cca6007ed52da7f0/scripts/validate_terminology.py)（MIT）与 [tm2tb 的双语句对处理](https://github.com/luismond/tm2tb/blob/d368036f778a62d9a559a9211d21c85ebb68d75c/tm2tb/core/biterm_extractor.py)（GPL-3.0）。没有复制这些项目的代码、案例或结果。