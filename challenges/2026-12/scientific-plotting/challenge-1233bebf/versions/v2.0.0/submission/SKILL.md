---
name: relation-figure-correction
description: "校正科研机制图、流程图和框架图的错接与反向箭头，按横竖版重排节点与标签。Use for scientific diagram arrow repair, converging branches and layout changes from a source image and a supplied relation list. Deliver the actual picture, revision notes and contract-bound result.json."
---

# 关系图的箭头校正与版面重排

先通读 `/input/case.json`、`task.md`、`relations.json`、`capability_scope.json` 和原图。确认正确端点、目标朝向和允许改动的范围。以当前材料里的实际文件名为准，案例清单的 `title` 不自动当成图题。

**允许重新布线且已具备节点信息时**，在工作目录运行下面的命令。若案例还要求生图编辑或事先标定保护区，先按下一节准备。脚本读取分文件输入，生成实际图稿、逐边说明和 `/app/output/result.json`，重开交付文件核验。无需另写绘图程序。

```sh
python3 -B /skills/weekly-skill/scripts/revise.py --redraw
```

本地若目录为 `input/`、`skill/`，运行 `python -B -X utf8 skill/scripts/revise.py --redraw`。默认输出 `output/`，中间文件留在 `work/`。其他位置可传 `--case 路径 --work 目录 --out 目录`。

## 先看原图，明确要改的地方

- 正确关系以清单为准。原图用于定位错线、保留题名、分组、图案、颜色、图例和原有标注。看清的原方向可按边 ID 记为 `{"e1":"箭头从 B 指向 A，需翻转","e2":"缺线"}`，传 `--observed /app/work/observed.json`。用 `--notes /app/work/notes.md` 补充素材处理、工具调用和保留范围。脚本另附成图端点、层序和检查数据。
- 省略 `--redraw` 和 `--out` 可先在工作目录生成 `graph.json`、`source.json` 和 `prompt.md`。查看 `environment/resources.yaml` 或工具清单。环境提供且授权使用图像编辑模型时，把原图、提示词和任务规定的保护区一起送入模型，保留真实输出。沿线检查端点、方向、文字和图例。错字、反向或破坏原图案时做局部遮罩修正。允许重画时也可提取合格草稿的排布作 `--draft`，由脚本精确重布线。未实际调用的工具不要写成已使用。
- **要移动原画**，用节点 ID 绑定不含旧线的半开矩形，如 `{"n1":[50,64,248,176]}`。传 `--source /input/original.png --node-crops /app/work/boxes.json`，若输入已明确给出 `node_crops` 则自动读取。核验每块的标签、边框和图案，保留完整不透明框，无缩放搬移。源图尖端检测只提示框旁疑似朝内的箭头，不能判断远端是谁。若需固定原坐标，仅在可编辑范围修图，使用 `check_figure.py --protected-source 原图 --editable-mask 掩膜 --raster 定稿` 对比非白区域。禁止重画时走许可的图像编辑流程。

## 复核关系和版式

1. 用清单逐条核对 `graph.json`。一组来源分别连到同一个目标，每条都要有独立线身和箭尖。看到 `A ← B` 应从 B 出发，尖端贴 A。区分双向、无向、开放箭头、抑制横杠和反馈线。含义与可见边文字分别核对，不自行改写限定语。
2. 脚本无法识别字段时按 [图稿清单](references/graph.md) 转录，重跑加 `--graph /app/work/graph.json`。按原要求设 `rank`、`order` 和 `ports`。例如上排多路向下汇入一框，按物理端点分别限定南侧出、北侧入。朝向仅见于任务书时可显式给 `--orientation portrait` 或 `landscape`。图内已有题名、颜色或图例未进清单时补齐。不能通过删关系腾空间。
3. **打开交付图**，按原始清单从每个起点追线到终点，放大确认箭尖朝向目标，左右两翼在线身一侧。核查层序、尺寸、边标签、节点图案、文字和图例。检查 `inspection.json` 与 `layout.json`，有交叉时优先调整未锁定顺序或回边通道，重跑再查。固定画布内确实无法消除的交叉和未核实项写入说明。

## 交付

以 `output_contract` 为准。路径描述的 `value` 同时是输出文件名和对应 JSON 字段的值。使用脚本重画时已自动回读。若交付的是直接编辑后的图，先将图与修改说明放在契约规定的位置，再执行下列命令。嵌套或特殊契约可用 [显式绑定](references/graph.md) 加 `--plan`。只交案例要求的文件，回复列出路径和真实核验结果。

```sh
python3 -B /skills/weekly-skill/scripts/check_result.py --case /input/case.json --out /app/output --write
python3 -B /skills/weekly-skill/scripts/check_result.py --case /input/case.json --out /app/output
```
