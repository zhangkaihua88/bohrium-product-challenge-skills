# 研究前沿与趋势分析 · 2.2.0

## 好任务

研究组决定是否换用一条技术路线时，往往同时看到文献增多、主题占比变化和相互矛盾的测量。样本时间窗长度不同，工作数、年均工作数和样本占比可能朝不同方向变化。性能证据还要核实测量对象、参考基准、相减顺序和单位。把这些结论分别写清，才能决定下一步优先复核哪项证据。

## 好作品

阅读 [SKILL.md](SKILL.md)，用原始案例的字段、材料和语言。按实际工作编码主测主题、版本和条件。在短材料中只填 ID 和必要的科学判断，执行一次 finish。程序回读原句，重算年表、分期、代表作及可比观测，保留筛选流向与限制。长文先 prepare 看原件。全部 Python 脚本均用标准库，建议 Python 3.9+。默认离线。PDF 文字层需系统 pdftotext，扫描页与图表要核实原图。详见 [接口](references/interface.md) 和 [方法](references/method.md)。

在本目录运行 `python3 -B scripts/selfcheck.py` 自动验证合成示例和逆序分表、定位与错误恢复。保留结果可从本目录运行下列命令，确保 demo/input 尚不存在。

```sh
python3 -c "import shutil; shutil.copytree('examples/input','demo/input')"
python3 scripts/frontier.py finish --root demo --fill examples/fill.json
python3 scripts/frontier.py verify --root demo
```

示例仅作演示。年度工作数为 [1, 0, 1]，2021 年的份额和 2022 年的增长率不可计算。按见刊年统计，S 移到 2021，仍属原窗。demo/output/result.json 是交付视图，frontier-audit.json 是复算材料。分期方向和数值均出自同一次计算，口头说明可直接引用 readout。另建独立目录处理真实案例。

## 好效果

本地将相同的工程测量摘要和逐行注释交给公开 2.0.0 与本版。两版都能核实原句和年度计数。旧版对条件相同、单位不同的差值分组后，未能识别同一方法下的相反结果，按主题覆盖选择代表作时还漏掉了其中一方。本版逐条保留原始数值及位置，统一相容单位，保留相反对照。若唯一有符号的原文差值与手抄数值不符，会要求复核。新增的逐主题比较直接展示工作总数、年均数和样本占比，对应的分母由时间窗和工作清单复算。

这些是局部复验。样本中出现更多工作不能证明一种方法更好，方向相反也可能源于样本或条件不一致。不同指标、量纲不相容、未明确相减顺序的材料不能自动合并。可比性、术语判定和实验资源仍需按原件确认。

## 来源与维护

由作者自有 [2.0.0](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-073af7d3-v2.0.0/challenges/2026-12/research/challenge-073af7d3/versions/v2.0.0/submission) 继续开发。contract.py 保留作者 [文献研究质量评价](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-bace1c46-v1.0.0/challenges/2026-12/search/challenge-bace1c46/submission) 改编与 [MIT 声明](LICENSE.txt)。参考 [Pint](https://github.com/hgrecco/pint) 的量纲和换算原则、[bibliometrix](https://github.com/massimoaria/bibliometrix/blob/master/R/sourceGrowth.R) 的分期统计、[ASySD](https://github.com/camaradesuk/ASySD) 的重复线索与 [starbilibili](https://github.com/starbilibili/bohr-skill-research-frontier/tree/02b5108dc9d35a98a9c80688a3d08a36c03bee61) 的入口设计。未引入第三方代码或论文。更新时同步修改接口与示例，核对零分母、证据迁移、单位转换和反证。
