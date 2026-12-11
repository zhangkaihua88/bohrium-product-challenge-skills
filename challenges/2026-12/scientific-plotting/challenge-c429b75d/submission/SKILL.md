---
name: curve-digitizer-vector-studio
description: Recover numeric data from a 2D curve image (PNG/JPG) using its meta.json coordinate description, then redraw it as an editable vector SVG. Use for line charts and vertical bar charts where the x axis is linear and the y axis is linear, log10, or proportional to the plot-box height. Produces data.csv (series,x,y), a truly editable figure.svg (real text + vector primitives, never an embedded raster), and result.json. 曲线图片数据恢复与可编辑重绘。
---

# Curve digitizer · vector studio

从一张曲线图片（PNG/JPG）和配套的坐标说明 `meta.json` 出发，估读出图片中可辨认的
曲线/竖棒数据，输出数据表和可继续编辑的矢量图。本 Skill 只做“图上能看到”的估读，
不声称找回实验当年已丢失的原始记录。

## 什么时候用

- 输入是 **二维折线图** 或 **竖棒图** 的 PNG/JPG，外加一份 `meta.json`。
- 横轴为线性轴；纵轴可以是线性、log10，或“按坐标框高度比例”表示。
- 图片里有若干条不同颜色/类型的系列，需要分清并各写一段数据。
- 需要一份文字可编辑、数据对象是真实矢量图元的 `figure.svg`。

不适用：自然照片、概念插画、复杂工程图纸、三维图、饼图/极坐标图、被完全遮挡而无法
辨认的曲线。

## 输入与输出

运行时调用方式（固定）：

```bash
python3 digitize.py <图片> <meta.json> <输出目录>
```

输入 `meta.json` 提供：坐标刻度、轴类型、轴名称，以及每个数据系列的
名称、颜色、图表类型（`line` / `bar`）。平台提供的 key 名称可能与本 Skill 的示例不同，
`digitize.py` 的解析器对常见别名做了兼容（见 `references/meta_schema.md`）。

输出到 `<输出目录>`：

| 文件 | 说明 |
| --- | --- |
| `data.csv` | 表头固定为 `series,x,y`；每个采样点一行 |
| `figure.svg` | 文字用 `<text>`，曲线用 `<polyline>`、竖棒用 `<rect>`；**不嵌入位图** |
| `result.json` | 平台约定的汇总：输入、输出、标定、系列统计、SVG 可编辑性检查 |

## 执行步骤（AI 照此执行）

1. **确认输入。** 列出工作目录，确认图片与 `meta.json` 的实际文件名和路径。
2. **查看坐标说明。** 打开 `meta.json`，读出横/纵轴的 `min`/`max`（或刻度范围）、
   轴类型（`linear`/`log`/`proportional`）、轴名称，以及各系列的名称、颜色、类型。
   如果字段名与本 Skill 示例不同，先照 `references/meta_schema.md` 的别名表核对；
   **必要时把平台给的 `meta.json` 归一化成下方示例的键名，另存为 `meta.norm.json`，
   再把它作为第二个参数传给 `digitize.py`。** 归一化时逐字保留原始数值，不要新造数据。
3. **运行脚本。** `python3 digitize.py <图片> <meta.json> <输出目录>`。
   脚本会自动：
   - 定位坐标框（优先用 `meta.json` 的 `plot_area` 像素框，否则从图片的轴线自动检测）；
   - 用坐标框与轴范围做像素→数值标定（线性 / log10 / 按框高比例）；
   - 按颜色把每个系列分离（竞争式最近颜色分配，避免相近色互相污染）；
   - 逐列提取折线，或按列聚类提取竖棒；
   - 写出 `data.csv`、`figure.svg`、`result.json`。
4. **核对输出。** 打开 `data.csv`，确认每个系列都有行、x 单调、数值落在轴范围内。
   打开 `figure.svg`，确认 `<text>` 是文本、曲线/竖棒是 `<polyline>`/`<rect>`、没有 `<image>`。
   检查 `result.json` 的 `status` 与 `warnings`。
5. **异常处理。** 若某系列没有点，或标定明显偏移，按 `references/calibration.md`
   用 `plot_area` 显式给出像素框后重跑；仍不行则如实写出部分结果并在
   `result.json` 记录 `warnings`，不要编造数据。

## 关键判断规则

- **坐标框优先来自 meta。** 若 `meta.json` 给了坐标框像素（`plot_area`），直接用它；
  否则用轴线检测。自动检测失败时可用 `--box left,top,right,bottom` 覆盖。
- **轴范围 = 坐标框边界。** 线性轴：框左右/上下边界对应 `min`/`max`。
  log 轴：按 `log10` 线性插值。按框高比例：值 = 该点到框底的相对高度。
- **系列分离用颜色。** 声明了颜色就按颜色；没声明就用图片里饱和度高的主色自动发现。
- **折线按列取中。** 每一像素列取属于该系列的连续游程，选与上一列最连续的一段，
  取其中点；对交叉和陡峭段按连续性跟踪，避免跳线。
- **竖棒按列聚类。** 某颜色在连续列上形成较高柱体即为一根竖棒；x 取柱心，y 取柱顶。

## 可编辑 SVG 的硬要求

- 所有文字（轴名、刻度、图例、标题）必须是 `<text>` 元素，不能转成路径。
- 曲线必须是 `<polyline>`/`<path>`，竖棒必须是 `<rect>`，坐标轴/刻度是 `<line>`。
- **任何情况下都不得把原 PNG/JPG 用 `<image>` 整体嵌入来冒充矢量重绘。**

## 参考

- `references/meta_schema.md`：`meta.json` 字段与别名对照，归一化示例。
- `references/calibration.md`：三种纵轴标定公式、坐标框检测与覆盖方法。
- `references/output_contract.md`：`data.csv` / `figure.svg` / `result.json` 的字段约定。
- `references/method.md`：算法步骤、失败模式与已实测的表现。
