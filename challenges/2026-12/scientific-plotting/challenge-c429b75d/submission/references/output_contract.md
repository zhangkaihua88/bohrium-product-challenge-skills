# 输出契约

## data.csv

- 表头固定：`series,x,y`（三列，顺序不变）。
- 每行一个采样点：`series` 为系列名称（与 `meta.json` 一致），`x`、`y` 为该点在
  轴数值空间中的坐标。
- 折线：每个有效像素列一行；竖棒：每根竖棒一行（`x` 为柱心，`y` 为柱顶）。
- 数值保留有效位数，x 单调不减。

## figure.svg

真实矢量图，可继续编辑：

- 文字（轴名、刻度标签、图例、标题）用 `<text>`，带 `font-family`。
- 坐标轴与刻度用 `<line>`，曲线用 `<polyline>`，竖棒用 `<rect>`，图例色块用 `<rect>`。
- 每个系列的颜色取自 `meta.json`。
- x 轴范围/刻度/轴名、y 轴同理，尽量与原图和 `meta.json` 对应。
- **不得包含 `<image>` 元素**（不得嵌入原始位图冒充矢量）。

## result.json

平台约定的汇总，字段尽量覆盖常见命名：

```json
{
  "case_id": "…",
  "challenge_id": "challenge-c429b75d",
  "status": "success | partial | failed",
  "image": "…",
  "artifacts": {"data": "data.csv", "figure": "figure.svg"},
  "outputs": [
    {"path": "data.csv", "role": "recovered_data", "format": "csv"},
    {"path": "figure.svg", "role": "editable_figure", "format": "svg"}
  ],
  "axes": {"x": {"label": "…", "type": "…", "min": 0, "max": 10},
           "y": {"label": "…", "type": "…", "min": 0, "max": 1}},
  "calibration": {"plot_box_px": {"left": 97, "top": 29, "right": 614, "bottom": 408},
                  "x": {"type": "linear", "value_min": 0, "value_max": 10},
                  "y": {"type": "log", "value_min": 1, "value_max": 1000}},
  "series": [{"name": "S1", "type": "line", "color": "#e41a1c", "points": 511,
              "x_min": 0, "x_max": 10, "y_min": 0.1, "y_max": 0.9}],
  "svg": {"text_elements": 16, "vector_elements": 19, "raster_embedded": false,
          "editable_text": true},
  "warnings": [],
  "_meta": {"generator": "digitize.py", "schema": "series,x,y"}
}
```

- `status`：所有系列都提取到点→`success`；部分系列无点或标定不确定→`partial`；
  无法运行→`failed`。
- `warnings`：如实记录发现的异常，不编造。
