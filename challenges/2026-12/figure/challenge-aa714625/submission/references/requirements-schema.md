# 字段和实测口径

| 要求 | 处理与证据 |
| --- | --- |
| `file_name`、`format` | 以相对文件名为准，包括没有后缀的名称。格式可从后缀推断。拒绝路径回退、绝对路径、报告重名、格式冲突。 |
| `width_mm`、`height_in`、`size_mm`、`physical_size`、`size` | 接受逐维单位、带单位字符串、数对和带 unit 的对象。1 in = 25.4 mm = 72 pt。只指定一边时按原图比例推算。两边都缺时用原图尺寸。 |
| `dpi`、`resolution_dpi`、`min_raster_dpi` | TIFF 未指定 DPI 时用 300。回读像素数、标签、物理尺寸、双轴采样率。矢量页没有单一 DPI。嵌入图按实际像素和放置尺寸算，检查配置给出的下限。另列源阵列诊断 `source_min_ppi`。若要求原生下限，使用 `min_native_dpi`。 |
| `color_mode`、`color_space`、`compression` | RGB、CMYK、gray。TIFF 支持 LZW、Deflate、PackBits、无压缩、JPEG 和二值 Group4。Group4 输出每样本 1 bit，不能同时满足 8 bit 灰度要求。PDF 查颜色算子、嵌入图和流过滤器。EPS 同时核对绘制命令与 Matplotlib 图像块。设备色转换不提供 ICC 打样。 |
| `font_family`、`embed_fonts`、`font_embedded` | 记录可用字体、缺字警告。PDF 查字体文件和描述符，EPS 查字体资源。字体回退无法满足特定字体硬要求。无文字时嵌入项不适用。明确要求 outline 时用矢量路径绘制，检查字体资源和路径，目视复核字形。 |
| `transparent`、`transparent_background`、`flatten_transparency` | TIFF 检查 alpha 极值。灰度透明输出 LA。PDF 读取绘制透明度和页面内部背景。EPS 不支持标准 alpha。矢量取消透明时对白底近似，需核对重叠图层。 |
| `min_line_width_pt`、`line_width` | 视为最小线宽。PDF 优先用最终页面描边，EPS 乘放置比例。TIFF 以线段和轴脊位置定位，在最终像素上沿法线取对比度截面，报告低十分位数和一个像素的容差，最小线宽向上取整到整像素。抽样不证明全局最小值。 |
| `keep_vector`、`preserve_vector` | 要求为真时查路径或文字，纯位图加白底不能算保留矢量。 |
| `max_file_size_mb`、`max_file_size_kb`、`max_file_size_bytes` | 以最终字节数判定，MB 与 KB 分别按 1024² 和 1024 字节。 |
| `case_id`、`output_contract` | 支持 required_fields、json_schema 及部分本地引用。未知语义和复杂组合须按实际契约复核。没有契约时提供状态、产物相对路径、文件清单和汇总。 |

每项检查均含 required、measured 和 pass。未适用或未验证时同时读 applicable、method、note，失败诊断见 failed_checks。只对实际执行的检查作结论。页面边缘、文字框、alpha 和像素统计无法穷尽排版风险。没有 PyMuPDF 或 Ghostscript 时采用结构与算子检查，渲染未验证。
