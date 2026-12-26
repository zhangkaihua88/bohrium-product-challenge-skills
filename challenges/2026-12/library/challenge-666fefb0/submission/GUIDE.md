# 交接手册 · 1.0

运行依赖 Python 3.10+ 标准库。PDF 自动试环境中已有的 PyMuPDF、Poppler pdftotext、pypdf 或 PyPDF2；其中一个能解析即可。如有安装权限可选用 `python -m pip install pypdf`。离线缺依赖时登记 no_pdf_reader，不解释为扫描件。不需要外部 API。适用已授权、本地可读、能容纳一份副本和一次临时恢复的资料库。

## 示例

见 examples/。在技能目录运行以下命令，demo-work、demo-out、demo-restore 使用互不包含的空目录。

```
python -B -X utf8 desk.py scan examples/raw demo-work
python -B -X utf8 -c "import shutil; shutil.copyfile('examples/plan.json','demo-work/plan.json')"
python -B -X utf8 desk.py build examples/raw demo-work demo-out
python -B -X utf8 demo-out/shelf.py find demo-out tag:湖泊 tag:声学
python -B -X utf8 demo-out/shelf.py verify demo-out
python -B -X utf8 demo-out/shelf.py restore demo-out demo-restore
```

示例预期见 examples/expected.json。原输入只读。前两条路径共享字节，但仍能恢复出两份原名，非正式案例。手工改分类前备份既有计划和结果。

## 接口

- scan 在工作区写 inventory.json 和每份文件的文本视图（跳过空行，L 为原文本行，PDF p 为物理页，HTML/Office 用提取块或段落编号）。文本支持 UTF-8、带 BOM 的 UTF-16、试读 GB18030，后者需人工复核。PDF 仅读文本层，未做 OCR；混排、截断、乱码需核原件。DOCX/PPTX 只取主文或幻灯段落，未展开图片、公式、评论、图表等。每件最多取约 400 万字符建索引。压缩包、表格工作簿、未知二进制文件保留原字节，需另行检查。无权限和链接跳过，权限字段为扫描时的 mode，不等同完整 ACL 或公开授权。
- W/plan.json 的可选 rules 是标签到同义短语数组的映射。未明确给 tags 时，按靠前 250 个非空行内的实义命中给候选标签，遇参考文献标题停止，过滤简单否定和英文子串。逐件审查语义，否定范围、隐含时态和多义词仍可能出错。推荐手写 support 映射，键即标签，值为各自逐字证据。也可给 tags 数组，此时每个标签须直接出现在本件 evidence 或命中规则，跨语言和同义词请用 support。用 reason 说明语义。字段修订用 field_quotes 指明出处。跨文件证据仅接受同字节文件，或明确列在 aux 且在引用行可定位本 ID 或文件名的记录。词义及声明本身由操作者核查。vocabulary 限定可用标签，允许无主题的特殊工单可设 allow_untagged 为 true 并给出处。confidence 为 low 或 hold 非空都进待核。对于既有标签又有版本争议的记录，标签可检索且保留审查标志。
- 默认 levels 为 ["primary","kind"]，template 为 "{author}-{year}-{title}"。变量支持上述字段及 id、journal、doi、version。缺作者、年份、标题分别改用佚名、n.d.、原文件名干，字段本身仍为 null。保留原后缀，清理跨平台禁用字符，按 UTF-8 字节截短，撞名追加内容摘要。逐条 dest 可直接指定 library/ 下完整相对路径含后缀，优先于待核路径；请只用合法、安全的文件名。默认路径为 library/主主题或待核/类型/规范名。
- 正常工单先用 items、relations、queries、answers，额外顶层字段可写在 extra 对象。工单字段结构特殊时，建库后按原约定转写 result.json，另存自定义报告。使用 case_id 原值。程序只检查原契约可识别的顶层键，任务正确性、证据含义和嵌套类型由操作者核定。

## 交付与恢复

- inventory.json 所有目录和物件，plan.json 决策，catalog.json 每条元数据、原路径、证据与目标路径，catalog.tsv 可筛选，relations.json 关系方向，changes.jsonl 搬入前后 SHA-256 与操作，verify.json 复核，recovery.json 恢复演练，lookups.json 真实查询，result.json 汇总。状态有 filed、review、duplicate、skipped、missing。封存后修改 result.json 不会自动更新底层索引。
- 在交付根运行 `python -B -X utf8 shelf.py find . alias:旧藏号5`。也可用 id:、tag:、doi:、year: 精确匹配，或 text:、title:、path: 等子串匹配。参数用空格分隔并取交集，含空格的参数加引号。多条件必须落在同一登记项。全文检索先用二元字符倒排召回，再核对同一行子串，返回原 ID、主件 ID、目标和命中位置。缺件也可命中元数据，须核实 target。
- 保留完整交付请复制整个输出目录。需要独立迁移核心库时，在交付根运行 `python -B -X utf8 shelf.py migrate . ../shelf-copy`。该命令逐一核对整理副本和工具清单，只带走建库工具生成的核心文件及 result.json，不含其他自定义附件。先运行 `python -B -X utf8 shelf.py verify .`。若索引丢失，可从 catalog.json 和分类实体执行 `python -B -X utf8 shelf.py reindex .`，再重试旧名和关键查询；若索引已经损坏，先保留损坏版并在干净副本中重建。不同 PDF 解析器可能改变行号和索引。verify 校验实体与目录记录，不能证明目录记录本身未被恶意篡改。
- 在交付根执行 `python -B -X utf8 shelf.py restore . ../restored`，从分类副本恢复每个原相对路径及字节。对比每条 expected 与 sha256，copied 为新复制，reused 为目录内已有相同内容，matched 是哈希一致总数。缺件等只列 unavailable，冲突 blocked 并继续其他文件。恢复目录须在交付根和输入外，建议空目录。不会复原空目录、权限 ACL、时间戳、外部账户或侧表。若要求回退，切回未动的原库或已验证的还原树，保留交付副本供核对。
- 保持输入冻结，单写者操作。重复命令复核现存字节并复用，换输入或计划换新工作区与交付目录。传输中断后用同一命令续跑。碰到残片、改写或文件名冲突先保留现场，再到空目录重建。若目标不可写或 build 中断，先报告异常并从盘点清单输出可证实部分。原件缺失要索回，有权后再读加密/受限件。对外共享前检查分类副本、全文索引、摘录和原文件名是否获准。
