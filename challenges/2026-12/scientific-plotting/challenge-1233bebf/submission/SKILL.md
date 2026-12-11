---
name: relation-figure-correction
description: Revise a scientific relationship diagram from a source image and authoritative nodes and edges. Use for arrow repair, arrow reversal, relation labels, and portrait or landscape re-layout. Produces a verified image, change notes, and the case-defined result.json.
---

# 关系图的箭头校正与版面重排

## 1. 读入案例并锁定内容

1. 打开 `/input/case.json`、案例的 `task.md`、原图和所有关系表。按运行环境中的 `environment/resources.yaml` 或工具清单确认可用的图像编辑模型、文件读取及图像导出工具。脚本位于本 Skill 自己的 `scripts/`。中间文件放 `/app/work`，交付写进 `/app/output`。
2. 先从 `output_contract` 记下必填字段、嵌套结构、允许值、产物文件名和格式。记录目标方向、尺寸、固定元素和可编辑范围。用原图定位错线，同时抄下需保留的标题、颜色和全部图例。实心箭头、开放箭头、T 端、线型和颜色按案例各自的定义。
3. 将节点、关系、需保留的图例抄入 `graph.json`，格式见 [图稿清单](references/graph.md)。每条边分别记录邻近 source 和 target 的端部符号，用显式 `rank` 和 `order` 落实指定的阶段和同层位置。保留逐字标签、并行关系和图例色标。回读原清单，逐条核对端点、端记号和关系含义。若输入有矛盾，记录涉及的边并处理能确认的部分。

## 2. 先调用生图模型

用 `python /skills/weekly-skill/scripts/render.py /app/work/graph.json --prompt` 生成逐边与图例提示，补上案例的编辑范围、固定对象和严格版式。把原图作为编辑输入，保存返回文件和实际工具引用。优先使用当前环境声明的图像编辑和区域遮罩能力。用原图和关系清单复核第一张结果，逐项核对节点标签、连接、端记号、图例与实际画布。已符合案例全部条件的生图可直接交付。

- **原图像素或插图必须保留时**，审阅生成图逐个端点、逐字标签，必要时对错误局部用掩膜再修一轮。优先保留合格生成图。允许局部绘制时，可在源图的可编辑区域合成已修图层。若案例提供同坐标的保护范围，使用 `check_figure.py --protected-source 源图 --editable-mask 掩膜 --raster 成图`，掩膜纯白代表可编辑，其他像素逐一比较。若合法重排改变画布坐标，按案例指定的变换逐区对照源图，记录复核位置。
- **允许重画关系图时**，把生成图中清楚的节点分列和反馈通道带入 `draft.json`。以可见节点标签匹配坐标和 ID，用画布宽高归一化。主列设 `cross_center`，选择 `feedback_side`。在工作记录写明草稿文件、所用设计和舍弃的冲突。未知节点、错箭头与模型新增文字都按给定清单纠正。
- 当前工具不可用或调用失败时，记录实际情况并在授权可重画范围内生成可查验图。保持限制像素的案例原约束，用案例允许的状态与说明描述具体残项。

在 900 秒预算内完成一次生图及必要的定点修改。首次草稿就能提供布局时，进入图稿制作与复核，将剩余时间用于可见差异和交付契约。

## 3. 重排与实际文件检查

授权重画时，按目标格式在工作目录导出实际图。例如：

```sh
python /skills/weekly-skill/scripts/render.py /app/work/graph.json \
  --draft /app/work/draft.json --out /app/work/revised.png \
  --proof-svg /app/work/geometry.svg --audit /app/work/geometry.json
```

草稿不可读时省略对应参数，并在修改说明里说明实际使用了哪种方式。渲染按主流向分层，给自环、回边和并行关系分配不同线路，优先选择交叉较少的排法。为指定图例预留画布空间，并按实测字宽排标签。原图给定 CJK 或专用字符时可以用 `--font` 选可用字体。PNG 等栅格输出用 Pillow。可用环境缺少 Pillow 时，先生成 SVG，再调用环境提供的栅格导出器生成要求的图片。

打开实际图稿，按输入清单检查下列各项。脚本重绘使用 `check_figure.py --graph ... --svg ... --raster ...`，同一次导出的 SVG 校验图元，实际交付图检查连线、端记号、虚实和文字像素。最后将可见文本与原清单逐字复核。

1. 从起点框沿线走到目标框，查看箭头或 T 端确实在规定的一端。双向、无向、虚线、平行边和反馈边逐条确认。方向看实际图元和框边，勿仅看 JSON 或台账。
2. 逐字核对节点、边标签、标题和图例，观察是否截断、方框缺字、重叠或漏项。重复名称用位置或节点 ID 复核。同一条线的文字靠近它并离开别的线路。确认交叉处的走向、目标横竖、阅读顺序、画布和固定元素。
3. 若有失败，优先拉开间距或挪通道、移动标签，然后重导出并再次检查。有限画布中出现不可避免的交叉时，明确交叉处的走向并记录。案例规定素材和区域边界时，按其限制执行。

## 4. 交付并回读本案例契约

将验过的实际图稿放进 `/app/output`，使用案例指定的文件名。修改说明逐条给出改动位置、原端点或线型、校正的端点和标记。补充目标排布、保留内容、实际使用的生图工具或替代路径及文件回读结果。原图看不清时记录具体走线和待复核项。按案例写成文件或内联字段。

用原案例的字段名和值写结果。辅助计划见 [图稿清单](references/graph.md)。`check_result.py --case /input/case.json --out /app/output --plan /app/work/result-plan.json --write` 检查文件和契约并原子拟定 `result.json`。去掉 `--write` 从输出目录重读验证。特殊契约以案例为准，额外执行案例要求的检查。最终交付只保留该案例要求的文件。
