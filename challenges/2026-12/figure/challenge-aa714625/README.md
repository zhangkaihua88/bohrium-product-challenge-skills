# 科研绘图｜规范导出与文件检查

[官方题面](https://play.bohrium.com/challenge/challenge-aa714625/guide) · ARMI:2612.000029v1 · [v1.2.0 作品目录](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-aa714625-v1.2.0/challenges/2026-12/figure/challenge-aa714625/submission)

将已有 Matplotlib 图稿导出为 TIFF、PDF 或 EPS，按实际文件核对尺寸、采样率、色彩、压缩、线宽、字体和透明度。预检报告同时记录未验证的项目。

## 使用

先读 [SKILL.md](submission/SKILL.md)。在本目录准备技术要求 JSON 和提供 `make_figure()` 的可信作图脚本。按 [依赖清单](submission/requirements.txt) 准备环境后运行以下命令。

```bash
python -B submission/export_artwork.py requirements.json figure.py output
```

输出目录中应有指定文件名的图件、`preflight.json` 和 `result.json`。检查 `failed_checks` 和 `unverified`，并打开成品复核标注位置和叠色。TIFF 线宽来自像素截面抽样。缺少 PDF 或 EPS 渲染器时，结构检查无法证明图稿已正确显示。

[字段与测量方法](submission/references/requirements-schema.md) · [设计、验证和限制](submission/SUBMISSION.md)

## 版本记录

| 版本 | 说明 |
| --- | --- |
| [v1.2.0](https://github.com/zhangkaihua88/bohrium-product-challenge-skills/tree/2026-12-challenge-aa714625-v1.2.0/challenges/2026-12/figure/challenge-aa714625/submission) | 增加 TIFF 线宽抽样、EPS 位图和缩放检查、PDF 设备色输出与独立案例契约。21 个自备案例符合预期，其中 1 个纯位图 PDF 正确触发矢量检查失败。 |
| v1.1.0 | 第二轮修复版。四模型复核后修正尺寸单位绑定、无 PyMuPDF PDF 降级、Type0 字体合并、RGBA 空白/不透明 alpha、闭包与 `$ref` 契约、PDF 透明误报、EPS 全字体内嵌、`clip_on` 文字裁切检测。21/21 本地案例 + 16/16 回归。 |
| v1.0.0 | 首版。21 个本地案例；四模型交叉复核后修正缺字捕获、RGBA alpha、矢量/栅格判定、无 PyMuPDF PDF 兜底、嵌套字段等。 |

## 许可

本作品采用 [MIT 许可证](submission/LICENSE)。第三方依赖按各自许可证使用。
