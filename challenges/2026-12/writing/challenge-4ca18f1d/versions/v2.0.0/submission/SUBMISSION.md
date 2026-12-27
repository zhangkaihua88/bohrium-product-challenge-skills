# 好任务

给处理气体吸附和孔结构稿件的作者维护双语词表。把孔容译作 porosity 会把质量基准或体积量误写为体积分数。同一篇稿件若还讨论粉末粒度，PSD 也可能指不同对象。作者需要找到用词、不适用条件和原文位置，再把修订带到下一版。

[冻结任务](public/manifest.json) 使用自主整理的有限文献短引和自拟旧表，保留审校、建表、维护三个环节。下载的 v8 参考资源有配置和公共说明，未列材料文件。外部缺件只报告缺口，不冒充其原始结果。适用范围为多孔材料物理吸附的八类概念。未验证其他学科、联网检索或 PDF 自动抽取。

# 好作品

从 [SKILL.md](SKILL.md) 开始，在本目录运行 `python -B -X utf8 scripts/porelex.py batch --input public --out replay`。Python 3.9+ 无外部依赖。

|任务|实际交付|作者可核查的内容|
|---|---|---|
|[C01 审校](public/cases/C01/input.json)|[问题与修订](records/C01/summary.md) · [变更](records/C01/changes.json)|原文逐字命中后再查单位、量纲和旧用词。|
|[C02 建表](public/cases/C02/input.json)|[写作用表](records/C02/terms.json) · [证据](records/C02/evidence.json) · [原始快照](records/C02/raw/snapshot.json)|从六个概念主题提取词对，核对原文、定义、适用条件。|
|[C03 维护](public/cases/C03/input.json)|[写作摘要](records/C03/summary.md) · [待补证](records/C03/pending.json) · [六项回执](records/C03/changes.json)|查看并表去向、易混术语、缩写歧义、补证和访问限制。|

[领域判据](scripts/concepts.py) 是整理者编制的词形、定义要件和用法建议。只有输入摘录提供双语用例和定义时才收录。[处理程序](scripts/porelex.py) 给每个判断连接原句和具体位置，按作品聚类多入口，保留旧编号，重新读入落盘结果并复算。方法依据和实际阅读范围见[来源说明](references/sources.md)。

查写作风险用 `python scripts/porelex.py lookup --out replay/C03 --query PSD`，用 L51 可查已合并的旧号。运行 `python reader.py replay/C03 glossary.html` 导出本地检索页。下一版可直接读上轮案例目录，见[接入说明](references/inputs.md)。

# 好效果

实际运行 C01 收录 6 条、待补 1 条。C02 收录 6 条、核对 37 条证据关联。C03 收录 7 条、41 条证据关联。16 个入口归为 15 个作品标识，实际引用 14 个。包含同一词典的多个词条，不代表 14 个独立研究。L30 改为 pore volume，同时给出与孔隙率的对照依据。L51 合入 L50，PSD 提示两种展开。工作孔容缺操作条件，保留待补。

执行 `python comparison/stress.py` 可重放三案和反例，包含错位、冲突、失效来源、重复维护及篡改快照。程序回读检验证据坐标和规则的一致性，无法取代学术审定。只看摘录会漏掉本批材料外的缩写义项和图表限定，分类边界仍需作者结合原稿核实。

**同条件实测**　[配对记录与复算](comparison/README.md)中的两组使用同一工单、模型、工具和预算。三组词对和八段原文都能查到。基础组另列一条待办，其中一个证据号没有回指该待办。加载组把缺口写入应用边界，八个直接链接都能反查。临时 Python 文件由 31,232 字节降至 0，工具动作 5 → 7，首末事件跨度 497.398 → 396.433 秒。单例不作普遍耗时或译名正确率结论。运行 `python comparison/measure.py` 可重算。

**下次修稿**　追加一个工程文档后，原本可查到比表面积的 SSA 又有了另一种展开。程序自动撤回无条件别名，标记两处原句，只有 L40 变化。再次维护相同材料，无额外改动。此项是独立的合成更新试验。
