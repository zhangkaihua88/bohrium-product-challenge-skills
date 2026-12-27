# 运行和复核

在含 ledger.py 的目录，输出选未占用的同级目录。输入全文为自写示例，日期与人物虚构。

```sh
python -B -X utf8 ledger.py build examples/input demo --plan examples/plan.json
python -B -X utf8 demo/lookup.py 冷却 --kind card --tag 采样
python -B -X utf8 demo/lookup.py --kind card --include-review
python -B -X utf8 ledger.py verify demo --root examples/input
```

示意输出。m1 以“东站，”区分重复句，命中第 2 行，保留读者疑问。m2 有第 2、3 行两个候选，进入复核。问“东站能否缩短冷却”，两份记录均不足以确认。核对时检查普通卡片命中一条、含复核卡片两条、正文复读一个区间。
另可运行 `python -B -X utf8 examples/selftest.py WORK`，WORK 为已有可写目录。测试在临时副本中比较首处匹配，追加旧版本、错引和遗失的别名，再查现行、恢复副本并逐字核对。通过则打印 Synthetic tests passed。

## 输入映射

inspect 默认只列目录中的文件名，并显示 case.json 和 task.md。--show 后跟一个或多个获准的相对文本路径，只显示这些文件，不自动代查权限。默认每份预览 5000 字符，truncated 时可用 --limit 增加，或分段读原件。build 的 --overview 会列明关键定位和检索命中。plan 中 queries 可直接存放下文批量查询数组，构建时在交接库（未交接时为临时库）运行，结果存入临时目录 hits.json。

plan.json 仅作本次读取配置。先查工作单和访问说明，勿把资料全文或无关字段写入配置。如有禁读项，先列 deny，路径用输入根相对路径。例子假定输入里有 samples/paper.txt 和 samples/log.tsv。

```json
{
  "auto": false,
  "deny": ["sealed", "private/*"],
  "sidecars": {"samples/log.tsv":"marks","admin.md":"instructions"},
  "bases": {"samples/log.tsv":"samples"},
  "legend": {"yellow":"待核"},
  "documents": [
    {"path":"samples/paper.txt","doc_id":"d","version":"draft","status":"obsolete","aliases":["旧题名"],"basis":"admin.md L4"},
    {"path":"samples/new.txt","doc_id":"d","version":"r2","status":"current","basis":"admin.md L4"}
  ],
  "reviews": {"h7":{"purpose":"采样约束","summary":"仅限东站","follow_up":"查西站的记录"}},
  "links": [{"left":"h7","right":"h9","type":"same_protocol","basis":"两处列出同一采样步骤，采集站点不同，仅作方法比较"}]
}
```

* auto 默认导入 case.json 下常见 files、documents、materials、metadata、marks、annotations 等数组和已识别的独立清单。显式 sidecars 可指定 documents（登记表）、marks（批注表）、instructions（只登记文件）、content（当正文）。bases 将该表行的相对路径解释到指定目录。遇到异名字段、嵌套路径或散文说明，设置 auto 为 false，按原资料映射为 documents、marks 数组，写明来源行。不要凭文件名补版本。管理说明若需要检索，保留为 content。
* documents 每行给 path，可带 doc_id、version、status、title、author、date、tags、source_url、permission、expected_sha256、aliases。管理版本按给定文献号单独归组，current、active、latest、现行、有效或当前才进入 --current。别名用于查找，不自动把历史路径当作有效原件。恢复时需要完整 SHA-256 及现存可读同字节副本。现存但冲突的文件保留不覆写。
* marks 每行可含 id、path、type、author、date、quote、prefix、suffix、page、line、comment、color、tags、version、doc_id、sha256。路径不明时仅在给出文献号且仅有一个相符记录时自动绑定。保留输入行与表内位置。工具按原文逐字比较，仅折叠空白，不能凭数字相近或编辑距离强行定位。标签可为数组。legend 只用明示图例。reviews 按唯一批注号补充整理者归纳，links 只接受两个有锚点、异源、标识唯一且附理由的端点。脚本核对结构和出处，语义仍由整理者阅读判定。
* 缺导出批注时，先核原文件是否有原生标注。按需要将自行选取的真实原文作为 type=agent_excerpt，附 purpose、agent_summary 和精确位置。不能命名为原读者批注。原有权限不足、资料未提供、已读仍无法确定三种情况分开记。
* 若登记表里单独给出的权限是自然语言或非标准字段，以手工核对后的 deny 为先。不要只依赖自动识别。脚本不跟随文件系统链接，不登录或请求外网。输入和输出目录必须分离，单个文件上限 128 MiB，超限另做授权分卷。

## 输出与定位规则

命令行 build 同时生成精简的 brief.json 供编写工单结果。默认留在临时目录。--handover 指向单独全新目录，仅导出检索工具、索引和获准复制的文档，逐件复算哈希。相对路径 output、target 以该交接目录为基准。若同族状态词无法明确归类，--current 暂不返回该族。审批说明能证实某个值的含义后，可设置 `"status_map":{"指定为现行":"current"}`。published 本身不能说明当前有效性。

| 位置 | 交接用途 |
| --- | --- |
| ledger.json 的 directories、inputs 和 inventory | 物理目录、输入文件、资料登记含缺件。mode 为系统模式，permission 来自登记。declarations 回指原行，sha256 为字节指纹，streams 为可定位文本流的 UTF-8 指纹。 |
| cards | id 与外部 mark_id 分开。original 保留标记字段，origin 指明文件、原生序号或数组指针。evidence 可由 anchors 各段 exact 复核。note 中摘录、原读者意见、本次归纳、后续复查分列。candidates 和 other_versions 仅供复查。 |
| edges | same_declared_work 为登记同族，same_bytes 为同内容，recovered_from 为复制方向，另有经核对的双端关系。不要把字节差异解读为科学修订。 |
| operations、issues、status | 实际读取、复制、索引构建，未完成项及补救。processed 仅说明工具处理完毕，partial 须保留限制。 |
| plan.json、library/、index.sqlite、lookup.py | 本次映射、可选交接副本、实际查询库和独立 CLI。SQLite 的 records 存每个文档、正文行块与卡片，grams 为可选三元组全文索引。 |

文本流位置 start 起点含，end 终点不含，以 Python Unicode 字符计数。page 是物理页（PDF 或换页符分段）、line 是段内行号，均从 1 起。没有可靠分页时用 segment、行或 Word 的段号。PDF 原生矩形和四边形使用 PyMuPDF 未旋转页面坐标（左上原点，单位 pt），结合 crop、rotation 和 xref 回看。多处联合高亮逐段保留，显示省略号仅作分隔。钢笔、便笺没有明确文本范围时只保留标注和位置。确认双栏阅读顺序、转角和连字需回看页图。DOCX 只读主体的基础标注，不推算排版页，网页只读静态标记和可见文字流。不要将重排后的网页字符偏移当作 HTML 源码索引。

## 实查、复读和维护

使用 `python -B -X utf8 demo/lookup.py --help` 看所有选项。空格分词默认全部匹配，--any 放宽。--kind passage 查正文，--kind card 查批注。--doc、--source、--version、--author、--tag、--since YYYY-MM-DD、--until YYYY-MM-DD 可组合，日期过滤跳过日期不全的项。--current 与 --include-review 分别控制现行和待核。索引对 NFKC、大小写及空白做归一。passage 仅按正文匹配，题名、DOI 和目录名请查 document。card 同时搜读者批注与短上下文，body_terms 才是引文中出现的词。相关度仅用于排序，回答必须回查实际命中位置。短词、跨行和超长行分块边界可能漏检，拆分查询，核对原文。重复哈希只算一份证据，别名召回另记。

把形如 `[{"id":"q1","query":"冷却","kind":"card","current":true},{"id":"q2","query":"夜航","limit":3}]` 的查询写入 queries.json，调用 `python -B -X utf8 demo/lookup.py --batch queries.json --save hits.json`，保存到新文件。批量选项用下划线（include_review、any_term）。逐条记录原问题、执行检索词、候选与排除理由、保留位置、回答和适用范围。查询是筛选，命中读者问题本身不能支持肯定答案。

脚本版本 2.1.0。标准库含 sqlite3 即可启动，无法使用 FTS5 三元组时以同口径逐行查找。需原生 PDF 标注且允许安装时可用 `python -m pip install PyMuPDF==1.26.3`（[PyMuPDF](https://github.com/pymupdf/PyMuPDF)，AGPL 或商业许可）。未安装时使用已有系统 pdftotext 只抽文本。图片或无文本页需预装 [Tesseract](https://github.com/tesseract-ocr/tesseract) 及相应语言包才可启用 --ocr chi_sim+eng。OCR 仅作待核，保留词置信度及渲染像素框，PDF 默认二倍缩放。缺引擎、无文字、缺密码、扫描手写等须列出待人工核实页。不能保证识别笔迹或压平的高亮，不能凭低置信文本自动校正位置。

复跑使用同一输入、plan、参数和实现。verify 检查可读输入哈希、交接副本、索引完整性、卡片与可重抽的引文片段。加 --result 时检查案例 ID 及常见契约顶层键和基础类型。--handover 复读移交后的检索代码、数据库、恢复件。自定义嵌套约束、操作授权和证据语义需另行核对。修改 plan 后在新目录重跑，记录旧值、新值、依据、修改人或工具与差异。复读失败保留先前可用版本，撤回本次派生副本即可，不回写输入。

## 版本、原始批注和交付边界

### 一次完成建库与组装

已读完工单和证据时，build 加 --result 生成最终文件，补答可以写在 plan.reply 内，也可以单独给 --reply。要先查询再作答时，使用 SKILL.md 中的两步流程。两种方式都检查原件哈希、恢复件、已定位批注和标准回答引文，不必重复生成索引。预览索引使用 --overview，实查用交接目录的 lookup.py。仅查验交接件可独立运行 `python -B -X utf8 output/book/lookup.py --audit output/result.json`。返回 checked 计数，字段形状不符合时不计入。数目少于预期要回到工单逐条核对。它检查登记身份、可识别的卡片、标准来源定位和文件哈希。验证完整原件还需用 ledger.py verify 并指明输入目录。脱离原始资料的字节复核不能证明真伪或语义。

工单要求制卡且没有现成批注时，在 queries 项里配 capture。设为 true 将 query 当作确切原文，或者直接给 capture 指定原文。只在可读、无身份冲突和非 OCR 的原文中按 doc、version、current 和精确 source 路径限定。不能将多个分开的搜索词冒充逐字引文。唯一位置会产生 excerpt-查询号，type 为 agent_excerpt，保留来源、用途与校验状态。多个位置暂缓选择。对应 answers 的 _refs 可写 @excerpt-查询号 或 @原批注号，要求该卡唯一、已定位、单一连续片段，多段标注分行引用。

### PDF 和检索边界

- PyMuPDF 提供行框与文本块时，跨行引文须在同一块中，方向与间距相容。rects 是供复读的整行框，原生标注本身的位置仍看 original 中的 rect、vertices。跨栏和被切为数块的真实引文可能转入待核。
- 断词只处理受限的小写英文行末连字符及少数排版连字，保留未经改写的 exact 和物理偏移。pdf_wrap 标志需要复查，原文的真连字符和术语拼写不能仅凭换行推断。正文实查可跨物理连续的相邻两行，页边、三行以上分词或过长单行可能漏检。
- 从第一页前部明确的独立 DOI 标签提取文献标识及其所在行。缺乏明确标签不猜测。doi: 或 DOI URL 可映射到唯一文档，同版同字节副本保留原来路径。多版本共享标识仍须阅读登记，不凭 DOI 推断具体版次。


支持 [W3C Web Annotation](https://www.w3.org/TR/annotation-model/) 的常见文本子集。target.source 只按已登记路径、来源或唯一别名解释，网络地址仅作比对，不打开。TextQuoteSelector 结合 TextPositionSelector、前后缀、页和行交叉核对。字符坐标按当前物理页或单个文本流的 Unicode 码点计，从 0 开始，左闭右开。只有位置没有原文、位置越界、与引文冲突、跨页没有页号或多个目标均待核。使用 UTF-16、字节下标、不同换行或网页排版偏移时先显式转换并记录。creator.name、commenting、tagging 分列，原导出保留在工作台账。数字前后缀有保护，避免截掉符号、小数或相邻数字。范围符、千分位和科学计数法需人工复读。

同族一个明确现行且版本号、哈希完全相符时，副本卡片能被 --current 找到，current_copy 指向现行路径，path 仍为原副本。仅同一版本号但不同字节的副本暂停采信。同族新旧正文对比最多展示四条行差异和各 120 个字符，超长文本或截断会标记，OCR 不参与。位置对照只便于回查。lookup.py 的 body_terms 标明实际正文命中词，--short 可压缩查询证据。

finish.py 读取工作目录、输入根、补答 JSON 和全新结果路径。标准键自动从 brief 取，_map 将工单键指向 brief 键，附加字段来自补答对象。补答会覆盖同名字段，避免重复填入数组。对常规 answers[].`_refs` 提供行级复读，支持相对路径加 #行 或 #页/行，亦可写 `{"path":"a.txt","line":2,"quote":"逐字短引"}`。长行、同一行多块或跨页歧义须指定明确片段。原文由索引读回，默认截取前 126 字符，clipped 代表仍须回看全文。无法唯一定位会拒绝写出，先核原件和索引或改用自定义证据结构，拒绝项留痕。文字式契约、嵌套约束与特殊工作流按任务自行投影，不强行适配。


