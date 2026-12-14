# 好任务

**写作场景**　给研究气体吸附的作者和课题组编辑维护一份可回查的中英术语表。制表人遇到“孔容 / porosity”、以半径标记的孔宽分档、只有关键词的吸附回滞环时，需要知道能否采用、如何限定、原句在哪。目标是将这几步判断保留到下一版。

[公开任务清单](public/manifest.json) 按题面中的材料领域及三个环节设计，建表前已冻结，随本包提供。C01 和 C03 的旧表为自拟七行及一条未决便笺。**实际从文献积累的成果**见 [C02 新表](records/C02/terms.json)、[逐条证据](records/C02/evidence.json)及 [C03 维护后的写作用表](records/C03/summary.md)。C02 不读旧表。旧表、输入材料和运行生成物分开保存。

官方 v8 可下载的清单只列三份配置与三份公共说明，未列材料子目录。这里提供同领域的参赛者任务，原始参考包缺件时单独报告 partial。本作品没有认领主办方旧表，也未使用其缺失资料。只验证气体物理吸附语境下七个概念，超出范围的主题需另加判据。没有做外网检索工具、论文全文抽取或其他学科实证。

# 好作品

先看 [SKILL.md](SKILL.md)。在包根使用 Python 3.9 以上版本，无第三方依赖。输出路径选空目录，示例依次复跑全部案例、复核建表、用已合并编号查回保留词条、导出可双击的本地浏览页。

```bash
python scripts/porelex.py batch --input public --out replay
python scripts/porelex.py verify --input public/cases/C02/input.json --out replay/C02
python scripts/porelex.py lookup --out replay/C03 --query L51
python reader.py replay/C03 glossary.html
```

| 案例输入 | 运行结果 | 适合核对的内容 |
|---|---|---|
| [C01 审表](public/cases/C01/input.json) | [审校摘要](records/C01/summary.md) · [前后值](records/C01/changes.json) | 七行与便笺逐项有去向，旧引文精确匹配也要核对概念。 |
| [C02 建表](public/cases/C02/input.json) | [成果摘要](records/C02/summary.md) · [原始输出](records/C02/raw/snapshot.json) | 从六个主题搜集候选。比对双语文本和另一处定义。 |
| [C03 维护](public/cases/C03/input.json) | [待补证](records/C03/pending.json) · [变更与六项请求](records/C03/changes.json) | 旧编号、回滞环新增、论文去重及访问限制。 |

[concepts.py](scripts/concepts.py) 是自编领域词形和判断规则，按同一来源、同一位置的中英文本排列识别候选，再核分类、单位、分母和限定语。规则包含编者归纳的定义及边界，未导入现成词库。没有可定位的输入证据就不收录。[porelex.py](scripts/porelex.py) 管理来源、旧证据、ID 和版本，按概念合并，写出七个文件及 raw 原始快照，再从指定输入重查。运行范围、限制与时间见各自 run-log.json。reader.py 将已落盘的词表和证据合成可搜索 HTML，待补证项与可复制用语分开。

新任务按 [材料格式与持续维护](references/inputs.md) 准备。文献、入口与方法参考见 [来源说明](references/sources.md)。每个摘录的用途与阅读范围见 [来源索引](public/materials/sources.json)。分类边界存在不同约定，编者对用法的建议不充当文献引文。所有收录均保留未审定标记。

# 好效果

**实际运行**　C01 收录 6 条，待补证 1 条。C02 收录 6 条，28 条证据，待补证表为空。C03 收录 7 条，32 条证据，另保留未确认的“工作孔容”。13 个来源入口归为 12 个作品标识，维护结果实际引用 11 个。L30 改为 pore volume，保留按质量归一的总内部空隙体积这一限定。L51 合入 L50，按旧 ID 或旧复数仍可找回。六项维护请求逐一留痕。

**同条件对照**　在两个正常结束的 Step 会话对里，建表从 5/6 条能直接回查同组双语原句提高到 6/6，维护从 4/7 到 7/7。基础组临时脚本分别调用 edit 1 和 6 次，Skill 组均为 0 次。两案耗时变化方向不同。DeepSeek 的建表基础组超时，另一次维护基础组超时后文件变化，后者排除。见 [实验设计、限制及回执](comparison/README.md)。执行 `python comparison/measure.py` 可从原始文件复算，`python comparison/stress.py` 可重放 15 项检查。

**边界**　显式双语对齐衡量证据路径，不证明每个译名正确。SH 的严格小于 2 nm 与 PAC 的约数应保留各自口径。规则能识别若干阈值和否定冲突，不能理解任意长句或识别全部错误的来源标注。关键词缺定义、位置字段丢失或只有失败入口都会影响收录。更换领域、直接处理未标注全文和专业审定仍需人工参与。
