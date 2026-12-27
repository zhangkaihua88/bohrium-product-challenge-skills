# 段落到有向图 · 2.0.0

适用于有独立来源与段号的论文 JSON。由当前阅读 Agent 标注科学语义，脚本不接入其他模型。所有运行代码与合成样例均在本目录内，Python 3.9+ 标准库即可。按当前目录运行下面的示例命令，也可以给脚本和输入传绝对路径。

## 最小可复现实例

```sh
python -B kg.py read examples/input scratch
python -B kg.py build examples/input examples/notes.json demo
python -B kg.py check examples/input examples/notes.json demo
python -B selftest.py scratch
```

**示意输出，合成数据**。8 个节点、7 条边、19 个证据锚，4 个查询依次命中 1、2、0、1 条。甲文对相同条件给出 8 与 9 mV，两条边都留下。乙文的 4 mV 来自另一个样品和温度。IR 的两种定义均能找回，直接降噪无命中，excluded 中列出被排除的二手转述。自检在指定的 scratch 内用长格式复测 6 个查询。

## 首选短标注

用 [notes.json](examples/notes.json) 的 facts 列表，直接写原文词面与关系。read 展示来源、段号与程序切分的句序。@1 指该段首句，只用于工作定位。省略 @句序 则取全段；长段可在第五个字段中加 quote 指定唯一短引，必须包含两端和限定值。句序按中英文标点估算，缩写、公式及跨句指代须回看整段。source_id、paragraph_id 总是来自原文。index 仍提供原来的逐段视图。

第五项是可选对象，mode、id、quote、note 为控制字段，其他均为原文限定值。行号默认从 e1 起，手工指定 id 可固定边编号。direct 的 method、technique、instrument 经 measures 关联具体结果且明确写 sample 时，产生相同语境的 applied_to 边。若这不是原文含义，请换准确谓词。给限定值使用同名键，尤其 sample、condition、temperature、dataset、time、group、load。路径拒绝这些已知键互相矛盾的连接；未经单位换算的等价条件也可能被保守隔离。缺失键不能证明条件相同。

按论文和词面建立局部身份，数值与论断按事实隔离。全称括注只有在首字母可以核对时才自动使用，其他别名用 aka 并先写全称。same 明确授权按同类全称对齐，匹配时忽略大小写，元素、单位、基因符号等大小写敏感词不用此项。若同篇同词多义、实例名重复或一个事实必须多段支撑，请用下文带局部 ID 的长格式，勿与 facts 混写。两种格式的 queries 均可使用词面或 ID，重名需加 source_id 或传局部 ID。别名命中的 usage 仅来自该篇，other_sources 是同一概念在其他论文中的补充定位。

build 自动回读所有已关联原件。audit.json 的 also_in_original 是可与独立原件逐段对齐的证据数，不能把多种文件格式视作独立重复。result.json 默认用 evidence_ids 指向证据表，同时保留各节点和边的直接短引。需要完整内嵌副本可设 compact=false。graph.json 提供完整属性和证据。

## 索引、布局与失败处置

1. 原始 case.json 必须含 case_id。读取清单的 sources、papers 等集合，用明确的来源字段、清单文件关系、独立文献 DOI 或题名对应文件。多格式同文只算一次。校验 manifest 中哈希的适用对象，input_sha256 是实际输入字节指纹，declared_hash 是清单原值，两者对象可能不同。工具不会自动宣称校验了出版商原件。不要把根作者复制给其他篇。
2. 自动扫描标准文件名，段落可位于嵌套 sections 或 paragraphs，支持段落数组和按段号索引的对象。核对 inventory.json 的 unassigned、warnings、来源数以及各篇段落数。检查来源同名、同 DOI 多文件以及异文同段号。按 source_id 与 paragraph_id 双键索引。相同键不同内容的段落会隔离，绝不靠一条相同模板句判别全文归属。
3. 非标准布局可在工作目录写 layout.json，给 read、index、build、check 都加 `--layout 工作目录/layout.json`。下例路径相对于输入根，每个文件一个配置，pointer 为 JSON Pointer，combined 文件必须有可靠行级或分组来源。
   
```json
{"files":[
  {"file":"text/corpus.json","combined":true,"pointer":"/entries","id_key":"anchor","source_key":"paper","text_key":"sentence"},
  {"file":"raw/one.json","source_id":"paperA","pointer":"/sections"},
  {"file":"raw/two.json","source_id":"paperB","pointer":"/sections"}
]}
```

只依据清单与正文确认的映射选文件。未解析的原文件仍应检查。若同一段采用多种 ID，以任务要求的汇总段号为准，回读独立原文，保留映射说明。不要用自造段号冒充组织方 ID。段号含特殊字符可用 [来源,段号] 作为锚点。引文可用字符串，或 [起始位置,结束位置] 表示原字段中从 0 起的 Unicode 字符半开区间。字符串仅容许连续空白差异，始终输出原始切片。相同词多次出现时用区间指定。最长引文 550 字符，优先一个完整短分句，勿删否定或条件。

4. 若资料不存在、只给图片或 PDF、解析失败、无段号、来源无法判定，明确分别报告缺件、技术故障或歧义。此版只直接处理段落 JSON，XML 供上下文核验；若另有 PDF 需单独用可用工具检查文字层和真实物理页，不能将页码混作本任务的段号。若输入仅部分可读，先提交可确认的部分。plan 可写空的 nodes、edges、queries，保留真实 topic、changes、uncertainty、limits、fields。若 case.json 也不可读，按能确认的标识和实际故障交付说明，标识缺失时不擅自编造。
5. 故障退出 1，先查看首个错误，修正并重跑。退出 2 表示结果已写出但契约存在缺口。若目录已有较完整结果且新执行会降级，转到工作目录排错，保留旧输出。文件逐个原子替换，整组并非事务；中断后执行 check 并重建。仅在确知旧输出可替换时使用 --replace。

## 自定义局部 ID 的长格式

当短格式无法表达同篇同名异物或复杂指代时，用 [plan.json](examples/plan.json) 的独立标注。nodes 行为 [局部ID,类型,锚点,原文词]，aliases 为 [局部ID,锚点,别名,理由]，align 为 [merge 或 separate 或 unresolved,主ID,另一个ID,理由]。edges 行为 [边ID,局部起点ID,谓词,局部终点ID,锚点,逐字短引,mode,限定对象]。合并前的局部 ID 也用于写边，借此检查篇际错接。changes 写本次改动列表。

详见 [完整标注](examples/plan.json) 和 [入口](SKILL.md)。所有科学节点均须有论文中的称谓、测量短语或结论原句。作者只有在允许的定位范围能找到原文时才建节点，否则在 sources 分篇保留元数据。优先建立方法—作用对象—观测指标—结论链，数值保留单位、误差、参照、分母、时间和条件。材料缺失时在 uncertainty 写具体遗漏，不能用空关系填充数量。

|类型|含义和对齐原则|
|---|---|
|method、technique、process、software、theory|通用方法、技术、过程、软件名、理论。相同品牌不代表相同版本或部署|
|material、concept、metric、task、property、variable、phenomenon|材料类别、概念、指标、任务、属性、变量、现象。定义、量纲、统计口径和上下文一致才允许显式合并|
|sample、material_instance、model、model_instance、system、instrument、dataset、benchmark、group、population、object、location|具体对象、数据与研究实例。不同论文独立保留|
|study、experiment、condition、parameter、quantity、result、observation、claim、conclusion、intervention、researcher、author|研究、条件、具体数值、论断或人名。同名不推定同一对象|

跨篇合并仅允许前两行同类型概念。首个节点 ID 为保留 ID，所有边依靠局部 ID 校验证据再映射。merge 的首项应为最终主 ID。缩写须录入有证据的展开，双方都只有短大写标记时保持分离。alias 理由要写明定义位置或大小写依据。证据记录有独立 offsets、source_id 和 paragraph_id。合并节点首页锚只指主词，source_ids、mentions、evidence 是完整对应关系。casefold 只用于提示待复核和检索，元素符号、基因名、量纲、软件大小写不能仅凭拼写合并。

|谓词|起点 → 终点|
|---|---|
|uses、requires、applied_to、evaluates、evaluated_on、tests、studies、targets|研究或工具 → 所用方法、前提、应用对象、测试对象、数据集或目标|
|measures、measured_by、measured_on、has_value、has_property、under_condition|方法 → 测量对象或读数；指标 → 测量方法；指标 → 样品；指标 → 值；对象 → 属性或条件|
|reports、describes、defined_as、observes、detects、proposes、demonstrates、predicts|报告主体、工具或方法 → 对象、原文主张、发现或预测。defined_as 专指被定义项 → 定义|
|compared_with、outperforms、improves、reduces、increases、affects、causes、associated_with|比较主项 → 参照项；因素 → 影响对象。无方向相关只存原文顺序，不解读因果|
|supports、contradicts、derived_from、part_of、contains、includes、instance_of、authored_by、implemented_in、produces、enables、limits|证据 → 论断；派生物 → 来源；部件 → 整体；容器 → 成员；实例 → 类；工作 → 作者；软件 → 实现语言；方法 → 产物、所支持或限制的对象|

扩展谓词须在 plan.relations 定义新名称和方向，如 {"stores":"系统→所存对象"}。direct 仅表示原文直接陈述，不指研究质量或独立重复验证。direct 的 outperforms、improves、reduces、increases、causes 要有 condition 与 metric 原词；没条件先降为可证实的观察，缺证据不入图。二手研究只作 cited，attributed_to 应是可定位的原词。别把“无显著差异”写成等效或零效应。

边第 9 个可选参数为附加证据，例 `{"also":[["A#p1","…完整原句…"]],"link":"同段明示的实验编号与上一句一致，说明代词指向","note":"被动句中的施事者是……"}`，示意省略号要替换成原文。每个补引须同篇同一研究上下文。link 说明衔接，note 说明被动语态、推导过程或特殊语义，不能用来豁免错引。所有 mode 均需真实引文。否定、转述和假设不应作为正向直接事实。脚本的词法提示仅覆盖部分表达，须回读前后句。

## 可复验查询

写一个 JSON 文件 query.json，内容为单个查询对象或对象数组，然后运行 `python -B kg.py ask demo/graph.json query.json`。例如下行会沿反向 applied_to 和正向 measures 找到 e5、e6 两条边。

```json
{"question":"乙文薄膜经哪种成像方法关联到哪个峰值？","kind":"path","from":"film F","source_id":"B","steps":["^applied_to","measures"]}
```

- edges 为默认，可用 from、to、touches、relation、source_id、mode、type、qualifiers 交集筛选。节点 ID 自动归一至主词，限定篇需明确写 source_id，限定条件按原文精确匹配。
- shared 列各篇对齐术语，可限定 type 或 term。resolve 按大小写折叠检索某个 term，可限 source_id、type，多义返回 ambiguous。alignment 可按 decision、touches 查对齐记录。conflicts 可按 decision、edge 查边的对照。
- path 从节点出发，1–4 步，可选 to、source_id、mode，每条路径同篇，默认 direct，无跨篇传递。超过 5000 条中间路径须缩窄起点。路径只说明连通，跨条件后不得宣称因果或同一实验。
- 查询直接在图数据上执行，回答有 results、subgraph、evidence、excluded、uncertainty。空命中只表示当前图无法支持。对选择 direct 被排除的间接记录单列提示。count 统计结果行，edge_count 统计本次真正命中的不同边。路径查询一条结果可以经过多条边，共有术语查询也可能有结果但没有边。单列排除的证据不计入命中。hit_summary 和 answer 自动生成，程序会从每条路径、关系或义项记录反查编号。不要手抄边数。
- 需要独立文字字段时，fields 里写 `{"first_answer":"@/query_results/0/answer","all_answers":"@/answer_index"}`，查询数组从 0 起，索引键按顺序为 q1、q2 等。非契约附加的 answers 字段一律用自动答案索引代替，并在 audit.json 的 generated_from_queries 标明；单独的科学判断请放 uncertainty 或指定解释字段。若工单明确约定 answers 特殊结构，遵循其字段，将叶子答案绑定到相应查询。原始资料不支持的含义不得自行添加。

## 结果、更新与复验

result.json 含 case_id、图、查询、状态和限制。graph.json 可继续分析，graph.graphml 是无排版的网络数据交换文件（record 属性有完整 JSON），queries.json 可回放，report.md 可浏览，audit.json 统计覆盖与告警。数据表不是排版图件，若任务另要求图形、办公文件或特定导出，按指定路径另生成并实看 PNG/PDF 预览。

工具能读常见字段列表、required、properties 和简单嵌套类型，不能自动解释自然语言或全部 JSON Schema。检查实际契约，plan.fields 通过 `@/字段` 取完整数据，或写经核验的具体文本与对象。例如 `{"fields":{"graph_bundle":{"vertices":"@/nodes","arcs":"@/edges"},"checks":"@/query_results","source_table":"@/sources","notes":"@/uncertainty"}}`。其他可引用字段有 graph、alignment、conflicts、evidence、coverage、change_log、artifacts、status 和 status_reason。严格键集合用 strict_fields=true 并显式列出遗漏字段，case_id 始终保留。状态本体为 success、partial、undetermined，契约要求其他枚举时按含义映射。切勿把部分完成改为成功。最终 JSON 与附加文件必须逐一回读。

增量追加时保留旧标注、旧 ID 和旧文献，在新目录用扩充后的输入与 plan 跑 build/check，二者都加 `--previous OLD/graph.json`。delta 报告新增节点、边、合并与差异，已有身份不得删除或悄改。只支持追加，纠错另起修订快照并记录原因。每次 check 重算指纹、查原件、重建图、重跑查询、读取 GraphML 与结果。它可发现错引、改动和结构缺口，不能证明抽取穷尽或语义必真。维护时修改 engine.py 的受控类型及关系规则后同步文档、样例与 selftest.py；版本升级先在新目录重放。
