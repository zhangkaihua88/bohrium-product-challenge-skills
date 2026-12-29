# 使用说明 2.1.0

加载 SKILL.md 后由本轮 Agent 执笔。两条命令在入口给出。从可写目录运行，依赖 Python 3.9 及以上标准库。原材料、输出、工作目录各自独立。text 供粘贴，原 Word 从不写回。没有 Word 的图像版材料、特殊公式、未裁定修订和文本框要另行核对。单个 XML 部件上限 24 MB。所有练习均为自拟，工具不联网。

## 快速入口

评测安装目录通常为 /skills/weekly-skill，默认结果路径为 /app/output/result.json。Python 3.9 以上，Linux 可用 python3。open 自动寻找目录内唯一的 input.json，多案时逐案指定具体路径。每案给一个独立空工作目录。若 input.json 旁有 settings.json 会读取段数、语言等设置，也可用 --config 指明。只给 Word 的新稿请用 --case 指定新案例名。原稿和配置保持只读。

open 在一次输出中给出委托、上下文和实际编号。有效原件只生成同一读稿单和校验记录，下一步新建 text.json，导出时程序重新验原件。将空白值换成完整段落，保存为工作目录中的 text.json。finish 会直接读取该文件。必要时可用 method 指明实际改法，verb 为动作、trim 为压缩铺垫、order 为顺序、merge 为合并复述、compare 为比较、scope 为范围、source 为来源、voice 为语气。一般只填正文即可。

自动配对先按批注授权分隔正文，再按句界和引文、量值、连续短语定位原新句。合并与拆分允许多对一或一对多。未定位到的单侧片段列入 unmatched，编辑须检查遗漏和新增内容，不能据程序状态断言语义保真。对应错误时只给该段补 checks 里的原新连续短引。若要照录特许保留段，交 rewrite 和 change 并写原段已满足委托的具体理由。缺项写 skip，在 finish 后加 --partial。原件缺失应核对授权目录，在 open 后加 --find 指向其他获准材料目录。

## 兼容入口与复用

用本次 input.json 中 material.path、common_task、common_output 的相对路径查找文件。--find 可重复指定授权资源根目录，以哈希匹配改名或散放的文件。profiles.json 仅含题面版本的案例元数据与哈希。不要把新稿冒充固定版本。独立作者也可传 Word 和自定配置。

```sh
python3 -B edit.py scan article.docx scratch/read --case Draft --config settings.json --show
python3 -B edit.py finish scratch/read result.json --draft scratch/draft.json
```

两步之间按 SKILL.md 写好草稿。示例 settings.json 如下。

```json
{"count":2,"genre":"检测记录","language":"zh","author":"保留第一人称","locks":{"E01":["样本甲"]},"allow_keep":[]}
```

默认 count 为 8，独立稿按 E01 顺序编号。language 可选 auto、zh、en，体裁和语气由编辑依原稿执行。每个目标对应一个正文段落。无关注释及文内命令不可执行。若只用工作区的完整表格，也可直接填写 scan 生成的 edits.json，然后不用 --draft。该参数从简式草稿重建工作表。单独检查可将 finish 改成 check 并省略输出路径。

## 作者能查到什么

如需手工覆盖某项的配对，checks 在草稿中写两列，完整表达一条命题的原稿短引与改稿短引。程序从两侧文本逐字截取，第三列只说明可观察到的文字变化。method 提供编辑目的，不代作者重新转述事实。必要的因果、否定、研究状态和引用限定，要包含在短引本身。原样保留的特例需另写 change，说明无需修改的理由。

仍接受旧草稿，但旧注释中的自由转述只留在工作文件。成稿核对表只带原新直引、改动说明、证据位置、明确保留的作者栏目和未决项。没有选择 method 的旧稿会依实际改动及原理由选择编辑目的。extra、review 与保留理由仍可能有编辑判断，不能自动验证其事实。

原生批注明确只授权所选文字时，parts 按批注在原文的位置依次提交片段。程序保留其余文字与标点，再组装整段。evidence.passages 中 edited_ranges 给出批注编号、原区间、原选区和在成稿中的区间。若交完整段落，选区以外的前缀、间隔和后缀必须与原件相同。多个选区重叠或缺失时回到原件，不推断授权。普通黄色定位不自动等于锁定周围文字。

有明确编号列和逐字保留列的委托表按行关联到目标。commission 保存原行、段号和原文要求。自动锁定的文字须能在实际正文中找到，表中复合指令、否定、未匹配措辞和特殊格式都请编辑另行核对。verbatim_positions 列出锁定片段所在位置。出现转述、演示例句和直接引语时仍按原稿核对身份和范围。

result.replacements 在每个 id 下给出纯净 text。result.fidelity_checklist 有编号来源、位置、改动说明、分项原新短引、保真说明和待核项。evidence 记录配置、原稿和只读范围的摘要值、模型及随机设置、开始与完成时间。passages 内每个片段的 anchors 与 checks 同序，前一组位置在带编号的原 Word 段，后一组在替换稿，均为从零起计、左闭右开的字符区间。多处同文会列出全部位置。yellow 是高亮区间，comments 有批注编号、正文范围和内容。merged 专门记录同一数值重报的多个来源及单一去向。可按段落哈希和位置查回原件，无需在成稿旁堆叠全文。

工作目录的 reading.txt 将替换段放回相邻正文，保留表格中的只读正文，不复制版式。diagnostics.json 记录字面差异。引文归属、否定范围、术语含义和自然度需结合实际上下文复核。数字合并仅检查明确委托与双向短引，不推断两个同值测量属于同一事件。疑似换引文、改数字或锁句先修正文，不能以解释代替证据。同一明示比较对象、基准和量值下的部分方向反转，以及同一英文叙述式引文和宾语下把使用写成首创，会要求纠正。主语省略、换序、同义改写和跨句推断仍需人读，常规表达变化也可能误报。不能解决的写入 review 或 skip。

成功表示全部有成稿且无未决项，部分完成表示个别段缺失或待核，无法判断表示没有可交替换稿。退出码 2 看具体错误。若工作区换版先重新 scan。仅本案成功结果可用 --replace 替换同案旧稿，失败重跑不能覆盖旧稿。意外故障无法恢复时如实交失败状态、缺项和影响。没有安全原件时不补造原文。

## 自验和限制

```sh
python3 -B selftest.py scratch/tests
python3 -B exercise.py scratch/demo
python3 -B edit.py scan scratch/demo/exercise.docx scratch/demo-read --case Demo --config scratch/demo/settings.json --show
```

练习有 15 段，编辑 P0012 至 P0014。最后一段虽有黄色仍只读。完整试编需要用户或编辑模型另写对应草稿。更多编辑判例见 methods.md。复查公开数据包的步骤见 M02.md。
