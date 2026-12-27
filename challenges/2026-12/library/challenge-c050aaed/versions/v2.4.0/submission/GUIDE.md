# 使用与复核

在作品目录运行以下命令，输出选新目录。示例中的文字和读者均为虚构。

```sh
python -B -X utf8 ledger.py build examples/input demo --plan examples/plan.json
python -B -X utf8 demo/lookup.py 冷却 --kind card --tag 采样
python -B -X utf8 demo/lookup.py --kind card --include-review
python -B -X utf8 ledger.py verify demo --root examples/input
```

示意结果中 m1 由前缀确定东站第 2 行。m2 有两处候选，待复核。读者问能否缩短冷却时间，材料只给了操作时长，不能证明可以缩短。运行 `python -B -X utf8 examples/selftest.py WORK` 在已有工作目录检查完整流程、反例和交接件。

## 适配实际资料

只处理授权输入，--show 只列允许读的文件。truncated 表示预览未完。输入与输出须分开。先按案例明确禁止项和文件范围。常见 JSON、CSV、TSV、JSONL 的 manifest、registry、metadata、marks、annotations、notes 等会自动导入，不必再写一份。遇非标准文件时提供以下可选配置，按需选键。

```json
{
  "deny":["禁止目录/*"],"sidecars":{"登记表.csv":"documents","导出.json":"marks"},
  "legend":{"橙色":"疑点"},
  "documents":[{"path":"读物/a.txt","doc_id":"R","version":"2","status":"current","aliases":["别名"],"basis":"管理说明 L4"}],
  "marks":[{"id":"new1","type":"agent_excerpt","path":"读物/a.txt","line":3,"quote":"逐字摘录","purpose":"限定条件"}],
  "reviews":{"m1":{"summary":"保留条件和对象的归纳","follow_up":"后续验证项"}},
  "links":[{"left":"m1","right":"new1","type":"对照","basis":"两处原文的共同方法和不可比较之处"}],
  "queries":[{"id":"s1","query":"实验条件","kind":"passage"}]
}
```

路径从输入根算起。bases 可指定某张表的路径前缀。auto 为 false 时显式映射所有行。登记字段含 path、title、doc_id、version、status、permission、expected_sha256、aliases。status_map 可按原有说明映射非标准状态。published 本身不证明现行。仅获准交接全文时加 --mirror。操作不修改原目录，不登录外部服务。

导出行还可提供 author、comment、date、color、tags、prefix、suffix、page、line、start、end。支持常见 Web Annotation 的 TextQuoteSelector 和 TextPositionSelector。用明确登记的图例解释颜色。多个目标、位置冲突、错误摘要、旧引文或扫描页不自动迁移。仅在同一登记号、版本、字节哈希、标记 ID、类型、字符区间、非空读者与评论匹配，日期不矛盾时，才将导出与唯一对应的原生对象合并。保留原生坐标、导出指针和标签，并在工作账本留原导出行。ID 相同但有疑问时分别列出。缺少版次时依赖文件字节与原生标识，仍须复查归属。

## 证据与交接

- work/book/ledger.json 保存目录、物理清单、元数据、标记、读取状态、实施脚本指纹和操作。brief.json 供结果投影。overview 只预览前 12 张卡及有限行差异，仍须检查全量。索引命中留 hits.json（已配置 queries 时）。同版同哈希副本只作一份来源，原路径仍登记。
- card 的 anchors 保留原文、定位与上下文。测量按原文件、物理页和所在行核对。PDF 或换页符的 page、段内行 line 从 1 开始，纯文本无物理页时用 segment。字符按提取后 Unicode 码点计，start 含、end 不含。PDF rect、vertices 为未旋转、左上原点的 pt，结合 crop、rotation 和 xref 复读。DOCX 只定位正文段落及字符范围，不推算排版页。
- other_versions 只列其他版候选，最多展示四个版本和各四个匹配位置。同行判断仅折叠空白，不能确认前一段标题、对象或语义。对比显示的 context 最长 150 字符，真正定位以偏移为准。另版任何候选均不能替代原始证据。links 需要两个不同来源的明确锚点和语义理由。
- SQLite 库附独立 lookup.py。--kind document 查题名或来源，passage 只按正文匹配，card 可查评论与短上下文。还支持 --source、--doc、--author、--tag、--since、--until。多词默认都要命中，--any 放宽。按原问题拆成短词查询并核对同名误召。零命中不代表不存在。--batch 可给查询数组。
- finish 只自动选择所需字段。补答文件可给 `"_map":{"files":"inventory"}`。同名键覆盖自动投影。长行引用可给 `{"path":"a.md","line":3,"quote":"短引"}`，默认截取前 126 字符。特殊结构、嵌套类型和语义要另行验收。用 `python -B -X utf8 skill/ledger.py verify work/book --root input --result output/result.json --handover output/book` 核对可读原件与交接副本、锚点、SQLite 和常见契约字段。修订保留原值和依据，在新目录复跑，失败可撤回本次副本。

## 按原问题复查

当工单要求 answers 和 handover 时，将 result.json 和同级 book/ 一起交接。问题表使用 id 与 question（也识别 text、query）。补答沿用 id、answer 和 _refs，若无题干字段可自行提供 question。进入交接目录后运行 `python -B -X utf8 book/lookup.py "原问题或编号" --kind answer --short`。优先匹配完整问题或编号，其次按题干字面短语。--current 和 --version 仅筛引文与相应标记，完整回答保留，omitted 标明隐藏的引文数。

checked_quotes 表示与登记索引核过的引文数，零条表示暂无可核原句。索引哈希或原句、版本和位置不符时须取回同批资料重核。读者标记按锚点相交关联，仅同版同字节且解析一致的登记别名可连到现行主件。无法据此验证回答本身或识别语义改写。无对应工单字段时，继续用独立正文与批注检索。

## 依赖与局限

2.4.0 版用 Python 标准库和 sqlite3。PDF 标记需 [PyMuPDF](https://github.com/pymupdf/PyMuPDF)（AGPL 或商业许可），获准安装时可用 `python -m pip install PyMuPDF==1.26.3`。只有 pdftotext 时仅读正文并报告降级。图像和无文字页可用 --ocr chi_sim+eng，需本地 [Tesseract](https://github.com/tesseract-ocr/tesseract) 语言包，OCR 结果待人工核实。静态网页、基础 Word 标注、跨栏阅读顺序、手写、排版断词和压平标记不保证全覆盖。单件上限 128 MiB，无权限或损坏的文件保留失败与恢复说明。


