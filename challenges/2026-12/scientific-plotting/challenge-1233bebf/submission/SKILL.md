---
name: relation-figure-correction
description: Correct arrow endpoints and rearrange an existing scientific relationship diagram. Read the source image, authoritative relationships, layout and output contract. Use available image editing and produce an actual checked figure, change notes and result.json.
---

# 关系图的箭头校正与版面重排

## 1. 读案例并准备

打开 `/input/case.json`、题面、原图和关系表。核对 `output_contract` 里的必填字段、格式、尺寸和文件名。记录可编辑范围、固定插图、全部文字、图例及色标。在原图中找到错接、反向、遗漏的关系，记录对应端点和记号。正确关系和科学含义以输入清单为准。

用本 Skill 的脚本读结构化案例。Harbor 中 Skill 路径为 `/skills/weekly-skill`，本地改为实际路径。

```sh
python3 /skills/weekly-skill/scripts/revise.py --case /input/case.json --work /app/work
```

脚本生成 `/app/work/graph.json`。在图中代表节点的 ID、字面标签、源与目标、两端记号、虚实、颜色、反馈侧和布局约束都要与输入核对。如果是自由文本或不同表结构，依 [图稿清单](references/graph.md) 转录并补齐这些字段。给重要节点填写案例指定的 `rank`、`order`。科学含义写入 `meaning`，图中标签使用实际要求的 `label`。

## 2. 原图编辑与定稿

在题目环境的资源清单和可用工具中检查图像编辑能力。可用时，把原图和以下提示交给图像编辑模型，补上具体错线、图例、固定对象、画布和允许改动的范围。保存实际工具引用和返回图。

```sh
python3 /skills/weekly-skill/scripts/render.py /app/work/graph.json --prompt
```

- **保留原像素、插图或结构时**，用掩膜编辑许可范围。逐条核对新图后按案例文件名导出。相同坐标可用 `check_figure.py --protected-source 原图 --editable-mask 掩膜 --raster 成图` 检查范围，纯白为可编辑像素。画布重排时按题目许可的变换对照原图，记录核查位置。指定图像工具调用失败时，记录实际状态，采用案例允许的局部编辑方式。
- **允许重画简单关系图时**，及时运行下方完整交付命令得到一张可检查的图。生图满足全部尺寸、位置、端点和原样保留要求时可直接交付。可复用草稿应先按节点标签标出坐标，再传入 `--draft`。无法调用图像编辑工具时，记录实际情况，继续采用已授权的重画。

```sh
python3 /skills/weekly-skill/scripts/revise.py --redraw \
  --case /input/case.json --graph /app/work/graph.json \
  --work /app/work --out /app/output
```

保留生成草稿时加入 `--draft /app/work/draft.json`。案例或确认过的草稿指定进出节点的方位时，用 `edge.ports` 写明接入边。原图可读时，写出逐条原走线、修正走线和生图实情，用 `--notes /app/work/changes.md` 交给脚本。自动绑定失败时，从原契约写出实际字段、输出路径和格式，传 `--plan /app/work/result-plan.json`。直接编辑路径也可用 `check_result.py --case /input/case.json --out /app/output --plan /app/work/result-plan.json --write` 写入并检查结果。PNG 优先用 Pillow，环境缺少时可使用现成 SVG 导出器。缺字时选覆盖对应字符的字体。SVG 仅在案例接受时交付。

## 3. 核对最终文件

打开实际交付图，对照关系表和原图逐条走线。确认端点贴对节点、虚线间断明确、开放箭头和 T 端与线身相接。逐字读节点、边标签、标题和图例，确认对比度、出血边界、目标版式、每个固定元素以及指定尺寸。重点复查靠得很近的支线、图例色标和任何线段交叉。保持独立端点、图例留白与反馈通道。发现差异时，只调整错误的元素，重新导出并复验。

重画结果的 `/app/work/inspection.json` 记录实际 SVG 几何和最终 PNG 像素回读。用实际文件复核 `/app/output/result.json`，确认 `case_id`、契约字段，以及每个文件路径对应真实成图和修改说明。逐条说明已改位置、前后端点、方向、排版和保留内容。遇到模糊原图或未完成检查时写明具体项。
