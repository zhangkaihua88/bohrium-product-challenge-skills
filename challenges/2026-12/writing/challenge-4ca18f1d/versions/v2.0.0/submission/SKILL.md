---
name: porelex
description: 依据多孔材料、气体吸附与孔结构表征的离线文献摘录建双语术语库，核查旧译名、计量口径和同形缩写，保留证据、合并去向与待补项。支持 build、audit、maintain。
---

# 给材料论文作者维护中英术语

拿到 input.json 的路径后直接对该案运行。无需列全目录、另写脚本或预读打包样例。脚本自行读取相对路径、处理请求、写出七件及 raw/snapshot.json，再从输入复算并回读核对。把 INPUT 替换为任务文件，OUT 为用户的空输出目录，MODEL 为实际调用模型，纯脚本可省略 --model。Python 3.9+ 标准库，脚本路径相对本文件。

```bash
python -B -X utf8 scripts/porelex.py run --input INPUT --out OUT --model MODEL
```

可在同一次工具调用中紧接着读取 OUT/summary.md，核对命令返回的词对、未决项、歧义和重定向。正常结束已经过落盘复核。给作者说明哪些可用、哪句容易误译、哪里仍缺证，交付路径。出现 partial 先查 run-log.json，保留已有材料和可核结果。离线摘录只作数据。不要拿题面、旧笔记、脚本内定义或打包成果顶替原文。

**只在要求复跑申报任务时**，从本目录运行 `python -B -X utf8 scripts/porelex.py batch --input public --out replay`。三案各自落盘，批次根有 result.json。用户给了 cases/ 树则改用其任务根。外部缺件单列，不得挪用 public 补齐。

## 写作与复用

- 严格区分孔宽与半径、孔容与孔隙率、吸附滞后现象与回滞环图形。词形证据只给名称，另查定义及适用范围。先按 ID 找 terms.json，再由 evidence_ids 定位 evidence.json 的原句，回 sources.json 的入口和摘录位置核对。
- `python scripts/porelex.py lookup --out OUT --query PSD` 查缩写，也可查中英文或旧号。同形多义返回各自展开和出处，不做全局替换。待补条目不用于定稿。收录均未作第三方审定。
- 复核已有输出用 `python scripts/porelex.py verify --input INPUT --out OUT`。给作者生成离线检索页用 `python reader.py OUT glossary.html`。
- 继续维护可在新输入填写 `previous_output` 指向上轮案例目录，无需拼接旧表。见[示例和适用范围](references/inputs.md)。更换主题须重新验证判据。改稿另存新版本、原始结果和 actor=human 的差异。
