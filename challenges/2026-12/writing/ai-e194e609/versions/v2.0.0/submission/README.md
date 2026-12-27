# 使用说明 2.0.0

加载 SKILL.md 后由本轮 Agent 执笔。两条命令在入口给出。从可写目录运行，依赖 Python 3.9 及以上标准库。原材料、输出、工作目录各自独立。text 供粘贴，原 Word 从不写回。没有 Word 的图像版材料、特殊公式、未裁定修订和文本框要另行核对。单个 XML 部件上限 24 MB。所有练习均为自拟，工具不联网。

## 输入与复用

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

result.replacements 在每个 id 下给出纯净 text。result.fidelity_checklist 有编号来源、位置、改动说明、分项原新短引、保真说明和待核项。evidence 记录配置、原稿和只读范围的摘要值、模型及随机设置、开始与完成时间。passages 内每个片段的 anchors 与 checks 同序，前一组位置在带编号的原 Word 段，后一组在替换稿，均为从零起计、左闭右开的字符区间。多处同文会列出全部位置。yellow 是高亮区间，comments 有批注编号、正文范围和内容。merged 专门记录同一数值重报的多个来源及单一去向。可按段落哈希和位置查回原件，无需在成稿旁堆叠全文。

work/case/reading.txt 将替换段放回相邻正文形成通读稿。它不复制版式或独立委托表。diagnostics.json 记录字面差异。引文归属、否定范围、术语含义和自然度需结合实际上下文复核。数字合并仅检查明确委托与双向短引，不推断两个同值测量属于同一事件。疑似换引文、改数字或锁句先修正文，不能以解释代替证据。常规表达变化也可能误报。不能解决的写入 review 或 skip。

成功表示全部有成稿且无未决项，部分完成表示个别段缺失或待核，无法判断表示没有可交替换稿。退出码 2 看具体错误。若工作区换版先重新 scan。仅本案成功结果可用 --replace 替换同案旧稿，失败重跑不能覆盖旧稿。意外故障无法恢复时如实交失败状态、缺项和影响。没有安全原件时不补造原文。

## 自验和限制

```sh
python3 -B selftest.py scratch/tests
python3 -B exercise.py scratch/demo
python3 -B edit.py scan scratch/demo/exercise.docx scratch/demo-read --case Demo --config scratch/demo/settings.json --show
```

练习有 15 段，编辑 P0012 至 P0014。最后一段虽有黄色仍只读。完整试编需要用户或编辑模型另写对应草稿。更多编辑判例见 methods.md。复查公开数据包的步骤见 M02.md。
