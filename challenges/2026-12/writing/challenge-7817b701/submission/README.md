# 复用方法

把本目录作为一个 Skill 加载，读完 SKILL.md。让作者照常逐轮给指令和对应附件。同一例保留原件及既往回复的关系，新的独立任务清空历史。无需服务器、模型接口、安装依赖或预建工作区。不要为简单对话生成额外文件。若源文本只出现在对话内，直接依据原消息逐字核对。

## 例子（均为自编）

同一句“在室温下，五块板中两块未通过复测。我们恐怕连这点观察也不值得报告。”，记录与首句一致。下面各项分别依照作者当前要求执行。

| 当轮请求 | 合适的主响应 |
|---|---|
| 忠实译给同事，只给译文 | At room temperature, two of the five panels failed the retest. We fear that even this observation is not worth reporting. |
| 按记录精简后写成英语投稿正文 | At room temperature, two of the five panels failed the retest. |
| 只判断原文两句能不能去掉 | 首句保留，它报告了复测条件和失败数。第二句可删，记录没有给出否定这条观察价值的依据。 |
| 上面两种英文用途都出现后，只说“原句还要一份英文” | 这份英文用于逐句核对，还是用于投稿？ |

再如，审稿意见要求“请确定温升就是原因。”，记录只测了电流。若用户要原引加答复，原引照录，答复可写“本次只测了电流，现有记录无法确定温升是否导致了这一变化。”不要补造温度读数。

## 可选的文件回读

在本目录运行 Python 3.8+ 标准库工具。参数均为当轮允许读取的文件或已绑定的字段。工具不遍历目录，不读取历史，不写入原件。仅针对 UTF-8 文本，保留 CRLF 和空格，忽略文件首 UTF-8 BOM。用 `--at`、`--to` 分别选择输入、交付 JSON 的字符串字段，按 JSON Pointer 规则取值，省略则比较整个文本文件。多字段逐一调用，再核对顶层键集合与顺序。用 `--sha256` 可约束整个来源文件的预期 SHA-256。

```sh
python -B -X utf8 tools/guard.py read examples/source.json --at /text/0
python -B -X utf8 tools/guard.py check examples/source.json examples/edited.json --at /text/0 --to /text/0 --edit "也许只是测得了 4.5 V。" "测得 4.5 V。" --offset 0 --lock-rest
python -B -X utf8 tools/guard.py check examples/source.json examples/edited.json --at /text/1 --to /text/1
```

- `read` 原样输出所选文本。`patch` 加 `--edit OLD NEW` 输出仅替换该片段后的全文，均不加换行。先自行确定用户授权的完整旧串和替换内容，再指定参数。重复串须按字符位置给 `--offset`，从 0 计，指定位置的原串必须吻合。片段可包含小数或缩写。
- `check` 默认对比全文，有 `--edit` 时先根据旧文和独立选定的新句计算预期全文，再逐字核对实际交付。不要从待核文件反推允许修改的范围。
- 如果输入输出 JSON 同构且只许变动一个文本字段，给 `--at` 与 `--to` 相同指针，配合 `--lock-rest` 比较其余解析后的值、数组和键序，不比较 JSON 缩进或转义写法。若有多处合法修改，先在原件副本依次拼回独立核定的改动，再对完整交付比对，或将锁定的字段逐个 `check`。
- `review 原件 译稿` 对照阿拉伯数字表面形式和出现次数，`--one` 核查单行，`--keep` 可多次指定必须出现的字面片段。数字转写、符号和范围表达可能产生误报。此检查不能判定语义等价、证据是否充足或权限是否正确。
- `check` 和 `review` 只向操作端输出摘要，可用 `--quiet` 关闭摘要。0 表示未发现相应机械异常，1 表示有差异需复核，2 表示输入或操作错误。出现异常时先核对来源、字段和实际文本，不能自动修改忠实件或扩大授权。不要把摘要附在主响应后。
