# 科研图表解析 v2.3.0

## 好任务

当正文、照片、剖面示意、谱线和字面表同时出现，读者需要确认图中每个构件和系列对应谁，表中的单位、误差和工况能否支持比较。一个容易漏掉的问题是上标被扁平化后，10 的 18 次方可能被读成数字 1018。另一个风险是把图例对应的颜色、线宽或不按比例的示意当成实测数据。

## 好作品

输入包括 case.json、material.json、清单指向的真实图片及任务说明。范围清单在 organizer_supplied_scope 或单独的 organizer-supplied-scope.json。用 SKILL.md 的 Python 入口读图、标区域、指定同条件对比，自动生成 result.json、原图坐标尺和标注图。缺图仅列图注，区分已知、推断和不能判断。原件不改动，所有数字和像素位置都可复查。

需要 Python 3.10+ 和 Pillow 9+（PyPI，自有环境可预装 `python -m pip install "Pillow>=9"`）。正式运行不联网。scripts/paper.py 组织证据，materials.py 保存原表和合并关系，ink.py 复核色带与位置，vision.py 执行标定。scripts/run.py 保留逐项 scan、probe、finish、verify 接口及冷启动错误说明，examples/demo.py 覆盖这一详细路径。NumPy 和 Tesseract 5 英文包仅用于详细扫描的可选候选分析。额外资源无须安装。

### 最小可复现示例

在本目录以新路径执行 `python -B -X utf8 examples/quick.py example-run`。输入为脚本现场绘制的两幅接触垫示意和表格，25 N 下 A 的挠度为 0.80 ± 0.06 mm，B 为 0.35 ± 0.02 mm。示例输出位于 example-run/output，打开 evidence-1.png 核对区域编号。result.json 的末条 claims 中，evidence.difference 为 `{"second_minus_first":"-0.45","unit":"mm"}`。差值只针对中心值，保留 SD 与样本数，不判断显著性。此为自造例，不是正式案例。

### 实心柱与曲线

类别柱图用 scripts/bars.py 的共用底线和柱顶中位数。确认类别、量纲和刻度即可调用 p.bars。示意参数如下，需换成图中真实信息。两张子图应在同一个 figure 调用里分别标定，不能套用另一侧的刻度。

```python
left=dict(box=[12,20,222,216],groups=["A","B","C"],series="(a)",
          y=dict(label="力",unit="N",scale="linear",ticks=[[210,10],[145,20],[80,30]]))
right=dict(box=[244,20,450,216],groups=["A","B"],series="(b)",
           y=dict(label="位移",unit="mm",ticks=[[210,0],[130,5],[50,10]]))
p.figure("图注段落","分面柱图",[("(a)",left["box"],"力的测量条件"),
         ("(b)",right["box"],"位移的测量条件")],axes="左右轴刻度独立，均为线性",
         legend="实际系列对应关系",plots=[left,right])
```

ticks 可用 [原始像素行,数值] 对，或至少三个自下而上的数值供外刻线匹配。柱顶定位独立于底线是否为零。估值范围由 1.5 px 柱顶定位预算、刻度定位和拟合残差传播。每个 point 给 category、pixel、box_px、y.approx、y.reading_interval。cap_y_px 是两端帽候选；复核其位置及语义，不把实验误差当成柱高。超出外侧标注刻度时留像素、不外推；若正文或刻度足以另行确认，需说明所用依据。相连堆叠、特别浅的颜色、无底线、重阴影、断轴和负向柱需按原图另读。

### 彩色曲线的可选 plots 参数

先核实图框、刻度和图例色样的原图像素。下列仅展示单面板参数写法，给 `p.figure(..., axes="实际坐标说明", plots=[plot])`。不要将示意数字用于实际图片。

```python
plot = dict(box=[55,25,410,265],
    axes={"x":dict(label="Time",unit="s",scale="linear",ticks=[[60,0],[230,2],[400,4]]),
          "y":dict(label="Voltage",unit="mV",scale="log10",ticks=[[250,1],[150,10],[50,100]])},
    series=[dict(name="A",swatch=[470,30],axis="y")],
    columns=[100,190,270,335])
```

swatch 指图例色条内的原图像素，columns 是要采样的横坐标像素列。框只包括实际绘图区，尽量避开图例、文字、色条和交叉。原图左上角为原点，右和下为正。证据图外加 43 px 标尺边距，JSON 一律采用原图坐标。ink_y_px 是实际色带，pixel 是中心。reading_interval 按定位半宽、刻度定位和标定残差传播，不是统计置信区间。双轴追加 y2，逐系列指定轴。两个刻度无法判别线性和对数，优先用三个以上刻度确认。多色带、超出标定范围或宽度异常的点列入 unread。密集标注为防重叠可省略编号，JSON 仍给位置。灰度、同色虚实线或误差线需核实可见标记，手动用 points 替换 series 和 columns，格式见 examples/demo.py。对 OCR、文字压平和面板语义无法确认的对象保留原文并标出复核位置。

## 好效果

同时检验答案与原图位置。较早的逐项流程能标定人工选定的像素，但需要填写原表和复核单。现在只指定观察及待比较的单元格，不重抄表格，脚本保留有效位、表头、统计符号和引用，并拒绝将误差简单相减。HTML 上下标在解析行中写为 ^(...) 与 _(...)，原 HTML 另存 raw。表格中的 JSON 数字保留原有词形，空白不替换成零。

本地用公开材料力学论文的双面板图复核实心柱。原有窄色带方法会舍弃宽柱；新版以原图像素识别共同底线与柱顶，能区分两个子图中不同的数轴。将读出结果与 PDF 中独立的矢量边界对照，不能由此推知实验原始值或线上成绩。维护时在新目录复跑 quick.py，再用 `python -B -X utf8 examples/demo.py audit-run` 复核双轴绑定、越界、引文和错误轴型。
