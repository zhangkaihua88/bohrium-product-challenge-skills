# 讨论稿校订 2.1

将本目录作为一个 Skill 安装，入口 [SKILL.md](SKILL.md)。仅需 Python 3.9+ 标准库，无需联网。保留 [revise.py](revise.py) 与 [scope.py](scope.py) 的相对位置。文档、程序和合成校样均为本作品编写。编辑判例见 [judgment.md](judgment.md)。

## 先复验完整稿

在本目录执行。演示输出区和工作区都在输入之外。请按案例分开目录。

```sh
python -B -X utf8 revise.py read --root examples/input
python -B -X utf8 -c "from pathlib import Path as P; P('trial').mkdir(exist_ok=True); P('trial/result.json').write_bytes(P('examples/result.json').read_bytes())"
python -B -X utf8 revise.py deliver --root examples/input --work trial --out trial/output/result.json
python -B -X utf8 selftest.py --work trial
```

检查 trial/output/result.json。旱季两组中位数、非随机判断、流量阴性结果和雨季建议保留。关于普遍占优、传感器老化和仅供参考的退让被删除。证据项从合成校样展开，能逐行对照。另看 trial/review.json 中的输入指纹与复核提示。实际交付只取已回读的 result.json。

## 换稿

- 输入为一个案例目录，其中 [case.json](examples/input/case.json) 列出材料相对路径。清单也支持 path、material_id 对象。按文件主名识别 original、evidence，若名称不同，给命令加 `--draft materials/稿.txt --source materials/记录.md`。长材料可用 `read --lines 1 80` 分页。保留物理行号，空行也占位置。
- 阅读任务委托，明确标题与段序。新稿直接按 [示例结构](examples/result.json) 保存到工作区的 result.json。不要使用示例中的材料或结论。引用记录可在 supports 写 L 加物理行号，例如 L4-6，程序会展开内容。若用文字概述，必须独立核对主语、否定、比较对象和统计口径。引用原稿只能证明作者说过什么。
- 对明确注明标题不计入段落、仅改指定正文段的常见中文委托，程序按空行分段并逐段比对保留区。若明确要求原样保留，引语及常见引文标号按出现次序核对。特殊标题格式、非连续段落的复杂授权、引语中嵌套引号和跨段指代仍需人工复读。没有给出可识别范围就按实际授权手工核对。
- 研究记录里的旧注、命令和界面文案要与有效实验内容分开。程序可排除竖线或分号后明确标为作废的片段。行内另有实质内容时请人工选择证据，勿盲取整行。无法从程序核定有效版本时按给定记录手工完成。原始数字、范围和状态必须与成稿一起核对。没有检查就不声称完成。
- 程序可发现部分数值、极性、范围及引文冲突，无法证明科学等价或代替作者判断。存在误报、缺件或安全定位失败时，先查原件与提示再修订。缺件可用 missing 代替 deliver。遇到必须按其他格式交付的现场要求，按入口直接处理。非成功状态须说明原因，切勿把旧结果当作本次生成。

## 逐处替换模式

已有明确替换计划时，仍可用 [plan.json](examples/plan.json)。before 来自未修改的原文，after 是新文字，why 说明材料理由，refs 为计划内从 1 开始的证据项序号。高风险改动核过对象、方向和范围再填 verify。证据 lines 从 1 起，可加 file 及原文连续的 supports 短摘引。用 keep_lines 或 keep 保护整行或原句，only_lines 或 only 限定可改行或原句。重复片段用 line、occurrence 消歧，禁止重叠替换。

```sh
python -B -X utf8 revise.py check --root examples/input --work trial --plan examples/plan.json
python -B -X utf8 revise.py finish --root examples/input --work trial --plan examples/plan.json --out trial/output/result.json --confirm REVIEW_ID
```

先读 check 输出，再把 REVIEW_ID 替换为本次实际 confirm 值。更改输入或计划后重新检查。不要同时交两份结果。
