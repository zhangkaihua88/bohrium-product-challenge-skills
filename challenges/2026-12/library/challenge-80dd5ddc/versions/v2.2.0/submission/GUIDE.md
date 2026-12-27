# 使用与交接 · 2.2.0

把本目录放在 skill/，从干净工作区执行。核心文件为 kb.py、readers.py、evidence.py，用 Python 3.9+ 标准库。仅面向授权的小中型资料库。无外部模型、联网或账号要求。

## 离线示例

```sh
python -B -X utf8 skill/demo.py work/example
python -B -X utf8 skill/kb.py verify work/example/records work/example/delivery --case work/example/case.json
python -B -X utf8 skill/kb.py search work/example/records work/example/delivery "Q=signal"
```

换空目录重跑。示意输入有 Markdown 数据表、跨行 CSV、改名副本、更正通知、禁读件和缺失配置的备份。运行后查看 delivery/result.json。示意输出应为 X9 的 red 条件 6.4 mV，副本不另算，另一有效来源给出 6.7 mV 时不自动平均，数周稳定性缺少可读依据。既能回查表头，也能回查数据行。恢复件摘要与备份相同。

## 指令和边界

1. batch ROOT OUT --case CASE --draft DRAFT。ROOT 是真实库，OUT 不与其重叠。先定权限，再读获准的文件。--deny 目录名可整棵排除，不打开、不哈希；--exclude 排除无关材料。默认排除根层 case.json 和 task.md。--prefer 指明正本，--restore "输出目标=来源" 只做明确授权的副本恢复，核摘要，不覆盖异物。可重复添加。权限不清先隔离，禁止将非授权内容放入策略。不能对外交付索引时，先在 work 临时运行再按许可导出。
2. --registry 指向根内获准的 CSV、TSV、JSON 或 JSONL，列含 path、file_path 或相对路径等路径字段。自动读 id、version、status、access、source、sha256、supersedes、role 等。record 为逻辑条目编号，表头计入。复杂台账用 --policy 指向 JSON，例如 `{"deny":["private"],"prefer":["p.txt"],"meta":{"p.txt":{"id":"A","version":"r2","source":"ledger L3","supersedes":"r1"}}}`。可含 scope、exclude 和 restore。目录模式 * 为一层，** 可跨层。脚本不跟随链接。若是白名单，请用已授权材料建立独立输入区并保留路径映射。
3. 自动从 questions、queries、searches、search_queries、qa_questions 取查询；不支持的布局用可重复的 --query "原ID=检索式"。-k 控制展示数，--only "sub/**" 路径过滤。中英混合分词、词频与长度归一，按样本编号、时间意图和表头重排，分散候选到不同来源。元数据、书目与废止状态只提示证据角色。索引保留每份正本、别名、片段范围及高权重词的频次和首次位置。全文只在内存。负检索需补同义词、原文术语、上下文和反证。后续只读 search 不改成品日志。
4. 引文路径与短引须唯一，重复或长行分块时改用片段号。还可用 `{"$cite":[4,"短句","copy.txt"]}` 指定字节一致别名。chars 是解析行或单元内从 0 开始的半开字符区间。跨行取多条原文，禁止拼成伪引。无权威版本信息时以内容摘要标快照。verify ROOT OUT --case CASE 重建原始片段、核对选择、问题号、常见顶层字段、引用、结果与操作摘要。复杂字段和语义需另核，遇到不兼容格式先在 work 核证再转换。未提供 --case 将跳过自动契约检查。
5. 表格查询也可运行 `measure ROOT OUT "*.csv" signal_mV sample=X9 film=red`。条件和列名精确匹配，去端部空白，保留大小写与前导零。--mode eligible 排除明确过期记录，current 仅显式现行，history 仅历史，all 同看。草稿 $read 或 $measure 可传 mode、files 相对路径或列表、where、field、可选 expect。$read 生成简短答复和回链，$measure 生成完整筛选对象。若指定 expect，必须得到唯一一致值且与预期相符，否则拒绝写入。数值不自动换单位，不从行数推断独立重复。完整对象最多列 12 个值和约 12 个代表片段，跨行证据会补全。
6. 查看 check.json 中的 answer_checks。对可映射的问题，工具会阻止以题录或废止记录单独证明现行数字等明显错误。若契约支持 decision，可明确 supported、abstain 或 administrative。自然语言否定、条件、歧义词和同名样本仍须复核。修订后保留旧包，在新目录重建，回滚仅移除本次新增且摘要未变的副本。

文本支持 UTF-8、带 BOM 的 UTF-16，GB18030 兜底需核对。PDF 优先系统 Poppler pdftotext，备选已安装的 PyMuPDF 或 pypdf，按许可安装 poppler-utils 或 python -m pip install pypdf。物理页从 1 计。扫描、加密、OCR、双栏错序、公式及图像要回原件确认。HTML/XML 使用解析文本块，DOCX、PPTX、XLSX 按段落或缓存单元格定位，不自动求公式。管道表需有分隔行，支持转义竖线；复杂嵌套、合并单元格与跨行 Markdown 请人工复核。单文件上限 64 MiB，Office 解包 128 MiB。跨机重放需要获准原库和相同解析器。
