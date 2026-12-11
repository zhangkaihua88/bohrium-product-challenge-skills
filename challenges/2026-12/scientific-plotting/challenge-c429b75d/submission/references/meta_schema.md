# meta.json 字段与别名对照

`digitize.py` 采用宽松解析：优先使用下表“推荐键名”，同时兼容常见别名。平台提供的
`meta.json` 只要包含“轴范围/刻度 + 轴类型 + 系列名称/颜色/类型”即可直接运行。

## 推荐结构

```json
{
  "title": "示例图",
  "x_axis": {
    "label": "Time (s)",
    "type": "linear",
    "min": 0,
    "max": 10,
    "ticks": [0, 2, 4, 6, 8, 10]
  },
  "y_axis": {
    "label": "Signal (a.u.)",
    "type": "linear",
    "min": 0,
    "max": 1,
    "ticks": [0, 0.2, 0.4, 0.6, 0.8, 1.0]
  },
  "series": [
    {"name": "Control", "color": "#e41a1c", "type": "line"},
    {"name": "Treatment", "color": "#377eb8", "type": "line"}
  ],
  "plot_area": {"left": 97, "top": 29, "right": 614, "bottom": 408}
}
```

`plot_area` 可选；提供时直接作为像素坐标框，最稳。

## 别名表

| 语义 | 推荐键 | 兼容别名 |
| --- | --- | --- |
| 横轴 | `x_axis` / `x` | `xaxis`, `xAxis`, `horizontal`, `haxis`；或 `axes.x` |
| 纵轴 | `y_axis` / `y` | `yaxis`, `yAxis`, `vertical`, `vaxis`；或 `axes.y` |
| 轴名 | `label` | `name`, `title`, `axis_name`, `unit`, `text` |
| 轴类型 | `type` | `scale`, `axis_type`, `kind`, `mode` |
| 轴范围 | `min` / `max` | `minimum`,`lower`,`start`,`from`,`vmin`,`value_min` / `maximum`,`upper`,`end`,`to`,`vmax`,`value_max`；或 `range`/`limits`/`lim` = `[min,max]` |
| 刻度 | `ticks` | `tick_values`, `tickvalues`, `values`, `gradule`, `labels` |
| 类别 | `categories` | `category`, `labels`, `tick_labels` |
| 系列列表 | `series` | `data_series`, `lines`, `curves`, `bars`, `datasets`, `plots`, `data`, `groups` |
| 系列名 | `name` | `label`, `legend`, `title`, `key`, `id` |
| 系列颜色 | `color` | `colour`, `hex`, `rgb`, `stroke`, `line_color`, `fill`, `marker_color` |
| 系列类型 | `type` | `chart_type`, `kind`, `style`, `plot_type`, `geometry` |
| 像素框 | `plot_area` | `plotbox`, `plot_box`, `axes_box`, `box`, `frame`, `plot_rect`, `roi` |

## 轴类型取值

- `linear`：线性轴。
- `log` / `log10` / `logarithmic` / `lg`：以 10 为底的对数轴。
- `proportional` / `ratio` / `fraction` / `height` / `relative`：纵轴按坐标框高度的
  相对比例表示；未给 `min`/`max` 时默认 `0..1`。

## 颜色取值

支持 `#rrggbb`、`rgb` 三元组 `[r,g,b]`，以及少量常见英文色名。缺颜色时脚本会在
坐标框内自动发现饱和度高的主色并按顺序分配。

## 归一化建议

若平台 `meta.json` 的键名不在上表且无法识别，AI 应先人工核对字段，把原始数值
原样搬到上面的推荐结构，另存为 `meta.norm.json` 后传给 `digitize.py`。归一化只改
键名、不改数值；看不懂的字段保留在旁并写入 `result.json` 的 `warnings`。
