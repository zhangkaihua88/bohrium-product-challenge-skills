# 研究方法与统计审查 · 1.0.0

## 好任务

审稿人需要知道重要结论有哪一段证据支撑，作者需要知道改哪一行、为什么改、改到什么程度。仅凭统计量的显示值重算 p 容易误报，忽略分析单位或混用调整前后结果还会改变结论。这个工具把全文位置、同口径计算和具体修订放在同一条意见里。

## 好作品

从 [SKILL.md](SKILL.md) 调用，按 [方法速查](methods.md) 选择适用条件。离线处理原稿和补件，限于研究方法、统计与相应论证的审查。脚本协助提取、回算与核验，人的判断或 Agent 阅读不可省略。保留原件只读，全文索引只留在合适的工作区。

### 最小示例和自查

在此目录用 Python 3.10+ 运行，Windows 可用 python，选择尚不存在的示例目录。以下是**合成示例**，不需第三方库。

```sh
python3 -B example.py demo_run
python3 -B finish.py demo_run/work demo_run/output --md review.md --check
```

示例在 demo_run/input 写入 25 台电表的普查摘要，表 1 为 `Passed: 9/25 (40%)`，未加权。example.py 创建演示用草稿并断言输出。打开 demo_run/output/result.json 和 review.md，示意条目为“A1，中等，inventory.txt L3。100 × 9 / 25 = 36，无法舍入为 40。按阈值复核逐台读数，若计数无误改为 36%”。由摘要不能判断哪个数字抄错。可把 work/draft.json 的某段 quote 改成原文中没有的字句，去除 --check 重跑，应指出错引并保留先前结果。

### 真实输入

1. 读题及 case.json。运行 `python3 -B readpaper.py input work`，回看完整原件、work/lines.txt 与 leads.json。索引包含输入 SHA-256、抽取方式与缺页警告。
2. 必要时运行 `python3 -B statscheck.py ratio 9 25 40` 等命令，记录独立单位、原文参数、计算前提、结果与对主张的影响。正则只找部分常见写法，前 50 个匹配供复核。遗漏、倒序与混排须人工检查。不得把所有线索视为错误。
3. 按本案原字段组织 work/draft.json，用 `python3 -B finish.py work output --md review.md` 写出作者可读报告和机器结果，严格单文件要求时省略 --md。检查缺键提示、状态、编号与报告原文，再加 --check 回读。宏可将索引行绑定到原件位置，file/line/quote 三元组会重查。其他证据形式和嵌套类型按原契约自行复核。若需恢复旧版，请保留原输入与工具版本，按旧顺序重建索引，不跨稿复用行号。

### 依赖和边界

原创脚本，无安装步骤，无联网依赖。核心索引、引文校验、z 值、百分比与 Holm 用标准库。t、F、χ²、Pearson r、配对与 Welch 复算需 [SciPy](https://scipy.org/)（本地 1.18.1），可用 `python3 -m pip install scipy` 在允许安装的环境预装。PDF 优先 PATH 中的 Poppler pdftotext（本地 24.03），备选 PyMuPDF 或 pypdf。DOCX 仅取主文段落文本，表结构和脚注另核。XLSX 可用 openpyxl 3.1 读取缓存值。可按需预装 `python3 -m pip install pypdf openpyxl`。来源为各项目公开发行版，按其许可证独立使用，本包不分发第三方实现。

未装依赖、OCR 失败或扫描图不清时，回查原页及可读附表。不能复算的列前提和所缺材料，标局部待核。空白页警告不证明缺页。动态字段提示不能替代逐级核对。原文短引可证存在，不能单凭命中判断是否支持主张。

## 好效果

三个可以独立验证的差异分别是保留原始小数位计算 p 的可行范围、按完整检验族复算并还原原序、在生成报告时回查原件位置及输入指纹。例如下列同一组数，仅增加一位明确的报告精度就会改变相容性判断。

```sh
python3 -B statscheck.py test t 2.05 .052 24 --tail two
python3 -B statscheck.py test t 2.050 .052 24 --tail two
```

前者按最近位舍入时，p 的可行区间约为 0.05092 至 0.05197，与报告区间 0.0515 至 0.0525 重叠。后者在相同自由度、双侧、未校正的前提下两区间分离，应核对原输出。这个反例只验证条件性复算。遇到调整 p、不同模型或截断取值需另核。
