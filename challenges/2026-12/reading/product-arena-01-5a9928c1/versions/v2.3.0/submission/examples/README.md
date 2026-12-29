# 使用示例与限制

本目录均为自造材料。Python 3.9 或更高版本，无须安装第三方库。下例的 S 表示 Skill 绝对路径。在可写目录运行，示例的中英文稿已经由译者完成。

## 成稿与原文一次对照

    python -B "$S/scripts/parallel.py" "$S/examples/peak.en.md" "$S/examples/peak.zh.md" --case-id demo --term "calibration=校准" --reviewed --out pairs.json

示例输入包括标题、论述、表题、表格和脚注。预期输出 5 个对照块且 findings 为 0。第二块的原文和译文都在第 3 行。“只有 P1 峰移动了 0.3 Å”中，限定落在 P1 上。另一个峰是否发生了更小的位移，原文尚不能排除。把这类语义判断按需补在对应段落的依据字段。

在译稿副本中把 [^a] 从 24.6 后移到 32.0 后，其他内容不动，重跑命令。uncertainty 会指出 R2C2 与 R3C2。表头算第 1 行，Markdown 对齐线不计数。若改动后没有保存译稿，命令只会读到原来的文件。把正文的 P1 改成 Q1 也会定位到原句所在的块。

- 适合两篇 UTF-8 文本，按空行分段。识别井号标题、常见竖线表、独立脚注定义和围栏代码。正文内可换行，段落维持一一对应。遇到段数不等，尝试用唯一的块类型和符号组合恢复其余段落，只对无法配对的位置保留疑点。对照中两端行号均从 1 开始，包含首尾。
- 输出是可编辑的对照草稿。--term 可重复，多个源词形式用竖线分隔。纯小写普通词兼容词首大写。ids 记录源词所在块，不声称逐次命中。指定 --reviewed 表示译者已核实文本含义。没有该参数或有待查项时状态为 partial。语义不确定、出处缺失需另外记录。输出路径必须独立于两篇原稿，重跑会重写该 JSON，请把译注和最终任务文件另存。
- 退出 0 表示没有机械警告，1 表示有待查项，2 表示命令或文件错误。警告需回看真实上下文。算法无法理解所有专业单位、跨句指代、合并单元格、复杂 Markdown 嵌套和隐式比较。没有独特标记的同形段落发生重排时，不能仅靠位置证明语义一致。分段方式不同、扫描材料或已有固定结构时请直接使用原件或下方带 ID 的流程。

## 中途落盘和续译

从文首开始，恰好译完前几个完整块时，在上面的命令中加 --prefix。比如把示例译稿只保留到第 3 行的整段末尾，将该副本用作译文参数。返回 partial，paragraphs 中前两块有译文，其余块保留源文，不会误报为已译完。resume.next_id 为 b3，source_line 为 5，remaining 为 3。读取上次译到的整段及下一段，按原顺序在同一译稿后追加。完成后去掉 --prefix 再跑，回看附注后补进最终要求的字段。未完成时勿直接把对照草稿标为成功。

这个选项依赖译者确认连续顺序，不适用于跳段、合并段落或只译中间一节的情况。结构不一致时保留提示，手工对照两个文件；连续出现无编号的同类正文时，程序不能判断中间是否漏了一段。已有来源编号的稿件优先按编号对应。默认方式仍保守对齐。

词表结果的 source_lines 是原文中命中的物理行，标题、脚注及跨行术语也能列入。例如输入 heat 后换行接 flux，--term "heat flux=热流密度" 会保留两行出处。指定词条允许空白折行，不自动改写连字符或推断别名。常见工程量会连同单位一起检查，dB 和 dBm 不等价。未识别的单位、隐含的数量关系和完整术语的含义仍需人工核对。

## 长文按已有 ID 分批

下例包含跨页句子、术语、数值、公式和图注。输入 units.json 每条含 id、source、locator，缺损条目填写 note。glossary.json 以 source 和 target 定词，可加 aliases、forbidden、basis 和作用域 ids。原文为普通文件时 prepare 也能读取 .txt、.md 或使用本机 pdftotext 提取简单 PDF。复杂页面先读 references/layout.md。

    python -B "$S/scripts/ledger.py" prepare "$S/examples/units.json" --terms "$S/examples/glossary.json" --plan plan.json
    python -B "$S/scripts/ledger.py" batch plan.json --count 3
    python -B "$S/scripts/ledger.py" check plan.json "$S/examples/translations.json" --out audit.json
    python -B "$S/scripts/ledger.py" export audit.json --case-id synthetic --language zh-CN --out bilingual.json
    python -B "$S/scripts/ledger.py" verify audit.json bilingual.json

示例预期 3 条译文、3 次术语命中、无机械警告。真实翻译时用原 ID 写 target 与简短 basis，可加 review、changes。位置标记如 ⟦2⟧ 随语义移动且仅出现一次，也可写回实际数值和译名。batch 加 --draft 和已译数组文件可跳过完成条目，并看到前后文。check 可接多个批次文件，不能重复 ID。删掉第二条的“并未”，可复查否定提示。export 导出的 bilingual.json 保持部分完成状态，须回读原文、补齐实际任务字段并确认交付。verify 适合原序逐段结果，可传 --rows /数组字段 --key 主键 --text 译文字段。
