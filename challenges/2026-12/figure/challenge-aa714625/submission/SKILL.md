---
name: scientific-figure-export-preflight
description: Export matplotlib scientific figures to TIFF, PDF or EPS under a JSON requirement file, then measure the real file and write a truthful preflight.json and result.json. Use for figure-format compliance, physical size, DPI, color mode, compression, font embedding, transparency, line width, file-size limits and clipping checks.
---

# 科研图规范导出与文件检查

## 1. 适用任务

当输入包含以下三样东西时使用本 Skill：

1. 技术要求 JSON（目标文件名、格式、物理尺寸、分辨率、色彩空间、压缩、字体、透明度、线宽、文件大小等）；
2. 一个 Python 作图脚本，其中 `make_figure()` 返回 `matplotlib.figure.Figure`；
3. 一个输出目录。

本 Skill 负责把该 Figure 按技术要求导出为 TIFF、PDF 或 EPS，并**读取真实生成的文件**写出 `preflight.json` 与 `result.json`。它不重新设计科学内容，不做数据分析，也不声称在未实际运行过的外部软件中验证过兼容性。

## 2. 快速执行

```bash
python export_artwork.py <要求.json> <作图脚本.py> <输出目录>
```

脚本在输出目录生成：

- `<file_name 指定的图文件>`（TIFF/PDF/EPS）
- `preflight.json`
- `result.json`

退出码通常为 0；导出失败时也会写出可读的失败报告，便于 Harness 继续检查。先看 `preflight.json` 的 `all_pass` 和 `failed_checks`。

## 3. 执行步骤

### 3.1 读要求并归一化

读要求 JSON，保留原始内容。脚本用 `scripts/requirements.py` 接受常见别名和嵌套写法，例如：

- 文件名：`file_name`、`filename`、`output_file`
- 尺寸：`width_in`/`height_in`、`physical_size`、`size: [w,h]`、`size: {value:[w,h], unit:"mm"}`
- 单位：`in`、`cm`、`mm`、`pt`、`px`
- 分辨率：`dpi`、`resolution`、`resolution_ppi`、`{value:600}`
- 色彩：`color_mode`、`colorspace`、`RGB`/`CMYK`/`grayscale`
- 压缩：`compression`、`LZW`/`deflate`/`none`/`jpeg`/`packbits`
- 字体：`font_embedded`、`font: {family, embed}`
- 透明度：`transparent`、`background: transparent`
- 线宽：`min_line_width_pt`
- 文件大小：`max_file_size_mb`、`{max_mb: 10}`
- 结果契约：`output_contract`（可含 `required_fields` 和 `json_schema`）

若字段缺失，脚本记录到 `notes`，不臆造要求。TIFF 缺 `dpi` 时默认 300 并在报告中注明。

### 3.2 载入图稿

`scripts/figure_ops.py` 用 `importlib` 载入作图脚本，调用 `make_figure()`。支持返回 `Figure` 或包含 `Figure` 的 tuple。载入前把 matplotlib 后端切到 `Agg`。

### 3.3 应用要求

在调用 `make_figure()` 之后统一应用，避免被脚本覆盖：

- **物理尺寸**：`fig.set_size_inches(width, height)`；TIFF 的像素尺寸为 `round(inch × dpi)`。
- **分辨率**：`fig.set_dpi(dpi)`。
- **字体**：优先使用要求字体；缺失时回退 `DejaVu Sans` 并在报告注明。PDF/EPS 用 Type 42 嵌入字体；要求 outline 时接受字形轮廓。
- **线宽**：对 `Line2D`、`Patch`、`Collection`、坐标轴脊线、刻度线、网格线和图例边框统一抬到最小线宽。
- **透明度**：要求透明时把 figure/axes 背景设为透明；要求不透明时把 artist 的 alpha 置 1，并把 RGBA 图像合成到白底。
- **色彩空间**：TIFF 用 Pillow 转 `RGB`/`CMYK`/`L`；PDF 的 CMYK/灰度用 PyMuPDF 重着色（不可用时在报告中如实失败）；EPS 重写 `setrgbcolor`/`setgray` 为 CMYK/灰度。

### 3.4 版面保护

先按固定物理尺寸布局，再检查文字边界。`fit_layout()` 会：

1. 关闭会与固定尺寸冲突的 layout engine；
2. 根据 tight bbox 增加子图边距；
3. 把越界的文字/刻度标签平移回画布内；
4. 记录 `overflow_before_in`、`overflow_after_in`、`fits`。

导出时先按 tight bbox 渲染，再放到精确尺寸的画布/页面上（TIFF 用 Pillow，PDF/EPS 用内容流变换或 PyMuPDF），因此不会为了“紧贴内容”而裁掉边缘文字，也不会改变目标物理尺寸。

### 3.5 导出

| 格式 | 做法 | 关键检查 |
| --- | --- | --- |
| TIFF | matplotlib + Pillow；设置 dpi、压缩、色彩模式、alpha | 像素尺寸、有效 dpi、mode、compression、透明通道、文件大小 |
| PDF | matplotlib `pdf.fonttype=42`；可选 PyMuPDF 重着色；tight 页面放到精确页面 | MediaBox、字体嵌入、色彩算子、透明 ExtGState、矢量、内嵌位图有效 dpi |
| EPS | matplotlib `ps.fonttype=42`；CMYK/灰度重写颜色算子；EPS 内容流包到精确 BoundingBox | BoundingBox、字体资源、颜色算子、`setlinewidth`、矢量 |

### 3.6 读取真实文件并写 preflight

`scripts/inspect_file.py` 只从最终文件读取。重要规则：

- **不信任 TIFF 头里的 dpi 标签**：有效 dpi 用 `像素数 / 要求物理尺寸` 计算；同时用标签换算的物理尺寸做交叉检查。改文件头 dpi 标签不能骗过本检查。
- **PDF** 读 MediaBox、字体对象、`FontFile`/Type 3、流过滤器、`ca`/`CA`、`w` 线宽；有 PyMuPDF 时读取页面字体、内嵌图有效 dpi、文字块边界和矢量线宽。
- **EPS** 读 `%%BoundingBox`/`%%HiResBoundingBox`、`%%DocumentProcessColors`、`setrgbcolor`/`setcmykcolor`/`setgray`、`FontType 3/42`、`setlinewidth`。
- **渲染可读性**：TIFF 用 PIL `load()`；PDF 用 PyMuPDF 打开/渲染；EPS 检查 PostScript 头和 `showpage`。
- **裁切**：PDF 用文字块 bbox 与页面比较；TIFF/EPS 用 tight bbox 的 `fits` 结果，并记录边缘像素警告。

`preflight.json` 的关键结构：

```json
{
  "checks": [
    {"name": "resolution_dpi", "required": 600, "measured": 600.0, "pass": true,
     "applicable": true, "method": "pixels / requested physical size"}
  ],
  "checks_by_name": {"resolution_dpi": {"required": 600, "measured": 600.0, "pass": true}},
  "metrics": {"file_size_bytes": 123456, "sha256": "..."},
  "required": {"file_name": "fig.tiff", "format": "tiff", "dpi": 600},
  "all_pass": true,
  "failed_checks": []
}
```

没有要求、或不适用于该格式的项会标 `applicable: false` 且 `pass: true`，并在 `note` 说明原因（例如 TIFF 不嵌入字体、PDF 无固有 dpi）。

### 3.7 写 result.json

`scripts/result_writer.py` 优先遵循输入里的 `output_contract`：

- 有 `json_schema` 时按 properties 生成字段；支持本地 `$ref`、`allOf`/`anyOf`/`oneOf`、联合 `type` 和 `minItems`；
- 有 `required_fields` 时保证字段存在；
- `additionalProperties: false` 时只输出声明字段，不写入 `_meta`/`status` 等额外键；
- 没有契约时写出通用结构：`case_id`、`status`、`artifacts.figure`、`artifacts.preflight`、`outputs`、`all_pass`、`preflight`、`_meta`。

`status` 为 `success`（全部适用检查通过）或 `partial`（有失败项但文件已生成）；导出崩溃时写 `failed`。`_meta` 保留要求摘要、失败项和契约回显，不写任何凭证。

## 4. 判断规则与边界

- **只报告实测值**。不要用“应该通过”代替测量；不要在报告里写“已在 Adobe/Photoshop 中验证”，除非确实运行过。
- **不伪造分辨率**。不要把位图插值放大或只改 dpi 头标签说成原生高分辨率；有效 dpi 由像素数/物理尺寸计算。
- **单位绑定**。尺寸单位跟随 `size`/`width`/`height` 对象解析，支持 `mm/cm/in/pt/px/um` 和逐维单位；不要把线宽的 `unit` 用到尺寸上。
- **矢量优先**。PDF/EPS 默认保留矢量；内嵌位图单独报告有效 dpi。
- **字体**：Type 42 或 Type 3 都算嵌入；Type0 与 CIDFont 按 BaseFont 合并；要求 outline 时接受轮廓。字体缺失时回退并在 `notes` 记录。
- **EPS 透明**：EPS 没有标准 alpha；要求透明时如实报告不支持，不用假 pass。
- **CMYK/RGB/灰度 PDF**：PyMuPDF 可用时按要求的色彩空间 `recolor`；不可用时导出并以真实算子判定，绝不谎报。
- **无 PyMuPDF**：PDF 用 header/xref/EOF 结构校验可读性，并用内容流算子判断空白；内嵌图 dpi 无法测量时如实标不可用。
- **文件大小**：实测最终文件；TIFF 在无固定压缩要求时尝试更小的无损编码，PDF 有 PyMuPDF 时做最大 deflate/garbage collection。
- **失败也要交付**：即使图导出失败，也写 `preflight.json` 和 `result.json`，让 Harness 能看到真实失败状态。

## 5. 复用与新案例

1. 把本目录整体作为 Skill 包，入口是 `SKILL.md`，运行入口是根目录 `export_artwork.py`。
2. 新案例只需替换要求 JSON 和作图脚本，不需要改 Skill。
3. 先跑一个案例看 `preflight.json` 的 `failed_checks`；若字段名陌生，先看 `requirements_raw` 和 `notes`，再在 `references/requirements-schema.md` 里补别名。
4. 本地自测可运行 `python validation/run_all.py`（需要把 `validation/` 与 `submission/` 放在同一工作副本中）。

## 6. 依赖

- 必需：Python 3.10+、matplotlib、numpy、Pillow。
- 推荐：PyMuPDF（PDF 的 RGB/CMYK/灰度重着色、内嵌图有效 dpi、文字裁切检查）。缺失时基础 PDF 仍可导出：可读性按 PDF 结构标记判断，空白按内容流判断，字体按对象/Type0 合并测量；内嵌图有效 dpi 会如实标为不可用。
- 可选外部工具（仅用于独立复核，不是运行必需）：`pdfinfo`、`pdffonts`、`epstopdf`。

详细字段表见 [references/requirements-schema.md](references/requirements-schema.md)。
