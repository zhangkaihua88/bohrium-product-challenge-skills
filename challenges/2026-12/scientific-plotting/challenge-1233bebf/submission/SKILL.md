---
name: relation-figure-correction
description: Revise a scientific relationship diagram from a source image and authoritative nodes and edges. Use for arrow repair, arrow reversal, relation labels, and portrait or landscape re-layout. Produces a verified image, change notes, and the case-defined result.json.
---

# 关系图的箭头校正与版面重排

## 1. 读入案例并锁定内容

1. 打开 `/input/case.json`、案例的 `task.md`、原图和所有关系表。按运行环境中的 `environment/resources.yaml` 或工具清单确认可用的图像编辑模型、文件读取及图像导出工具。脚本位于本 Skill 自己的 `scripts/`。中间文件放 `/app/work`，交付写进 `/app/output`。
2. 先从 `output_contract` 记下必填字段、嵌套结构、允许值、产物文件名和格式。记录目标方向、画布尺寸、必须保留的元素和可编辑范围。读取图例对空心/实心箭头、T 端、无向、双向、实线/虚线的定义。以案例指定关系和端点角色为准。原图用来定位问题、固定元素和延续画风。
3. 将逐节点、逐条边抄入 `graph.json`。字段见 [图稿清单](references/graph.md)。每条边分别填写贴近 source 和 target 的端部记号及线型。同一对端点的不同关系各占一行。别名只用于找回 ID，画面里保留原标签。回读一次，逐条勾对原清单。若输入内部矛盾，保留能确认的内容，在说明里写明冲突和涉及的边。

## 2. 先调用生图模型

用 `python scripts/render.py /app/work/graph.json --prompt` 生成逐边提示，再补上原图和案例的改动范围、固定对象和严格版式。把原图作为编辑输入，保存返回文件和实际工具引用到工作区。选用当前环境声明的生图或图像编辑模型。优先使用图像编辑和区域遮罩能力，锁定授权范围之外的内容。

- **原图像素或插图必须保留时**，审阅生成图逐个端点、逐字标签，必要时对错误局部用掩膜再修一轮。优先保留合格生成图。允许局部绘制时，可在源图的可编辑区域合成已修图层。若案例提供同坐标的保护范围，使用 `check_figure.py --protected-source 源图 --editable-mask 掩膜 --raster 成图`，掩膜纯白代表可编辑，其他像素逐一比较。若合法重排改变画布坐标，按案例指定的变换逐区对照源图，记录复核位置。
- **允许重画关系图时**，把生成图中清楚的节点分列和反馈通道带入 `draft.json`。以可见节点标签匹配坐标和 ID，用画布宽高归一化。主列设 `cross_center`，选择 `feedback_side`。在工作记录写明草稿文件、所用设计和舍弃的冲突。未知节点、错箭头与模型新增文字都按给定清单纠正。
- 当前工具不可用或调用失败时，记录实际情况并在授权可重画范围内生成可查验图。保持限制像素的案例原约束，用案例允许的状态与说明描述具体残项。

在 900 秒预算里，优先确保实际交付。一次生图加一次针对已定位差异的修复通常足够。为实际文件回读和 result.json 留时间。

## 3. 重排与实际文件检查

授权重画时，按目标格式在工作目录导出实际图。例如：

```sh
python /skills/weekly-skill/scripts/render.py /app/work/graph.json \
  --draft /app/work/draft.json --out /app/work/revised.png \
  --proof-svg /app/work/geometry.svg --audit /app/work/geometry.json
```

草稿不可读时省略对应参数，并在修改说明里说明实际使用了哪种方式。渲染会按主流向分层、区分自环/回边和并行关系，依实际字宽排标签，避开节点及已有线段。原图给定 CJK 或专用字符时可以用 `--font` 选可用字体。PNG 等栅格输出用 Pillow。可用环境缺少 Pillow 时，先生成 SVG，再调用环境提供的栅格导出器生成要求的图片。以真实内容格式为准，后缀随编码一起确认。

打开实际图稿，按输入清单检查下列各项。对脚本重绘还可使用 `check_figure.py --graph ... --svg ... --raster ...`，将 `--svg` 指向同次导出的图稿或几何副本，`--raster` 指向实际交付图片。

1. 从起点框沿线走到目标框，查看箭头或 T 端确实在规定的一端。双向、无向、虚线、平行边和反馈边逐条确认。方向看实际图元和框边，勿仅看 JSON 或台账。
2. 文本与输入逐字核对，确保没有截断、方框缺字、重叠、漏项；重复名称用位置或节点 ID 复核。同一条线的文字优先靠近它并离开别的线路。区分十字交叉与实际汇接。确认目标横竖、阅读顺序、版心和固定元素。
3. 若有失败，优先拉开间距或挪通道、移动标签，然后重导出并再次检查。有限画布中出现不可避免的交叉时，明确交叉处的走向并记录。案例规定素材和区域边界时，按其限制执行。

## 4. 交付并回读本案例契约

将验过的实际图稿放进 `/app/output`，使用案例指定的文件名。修改说明至少交代已修的端点/方向或线型、重新布局的位置、保留的标签和元素、实际生图及核查方式，以及仍待复核的内容。原图看不清的线段标记为无法定位原走向。把说明写成本案例指定的文件或内联字段。

用原案例的字段名和值写结果。辅助计划见 [图稿清单](references/graph.md)。`check_result.py --case /input/case.json --out /app/output --plan /app/work/result-plan.json --write` 检查文件和契约并原子拟定 `result.json`。去掉 `--write` 从输出目录重读验证。特殊契约以案例为准，额外执行案例要求的检查。最终交付只保留该案例要求的文件。
