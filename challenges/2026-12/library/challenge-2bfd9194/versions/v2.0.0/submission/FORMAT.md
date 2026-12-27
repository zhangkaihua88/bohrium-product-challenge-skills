# 文件、规则与验证接口

本地 Python 3.10+，命令从 Skill 根运行，路径可换成任意新工作区。所有 JSON 为 UTF-8。脚本不会覆盖文件。每次构建选独立输出根，源与输出互不嵌套。源树在读取期须静止。

## 一次调用

首选用 transfer.py 调度底层模块。建议直接执行以下命令。

~~~sh
python -B -X utf8 transfer.py SOURCE NEW_OUTPUT RULES.json NEW_ROLLBACK
~~~

末尾可附一个 JSON 文件，将已核实的恢复记录 ID 映射到相对输出根的新路径。调用返回的 inventory、records、index 中 target 已转换为相对输出根。封存库内部、manifest 和原始搜索命中的 target 相对 shelf。根 index.json 的 documents 按文献 ID 组织，每个版本经 sha256 在 objects 找到原文和行号。源有重复或版本时注意检索口径。误把管理表作为文献会污染索引，务必显式分配 controls。所有关键记录均保留在封存库。修复目标、回滚目录与其他交付名应互不重叠。

若已在 Python 中组装规则，可用 from transfer import transfer 后调用 transfer(src,out,recipe,rollback) 获得 inventory、records、searches、report、issues 和 changes 等实际结构。仅调用一次即可，不和命令行重复写同一输出。transfer.finish 根据工单键、类型、ID 集及自定义缺证规则检查交付，可在 work 定制脚本。先确认输出路径、命名及运行预算，复杂结构请自行补充验收。回读工单和实际生成文件才算完成。

## 可直接运行的示例

```sh
python -B -X utf8 demo.py example
python -B -X utf8 library.py build example/inbox example/recipe.json example/copy
python -B -X utf8 library.py audit example/copy example/index-again.json
python -B -X utf8 library.py find example/copy "probe"
python -B -X utf8 library.py restore example/copy example/before
python -B -X utf8 handoff.py make example/case.json example/shelf example/bindings.json example/next.json
```

合成输入由 `demo.py` 在新目录创建。`A/记录.txt`、改名备份、同名的 `B/记录.txt`、行政登记簿两版、管理说明和元数据表形成 7 份文件。示例会演练缺失记录恢复、同名冲突、索引丢失和问答。示意输出为 `7 files 6 contents 7 restored`，正文短语 `probe` 与 `21 C` 联合检索仅匹配 S1 的主文，质量 `8 g` 匹配 S2，行政边 R1→R2。`test-damage` 是故障演练副本，不用于交接。示例中预约的恢复哈希来自合成原件。真实修复必须有独立的预期指纹。

## recipe.json

先读授权。`include` 必填，`case_id` 须与实际案例匹配。其余块按需提供。所有材料路径用源根相对路径和 `/`，含中文或空格可用。不能有绝对路径、盘符、反斜线、冒号或 `..`。不跟随链接和目录联接点。

| 名称 | 内容和证据 |
|---|---|
| `include` | 明确授权的相对目录或文件名数组。路径逐字匹配。全根授权才可用 ["."]。不支持通配符。只访问获准路径及必要父目录，遇链接不跟随。 |
| `auto_recover` | 默认关闭。设为 true 时，从非管理资料找与独立预期摘要相同的备份，保留全部候选，优先按字典序取第一份。显式指定 recover_from 时只核对该副本。 |
| `registered_only` | 仅登记范围内文献进入科学检索。未登记文件如与唯一文献完全同字节，记为该文献的副本。其他未绑定文件归档待查。 |
| `handover` | 可用输出根内目录名或记录 ID 到输出相对路径的映射。目录形式包含 primary、attachment、supplement 及有文献 ID 的 unclassified。无有效字节的记录不会写入当前树。路径冲突时改用显式映射。 |
| `exclude` | 不可纳入库的相对文件或子目录列表，扫描到该项即跳过，不能再作为证据。提前设定根和排除范围，禁止先查看受限文件。 |
| `controls` | 允许留档、仅作管理证据的文件路径数组。可核实引文，不计入科学文献或一般查询。需检索管理记录时给它 `administrative` 角色并通过 `roles` 区分。 |
| `records` | 每行一个 `path`，另可含 `id`、`doc_id`、`role`、`aliases` 字符串数组、`fields` 键值对象、`source`、`field_sources` 单字段来源对象。字段例有标题、年份、DOI、作者、项目、仪器、限制级别、保留期限。只采纳有来源的非空值。以同 ID 多行录入相互矛盾的声明，保留原值并将争议字段设 null。不同身份或版本的同路径材料用不同 ID。 |
| `tables` | 读取相对路径 `path` 的 CSV、TSV 或 JSON 数组。可用 `key` 列表逐层访问 JSON，`map` 将记录键绑定到原列名，`fields` 将字段名绑定到元数据列名，`prefix` 用于源相对路径前缀，`separator` 默认为竖线。来源中 record 计数从第一条数据记录起，不含表头。不同表按相同 ID 与确切路径关联。 |
| `required_fields` | 所有非控制记录必填的元数据名数组。分角色要求应另外检查。 |
| `versions` | 数组，每条含 `from` 旧记录 ID、`to` 新记录 ID、`scope` 和 `source`。允许 administrative、content、publication 或 attachment（主体指向附属件）。`source` 使用下文引文对象。工具核对原文字面、端点、环路和同内容矛盾。须人工判断引文有没有明确支持方向，特别留意否定或仅为管理标签的情况。并列分支不自动选最新版。 |
| `queries` | 字符串列表或查询对象列表。`id` 继承工单，`query` 是单个字面串，`terms` 非空数组优先，`mode` 为 any 或 all（同条记录内），`scope` 为 all、alias、path、metadata、text。可用 `roles`、`documents` 数组和 `where` 字段精确值筛选。大小写与全半角归一，只做字面匹配。保留所有命中，每词取首处，正文证据优先。`path_baseline` 是相同过滤条件下仅匹配原路径的简易参照。 |
| `notes` | 自定规则、字段字典、任务来源和维护说明。勿含凭据。 |

示例表格映射和行为配置片段如下。

```json
{
  "include":["meta.csv","articles","note.txt"],
  "tables":[{"path":"meta.csv","map":{"id":"编号","path":"文件","doc_id":"文献","aliases":"别名"},"fields":{"title":"题名","access":"授权范围"}}],
  "versions":[{"from":"V1","to":"V2","scope":"administrative","source":{"path":"note.txt","line":3,"quote":"V2 replaces V1"}}],
  "queries":[{"id":"Q7","terms":["sensor","21 C"],"mode":"all","roles":["primary"],"scope":"text"}]
}
```

### 归位与冲突

- `target` 是相对 `shelf/data` 的精确目标。可由工单字段批量生成，如 `project/year/type/name.ext`。同一目标遇到不同哈希会停止，人工追加稳定 ID 或摘要后重跑。未指定时取角色、净化文件名、摘要前 16 位和扩展名。相同内容默认共享一份实物，独立指定多个目标时逐份校验。原记录到对象用完整 SHA-256。无工单 ID 时记录以路径为键，文献以内容摘要暂代，须注明身份未确认。
- 手动指定备份时在 `records` 指定预期 `path`、`expected_sha256`、`recover_from`（实际可读的备用路径）、证明来源 `source` 与 `target`。恢复只写副本。错误原件保留在归档中并在清单映射。无匹配哈希则不绑定该记录，返回缺失或校验冲突。修复前后分别见 `observed_sha256`、`sha256`、`state` 和事件。缺失源路径不会出现在原状恢复树。
- 非常规表格（仅按别名关联、BibTeX 等）先在 work 做带行号的确定性转换，逐项核实，不基于相似度直接改写。缺字段不能靠文件名、文件修改时间补造。权限模式与可读测试不代表法律许可或 ACL。所有输出继承输入最严格授权，私有本地目录内处理。

### 异地恢复

从发送端输出的 audit.json 另存 seal_sha256，接收端只复制 shelf。运行以下命令，传入真实的独立摘要。接收端须具备兼容的 Python 和相同文本提取环境。

~~~sh
python -B -X utf8 transfer.py receive COPIED_SHELF EXPECTED_SEAL_SHA256 NEW_ROOT
~~~

命令先核对封存摘要与所有内容，再从副本重建索引、查询、指定交付树和原始树 before。仅重放文件操作，不恢复宿主另写的 result.json、人工释义或外部系统。根目录 changes.json 列实际操作、当前视图摘要与未决事项。索引命中 source 指向有证据的实际文件，registered 保留逻辑路径。原件模式、属主和 ACL 无自动重设。未确认签署来源时，哈希只能核对传输完整性。

### 产物与故障处理

`manifest.json` 列明目录、空目录、文件、模式、mtime、字节、哈希、链接跳过、失败和源→目标映射。`catalog.json` 保存独立记录、原声明、文献分组、跨条目元数据差异和同名别名歧义。`relations.json` 记录显式边及差异，另附候选对（前 4 万字符，英文词或汉字三元组的 Jaccard ≥0.45，少于 5 个不同三元组不比，文本对象超过 80 跳过）。`tree.json` 为真实文件列表。`index.json` 按摘要保存正文页行和记录，`searches.json` 为实际查询证据。`summary.json` 记问题及统计，`events.jsonl` 记复制、校验、恢复和异常。`recipe.json` 存机器可复跑规则。`seal.json` 为其余全部文件的 SHA-256 快照；独立保存 audit 返回的 seal_sha256。摘要用于发现损坏，不保证来源真实性。

读写异常、空间不足、权限不足先看标准错误与清单事件。无 seal 的目录不能交付。修复问题后另建新目录重跑，对照每个源摘要。`audit` 拒绝缺失、额外或改动文件，重播每次查询。若仅索引损坏，先核实独立封存摘要，执行 `python -B -X utf8 library.py rebuild STORE NEW_INDEX.json`，重新提取并核对原摘要和查询。原件受损须另找可信副本。`restore` 仅按原路径还原字节和空目录；不恢复链接、时间、属主、ACL 或权限模式。恢复树不与已有目录合并。若需要迁移包，可打包完整 shelf 并在独立位置安全解包后验证。

完整文件流式计算摘要，文字索引限每件 8 MiB 的 UTF-8 或 UTF-16 BOM 文本。PDF 需本地 Poppler `pdftotext`（可选，按系统许可），每件转换限时 35 秒，输出限 8 MiB。行号为提取结果中的物理行，页从 1 起，空白行不入索引但占行号。不可读图像、超限、未解码、无文字层等列入摘要，不能据此断言未出现某内容。需要时依实际环境在 work 另行提取并保留页图、坐标和复核记录。仅能处理获准、规模适配本机内存的目录，未提供远程上传、自动 OCR、档案解压或用户权限变更。

## bindings.json 与输出检查

`result` 完全遵从原字段名、类型、层次与顺序约定，可直接填写经核实的对象，或使用唯一键 `{"$use":["records",0,"target"]}` 引用对应真实值。可用首项有 manifest、inventory、catalog、records、tree、summary、relations、events、searches、evidence、report。嵌套访问用键或从 0 开始的数组位置。`evidence` 用确切记录 ID 或唯一绑定路径，页默认 1。正文 `quote` 必须是同一行的连续原句片段。多行按多条提交，另保留问题 ID。`coverage` 将每组答案或查询与工单完整 ID 集比对，`artifacts` 相对候选 JSON 的目录。以下为接口示例。

```json
{
  "evidence":[{"id":"M1","page":1,"line":2,"quote":"calibrated at 21 C"}],
  "result":{"status":"complete","records":{"$use":["records"]},"answers":[{"qid":"Q1","answer":"21 C","evidence":{"$use":["evidence",0]}}],"sources":{"$use":["evidence"]},"limits":["Illustrative data only"]},
  "coverage":[{"field":"answers","id":"qid","expected":["Q1"]}],
  "artifacts":["shelf/index.json"]
}
```

`case_id` 从原案继承。对不规则自然语言契约用 `keys` 明确列出全部输出名。工具核对常见 JSON Schema 类型、必填字段、最短数组、枚举、引用、清单及选定产物，不作完整 Schema 验证或语义裁决。缺资料、不能判定、执行失败要分开标注。提交前人工逐项比对来源和事实，不要用空壳、约束文字或示例代替原案结果。
