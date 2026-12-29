# 多孔材料的气体吸附与孔结构表征 · C03

词表 0.10.0。目标 7 条，收录 **7** 条，待补 **1** 条。阅读 32 段离线摘录，实际引用 12 个作品标识。

## 作者用表

按末列摘录号查 evidence.json 中的原文和位置。名称与定义分开列，便于核对译法和适用范围。

| 编号 | 中文 / 英文 | 简义 | 写作边界 | 用例 / 定义 |
| --- | --- | --- | --- | --- |
| L10 | 微孔 / micropore | 在气体物理吸附分类中，孔宽不超过约 2 nm 的孔。 | 比较孔宽，不把半径代入。2 nm 附近按作者的分箱约定报告，严格 <2 nm 的口径要另标，不能将同一孔在两档重复计数。 | SH-1、SH-2 / PAC-2 |
| L20 | 介孔 / mesopore | 在物理吸附分类中，孔宽约在 2 至 50 nm 之间的孔。 | 2 nm 和 50 nm 是约定分界。确认几何和端点口径，孔宽不能一概替换成半径。仅在相同分级下使用“中孔”。 | SH-1、SH-2 / PAC-1 |
| L30 | 孔容 / pore volume | 所考察孔隙占有的体积。仅在指每单位质量吸附剂的总内部空隙体积时，才对应此处的 specific pore volume（比孔容，整理性译名），可用 cm³/g 表示。 | 写明孔径段与归一基准。孔隙率 porosity 是体积分数，无量纲。平均孔容、分段孔容和总孔容分别报告，仅凭单位不能判定是哪一种。 | CF-1、CF-2、WOOD-1、WOOD-2 / WRI-1 |
| L40 | 比表面积 / specific surface area | 固体表面积与其质量之比，常用 m²/g 表示。 | 以质量为分母。单位与测量方法按原报告注明，不能用总面积代替。 | CF-1、CF-2 / S05806-1 |
| L50 | 孔径分布 / pore size distribution | 按孔径描述孔体积或孔面积在不同尺寸区间的分布。 | 写明分布按孔体积还是孔面积加权，勿用单一平均孔径代替。 | CF-3、CF-4 / P04760-1、P04760-2 |
| L60 | 吸附等温线 / adsorption isotherm | 温度恒定时，给定量固体对单一气体的吸附量随平衡压力变化的关系。 | 注明气体、温度、压力与吸附量基准。与恒压改变温度的吸附等压线区分，个别体系的峰形不能推广。 色谱中固定相与流动相之间的同名关系另论。 | SW-1、SW-2 / ISO-1、ISO-2、ISO-3 |
| PL-27bdca3a4e55b4 | 吸附回滞环 / adsorption hysteresis loop | 同温吸附和脱附过程中，两支曲线在部分压力范围内不重合所形成的环状图形。 | 吸附滞后是现象，回滞环是图形。应交代分支、吸附质与温度，单凭环形不能唯一反推孔形或连通性。 | SH-4、SH-5 / SH-6 |

**孔容**　分段或平均孔容须保留对应范围和平均方式。不要仅凭 cm³/g 把它写成单位质量总孔容。

**吸附回滞环**　图形释义据两支曲线的分离描述整理。英文定义只界定滞后现象，尚缺回滞环的独立标准定义。

## 原文用法

下列为正文、表题或关键词中的短摘，保留原有限定。

| 位置 | 中文原文 | 对应英文原文 |
| --- | --- | --- |
| SH · 中文摘要，Ⅱ类 / Abstract, Type Ⅱ | 0~4 nm的微孔、介孔 | 0-4 nm micropores and mesopores |
| CF · 表1 中文表题 / Table 1, caption | 比表面积，平均孔径和平均孔容 | Specific surface area, average pore size, average pore volume |
| WOOD · 摘要，4–7 nm 分段统计 / Abstract, 4–7 nm interval | 孔径在4~7 nm的孔体积 | pore volume with diameter ranging from 4-7 nm |
| CF · 图3(a) 中文图题 / Fig. 3(a), caption | 孔径分布曲线 | pore size distribution curve |
| SW · 中文摘要，结果句 / Abstract, peak statement | 氮气吸附等温线出现峰值 | The nitrogen adsorption isotherm has a peak |
| SH · 关键词，第3项 / Key words, 3 | 吸附回滞环 | adsorption hysteresis loop |

**旧译辨析**　0.9.0 的 孔容 / porosity 已改。这里用 孔容 / pore volume。限本词义，不作批量替换。

## 旧稿核查

原句命中后仍单独核对含义。修改前后值与证据号变化见 changes.json。

| 旧号 | 原说法 | 本轮判断 | 现用词或去向 |
| --- | --- | --- | --- |
| L10 | micropore · 半径不超过2 nm | PAC-2 · 旧引文与位置相符。旧表按半径分档，原文按孔宽分档。二者不能直接代换。 | micropore |
| L20 | mesopores · 2–50 nm，未写明量的类型 | SH-2 · 旧引文与位置相符。该句列出样品中两档孔，不能把样品区间当作任一档的限值。 | mesopore |
| L30 | porosity · 孔空间体积，单位 cm³/g | CF-2 · 旧引文与位置相符。旧英文指体积分数。按中文定义及单位确认是体积还是比例。 | pore volume |
| L40 | specific surface area · 单位体积的表面积，m²/cm³ | S05806-1 · 旧引文与位置相符。旧释义按体积归一，原文的分母是质量，不能沿用旧单位。 | specific surface area |
| L50 | pore size distribution · 一条分布曲线 | CF-4 · 旧引文与位置相符。图表或关键词只证明名称，另寻定义。 | pore size distribution |
| L51 | pore size distributions · 孔径的分布 | CF-4 · 位置不符，原记 Fig. 3(b), caption，现为 Fig. 3(a), caption。旧证据不足，按本轮可读材料重新核查。 | 并入 L50 |
| L60 | adsorption isotherm · 固定相表面对流动相中组分的吸附曲线 | AT-1 · 旧引文与位置相符。同名色谱术语讨论固定相与流动相，不能证明这里的气体吸附量与平衡压力关系。 | adsorption isotherm |
| N9 | working pore volume · 旧笔记，操作条件未知 | 原条目未附证据。旧证据不足，按本轮可读材料重新核查。 | 保留待补证 |

## 尚不能采用

- N9 工作孔容 / working pore volume　没有可核实该术语定义和中英对应的材料，需补相同测量条件下的双语用例和定义。

## 编辑请求

- Q1 对应和口径 · 完成　L30 孔容 / pore volume，L40 比表面积 / specific surface area，L60 吸附等温线 / adsorption isotherm。
- Q2 词形合并 · 完成　合并去向 L51 → L50。孔径分布 · 写明分布按孔体积还是孔面积加权，勿用单一平均孔径代替。
- Q3 入口去重 · 完成　15 个入口对应 14 个作品标识。合并入口 CF / ENTRY。
- Q4 分类边界 · 完成　L10 微孔 / micropore，L20 介孔 / mesopore。2 nm 附近按实际分箱约定归一档，写明端点是否包含。
- Q5 新增 · 完成　PL-27bdca3a4e55b4 吸附回滞环 / adsorption hysteresis loop。
- Q6 未读影响 · 完成　仅见摘要时只认语境，不推断全文数值或机制。未读和访问失败均不采证。ENTRY · unread · 仅登记 DOI，未另读此入口。 LI · access_failed · 准备阶段该入口跳转到验证页，未取到正文。未采用搜索片段。

## 阅读范围

15 个入口对应 14 个作品标识。书目、原文与阅读范围见 sources.json。收录是整理者判断，未作外部审定。
