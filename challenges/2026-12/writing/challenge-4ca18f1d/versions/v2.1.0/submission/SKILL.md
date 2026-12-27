---
name: porelex
description: 从离线多孔材料文献摘录整理可回查的中英术语、写作搭配和边界。支持气体吸附与孔结构的建表、旧表审校、逐项修订及词义检索。
---

# 多孔材料写作词表

**有 input.json 就直接运行。** 从当前目录给出脚本路径（相对本文件为 scripts/porelex.py），INPUT 换为用户任务文件，OUT 换为空输出目录，MODEL 填实际调用方，纯脚本可省略。Python 3.9+，全程离线。

```bash
python -B -X utf8 scripts/porelex.py run --input INPUT --out OUT --model MODEL
```

程序会读任务指定的相对路径，生成六份 JSON、summary.md 和 raw/snapshot.json，随后逐条回读证据并复算。终端直接报告收录、空缺、歧义与旧号去向。一次运行即可交付。向作者指出摘要路径、关键改法和待补证项。只处理当前输入，勿拿参考成果或模型记忆代填。partial 时查 run-log.json 说明缺件。

- **建表与审校**　看 [输入说明](references/inputs.md)。同一来源可利用双语表号、分图、关键词序号或带条件的摘要自动配对，不必预填配对组。只有名称、没有定义时留待补。搭配是编者拟写，原句与位置保存在 evidence.json。
- **写作检索**　`python scripts/porelex.py lookup --out OUT --query "average pore volume"` 也可查中文、旧号或含术语的句子。若缩写有多义，先对照原句及对象，勿整篇替换。报告术语时保留单位、几何量、试样范围。收录不等于专业审定。
- **维护**　给新任务的 previous_output 指定上次的完整案例目录，可直接接续。更新证据后以新目录保存结果。人工更改另存差异并标明 actor=human。事后单独复核用 `python scripts/porelex.py verify --input INPUT --out OUT`。
- **成套复跑**　只在给出批次或要求复跑作者任务时使用 `python scripts/porelex.py batch --input public --out replay`。换批次就替换 public 根目录。默认每案独立目录，另有汇总 result.json。外部材料缺失时单独报告，不替换输入。

只使用获准引用的离线摘录。未提供、未读、访问失败和确认概念错配分别处理。超出八类概念、缺少定位或证据相互矛盾时报告缺口，不按数量凑词。