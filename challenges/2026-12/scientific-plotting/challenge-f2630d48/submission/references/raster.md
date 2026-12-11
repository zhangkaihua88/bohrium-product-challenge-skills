# 栅格改稿说明

调用所需依赖是 Python、Pillow 和 fontTools。脚本负责从原图合成实际 PNG 和布局证据，案例适配与契约由调用方完成。将每个需要交付的图版写成一份独立的 UTF-8 计划。路径相对于计划文件，也可使用实际挂载的绝对路径。

```bash
python /skills/weekly-skill/scripts/relabel.py /app/work/plan.json \
  --out /app/work/candidate.png --audit /app/work/layout.json
```

坐标为原图像素 `[x0,y0,x1,y1)`，左上角为原点。选用案例指定字体的真实文件，`index` 可指定字体集合中的字面。字体来自场景提供的素材或系统字体。Linux 可用 `fc-match -f '%{file} %{index}\n' 'Noto Sans CJK SC'` 查询，并核对返回的实际字族。可用字体覆盖由脚本按文字原码位验证。

```json
{
  "source": "/input/source.png",
  "fonts": {
    "latin": {"path": "/实际路径/Arial.ttf"},
    "cjk": {"path": "/实际路径/NotoSansCJK-Regular.ttc", "index": 2}
  },
  "protect": [[245, 76, 360, 102]],
  "labels": [
    {
      "id": "offset", "object": "panel A axis",
      "old_box": [48, 40, 160, 62],
      "background": {"kind": "solid"},
      "slots": [[42, 30, 242, 108]],
      "text": ["温差", "Temperature offset (−5.0 °C)"],
      "fonts": ["latin", "cjk"], "no_break": ["(−5.0 °C)"],
      "size_px": 21, "min_size_px": 17, "max_lines": 3,
      "group": "axis-labels", "align": "center", "color": "#202830"
    }
  ]
}
```

- `old_box` 包住旧字所有抗锯齿像素。`solid` 从原图四周的单色边验证候选底色。先看局部，确认区内只有应删文字。已知干净裁片或审核过的模型背景用 `{"kind":"patch","path":"clean.png","context_box":[x0,y0,x1,y1]}`。补片尺寸要等于含上下文的 `context_box`，旧字区域四周至少有 2 px。默认上下文逐通道一致，只有对齐和底纹已人工复核时才按需要设置 `context_tolerance`。补片最终只应用于 `old_box` 内。仅新增文字时省略 `old_box`。
- 每个 `slots` 候选必须能归属于同一对象。`protect` 覆盖周围非目标文字、线条、色块及所需留白。默认内边距 3 px，可用 `padding_px` 调整。`align`、`valign` 分别控制横向和纵向位置。可传 `rotation_deg` 为 `90` 或 `-90` 处理竖排轴标题，`line_gap_px` 控制多行间隔。
- `text` 每项按给定语言顺序完整复制。脚本按可行断点换行，`no_break` 中的输入原样保留。对齐同类标签可使用同一 `group`。案例要求不可换行时给 `max_lines` 等于源行数。没有可读排布或遇到字库缺字时，调整可用槽或字体并重跑。需要混合字族的单行可用具有完整覆盖的字体，或在运行时用经过逐字核对的分段渲染。
- `rendered_rows[].text` 无损连接回每条批准文本，`display_text` 用于绘制，断行后的行尾分隔空格仍保留在逻辑文本中。`ink_box` 指实际墨迹边框，`outside_edit_changed_pixels` 对比原像素。核对旧字清理、边缘、颜色对比、字号、对象归属和可读性后，再把工作 PNG 转移到契约指定路径。要求其他格式时实际生成并重新打开所需文件。
