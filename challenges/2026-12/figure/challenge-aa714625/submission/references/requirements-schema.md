# 字段、别名与报告约定

## 1. 要求 JSON 的规范化字段

脚本不要求固定键名；下列别名都会被识别。嵌套在 `output`、`requirements`、`spec`、`target`、`export` 等对象里的字段也会被搜索。

| 规范字段 | 常见别名 | 说明 |
| --- | --- | --- |
| `case_id` | `case_id`, `caseId`, `id` | 原样写回 `preflight.json`/`result.json` |
| `file_name` | `file_name`, `filename`, `output_file`, `output_name` | 可含子目录；无扩展名时按格式补 |
| `format` | `format`, `file_format`, `export_format`, `output_format`, `type` | `tiff`/`pdf`/`eps`，可从文件名推断 |
| `width_in` / `height_in` | `width_in`, `width`, `physical_width`, `page_width`, `width_mm`, `width_cm`, `width_pt`, `width_px`, `width_um` | 单位可来自字段名、`{value, unit}` 或尺寸对象 |
| `unit` | `unit`, `units`, `size_unit`, `dimension_unit` | `in`/`cm`/`mm`/`pt`/`px`/`um`；只作用于尺寸，不受线宽单位影响 |
| `dpi` | `dpi`, `resolution`, `resolution_dpi`, `resolution_ppi`, `raster_dpi`, `target_dpi` | 可为数字或 `{value: 600}` |
| `color_mode` | `color_mode`, `colorspace`, `color_space`, `colour_mode`, `mode` | 归一为 `rgb`/`cmyk`/`gray` |
| `compression` | `compression`, `compress`, `tiff_compression`, `pdf_compression` | 归一为 `lzw`/`deflate`/`none`/`jpeg`/`packbits`/`ccitt` |
| `font_embedded` | `font_embedded`, `fonts_embedded`, `embed_fonts`, `font.embed` | 布尔或 `embedded`/`outline`/`none` |
| `font_family` | `font_family`, `font_name`, `font.family`, `typeface` | 缺失字体时回退并记录 |
| `transparent` | `transparent`, `transparency`, `background: transparent`, `alpha` | 布尔 |
| `min_line_width_pt` | `min_line_width_pt`, `line_width_pt`, `linewidth.min_pt` | 单位 pt |
| `max_file_size_mb` | `max_file_size_mb`, `max_size_mb`, `file_size.max_mb`, `max_file_size_kb` | 最终文件大小 |
| `min_raster_dpi` | `min_raster_dpi`, `image_dpi`, `embedded_image_dpi` | 只对 PDF/EPS 内嵌位图有意义 |
| `keep_vector` | `vector`, `keep_vector`, `preserve_vector` | PDF/EPS 默认矢量 |
| `output_contract` | `output_contract`, `output_schema`, `result_contract` | 见第 3 节 |

尺寸也接受：

```json
{"physical_size": {"width": 3.5, "height": 2.5, "unit": "in"}}
{"size": {"value": [90, 60], "unit": "mm"}}
{"figure_size": [3.5, 2.5]}
```

## 2. preflight.json

```json
{
  "schema_version": "figure-export-preflight/v1",
  "file": "figure.tiff",
  "format": "tiff",
  "case_id": "case-1",
  "required": {
    "file_name": "figure.tiff",
    "format": "tiff",
    "width_in": 3.5,
    "height_in": 2.5,
    "dpi": 600,
    "color_mode": "rgb",
    "compression": "lzw",
    "font_embedded": null,
    "transparent": false,
    "min_line_width_pt": 0.5,
    "max_file_size_mb": 10
  },
  "metrics": {
    "width_px": 2100,
    "height_px": 1500,
    "effective_dpi": 600.0,
    "declared_dpi": [600.0, 600.0],
    "color_mode": "rgb",
    "compression": "lzw",
    "file_size_bytes": 123456,
    "sha256": "..."
  },
  "checks": [
    {
      "name": "resolution_dpi",
      "label": "effective resolution (dpi)",
      "required": 600,
      "measured": 600.0,
      "pass": true,
      "applicable": true,
      "tolerance": 9.0,
      "method": "pixels / requested physical size (not the header tag alone)",
      "note": ""
    }
  ],
  "checks_by_name": {"resolution_dpi": {"...": "同上"}},
  "all_pass": true,
  "failed_checks": []
}
```

检查项名称包括：`file_name`、`format`、`readable`、`render_ok`、`non_blank`、`physical_size`、`pixel_size`、`resolution_dpi`、`color_mode`、`embedded_image_colorspace`、`compression`、`font_embedded`、`transparency`、`vector`、`min_line_width_pt`、`min_raster_dpi`、`max_file_size_mb`、`text_clipping`、`missing_glyphs`。

- `applicable: false` 表示该要求不适用于该格式或没有要求；此时 `pass` 为 `true`，`note` 说明原因。
- `all_pass` 只由 `applicable: true` 的检查决定。
- `metrics.file_size_bytes`、`metrics.sha256` 和 `metrics.file_path` 都来自最终文件。

## 3. result.json

优先遵循要求 JSON 里的 `output_contract`：

```json
{
  "required_fields": ["case_id", "artifacts", "status"],
  "json_schema": {
    "type": "object",
    "properties": {
      "case_id": {"type": "string"},
      "artifacts": {
        "type": "object",
        "properties": {"figure": {"type": "string"}, "preflight": {"type": "string"}}
      },
      "status": {"enum": ["success", "partial", "failed"]}
    }
  }
}
```

字段填充规则：

- 支持本地 `$ref`（`#/definitions/...`、`#/$defs/...`）、`allOf`、`anyOf`/`oneOf`（取第一个分支）、`type: [..]` 联合类型；
- 按 `required`/`required_fields` 递归补齐；数组按 `minItems` 生成元素，`items` 为对象时补其必填字段；
- `additionalProperties: false` 时只输出 `properties` 声明的字段；`_meta`/`status` 等额外字段不会写入；
- 违约时 `_meta.contract_satisfied=false` 并在 `_meta.contract_validation_errors` 中给出路径；闭包契约不写 `_meta`，错误只保留在 preflight 的 notes/metrics。
- 名称含 `figure`/`image`/`output`/`file`/`png`/`tif`/`pdf`/`eps` → 图文件相对路径
- 名称含 `preflight`/`report`/`check`/`log` → `preflight.json`
- `case_id` → 原值
- `status` → `success`/`partial`/`failed`
- `all_pass`/`passed`/`ok` → 布尔
- `orientation` → 按宽高判断 `landscape`/`portrait`
- `review.nodes`/`review.edges` → 图稿中文本/线/面元素计数
- `width`/`height`/`dpi`/`color_mode`/`compression`/`file_size_mb` → 实测值
- `checks`/`measurements` → preflight 的检查列表

没有契约时输出：

```json
{
  "case_id": "case-1",
  "status": "success",
  "artifacts": {"figure": "figure.tiff", "preflight": "preflight.json"},
  "outputs": [
    {"path": "figure.tiff", "role": "figure", "format": "tiff"},
    {"path": "preflight.json", "role": "preflight", "format": "json"}
  ],
  "all_pass": true,
  "preflight": "preflight.json",
  "_meta": {"challenge_id": "challenge-aa714625", "generator": "export_artwork.py"}
}
```

## 4. 不适用与失败

| 情况 | 行为 |
| --- | --- |
| TIFF 被要求“字体嵌入” | `font_embedded` 标 `applicable: false`，说明 TIFF 是像素不是字体程序 |
| PDF/EPS 被要求“dpi” | 页面本身无固有 dpi；`resolution_dpi` 标不适用，内嵌位图另查 `min_raster_dpi` |
| EPS 被要求透明 | 标准 EPS 无 alpha；`transparency` 如实失败 |
| 没有 PyMuPDF 的 CMYK PDF | 导出 RGB，`color_mode` 如实失败 |
| 文件超限 | 尝试更小压缩；仍超限则 `max_file_size_mb` 失败 |
| 图稿导出异常 | 仍写 `preflight.json`/`result.json`，`status: failed`，保留 traceback 摘要 |
