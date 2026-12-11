# 科研绘图｜S06｜规范导出与文件检查

- 官方题号：`challenge-aa714625`
- 题面版本：`ARMI:2612.000029v1`
- 当前公开版本：`v1.1.0`
- Skill 入口：[submission/SKILL.md](submission/SKILL.md)
- 运行入口：`submission/export_artwork.py`

## 用途

读取技术要求 JSON 和提供 `make_figure()` 的 matplotlib 脚本，按 TIFF/PDF/EPS 导出，并读取真实文件写 `preflight.json` 与 `result.json`。覆盖物理尺寸、有效 dpi、色彩空间、压缩、字体嵌入、透明度、最小线宽、文件大小、矢量保留和文字裁切检查。

## 调用

```bash
python submission/export_artwork.py <要求.json> <作图脚本.py> <输出目录>
```

输出：目标图文件、`preflight.json`、`result.json`。

## 版本记录

| 版本 | 说明 |
| --- | --- |
| v1.1.0 | 第二轮修复版。四模型复核后修正尺寸单位绑定、无 PyMuPDF PDF 降级、Type0 字体合并、RGBA 空白/不透明 alpha、闭包与 `$ref` 契约、PDF 透明误报、EPS 全字体内嵌、`clip_on` 文字裁切检测。21/21 本地案例 + 16/16 回归。 |
| v1.0.0 | 首版。21 个本地案例；四模型交叉复核后修正缺字捕获、RGBA alpha、矢量/栅格判定、无 PyMuPDF PDF 兜底、嵌套字段等。 |

## 许可

MIT，见 `submission/LICENSE`。第三方依赖和参考资料见题目录 `调研与验证.md`。
