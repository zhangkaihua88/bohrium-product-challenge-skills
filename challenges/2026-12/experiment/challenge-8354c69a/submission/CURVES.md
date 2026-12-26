# 曲线 · 从原行到可复算差值

一次运行 `python -B -X utf8 skill/curves.py input work work/plan.json`。平台把三处路径换成安装、输入与工作目录。先在 work/ 按真实字段写 plan.json。以下为独立示例，键均区分大小写。

```json
{
 "pattern":"series/*.csv",
 "method":{"x":1,"y":3,"start":3,"unit_row":2,
  "xunits":{"mm":1},"yunits":{"N":1,"kN":1000},
  "zero":"first","sign":1,"mode":"fraction","window":[0.2,0.6],"prepeak":true},
 "key":"name",
 "registry":{"book":"records.xlsx","sheet":"specimens","first":2,
  "columns":{"join":"B","sample":"A","batch":"D","arm":"C","logged":"G"}},
 "by":["arm","batch"], "compare":[{"metric":"K","against":"logged","abs_gt":1}]
}
```

- pattern 相对输入目录，支持 **/*.txt。压缩包从 work/ 解压目录取。CSV、制表、分号或空格分隔文本可显式指定 sep 为单字符或 space，decimal 可设逗号。x、y 是从 1 起的列序号，start、end 为闭区间原始行号。unit_row 指单位原行，字典键须与该列完整表头严格一致，值为乘数。未设置映射即沿用原数，务必核实每个文件的单位再汇总。多格式应分批处理。
- zero 可选 first、none 或目标单位中的数值，按 sign × (y − zero)；offset_x 从 x 扣除。P 为首个最大值，x_at_P 为其位置。W_peak 用原序相邻点梯形积分至该点，W_all 积至末行。保留回程负面积，不擅改绝对值。K 为带截距的最小二乘斜率；mode 可为 x 原横轴、fraction 峰值比例、index 有效点序号或 none 不拟合。window 默认含两端，low_open/high_open 可改，prepeak 限首峰之前含峰。saturation 为已知上界，仅标记。点不连续、回程、首末峰、并列峰、少点拟合均复核。缺测行会暂缓运算，除非材料允许跨越并显式 allow_gaps。
- registry 可省，first/last 限样品行。columns 把工作簿列字母投影为输出字段，必须有 join，其余自定且避免与提取字段同名。按 name 精确文件名、stem 文件名去扩展名或 path 相对路径来配。保留前导零，检查 Excel 的数字格式。两侧有多重同键时不自动选一。检查重复试样、重测标记、同哈希不同名、一件多段、多文件共一物等。要按试样和组别另报独立量，绝不将采样点算作重复。
- 若日志单独按同一文件键登记，可在计划顶层加 `"log":{"book":"records.xlsx","sheet":"Events","first":2,"join":"A","values":["B","D"]}`。所有命中原行进入 log_rows，未命中日志另列。不把同名日志当作因果证据，遇重名先核查路径和时间戳。区分日志无记录、明确写无事件、已知事件和未知原因。仅匹配上了日志不构成异常。
- work/traces.csv 包括文件、工作表原行 row、link、列头/乘数、行区间、峰位、拟合范围、K、P、积分与 flags。work/trace_summary.json 含计划、计数和 by 分组的 K、P、W_peak 描述性汇总。若契约需要，裁剪或补充单位、日志、定位和异常依据后交付明细。文件与登记两侧分别核平衡。compare 同单位按绝对差严格大于 abs_gt 标记登记疑点。分组汇总仅含已配对有效数，包含 QC 候选。按要求另做暂缓候选的敏感性复算。
- 探索筛查仅在至少 min_n=5 个可比观测且 MAD 非零时用 |值−中位数|/(1.4826 MAD)>z_cut=3.5。更改阈值检查名单稳定性。少于五个或 MAD=0 报绝对差和范围，比较相邻原行、同层其他样品与日志，不能据此单独宣判异常。离群与质量失败分开计数。

## 复现脚本优先于通用窗口

按脚本原行建立小表，逐项对应文件命名、删头、归零/预载、正负号、平滑/导数、截点、回归式、关键载荷或位移、几何量、单位换算和排除。MATLAB 是从 1 起的闭区间，区分 max 首个索引、最近点与首次过阈、trapz(Y) 与 trapz(X,Y)、polyfit 与过原点回归。脚本不完整时列缺失依赖与替代方法差异。若与上面的提取条件不同，用 records.table、records.grid 和 curves.fit 在工作脚本逐式翻译，勿硬套。记录一条正常和一条可疑曲线手算中间值及脚本行号。

载荷/位移斜率是结构刚度。材料模量或强度还要有试验构型、跨距、截面尺寸、方向与适用公式。按原脚本逐单位传播计算，缺尺寸就止于原单位观测。峰落在末端时称观测最大值，截断可能没有覆盖下降段。要解释峰值异常，分开判断截断能否解释早期斜率、登记偏差和整段水平变化，再用同通道正常件、不同通道同批次、同方法重算作反证。若组别与批次完全重合，报告无法分离。

