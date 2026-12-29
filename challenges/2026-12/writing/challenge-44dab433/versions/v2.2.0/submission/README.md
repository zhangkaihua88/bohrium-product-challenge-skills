# 使用说明

将整个目录作为一个 Skill 安装，入口为 [SKILL.md](SKILL.md)。无需联网、账号、包管理器或额外服务。代理负责证据判断与措辞，[revise.py](revise.py) 2.2 用 Python 3.9 以上标准库定位、组装、校验和回读。文件均为本作品原创，样例数据为虚构。编辑判例见 [judgment.md](judgment.md)。

## 用合成校样复验

在本目录执行下列命令。可将 python 换为 python3。演示把工作文件与唯一交付分开，临时目录应位于输入目录之外。

```sh
python -B -X utf8 revise.py read --root examples/input
python -B -X utf8 revise.py check --root examples/input --work trial --plan examples/plan.json
python -B -X utf8 revise.py finish --root examples/input --work trial --plan examples/plan.json --out trial/output/result.json --confirm REVIEW_ID
python -B -X utf8 selftest.py --work trial
```

第三条把 REVIEW_ID 换成第二条实际打印的 confirm 摘要。检查 trial/review.json 和 trial/output/result.json。预期标题和建议原样保留，旱季和两组中位数仍在，非随机设计及阴性结果保留，移去“任何环境”“传感器老化”和“仅供参考”三处内容。自测会在指定目录下新建独立临时目录并自行清理。

## 迁移

为每案准备独立输入、工作区和输出区。输入按 [examples/input/case.json](examples/input/case.json) 列明 UTF-8 相对路径，也支持对象形式的 path、material_id。清单里须能区分原稿与研究记录。计划格式见 [examples/plan.json](examples/plan.json)，所有内容按新材料重建。默认按真实清单中的材料标识输出，没给编号时使用清单相对路径。changes 中的 evidence 数字从 1 开始，指向顶层证据项。没有指定局部范围时默认按任务允许的整稿修订。若为忠实摘录或忠实翻译，直接按任务输出相应内容，禁止借机改写。

- read 同时读任务、文章、记录和输入目录下的 output-contract.md（若有）。物理行号从 1 起，空行占位。优先在 keep_lines 和 only_lines 写行号或连续范围，避免重复誊写段落。部分行需要保护时使用完整原句。在改动中指定 line 可以缩小定位范围。计划中跨行片段须与原有换行符一致。含特殊符号时用 JSON 标准转义。
- check 遇到无依据的新增数字、侵入 keep 或越出 only、重叠替换、证据越界等会退出。按错误定位核对原件，修正计划。涉及风险项时须先核对变化是否获准，再填写 verify，记录核对结果。证据原句不完整时扩大行范围。发现材料矛盾不要强行通过。
- 重句按原文精确查找。未指定 occurrence 时，只在保护范围和授权区共同确定唯一合法位置时自动定位。仍有多处可选就扩大原文片段或明确给出 line。若明确给出 occurrence，它从 1 开始计，先按原文位置选择，再核对授权，不会自动跳到另一处。
- 记录和原稿一致时，程序检查部分显式的统计量次序、单位、正负号、区间、标号、阴性结果和未检验状态。它不解析复杂公式，也不能证明否定范围、统计语义及因果关系正确。不同终点共用数值、正当单位换算、引用整体移位都可能误报或漏报。原稿与记录冲突须按委托和正确版本处理，遇程序不支持的合法编辑请手工复核并按契约交付。
- 清单采用其他文件名时，给所有命令加 `--draft materials/稿.txt --source materials/记录.md`，填写真实路径。按 `read --lines 1 80` 分页时不要遗漏后文。跨记录引用可在证据条目用 file 指定清单路径、lines 定位原行。
- finish 核对输入与计划摘要，准备临时文件、解析成功后替换输出并回读。核对本次打印的路径、状态、read_back_equal 和全文。失败时不要把旧文件当成新结果。missing 只适合已经确认清单里的必需文件缺失的情形，现场优先检查路径和文件名。
- 分支、真实原因与最终交付遵循 [SKILL.md](SKILL.md)。遇到未支持的格式可按入口人工完成。逐字定位依赖正确信息录入，程序不能自证材料完整、授权、语义等价、改动必要或科学结论正确。
