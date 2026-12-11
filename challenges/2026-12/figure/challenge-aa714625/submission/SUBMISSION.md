# 规范导出与文件检查 · 提交说明

## 好任务

本 Skill 面向“已有 matplotlib 图稿，但需要按期刊/出版社技术要求导出并验收”的场景。典型输入是三样东西：一份技术要求 JSON（目标文件名、TIFF/PDF/EPS、物理尺寸、dpi、色彩空间、压缩、字体嵌入、透明度、最小线宽、文件大小上限等）、一个提供 `make_figure()` 的 Python 作图脚本、一个输出目录。期望产出是真实可打开的目标图文件、`preflight.json` 和符合案例 `output_contract` 的 `result.json`。

它明确不处理：重新做科学数据分析、重画科学内容、替代作者判断科学含义、在没有实际运行的情况下声称某个外部软件兼容，以及把插值放大或只改 dpi 标签说成“恢复原生高分辨率”。这些边界让报告中的每个数字都能回到真实文件。

这个任务值得做，因为科研图最常见的交付事故不是“图画错了”，而是导出后才发现边缘文字被裁、特殊符号缺字、dpi/尺寸/色彩模式不符、字体没嵌入、TIFF 压缩方式不对或文件超限。把这些检查固化成可复用的脚本和报告，比每次手工打开软件逐项核对更稳定，也更容易在 Harness 中复现。

## 好作品

入口是 `SKILL.md`，运行入口是根目录 `export_artwork.py`，调用方式固定为：

```bash
python export_artwork.py <要求.json> <作图脚本.py> <输出目录>
```

模块分工：

- `scripts/requirements.py`：读取要求 JSON，兼容扁平、嵌套、别名和单位换算；单位与所属字段绑定（支持 `mm/cm/in/pt/px/um`、`width_mm`、逐维单位和字典写法），不会被线宽单位污染；保留原始 JSON。
- `scripts/figure_ops.py`：载入 `make_figure()`，应用尺寸、dpi、字体、线宽、透明度；做版面保护并检测 `clip_on` 文字是否越过裁剪框；按 TIFF/PDF/EPS 导出。TIFF 用 Pillow 控制 dpi/压缩/色彩模式；PDF 用 Type 42 字体并按 tight 内容放到精确页面；EPS 重写颜色算子并用 `gsave/concat` 包到精确 BoundingBox。
- `scripts/inspect_file.py`：只读最终文件。TIFF 用像素数/要求尺寸计算有效 dpi，不信任头标签；alpha 全不透明不再误报透明，空白 RGBA 先合成白底再判断；PDF 读 MediaBox、字体对象/`FontFile`、流过滤器、实际使用的 ExtGState、线宽和内嵌图；EPS 读 BoundingBox、字体资源和颜色/线宽算子。无 PyMuPDF 时用 PDF 结构标记判断可读性并补空白检测，不把合法 PDF 直接判失败。
- `scripts/preflight.py`：把要求与实测值逐项比较，输出 `checks`、`checks_by_name`、`required`、`metrics`、`all_pass`、`failed_checks`。
- `scripts/result_writer.py`：按案例 `output_contract` 的 `required_fields`/`json_schema` 生成 `result.json`；支持 `$ref`、`allOf/anyOf/oneOf`、联合类型和 `minItems`，遵守 `additionalProperties: false`，没有契约时写通用结构。
- `references/requirements-schema.md`：字段、别名、preflight 和 result 约定。

主要判断规则：

1. 物理尺寸和 dpi 都以真实文件为准；TIFF 的有效 dpi = 像素数 / 要求物理尺寸，改 dpi 头标签不能通过。
2. 先按 tight bbox 渲染，再放到精确尺寸的画布/页面，避免为了“贴边”裁掉文字；同时保持目标物理尺寸不变。
3. 字体嵌入、透明、矢量、压缩、文件大小分别检查；不适用项标 `applicable: false` 并说明原因。
4. CMYK PDF 依赖 PyMuPDF 时如实转换；不可用时如实失败，不谎报。EPS 没有标准 alpha，要求透明时如实报告限制。
5. 失败也写 `preflight.json` 和 `result.json`，保留真实失败状态。

复用到新案例时，只需替换要求 JSON 和作图脚本；如果字段名陌生，先看 `requirements_raw`/`notes`，再在 `references/requirements-schema.md` 补别名。

## 好效果

本地用 21 个自备案例做了反复测试，覆盖：

- TIFF：RGB、CMYK、灰度、LZW、deflate、packbits、透明 RGBA、mm 单位、600/400/300 dpi。
- PDF：矢量、字体嵌入、透明、CMYK、灰度、内嵌位图有效 dpi、tight 内容放到精确页面、嵌套要求字段。
- EPS：矢量、字体嵌入、CMYK/灰度颜色算子转换、精确 BoundingBox、边缘文字裁切。
- 契约：带 `output_contract` 的 `result.json` 字段生成。
- 异常：缺少文件、格式不匹配、伪造 dpi 头标签、缺字段、`make_figure()` 返回 tuple、无扩展名文件名、子目录文件名。

最近一次 `python validation/run_all.py` 的结果是 **21/21 案例通过**；针对第二轮复核新增的 `python validation/review_regressions.py` 为 **16/16 通过**（尺寸字符串/逐维单位、字典要求、RGBA 空白、不透明 alpha、无 PyMuPDF PDF、Type0 字体合并、空白 PDF、闭包/`$ref`/`minItems` 契约、裁剪文字检测）。独立复核不只读本 Skill 的 preflight：TIFF 用 Pillow 重新读尺寸/mode/dpi/压缩；PDF 用 PyMuPDF 重新读页面尺寸、用 `extract_font()` 重新确认字体嵌入、渲染页面并检查文字块是否越界；EPS 用 `epstopdf` 转 PDF 后用 `pdffonts` 和 PyMuPDF 复核。另有一个负例：创建“像素只有 300 dpi、头标签写 600 dpi”的 TIFF，检查器正确判定 `resolution_dpi` 与 `physical_size` 均不通过，证明没有信任头标签。

第二轮四模型复核（DeepSeek、Step-5、Hy4、Doubao）在修复后版本上实际运行并读取会话；主要修复了尺寸单位绑定、无 PyMuPDF 的 PDF 降级、Type0/CIDFont 字体合并、RGBA 空白与全不透明 alpha、闭包/`$ref`/`allOf`/`minItems` 契约、PDF 透明 ExtGState 误报、EPS 全字体内嵌判定、axes 内 `clip_on` 文字裁切检测。审查输出与会话导出保存在 `validation/reviews/round2/`。

最终交付前还用本机真实会话生成了 `validation/genuine-trace.jsonl`，`playground trace validate` 返回 `valid=true`（34 个事件、26 个可用事件）；`playground submit --dry-run` 返回 `status=dry_run`，仅做打包预检，未占用正式提交次数。

仍会失败或有限制的情况：

- 没有 PyMuPDF 时，PDF 的 CMYK/灰度重着色、内嵌位图有效 dpi 能力下降；基础 PDF 仍可导出，`render_ok` 改为按 PDF 结构标记实测，字体和空白另有正则/内容流兜底，但复杂 PDF 的裁切细节仍以 PyMuPDF 可用时最可靠。
- EPS 标准不支持 alpha；要求透明 EPS 时会失败而不是假通过。
- EPS 中已嵌入的 RGB 位图不会在颜色算子改写时被转成 CMYK；遇到这种组合会如实增加 `embedded_image_colorspace` 失败项，而不是谎报通过。
- 字体缺失时会回退到 DejaVu Sans，报告会记录回退；如果案例强制要求某个未安装字体，外观可能与要求不同。
- 极端版式（大量图外标注、复杂嵌套坐标变换）可能只能缩小内容或如实报告裁切风险，不能保证 100% 自动修复。
- 以上都是本地合成案例的验证结果；没有运行官方隐藏案例，因此不声称官方分数。

作品公开位置见 `GITHUB_URL.txt`。


