# 使用与复验

版本 1.0.0。入口 SKILL.md，方法见 methods.md。安装时将整个目录放在一起，加载入口的 Agent 负责语义判断和实际执笔。命令行工具仅用 Python 3.9+ 标准库，UTF-8 读写，允许在只读 Skill 目录中运行。运行时不联网、不读外部配置、不下载模型。未提供模型版本或随机参数时如实填“未提供”。启动前核查任务给定的实际资源目录，勿把本地开发时的缺件状态沿用到新会话。

## 从新材料开始

建议直接用 SKILL.md 的简式调用。scan 加 --show 可在一次调用内看到材料。finish 加 --draft 指向独立草稿 JSON，程序自动补齐源位置、批注定位与未设置的空字段，在工作目录展开为 edits.json 并完成检查，再回读实际结果。草稿内容以同一份原稿为准，复跑此参数会用该草稿重建 edits.json。核对表的 marker 直接取自 Word，printed 为 null 表示该段没有印在段首或段末的编号。编号可能位于旁边的标签或原生批注中。

也可手动填写展开版。下列方法与简式二选一。

```sh
python3 -B /skills/weekly-skill/edit.py scan "$INPUT_JSON" "$WORK" --find "$RESOURCES"
python3 -B /skills/weekly-skill/edit.py check "$WORK"
python3 -B /skills/weekly-skill/edit.py finish "$WORK" /app/output/result.json
```

第一行完成后先读 source.txt，按 SKILL.md 修改 edits.json，保留 context.json 原样，再执行后两行。不要让空白草稿流到交付。WORK 用本案独立的空目录。第一行接受真实 input.json，material.path、common_task 和 common_output 均相对输入 JSON。--find 可重复指定受允许的资源根目录，优先检查声明路径，再按 SHA-256 查找同版文件。profiles.json 来源为 ai-e194e609 的 ARMI:2612.000030v1 案例说明，仅包含元数据、原件哈希及保留权限。固定版本有变需根据新的正式出处核实后更新，不能用其他文档替换。

直接处理作者的新稿时用自定案例名，避开固定案编号。例如

```sh
python3 -B edit.py scan paper.docx work1 --case LabDraft --config my.json
```

my.json 可指定以下参数。例中两个目标，默认编号顺序为 E01、E02。未配置时默认八段。体裁、语言、作者要求可按新任务调整，锁定文本按原稿逐字填写。

```json
{"count":2,"language":"zh","genre":"方法说明","author":"保留样品编号及分组条件","locks":{"E01":["A-7"]},"allow_keep":[]}
```

## 读稿和填写

- source.txt 展示全文及表格，黄色和批注位置用从零开始的左闭右开字符区间，包含仍在原段里的编辑标签。文后按编号重列相关委托表行供核实。context.json 保留完整提取记录和原路径，工作区不公开。
- 建议 loc 优先取正文候选，显式标号、独立编号行、原生批注和表格同行编号都可形成线索。**逐一与 Word 委托核清**。同号多处、段落未高亮、表格内正文或复杂格式都写明 basis。特殊版式只有在委托明确对应某处高亮时才能调整 loc，basis 引用带该编号的 P 段号和定位依据。无编号无关联的黄色不能改。脚本按每个 ID 对应一个正文段落设计，范围跨段或原文版本有歧义不能猜选。
- 先写约束，再填 rewrite 与 checks。checks 每行的第三格记保留了什么，前两格分别是原段和新段中确有的连续字符，不能带省略占位。示例行是 `["据访谈，3 人表示愿意参加","3 人在访谈中表示愿意参加","人数为 3，依据是访谈中的意愿陈述，实际参与情况未知"]`。每条数字、引文及主要条件都要落在核对行中。在 extra 用 Word 自定栏名补充交付项目。更长文档分小批写入，不改已有编号。
- check 在 diagnostics.json 和标准输出列出段号、problem 和 alerts。数字、引文、锁定文本、原新短引匹配错误应修正。语气、方向、引文邻句变化、局部范围或核对覆盖提醒应重读原段。改错后重跑，确属等义改写的说明写在 explanation。检查表不是语义证明。中文姓氏、区间、转录序号、复杂统计式和跨句范围可能误报或漏报。无警报也要从新段逐句追溯，检查归属、条件和对象。未解实质风险进入 review 或 skip。
- finish 再读源 Word 校验哈希及段落映射，写入 JSON 后回读。result.replacements 中按 id 取 text 即整段正文。result.fidelity_checklist 在同一 id 下给出位置、原文、处理理由、逐条对照、边界及待核项目。evidence 包含版本、时间、模型与设置、输入哈希、只读范围摘要、原段格式片段、原生批注、精确比对与警报处理。留存运行的 input.json、原件、两份公共说明、工作目录和输出，可核查全部过程。

## 恢复及限制

成功表示映射与核对齐备且无未决事项。部分完成表示只有部分稿件可用或有具体待核。无法判断表示没有安全的替换稿。整件缺失先核查挂载和改名文件，再用 finish 输出真实缺项。个别缺项写 skip，使用 finish 的 --partial 导出其余段，缺项仅记录影响。check 有阻断项时退出 2。遇程序失败，先保留草稿与诊断，核查权限、路径、重复键、格式、版本和编码，再从源文件复跑。未能恢复应按五字段交付失败原因、可核验位置和未决项。不能用虚构段落填空。

输出目标默认必须不存在，--replace 只允许本案完整成功结果替换同案旧结果。源 Word 不写回，交付为可粘贴正文及核对表，复杂域、批注及样式不会自动带入粘贴文本。主体读取范围为 Word 主文档与表格、标准原生批注、脚注及尾注文本文字。文本框、扫描件、特殊公式对象、未裁定修订和断开引用需查原件。单个 XML 部件读取上限 24 MB。若脚本遇不支持版式，先用可用的只读工具核实原 Word 及同一哈希，再照同一核对表结构填写结果并明确未完成的软件检查。没有材料时不得跳过核查。

## 复跑独立练习

从本目录执行，或给脚本加上路径。无需运行官方实例。

```sh
python3 -B selftest.py scratch
python3 -B exercise.py scratch/demo
python3 -B edit.py scan scratch/demo/exercise.docx scratch/case --case Demo --config scratch/demo/settings.json
```

练习的论文片段、资料和引文均为自拟。预期只读 12 段，编辑 P0012、P0013、P0014，其中一项仅在批注标号。按上文实际执笔后运行 check 和 finish。验证每个 id 只有一个成稿，核对表能回查，最后的未编号黄色不在成稿中。selftest.py 在指定目录内建临时样稿做独立断言，不改已有样稿。public_run.py 仅用于复查公开数据包，见 M02.md。
