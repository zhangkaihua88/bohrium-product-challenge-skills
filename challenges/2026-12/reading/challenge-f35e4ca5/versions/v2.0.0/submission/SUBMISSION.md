# 科研图表解析 v2.0.0

## 好任务

论文图表常只给图片和零散正文。需要知道同条件下各组在哪里转折、表中有多少有效位、哪些说法没有像素依据。读者最好能从结论直接找到表格行列或图上位置，复核图例、倍率和误差。

## 好作品

在 Skill 目录运行 `python -B -X utf8 scripts/read.py --root 案例目录`。案例目录含 input/case.json、input/material.json 和清单所列图片。清单可内嵌于 organizer_supplied_scope，或单放 input/organizer-supplied-scope.json。平台路径和选项见 SKILL.md。

一次调用生成 output/result.json。result.images 记录图号、色带、标定、点值和趋势。每点的 pixel 是原图零基像素，ink_y_px 是色带范围，x.tick_label 是轴上标称刻度，approx 是拟合估值，reading_interval 是像素定位敏感区间。output/evidence-序号.png 与读数编号互查。图例和刻度未核实时保留缺口。表格按原段落存入 result.tables，保留 raw、rows、span_origin 和逐列定位。claims 带原文和条件，uncertainties 记录未确认内容。Agent 最后核查图片、脚注、推断和实际输出契约，直接完善结果文件。

离线运行需要 Python 3.10+、Pillow 9+ 与 NumPy 1.23+。自有环境可从 PyPI 预装 `python -m pip install "Pillow>=9" "numpy>=1.23"`。可选系统 Tesseract 5 及英文语言包供 OCR 辅助。无 OCR 不影响刻线定位。无图像工具时应保留已读原表并交代图片限制。

scripts/materials.py 管理原表与来源。series.py 定位外刻线、绑定颜色、拒绝多带或截断的取点，按不重叠读数区间说明分段方向。vision.py 支持线性及常用对数拟合、双轴、误差条和局部取色。区间将标记半宽、刻度误差和最大拟合残差相加，再映射回数据空间。它不是统计误差，斜率很大时请核对相邻列。脚本没有训练或网络请求。旧版 scripts/run.py 的 scan、probe、finish、verify 仍可按 examples/demo.py 逐条复跑，适合需要显式双轴、误差条或合并表格复核的情形。

## 好效果

**可复现示例，非正式案例。** 在本目录传入一个新的工作目录。

```sh
python -B -X utf8 examples/demo.py quick-run --quick
python -B -X utf8 examples/demo.py audit-run
```

第一个调用现场产生蓝色单系列、合并表头、保留尾随零的原表及一张仅有图注的对象。纵轴像素与标签为 `210:1,130:10,50:100`，单位 mV。示意输出的中点在 `[170,130]`，约 10 mV。两端线性内插会给出 50.5 mV，第三刻度可用于否决这一轴型。第二个调用自检实际误差条端点、两层表头、文本精度和五类无效复核输入。

在另一幅自造双系列测试图上，无预填点值时，原先首个命令只建立清单；新入口读取了两条线的十个标记，给出两处局部回落并生成编号图。给出标定信息后，异尺寸对数图的八个位置也能逐点读取。该结果限于合成输入，不代表实际论文样本准确率或平台增益。

自动模式适合清楚、无重叠的有色系列和显式刻度。图注自动识别仅覆盖部分英文表达；同色线、双轴、多个面板、注释穿过曲线及微弱对比度需分开复核。脚本给出的每列纯数字极值只用于定位，带 ±、区间及缺失标记的单元格保留原文，不参与该比较。照片、示意图和无像素图注不得被强行数字化。
