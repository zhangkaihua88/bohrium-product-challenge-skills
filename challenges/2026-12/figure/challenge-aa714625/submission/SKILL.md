---
name: scientific-figure-export-preflight
description: 按投稿规范将已有 make_figure() 图稿导出为 TIFF、PDF 或 EPS，实测成品并生成 preflight.json 和 result.json。用于给定 JSON 的科研图稿导出、印刷属性检查和边缘裁切排查。
---

# 科研图导出与预检

## 从实际输入开始

读取案例说明、技术要求 JSON 和作图脚本。找准含 `file_name` 的配置、提供 `make_figure()` 的可信 Python 文件和任务指定输出目录。若另有 `case.json`，先核对 `case_id`、`output_contract` 和路径。放在同一输入目录的契约会自动合并。分开放置时在工作区复制要求 JSON，只补入缺少的契约和编号，保留原稿及数据路径。需要执行输入 Python，限可信材料和隔离环境。

以本文件所在目录为 Skill 根目录。不要假定当前目录就是安装目录。每例单独使用空输出目录。

```bash
python -B "$SKILL_ROOT/export_artwork.py" "$REQUIREMENTS" "$FIGURE_SCRIPT" "$OUTPUT_DIR"
```

入口依次接受要求 JSON、作图脚本、输出目录。依赖 Python 3.10+、Matplotlib、NumPy 和 Pillow。PDF 推荐使用 PyMuPDF，EPS 有 Ghostscript 时实渲染。离线时使用现有依赖。需要核对别名、单位、方法或降级边界时读 [字段与实测方法](references/requirements-schema.md)。

## 交付前逐项回读

1. 确认指定的相对路径、扩展名和实际格式。检查成品、`preflight.json`、`result.json` 三件是否齐全。不要用样例、预览、日志替代成品。遇到脚本返回 0 仍要检查报告。
2. 把原配置逐条与报告的 `required` 和 `checks` 比对。要求中缺失的映射须补到工作副本，使用原值和单位重跑。不要靠删掉失败条件通过检查。每项查看 `measured`、`pass`、`method`、`applicable`。检查 `all_pass` 与所有适用项的合取、`failed_checks`、`unverified`。没有实渲染时只报告结构检查。
3. 能渲染时打开成品，比较原图和成品中的轴、图例、数学符号、外侧标注、色条和误差带。看是否缺字、压线、裁边、失去层次或错误栅格化。TIFF 线宽仅为抽样估计。对嵌入图分别报告源阵列 PPI 和成品有效 DPI。插值、重写标签均不能增加原生细节。
4. 发现问题时仅在工作区调整导出和检查步骤，如校正单位、使用已安装且覆盖字符的字体、增加边距、重绘矢量元素或改用允许的无损编码。保留原始数据、系列、坐标含义和必要标注。重新导出到新目录并复检，用合格版本交付。冲突或无法实测的项目写明原因，禁止把失败改为通过。
5. 对照平台实际契约复读 `result.json`。核实编号、每个必填字段、相对路径、字节数和状态，关闭额外属性的契约只写允许项。若契约包含脚本未识别的字段，按真实文件证据补齐并验证类型。不能确认时说明限制，保留部分成果。不要声称在未运行的应用中验证过。

每例只交任务指定文件。保留 `file_name` 的子目录和中文名。禁止用其他目录下的旧成品填补失败结果。
