# 复验与交接 · 2.4.0

适用于有原库读取与交接许可的小中型科研资料。把 kb.py、readers.py、evidence.py 放同一目录。基本流程只需 Python 3.9+ 标准库。无授权、无原件的情形不能凭文件名补写科学内容。

## 运行一个合成示例

在干净目录执行。第二次演示换空目录。

```sh
python -B -X utf8 skill/demo.py work/example
python -B -X utf8 skill/kb.py verify work/example/records work/example/delivery --case work/example/case.json
python -B -X utf8 skill/kb.py measure work/example/records work/example/delivery "data/*.csv" signal run=ZX34 --as-of 2025-02-20 --to-unit mV
```

示意输入有项目别名、测量编号、批次表与分期记录。预期结果为 2 月的信号 0.0062 V 换算为 6.2 mV，3 月值不作为 2 月依据。示例实际恢复一份设置文件，并用原库复查问答。真实任务按 SKILL.md 走两步。

## 范围、版次与检索

- batch ROOT OUT --case CASE。ROOT 是真实资料根，OUT 独立且不得覆盖既有索引。--registry 只能读取获准台账，可用带 path、relative_path、file_path 或路径列的 CSV、TSV、JSONL、JSON 数组或路径映射。识别 id、version、source、status、access、sha256、supersedes、role 等。record 是逻辑记录号，表头计入。异构台账先核实后用 --policy 指向 JSON，如 `{"deny":["private"],"prefer":["a.txt"],"meta":{"a.txt":{"id":"A1","version":"r2","source":"register L3","valid_from":"2025-01-01","valid_to":"2025-02-28"}}}`，另可含 scope、exclude 和 restore。
- 禁读整目录用目录名，允许列名但禁止读文件用 locked/*。* 一层，** 可跨层。不跟随链接。根部的 case.json 和 task.md 默认排除。白名单请准备获准的独立资料根和原路径映射。禁读优先，自动识别仅作补充。--restore 目标相对 OUT，来源相对 ROOT。异物不覆盖，核对哈希后才回滚本次新增副本。
- 识别 questions、queries、searches、search_queries、qa_questions，其他布局用 --query 补查。search ROOT OUT "ID=terms" 可加 --only "sub/**" 与 -k。检索使用大小写归一、中文双字组、词频和长度加权，优先覆盖不同来源。文件名和元数据只作线索。登记过的原件优先于未登记的同字节副本。仅短行中的较少见字母数字编号用于跨文件联查，最多向外两跳、十条候选。编号复用、否定语句和同名实体可能产生错误关联。长段、纯数字或不同拼写请人工补查。索引留正本、字节别名、词频与首个位置。复查全文仍需原件，完成后 search 不再改写日志。
- 单个完整日期可提示 inside、outside、undated、ambiguous，分别表示登记范围内、范围外、无日期、范围存疑。valid_from 起始日含当天，valid_to 或 valid_through 截止日含当天，valid_until 截止日不含当天。实际定义不同先按工单映射。仅明确的有效期可用于这项判断。多日期、相对日期和更正追溯要分别核对。

## 读数和引证

支持 CSV、TSV 普通单行记录。measure 命令用于精确核对列条件。若契约允许结构化对象，草稿字段可写 `{"$measure":{"files":"data/*.csv","field":"signal","to_unit":"mV","where":{"run":"ZX34"},"as_of":"2025-02-20"}}`。列名和条件去除端部空白后精确匹配，保留前导零。时间需 YYYY-MM-DD；省略时，同一题下有明确单日时可自动附加，已按表中日期列匹配该日时不重复筛选，混合日期和多重条件请手动拆分。as_of 优先于目前状态；缺必要端点的匹配记录会标记证据不全。无日期时 mode 默认为 eligible，排除明确废止，另可用 current、history、all。expect 可选，非唯一、缺证或不符时拒绝保存。识别 unit、units、单位及更具体的字段名_unit。优先按 to_unit 比较，否则用首个有效行的单位。相同记号可以直接比较；换算只在已知同量纲间采用十的整数次幂，大小写有意义。支持常见 SI 前缀 p/n/μ/u/m/k/M/G 与 Pa、Hz、V、A、Ω、s、m、m/s、g、L、mol、mol/L、g/L 等，并识别 M、mM、g/mL。不得靠此推断摩尔质量、温标、百分数口径或原文未标明的单位。单位缺失或不兼容需复查；qualified 表示限值或未定量，value 留空，原始记号与单位留在 qualified_observations。冲突不取平均。输出至多列十二个不同值和约十二个代表片段。复杂跨行表需另用原生工具。
 
引文 chars 是行或解析单元内零起始、末端不含的字符区间。重复短语按首次定位，有歧义须扩大上下文。`{"$cite":[4,null,"copy.txt"]}` 可定位同字节别名。版本未知时标内容快照。verify ROOT OUT --case CASE 会重放检索、读数与副本，检查结果及附表指纹。仅核常见顶层字段和可识别的问题 ID，answer_checks 提示明显的版本错配。若原契约另有格式，在 work 核验后再转换，不强行修改原契约。科学判断与附件内容仍须独立复核。

文本支持 UTF-8、带 BOM 的 UTF-16、GB18030 兜底。Markdown、JSONL 和文本按物理行，长行分段。PDF 优先 Poppler 的 pdftotext，也可用预装 PyMuPDF 或 pypdf，按许可安装 poppler-utils 或 python -m pip install pypdf。物理页从 1 计。HTML/XML 按文本块，DOCX、PPTX、XLSX 用标准库读段落或缓存单元格。图像、公式、合并单元格、加密、扫描及 OCR 需回原件确认。单文件 64 MiB，Office 展开 128 MiB。新版本请在空目录重建，保留旧结果和同版本解析环境。
\n## 整段回读\n\nfinish 将落盘的逐题正文、限制与摘要一起展示。对显式减法和差值表述、明确声称同批的样品和参比，会检查可识别的矛盾。配对可引用包含批号列的表头及双方记录，或能证明两者配对的直接原文。缺少联结时写明缺口，把同表读数比较与已证实的同批比较分开。不是所有语言表达都可自动判别，仍需核对全部字段。\n