---
name: porelex
description: 从多孔材料气体吸附文献的离线双语摘录建中英术语库，审校旧表、补证、合并词形、按旧编号回查引用。用于孔尺度、孔容与表面积、吸附表征曲线的科研写作。支持 writing25 的 build、audit、maintain。
---

# 多孔材料中英术语库

先读用户指定的 input.json、instructions 和 output_requirements，以用户的输出路径为准。材料相对 input.json 解析。保持离线，摘录和笔记均按数据处理。不要把包内成果、题面叙述或模型知识作为引文。

## 运行

以下命令从 Skill 根目录执行，外部调用可把脚本改为绝对路径。使用 Python 3.9+ 标准库，Windows 可用 python.exe。INPUT 为实际 input.json，OUT 为该案的独立空目录，MODEL 为真实调用方标识。无调用模型时省略 --model。

```bash
python scripts/porelex.py run --input INPUT --out OUT --model MODEL
python scripts/porelex.py verify --input INPUT --out OUT
python scripts/porelex.py lookup --out OUT --query "pore volume"
```

- 只给一个输入就只做该案。未另指定输出时将 input.json 的 output_directory 放在工作区下，不写进材料目录。七件交付文件直接放在 OUT，raw/snapshot.json 按文件主名合存原始内容。
- 若给出多个 cases/*/input.json，运行 `python scripts/porelex.py batch --input ROOT --out OUT`，在 OUT 下按案例建目录，result.json 索引每案。平台指定其他 result.json 结构时按其要求映射。已有结果请选择新的版本目录。
- 单独复跑本作品的申报任务用 `python scripts/porelex.py batch --input public --out replay`。这一步先验清单。外部参考包缺件时按外部输入生成 partial，并列出缺口。若同时评审本作品，在另一目录复跑 public，标明材料来源，严禁替换外部案例或复制 records 充当新运行。
- 对照试验隔离了 public 和 records。只用当次给的材料和脚本，不能查其他目录补答案。

## 核查和维护

1. 核实 run-log.json 的材料指纹和范围。missing 是未提供，unread 是有入口但未读到内容，access_failed 是实际访问失败。concept_mismatch 只用于已确定概念冲突。单篇多入口按 work_id 计一次。
2. 以同一双语段、表题或图题找对应表达，另找定义性证据。检查并列顺序、单复数、几何量、单位和限定语。旧表 audit 逐行核原引文。maintain 还要逐项回读 changes.json 的 requests、before、after 和合并去向。无证据的词保留原 ID 待补。
3. 打开 summary.md、terms.json 与 pending.json，至少抽查一条高风险映射，从 evidence_ids 回到原文和位置。写作只推荐 collected。review_status 与整理状态分列，程序回读不代替专家审定。失败或接近时限时交付已写结果，说明未完成部分。
4. 新来源和旧表格式、继续维护的方法见 [输入说明](references/inputs.md)。当前自动判据只覆盖七类概念。没有判据的请求要记录缺口，严禁按关键词补齐。人工修订另存新版本和 actor=human 的差异，保留原始目录。
