---
name: relation-figure-correction
description: Repair reversed or misplaced arrows in a scientific diagram, preserve node artwork, and reflow the figure to the requested layout. Reads the original image and authoritative relations, then delivers a checked image, change notes and contract-matching result.json.
---

# 关系图的箭头校正与版面重排

## 1. 确认真值、范围和文件名

打开 `/input/case.json` 及其中引用的案例说明、关系表、原图与 `capability_scope`。常见分文件输入是 `/input/task.md`、`/input/relations.json`、`/input/original.png` 和 `/input/capability_scope.json`。关系表决定正确端点和科学含义。看原图确认哪条线连错或反向，记下需保留的标题、逐字标签、色标、图例、节点图案和固定区域。按任务书确认层序和同层顺序。`output_contract` 中路径描述的 `value` 是落盘文件名，字段和值均须复制到 `result.json`，另带原样的 `case_id`。

工具和联网以本案例能力约束为准。工作文件放 `/app/work`，结果落盘在 `/app/output`。本地用 `python <Skill目录>/scripts/revise.py --case <输入目录>/case.json --work <工作目录>`，重画时再加 `--out <输出目录>`。

```sh
python3 /skills/weekly-skill/scripts/revise.py
```

命令从案例和独立关系表准备 `/app/work/graph.json`。仅当目标方向只写在任务书中时，用 `--orientation portrait`、`landscape` 或 `square` 明示。如果输入是自由文本或结构不同，按 [图稿清单](references/graph.md) 转录并传 `--graph`。回读所有关系和布局，特别核对每条汇聚边的箭头是否分别指向同一目标、反馈经过哪一侧、双向或 T 端各在哪一端。显式约束用 `rank`、`order` 和 `ports`。原图有需复刻的标题或图例时补入图稿清单。

## 2. 按授权范围生成可交付的图

- 案例允许且环境提供图像编辑时，把原图和逐边要求送入已声明的图像编辑工具。可先运行 `python3 /skills/weekly-skill/scripts/render.py /app/work/graph.json --prompt`，再补任务书与保护区域。若任务要求用生图模型，按此步骤编辑已有原图。放大查看各箭头的尖端与两翼、节点纹理和逐字标签，再决定是否采用生成图。发现错字、反向、少边或图形变样时，按允许范围用掩膜修正，或将合格的布局草稿作为 `--draft` 交给下方重画流程。说明实际调用及取舍。
- 允许移动原节点并重画连线时，按 ID 为需要保留的节点记录源图矩形 `[left, top, right, bottom]`，右下边界不含，框内须排除旧箭头或连线。把这些坐标写入 `/app/work/node-crops.json`，并在命令中加入 `--source /input/original.png --node-crops /app/work/node-crops.json`。脚本原尺寸搬运框内图案与标签。普通标签或不需保留原像素的节点按清单重画。必须保留其他复杂插图时，在获准的重排或局部编辑中保留对应区域。
- 对原坐标固定的区域，只修改许可的像素。若给了同坐标编辑掩膜，以 `check_figure.py --protected-source 原图 --editable-mask 掩膜 --raster 成图` 校验，纯白为可编辑。工具不可用时在说明中写明实际状态，按许可范围处理。

把看图确认的原箭头、改后端点、层序和保留内容写入 `/app/work/changes.md`。重画已获准时，用下面的命令生成成图并读回，必要时加 `--draft`、`--source` 与 `--node-crops`。

```sh
python3 /skills/weekly-skill/scripts/revise.py --redraw \
  --graph /app/work/graph.json --notes /app/work/changes.md
```

`--redraw` 默认写 `/app/output`。标准路径契约自动绑定结果。图像编辑路径也把成图和说明写入契约指定路径，然后直接执行下方命令生成及校验 `result.json`。遇到额外或复杂字段时，按图稿清单说明准备显式 `--plan`。按要求导出真实 PNG 或其他许可格式。

```sh
python3 /skills/weekly-skill/scripts/check_result.py \
  --case /input/case.json --out /app/output --write
```

## 3. 打开成图后验收

1. 从每个源节点沿实际的线走到目标，逐条确认箭头、平头、虚线、反馈和边标签。汇聚箭头分别对齐目标的不同接点。每个箭头的尖端朝向目标，张开的两翼留在线杆一侧。检查交叉、碰框和短线断口。
2. 对照原图逐字核对标题、节点、图例和边标签。逐块查看复杂图案、线色和端记号，实际画布须满足尺寸和横竖版。重画记录在 `/app/work/inspection.json`，包括图元、终端像素和已搬运区的逐像素回读。发现偏差后重新生成并复验。
3. 阅读实际修改说明，区分原图确认的改动、版面迁移和未核查项。在输出目录验证 `result.json` 中的字段和文件可读。最终回复给出这些路径及实际检查结果。
