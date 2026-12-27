# C03 · 多孔材料的气体吸附与孔结构表征 · 0.10.0

目标 7 条，收录 **7** 条，待补证 **1** 条。16 个入口归并为 15 个作品标识，其中 14 个实际用于证据。

## 写作用表

| ID | 中文与英文 | 含义 | 使用边界 |
|---|---|---|---|
| L10 | 微孔 · micropore | 在气体物理吸附分类中，孔宽不超过约 2 nm 的孔。 | 比较孔宽，不把半径代入。2 nm 附近按作者的分箱约定报告，严格 <2 nm 的口径要另标，不能将同一孔在两档重复计数。 |
| L20 | 介孔 · mesopore | 在物理吸附分类中，孔宽约在 2 至 50 nm 之间的孔。 | 2 nm 和 50 nm 是约定分界。确认几何和端点口径，孔宽不能一概替换成半径。仅在相同分级下使用“中孔”。 |
| L30 | 孔容 · pore volume | 所考察孔隙占有的体积。仅在指每单位质量吸附剂的总内部空隙体积时，才对应此处的 specific pore volume（比孔容，整理性译名），可用 cm³/g 表示。 | 写明孔径段与归一基准。孔隙率 porosity 是体积分数，无量纲。平均孔容、分段孔容和总孔容分别报告，仅凭单位不能判定是哪一种。 |
| L40 | 比表面积 · specific surface area | 固体表面积与其质量之比，常用 m²/g 表示。 | 需交代测量或模型口径。BET 比表面积是指定方法的结果，不能把 BET 当作该物理量的通用同义词，也不能用总面积替代。 本批 SSA 用作缩写，首次出现先写全称。 |
| L50 | 孔径分布 · pore size distribution | 按孔径描述孔体积或孔面积在不同尺寸区间的分布。 | 写明分布按孔体积还是孔面积加权，勿用单一平均孔径代替。 PSD 还可指粒径分布（particle size distribution），混用时写全称。 |
| L60 | 吸附等温线 · adsorption isotherm | 固定温度下，对给定量的固体，单一气体的吸附量或相应超额量随平衡压力的关系。 | 注明气体、温度、压力与吸附量基准。与恒压改变温度的吸附等压线区分，个别体系的峰形不能推广。 |
| PL-27bdca3a4e55b4 | 吸附回滞环 · adsorption hysteresis loop | 同温吸附和脱附过程中，两支曲线在部分压力范围内不重合所形成的环状图形。 | 吸附滞后是现象，回滞环是图形。应交代分支、吸附质与温度，单凭环形不能唯一反推孔形或连通性。 |

## 可直接改写的搭配

以下为编者示例。原文、词义和限定条件分别由每行的用例与定义位置支持。

| 中文搭配 | 英文搭配 | 双语位置 | 定义依据 |
|---|---|---|---|
| 微孔的孔宽 | micropore width | SH · 中文摘要，Ⅱ类 / Abstract, Type Ⅱ | PAC · p. 1054, §2 (iii), PDF p.4 |
| 介孔的孔宽 | mesopore width | SH · 中文摘要，Ⅱ类 / Abstract, Type Ⅱ | PAC · p. 1054, §2 (ii), PDF p.4 |
| 平均孔容 | average pore volume | CF · 表1 中文表题 / Table 1, caption，WOOD · 摘要，4–7 nm 分段统计 / Abstract, 4–7 nm interval | S05804 · S05804, Definition, clause 1 |
| 用 BET 法计算的比表面积 | specific surface area calculated by the BET method | CF · 表1 中文表题 / Table 1, caption | S05806 · S05806, Definition, clause 1 |
| 孔径分布曲线 | pore size distribution curve | CF · 图3(a) 中文图题 / Fig. 3(a), caption | P04760 · P04760, Definition, clause 1，P04760 · P04760, Definition, clause 2 |
| 氮气吸附等温线 | nitrogen adsorption isotherm | SW · 中文摘要，结果句 / Abstract, peak statement | ISO · node21, Adsorption isotherm, subject，ISO · node21, Adsorption isotherm, equilibrium variable，ISO · node21, Adsorption isotherm, temperature constraint |
| 吸附回滞环的形状 | shape of the adsorption hysteresis loop | SH · 关键词，第3项 / Key words, 3 | SH · §3.2 首句，吸附与脱附曲线 |

## 缩写怎么用

- **SSA**　首次出现写全称。specific surface area（NANO · §2, parameters of porosity, item (i)）。
- **PSD**　有多种展开，混合语境写全称。pore size distribution（NANO · §2, parameters of porosity, item (iii)），particle size distribution（POWDER · NIST publication page, Abstract, opening noun phrase）。

**孔容**　主词是所列分段与平均用例的共同中心词。词典明确定义的是总内部空隙体积按质量归一，不能反推所有孔容均为总量。

**吸附回滞环**　图形的含义据作图描述整理。英文术语定义讲的是滞后现象，没有借它断言具体孔形。

## 待补证与修订

- N9 工作孔容 / working pore volume　没有可核实该术语定义和中英对应的材料，需补相同测量条件下的双语用例和定义。
- 修订　L10 micropore。原释义“半径不超过2 nm”。旧引文逐字匹配，另核概念。按孔宽分级。样品跨档范围不能当成单个孔类的阈值。
- 修订　L20 mesopores → L20 mesopore。原释义“2–50 nm，未写明量的类型”。旧引文逐字匹配，另核概念。用孔宽和两个分界值复核。中孔仅作同尺度别名。
- 修订　L30 porosity → L30 pore volume。原释义“孔空间体积，单位 cm³/g”。旧引文逐字匹配，另核概念。concept_mismatch · 旧英文为无量纲孔隙率，中文及体积单位支持孔容。区分平均孔容与分段孔容，质量基准只适用于比量。
- 修订　L40 specific surface area。原释义“组内记忆，尚待核查”。原条目未附证据。以质量作分母，区别于总面积。
- 修订　L50 pore size distribution。原释义“一条分布曲线”。旧引文逐字匹配，另核概念。核对分布所指的对象及加权量，区别于单一平均值。
- 合并　L51 pore size distributions → L50 pore size distribution。原释义“孔径的分布”。旧引文逐字匹配，另核概念。同一概念、同级别，归并单复数或已核别名。旧 ID 不再分配。
- 修订　L60 adsorption isotherm。原释义“吸附曲线”。旧引文逐字匹配，另核概念。局部曲线形状不作一般定义，另核恒温和平衡压力。
- 新增　∅ → PL-27bdca3a4e55b4 adsorption hysteresis loop。名称不界定图形。另核两支曲线分离的图形描述和吸脱附差异的现象定义。

## 请求回执

- Q1 done　L30　孔容 / pore volume
- Q2 done　合并去向 L51 → L50。孔径分布 · 写明分布按孔体积还是孔面积加权，勿用单一平均孔径代替。 PSD 还可指粒径分布（particle size distribution），混用时写全称。
- Q3 done　16 个入口对应 15 个作品标识。合并入口 CF / ENTRY。
- Q4 done　L10、L20　微孔 / micropore，介孔 / mesopore
- Q5 done　PL-27bdca3a4e55b4　吸附回滞环 / adsorption hysteresis loop
- Q6 done　未读入口和访问失败项均未采证。仅见摘要时只认上下文用法，不推断全文图表、数值或机制。ENTRY · unread · 仅登记 DOI，未另读此入口。 LI · access_failed · 准备阶段该入口跳转到验证页，未取到正文。未采用搜索片段。

## 回查原文

本轮读取 38 段摘录。按 terms.json 或 pending.json 内的 evidence_ids 到 evidence.json 取原句，再由 source_id、excerpt_id 定位 sources.json 中的书目和阅读范围。用例的 usage_pairs 分别给出中、英文证据号。

## 范围与未完成项

- 只检查离线摘录，归纳定义和边界是编者判断，收录不代表审定。
- 摘要、题注及关键词只证明用法。未见全文的结论和无定位的摘录不采信。
- ENTRY · unread · 仅登记 DOI，未另读此入口。
- LI · access_failed · 准备阶段该入口跳转到验证页，未取到正文。未采用搜索片段。
