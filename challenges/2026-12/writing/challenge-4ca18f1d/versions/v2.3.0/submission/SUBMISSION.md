# 好任务

“孔容（porosity）为 0.46 cm³/g。” 数字、量纲、英文中至少一处要回到原表确认。若原列是质量归一的孔体积，英文要改。若测的是体积分数，错的可能是中文和单位。仅凭这句话不能批量替换。

PoreLex 面向用气体物理吸附表征多孔材料的作者与编辑，可在断网条件下从短摘录建表、复核旧稿和接续修订。先打开 [离线术语库](glossary.html)，在“检查稿件”粘贴上面那句，点提示即可查看词义、原句和出处。系统不会改动稿件。要做筛选与批注，可用 [编辑用表](writing.csv)。[工作孔容](records/C03/pending.json) 留在表外，尚缺相同操作条件下的用例与定义。

输入限有权使用的带定位资料。自动判据覆盖本文列出的七个概念及孔隙率。不进行联网综述、全文提取或外部学术审定。旧稿、任务和请求由作者编写，学术依据取自真实文献。

# 好作品

[SKILL.md](SKILL.md) 提供单案入口。[输入说明](references/inputs.md) 说明如何换入新材料和修订上版。Python 3.9+，只需标准库。在作品根目录执行以下命令即可从冻结材料重建三案，核对交付件并运行反例。

```bash
python -B -X utf8 scripts/porelex.py batch --input public --out replay
python -B -X utf8 comparison/measure.py
python -B -X utf8 comparison/stress.py
```

- **先定用法。** [领域判据](scripts/concepts.py) 比对中英文原位置，检查图号、次序、样品范围与限定条件。用语来自材料。孔宽、物理量、分母和温度另找定义依据。同一摘要的两个词代表不同孔类时，不能直接拿样品区间替代分类阈值。
- **再核旧稿。** [整理程序](scripts/porelex.py) 逐项核对旧引文、定位和概念。L51 的原句可查，图号却错了一幅。L60 的来源和引文都对，定义针对色谱。对应修订见 [修改前后与请求处置](records/C03/changes.json)。每案保留自动生成的七件和原始快照，未人工修改原始成品。
- **让词表可接续。** 后续修订可以只提供变化的来源。按入口号替换后重查词条，缺依据者转回待补证表。正常复数可作别名，合并旧号仍可检索。误译连同旧版本号保存在相应概念下，即使下一次没有改词，仍可查到原纠正。若另有充分依据，原英文仍可用于其他概念。
- **边写边查。** [浏览器阅读页生成器](reader.py) 与命令行 check 共用稿件检查规则。提示附行列、原片段和当前证据。待补证项不可一键复制。生成另一版只需 `python reader.py replay/C03 another.html`。

# 好效果

沿用作者 [已公开的固定输入](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/b8c79780b47413e57df39427817593d51ddf9485/challenges/2026-12/writing/challenge-4ca18f1d/versions/v2.2.0/submission/public)，[本地清单](public/manifest.json) 和其中十份材料逐字节沿用。以下是三次独立业务的结果，词条有重叠，不能相加作词库规模。各案限 32 段已读摘录，15 个入口对应 14 个作品标识。

| 任务输入 | 结果 | 收录 / 待补 | 可从词条双向回查的证据 | 关键判断 |
|---|---|---|---|---|
| [C01 审校](public/cases/C01/input.json) | [逐行审校](records/C01/summary.md) | 6 / 1 | 31 | 分清术语限值与样品范围，修订几何量、分母和错误旧译。 |
| [C02 从主题建表](public/cases/C02/input.json) | [新表](records/C02/summary.md) | 6 / 0 | 31 | 未提供旧表。收录六个词义，分别回查同位置中英用法与定义。 |
| [C03 维护](public/cases/C03/input.json) | [作者用表](records/C03/summary.md) | 7 / 1 | 35 | 六项请求均有答复。区分吸附滞后现象与回滞环图形，保留后者缺少独立标准定义的说明。 |

## 同条件实测

同一模型 newapi/deepseek-v4.1-flash#high、同案输入、工具和每案 20 分钟、40 步预算，各做一次。加载组在时限内交齐 3 案，基础组交齐 2 案，另有 1 案只交原始审校稿。加载组 C03 的工具调用次数更多。基础组三次均触及进程时限，所以只比较当时已落盘的实物，不计算提速比。

按完整 evidence_ids 回查，C02 两组的六个词均可回到双语用法和定义。C03 两组均答复六项请求，七个词的定义依据都可回查。直接从词条调取同位置的中英用例，基础组可取 6 个词，加载组可取 7 个。基础组仍可经变更记录找到“孔容”的英文表题。另按 support_type=bilingual_mapping 单列筛选做编辑导出时，C02 基础组有五个词把中英原句分入不同角色，加载组六个词都能一次取出双语对。此差异涉及导出方式，基础组的文字释义同样有据。

[复算方法和逐案判断](comparison/README.md) 说明模型、预算、耗时边界以及难以机械判断的地方。[可核算的摘要](comparison/paired.json) 只保留非敏感结果、标识与指纹。自动检查只证明给定材料和产物的关联能复现。上面的收录状态均为整理者判断。

## 可复验的边界

断开同一条定义中的温度限制后，程序会拒绝用同文另一处天平校准温度补齐气体吸附等温线。撤回比表面积定义的引用权限后，现有条目转待补，旧引文不再出现在本轮结果。空增量不会恢复它，重新给出允许使用的卡片后才会沿用原编号复收。脚本检查还覆盖错位的分图、调换顺序、改写引文和正常相对变化。

稿件检查只覆盖部分相邻的名称、单位和分类表述。否定句、非常规量纲、跨行引用和复杂指代仍可能误判。来源授权须由提供者逐一确认。材料由编写判据的作者选定，未作独立专家盲评。

## 资料来源与适用范围

[来源索引](public/materials/sources.json)记录文献标识、实际阅读范围、定位、原句及许可说明。以下是本作品的取材边界。程序运行仅使用本案指定的离线材料。引用的只是必要短片段，未附论文原件和图表。

### 两个容易用错的概念

**孔容。** [USGS 报告](https://pubs.usgs.gov/wri/1984/4369/report.pdf#page=34)第 19 页首段把空隙所占体积称为 pore volume。这里仅取一般体积含义，未采纳该报告的地下水模型。气体吸附论文的平均孔容、指定孔径段孔体积还各有限定。[IUPAC 的 S05804](https://goldbook.iupac.org/terms/view/S05804/plain) 为 specific pore volume 给出“总内部空隙”和“每单位质量”两个条件。比孔容为编者拟译。仅见 cm³/g 不能反推它必为总量。孔隙率 porosity 还需除以相应总体积，量纲也不同。

**吸附等温线。** [IUPAC 手册](https://media.iupac.org/reports/2001/colloid_2001/manual_of_s_and_t/node21.html)的单组分气体定义分存三个片段，保留单一吸附质、给定量固体的吸附量与平衡压力、恒温三个限定。ISO 只是本地简称。[AT06934](https://goldbook.iupac.org/terms/view/AT06934) 为色谱中的同名词，固定相与流动相对应的是另一种情境。C01 与 C03 的 L60 旧引文能回到真实词条，但不能直接证明此处的气体关系。因此只在旧稿检查和出处表保留该引文，不把它列为新定义的依据。

### 用例和分级依据

| 入口 | 阅读位置和取舍 |
|---|---|
| [PAC](https://doi.org/10.1515/pac-2014-1117) | 2015 年 IUPAC 技术报告第 1054 页 §2，孔宽分类与体积分数口径。保留约数，勿用样品范围替换阈值。 |
| [SH](https://doi.org/10.12108/yxyqc.20220504) | 摘要Ⅱ类样品与关键词第三项用于中英名称。§3.2 描述曲线分离、§3.3 给出实际分档。 |
| [CLASS](https://doi.org/10.13225/j.cnki.jccs.Z022.1889) | 引言回顾的 1972 年分类。“中孔”仅在相同分档下作为别名。 |
| [CF](https://doi.org/10.11868/j.issn.1001-4381.2017.001400) | 表 1 双语表题、单位与图 3(a) 双语图题。ENTRY 是另一个未读入口，不再计数。 |
| [WOOD](https://html.rhhz.net/linyekexue/html/20111021.htm) | 摘要中的 4–7 nm 孔体积及 §1.2.3 的温度和平衡量。测量温度不代替概念定义。 |
| [SW](https://doi.org/10.7498/aps.71.20220765) | 双语摘要中的氮气等温线。峰形只描述该体系。 |
| [LI](https://doi.org/10.13225/j.cnki.jccs.2018.1374) | 首次准备时入口访问失败，只留书目，不采证。 |

### 定义与材料权利

[IUPAC Gold Book](https://goldbook.iupac.org/) 第 5 版，在线 v5.0.0（2025）。各词条的原定义必要片段按 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) 保留署名、DOI、原文与适用领域。除上面两条外，还使用 [S05806 比表面积](https://goldbook.iupac.org/terms/view/S05806/plain)、[P04760 孔径分布](https://goldbook.iupac.org/terms/view/P04760/plain) 和 [A00161 吸附滞后](https://goldbook.iupac.org/terms/view/A00161/plain)。滞后是现象，回滞环的图形含义由 SH 的描述整理。不同词条不是不同独立实验。

Voss（1984），美国地质调查局 [Water-Resources Investigations Report 84-4369](https://doi.org/10.3133/wri844369)，纸页 19，PDF 第 34 页。WRI-1 按原句合并空格与换行。其他来源的网页文本保留准备时的上标顺序和节点空格。origin.basis 区分原页面或文件与所引文字的指纹。索引中的短摘属于各原权利人，项目 MIT 许可仅覆盖本项目原创部分。旧表和错误的旧定位是作者自拟审校练习。

### 开源方法参考

参考 [liang-92 的语料回查](https://github.com/liang-92/bohrium-2026-12-academic-skills/blob/3a1582058c3fde7f66ef033f39cc665f36481c70/skills/12-bilingual-termbase/scripts/corpus.py)（MIT）、[promaty231 的位置和字形核验](https://github.com/promaty231/boer-4ca18f1d/blob/16f6e1ae3c3e2abb56a79519cca6007ed52da7f0/scripts/validate_terminology.py)（MIT）与 [tm2tb 的双语句对处理](https://github.com/luismond/tm2tb/blob/d368036f778a62d9a559a9211d21c85ebb68d75c/tm2tb/core/biterm_extractor.py)（GPL-3.0）。另参照 [Weblate 术语表](https://github.com/WeblateOrg/weblate/blob/main/docs/user/glossary.rst) 区分变体与误译的做法（[GPL-3.0-or-later](https://github.com/WeblateOrg/weblate#license)）。本作品将误译限制在原词义，并用量纲提示回查。未复制上述项目的代码、案例或结果。
