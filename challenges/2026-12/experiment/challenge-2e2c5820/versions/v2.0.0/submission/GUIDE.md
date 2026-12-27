# 安装与复核 · 2.0.0

基本流程使用 Python 3.9+ 标准库，指令、脚本和小例均为原创，无网络。放在 skill/，在相邻目录准备 input/case.json、任务说明与附件。输入模板见 example/case.json，真实资料按其原格式，未知字段留空说明原因。只处理低风险、非生物和非化学的计算或工程实验。超出范围见 SKILL.md。

请 Agent “按各版原值核对能否开工，给出最迟决定时间、证据与异常处理，按原契约交付”。若使用命令行，先预览，再按 SKILL.md 核算和写入 output/result.json，最后回读。路径可用 --src、--work、--out 覆盖，平台默认 /input、/app/work 和 /app/output。新案例用新目录。

```sh
python -B -X utf8 skill/review.py
python -B -X utf8 skill/review.py find "约束" "费用"
python -B -X utf8 skill/review.py check
```

预览登记原件摘要、文本副本和空白页提示，不覆盖已有结果。PDF 引用用物理页码，pdftotext 缺失或图表抽取不全需看原页。过长文档按版本号、表头和单位搜索。冲突先保存双方原句和版本，按明示优先级处理，否则分别估算并请责任人确认。check 辅助查原标识、契约键和版本线索。环境有 jsonschema 且不需解析引用时可选校验结构。不能代替语义与数值核对。

没有指定契约时，用 case_id、status、reviews、sources、gates、uncertainty、changes。reviews 每版一行，含原值、七项评价、证据与余量、决定。gates 写负责人、最迟确认时点、核验凭据及逾期动作。changes 标基版、变化、代价和保留的研究目标。来源用原始论文的页表、协议版本和记录行，不能将推算值标成原始记录。

## 复算接口

- `assess(book,steps,due,lines,cap,gates,locked=0,busy=None)` 一次给串行资源、费用和条件结论，见入口。busy 是确定已占用的半开区间。locked 仅为未计入本单费用的外部锁款，未知用 None。单价按同币种，需求可用十进制字符串。缺报价时只列有据的费用下界并标不可确定，勿填零。门槛只能用 True、False、None。审批文件没有覆盖本版时缺证，明确禁止时才是硬违反。
- `chain(book,steps,due,busy=None)` 单算串行。每步最多六项，等待界后还能写最早开始、最晚结束，不限等待填 None。把多人/设备列成名称数组，空数组表示无人机占用。时段半开，不跨场，时长为正。每步起点由日历交集得出，前推保留前段可达点，后推删去无法交接的点。输出起点闭区间，单个时点写成 [t,t]。每段内的点各自有完整排程支持，跨步不能随意混搭。使用 spans 或 latest_spans 的完整一组。缺日历或时间单位不兼容时不得宣称无解。
- 并行用 `schedule(book,jobs,due,limit=20000)`。行 [名,时长,资源,前驱列表,最早开始?,最晚结束?]，无前驱填空列表。枚举有向无环图中就绪活动的资源次序，选最早共同窗口，`verify(book,jobs,due,spans)` 返回冲突。只有 complete 为真才证明最早或无解。fixed_order_slack 固定次序和场次，不可相加。该接口不处理最大等待。共享容量、跨窗或复杂时滞须另算。
- `bill(lines,cap,locked=0)` 每行扣库存再按计费单位向上取整。 `units(互斥组数量字典,repeats, reserve=0)` 分实物与读数。 `limits([[编号,实值,关系,限值,单位,来源],...])` 支持 <、<=、>、>=、= 与 in，缺值或缺出处列待核。 `review.cite(原案例,"/plans/0/n",原值)` 逐字段核对，数组从零开始。
- `sweep(有限域字典,检查函数,limit=50000,where=结构条件函数)` 两个函数接收参数字典，where 仅筛结构合法性，检查函数返回全部违规码列表。complete 时 eligible 为合法点总数，passes 为检查通过数。未穷尽只报已检查范围。前五个通过点不保证最优。

## 合成示例与维护

执行 `python -B -X utf8 skill/demo.py work/demo-result.json`，目标须为新文件。示例是离线场景渲染，原契约与条件见 example/case.json。a 少一次技术重复，b 所需 GPU 时间为 2×2×2+3=11 分钟，c 需 15 分钟而窗口仅 12。三版费用各为 24、31、31 元。只有 b 满足数值门槛，预约回执未给，仍须暂缓。脚本内含额外交接与授权反例。示意结果不代表执行实测。更新约束时保留旧来源，重跑示例并独立验算一个贴边与一个越界情形。
