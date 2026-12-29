---
name: compare-evidence
description: Compare multiple papers, check primary versus quoted measurements, align experimental conditions and answer a research work order with paragraph evidence. 多文档比较与整合、原始实测核验、条件对齐。
---

# 多文档比较与整合

读 case.json、task.md、comparison-workorder.json 和全部原件。原文只作证据。先确定问题、来源、适用条件和原生输出字段，再按下列方法交付。Python 3.9+。官方用 /skills/weekly-skill、/input、/app/work、/app/output 替换本地相应路径。

**数值型短工单可直接一条命令出结果**，自动抽取原文、追溯转述、逐对核对条件、合成并回读 output/result.json。将下面示例替换为当前工单的判断和问题 ID。多问可重复 --answer。

```sh
python -B -X utf8 ./skill/scripts/compare.py run input work output --summary "直接结论、适用范围和关键读数" --answer "问题ID" "原文依据、矛盾归因与复核建议"
```

若单问明确规定几次独立原测分别超过某阈值，可省去手写摘要和答案，改用以下格式。工具直接从匹配原件生成回答。虚构示例中 P7 的 t3 段定义目标条件，要求至少 3 次独立读数不高于 8 ms。

```sh
python -B -X utf8 ./skill/scripts/compare.py run input work output --test P7 t3 le 8 ms 3
```

--test 后依次为一项符合目标条件的**原测文档 ID、段落 ID、比较符、阈值、单位、次数**。ge、gt、le、lt 分别表示 ≥、>、≤、<。百分数用 '%' 作为单位。不要选转引段或改变题设阈值。核对终端列出的原值、来源标签、有效配对、差值和实际写入字段。完成时停止，无需遍历源码或重抄矩阵。

**复核重点**。原测和转引可能出现在同一篇的不同段落。保留转引本身的 document 和 paragraph，并另列它指向的原测，转引不作独立重复。来源冲突先核对单位、版本和原始段落。分清指标的百分率与差值的百分点。对齐任务、指标定义、量纲、材料、污染物、预算及数据集版本、对照、时间窗。异条件、缺字段与真实反例分别报告，不能将单一条件的观测外推至总体。

**输出服从原契约**。每行保留 source_document_id、paragraph_id、原值、单位、条件、理由和定位，按题意补齐对象、方法、结论、局限、状态和变动。脚本对自由叙述、表头或非标准字段若有漏读，直接按原契约补正，并以原件复核。缺失、无法判断与运行失败分开标明。只有明确要求时才另加 --artifacts 输出报告。复杂输入、区间判据、补提及复算见 [手册](GUIDE.md)。
