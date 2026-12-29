---
name: porelex
description: 用多孔材料文献的离线摘录建立、审校和修订气体吸附中英术语表。核对旧引文实际支持的物理量、语境和边界，保留可回查的原文及修改历史。
---

# 给材料论文作者的术语表

有 input.json 时直接运行一次。脚本位置相对本文件，若入口是 skill/SKILL.md 就用 skill/scripts/porelex.py。INPUT 是指定配置，OUT 是用户要的空输出目录，MODEL 填实际调用模型。纯脚本可省略 --model。

```bash
python -B -X utf8 scripts/porelex.py run --input INPUT --out OUT --model MODEL
```

Python 3.9+，离线，无第三方依赖。程序读取本案说明与材料，交付七件及 raw/snapshot.json，并自动从输入重算、核对证据后才写入最终目录。无需先遍历脚本和其他案例。读 OUT/summary.md 回答作者哪些可用、哪些要改、哪些仍待补。出现 partial 时保留现有结果，简述 run-log.json 中的缺口。

**核对原则**　分别回答“旧引文和位置对吗”“它说的是此处的概念吗”。同名术语在不同领域可能有不同定义。同一文件里出现的数字也可能属于其他测量。保留原限定、量纲和词号，按 changes.json 回查判断和修改前后。不要把别的表、题面说明或模型记忆当作引文。收录是整理者判断，仍需专业复核。

**按需操作**　若明确要求复跑本作品，到包根运行 `python scripts/porelex.py batch --input public --out replay`。其他批次改用各自的任务根，不要用自备任务替代用户的缺失材料。可用 `python scripts/porelex.py lookup --out OUT --query L51` 按词号或中英文回查，用 `python scripts/porelex.py verify --input INPUT --out OUT` 复核已交结果。后续版本可在新输入中用 previous_output 指向上一案目录。材料格式、引用限制和接续方法见 references/inputs.md。
