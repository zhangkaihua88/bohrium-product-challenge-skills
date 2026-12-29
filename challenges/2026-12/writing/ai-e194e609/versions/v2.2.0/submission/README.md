# 中英文稿件保真改写 2.2.0

编辑模型负责判断和写作。Python 3.9 或更新版标准库负责取证、原件校验、组装和回读，无需联网。可在任意可写目录工作。原稿与输出、草稿分开。结果是文字替换件，不直接修改 Word。只使用获准的任务目录。

## 一次读稿，一次交稿

读法和最小 JSON 见 SKILL.md。可给单案 input.json、单案资源根或 Word 本身。多案指定本案路径或 --case。授权原件另存时可用 --find 指向另一个目录，按声明的 SHA-256 核对。公共说明按 input.json 内的相对路径找。题面约定的固定版本与段数保存在 profiles.json。若配置与已公布的原件不符，先核实版本，不套用其他案例。

```sh
python3 -B edit.py article.docx --case Memo --config settings.json
python3 -B edit.py article.docx copy.json output/result.json --case Memo --config settings.json
```

自拟 settings.json 示例如下。两次命令用同一配置。稿内说明优先，逐字要求在输入给定时逐项保留。语言可选 zh、en、auto，体裁与作者要求由编辑实际执行。

```json
{"count":2,"language":"zh","genre":"交班笔记","author":"保留第一人称","allow_keep":[],"locks":{"E01":["当时没拆封。"]}}
```

## 特殊情况

通常只需两格。第三格可填待核事项，含影响和需要向作者核实的具体证据。要交额外作者栏目或处理歧义时，单项也可写成 {"text":"整段","check":"实际改法与保护点","extra":{},"review":[]}。同号歧义按原件明确证据补 loc 和 basis，例如给出对应正文 P 段及说明编号的委托 P 段。若多个批注明确只准改各自选区，允许用 parts 字符串数组代替 text，按原文顺序填写选区，前后文字自动从原件取回。不能安全定位时写 {"skip":"缺项和影响"}。

当调用方确实披露模型或随机参数时，草稿最外层可另记 model 和 randomness。未说明时如实标记。自动读取版本、输入指纹、处理时间和 Word 坐标。结果以 case_id 绑定案例，result.replacements 的 id、text 直接供作者替换。result.fidelity_checklist 中同号 original 为原正文，check 是编辑判断，review 列待核内容。evidence.passages 记录位置、编号来源、批注、委托表行、锁句和黄标。黄标与选区左侧的字符区间从含编号的原段计，右侧从成稿计，merged 的原新区间分别从 original 和 text 计，均从零开始并且不含右端。未编号段落不生成替换件。

程序能检查数字、引文拼写及邻近表述、表格逐字要求和常见批注范围。对明确要求压缩的同一读数，核对各处原句、单位与保留位置。不同对象碰巧同值、主语省略、复杂引用组合、比喻、归因与逻辑强度仍须人工读。建议优先保留原有引文句的实词。重复数值、引文重组和单位换写可能误报。渲染效果、图中原文、损坏批注、文本框、修订与特殊公式须人工核实。

全部交付且无未决项为成功。有待核项或未交齐时部分完成。每项失败列缺项及影响，其他项仍随稿交付。整件不在或哈希不符时不补写，运行读取命令即可生成默认 output/result.json，状态无法判断。指定其他路径可用原命令在输入后给 - 和路径。写入错误或 JSON 不合法会报告失败并退出，保留原有文件，修复后重试。加 --replace 只可改同案，不能用未完成稿覆盖成功稿。若无运行条件，按相同五字段直交，说明限制与未做的检查。

## 自查

在资源目录外运行 python3 -B selftest.py。另可用 python3 -B exercise.py demo 创建虚构双语练习，以上示例两步换用 demo/exercise.docx 和 demo/settings.json。练习只给原稿，成稿自己写。公开开发资料清单与缺件复验见 M02.md。
