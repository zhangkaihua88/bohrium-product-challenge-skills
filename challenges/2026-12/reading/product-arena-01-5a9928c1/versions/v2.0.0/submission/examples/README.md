# 原创小例与接口

## 一条命令检查已经写好的双语稿

示例输入 source.json 为三个独立单元。示例成品 delivery.json 由译者直接撰写。第二段把成对列举改写成两个明示主语的分句，指定译名后可以按主语复查各自的数值。以下命令在 Skill 根目录运行，依赖 Python 3.9+ 标准库。

    python scripts/ledger.py readback examples/source.json examples/delivery.json --term "casing=壳体" --term "flange=法兰"

预期 mechanical_pass，三段有译文，四处指定词命中，findings 为空。复制一份 delivery.json，任选一项只改 translation 后用相同命令复查。

- 把 m1 改成“壳体发生了屈曲，法兰未发生屈曲。”，两者的否定归属都会提示。
- 在 m2 互换 45 N 和 12 N，提示原对象和两边的数值。若只调整分句顺序，仍将对应载荷交给原对象，机械检查可以通过。
- 在 t1 互换 28 N 和 40 N，指向 R2C2、R3C2。行列从 1 起，计入表头、跳过 Markdown 对齐线。

readback 读取数组或默认 /paragraphs，字段名不同用 --rows /data/items --key pid --text zh。工具只读，输出 JSON 到标准输出。退出码 0 表示机械项通过，1 表示有待核对项，2 表示输入或调用错误。每条源文需 id、source、locator，成品需同序 ID、译文，如有 source 和 locator 也会原样比对。可传 --terms glossary.json，或重复 --term "原词=译词"。省略术语表时不统计术语、不检查具名对象的分配。对齐表适合简单竖线表或制表符表，合并单元格、转置、行内竖线及复杂公式请看原件。

归属提示覆盖可唯一识别的词条、短分句和等长的分别列举。多义、同名重复、嵌套否定、指代补全、复杂单位或重排仍需人工或宿主模型逐句核实。不要为通过计数删去已在相邻段落找到依据的必要主语。词表和原文都无法代替专业判断。

## 长文分批示例

跨页示例用 units.json 和 glossary.json。S 为本目录上一级的绝对路径，在可写工作目录运行。

    python "$S/scripts/ledger.py" prepare "$S/examples/units.json" --terms "$S/examples/glossary.json" --plan plan.json
    python "$S/scripts/ledger.py" batch plan.json --count 3
    python "$S/scripts/ledger.py" check plan.json "$S/examples/translations.json" --out audit.json
    python "$S/scripts/ledger.py" export audit.json --case-id synthetic --language zh-CN --out bilingual.json
    python "$S/scripts/ledger.py" verify audit.json bilingual.json

预期三条译文、三处命中、无机械警告。第一条将时间移到变化量之前。导出的 bilingual.json 是待语义校读的草稿，按真实交付规范完成并更新状态。verify 针对已验译文检查交付稿的顺序和文本，可用与 readback 相同的 --rows、--key、--text。

- 原稿可用带 id、source、locator 的 UTF-8 JSON 数组，空白缺损行注明 note。普通文本或 Markdown 按换页符、空行切分，简单 PDF 可选系统 Poppler 的 pdftotext。复杂页面见 references/layout.md。
- 词表用 source、target，按需补 aliases、forbidden、basis、ids。冲突词义用不重叠的 ids 分开。普通小写多词短语兼容句首及标题大写，可用 case_sensitive 为 true 禁用。符号、缩写和专名须核对大小写。
- 译者用原 ID 写 target 及简短 basis，按需写 changes、review。可直接写实词，或按语义移动 ⟦1⟧ 等标记，保持各出现一次。batch --draft 已译数组 可跳过完成条目并看到相邻语境，check 支持多个批次文件，拒绝重复或未知 ID。改术语后重建 plan，改译文后重查。完成后回到真实成品确认无残留标记。
