# 好任务

在气体吸附稿件里，旧表给 adsorption isotherm 引了真正的 IUPAC 词条，文字和位置都对，释义却在说色谱的固定相与流动相。作者需要知道为什么要换依据，下次修稿时也要能查到原先的判断。

本作品面向撰写气体物理吸附和孔结构表征论文的作者与编辑。输入带位置的离线文献摘录、主题、可选旧表与修改请求，交付中英名称、简义、写作边界、证据及待补证项。范围限八类概念，不做联网搜文、全文自动解析或其他学科的通用翻译。

**给作者使用**　下载 [可编辑写作用表](writing.csv) 或直接查看 [修订后词表和逐项理由](records/C03/summary.md)。CSV 只列收录项，按表中摘录号可回查原文。工作孔容缺操作条件，留在[待补表](records/C03/pending.json)。收录均未作第三方审定。

# 好作品

从 [SKILL.md](SKILL.md) 开始。Python 3.9+ 标准库，在包根用下列一条命令复跑全部任务。另两个命令用于回查旧译、导出可独立检索的离线网页。

```bash
python -B -X utf8 scripts/porelex.py batch --input public --out replay
python -B -X utf8 scripts/porelex.py lookup --out replay/C03 --query porosity
python -B -X utf8 reader.py replay/C03 glossary.html
```

[公开输入已按文件冻结](public/manifest.json)。下载的参考任务只有配置和公共说明，未附配套材料。这里使用自拟旧表和编辑请求，依据具名文献的必要短引做三项独立任务，不替代外部缺失数据。

| 入口 | 实际结果 | 可核查的问题 |
|---|---|---|
| [C01 审校](public/cases/C01/input.json) | [旧稿核查](records/C01/summary.md) · [逐条记录](records/C01/changes.json) | 原句是否相符，能否支持原释义，旧号怎样处理？ |
| [C02 从六个主题建表](public/cases/C02/input.json) | [词表](records/C02/terms.json) · [证据](records/C02/evidence.json) · [原始输出](records/C02/raw/snapshot.json) | 不看旧表能否找出中英用法、定义和限制？ |
| [C03 六项编辑请求](public/cases/C03/input.json) | [变化与回执](records/C03/changes.json) · [来源](records/C03/sources.json) · [运行摘要](records/C03/run-log.json) | 编号、旧错引和新证据如何衔接？ |

[概念判据](scripts/concepts.py) 分别核对双语用例、定义片段和旧说法。等温线的恒温条件必须和吸附量、平衡压力同属一条定义。数量、几何量、领域不同会影响判断。[程序](scripts/porelex.py) 从本案重新取证，保存修订前后值和变化的证据号，复算原稿与成品。下一版可用 previous_output 指向已有案例目录。用 `python comparison/measure.py --case replay/C03 --csv writing.csv` 可重新导出编辑表。见[接入说明](references/inputs.md)及[文献与许可](references/sources.md)。

# 好效果

三案分别收录 6、6、7 条，待补 1、0、1 条。C03 将 L30 的英文改成 pore volume，用一般空隙体积的命名句和质量归一的专门定义分别说明两层含义。L40 从体积基准改回质量基准。L51 的旧定位写成图 3(b)，核对后按图 3(a) 处理并并入 L50。L60 的旧色谱引文留在核查史，主表采用气体等温线的定义。15 个入口归为 14 个作品标识，包含同一辞书的多个词条。


**同一工单的实物比较**　两组均收录七条，所有短引和位置均可核。同一行能直达成对双语原句的条目从 6/7 增至 7/7。基础组的色谱反例已在文字中说明，程序只读取其定义标签时仍会混入。本版将反例保留在修订史。基础组外层记录中断，成品已保留，整次会话超出预算，不主张提速。详见 [比较限制与复算](comparison/README.md)。

**可证伪的边界**　运行 `python comparison/stress.py` 可复查。把恒温条件移到另一项校准测试后，程序保留另外五个主题，把等温线移到待补表。若引文内容和位置不变但作品标识变了，仍生成证据修订。自动核对依赖可识别的句式和清楚的定位，隐含指代或遗漏上下文可能导致误判。收录不表示专家审定。
