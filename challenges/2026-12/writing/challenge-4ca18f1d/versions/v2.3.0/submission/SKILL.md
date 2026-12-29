---
name: porelex
description: 从多孔材料与气体吸附的离线摘录新建、审校或维护中英术语表。逐词核对出处、定义和物理量，保留改动、合并去向和待补证项。可检查稿件中的特定错配。
---

# 论文用词与文献回查

给出 input.json 时，直接运行一次。INPUT 换成指定的配置文件，OUT 换成空的交付目录，MODEL 填实际调用模型。命令相对本文件，若入口在 skill/ 则把程序路径写作 skill/scripts/porelex.py。

```bash
python -B -X utf8 scripts/porelex.py run --input INPUT --out OUT --model MODEL
```

Python 3.9+ 标准库，离线。纯脚本运行可省略 --model。程序按本案说明读取材料，写七件和 raw/snapshot.json，再从输入核对证据与结果。成功即已复核，无需先遍历源码、其他案例或现成结果。读 OUT/summary.md，告诉作者可以采用的用词、修改依据与尚缺的证据。如返回 partial，保留实物并说明 run-log.json 的缺口。

**审校原则**　先对照引文和位置，再判断原文能否支持这个说法。表题可印证两种语言的写法，定义还要核对对象、物理量与限定条件。旧依据和合并去向见 changes.json。材料缺失就说明，别用别案记录或记忆补齐。收录仍需专业复核。

- 仅查成品时，离线打开 glossary.html。新结果用 `python reader.py OUT index.html` 生成同样的查词和稿件检查页。
- 指定复跑本包时，在包根运行 `python scripts/porelex.py batch --input public --out replay`。不要用本包示例替换用户指定材料。
- 按词号、中英文或原句复查用 `python scripts/porelex.py lookup --out OUT --query "用词"`。验证已有结果用 `python scripts/porelex.py verify --input INPUT --out OUT`。输入、权限和增量维护见 references/inputs.md。
