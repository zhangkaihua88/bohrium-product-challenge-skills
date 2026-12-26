---
name: local-figure-revision
description: Edit one scientific illustration region on the specified historical base. Replace legends or materials, change color and shape, preserve confirmed edits across rounds, verify pixel locks and export a comparison, a short record and case-specific result.json.
---

# 科研图局部修订

**先运行 scan，有明确坐标时紧接着 run。** scan 一次读任务、版本表、能力范围、契约和输入摘要，校验清单并生成原图坐标预览。坐标与颜色完整时，直接把所给条件写入计划，出图后核对成品。仅缺位置或颜色时才需 probe。输入文件可写文件名、input/文件名或 /input/文件名。依赖 Python 3.9+、Pillow、NumPy。

```sh
python -B /skills/weekly-skill/edit.py scan
# 查清底图和选区后写 /app/work/plan.json，再一次交付和回读
python -B /skills/weekly-skill/edit.py run
```

本地有 input/case.json 时在该目录用 `python -B -X utf8 skill/edit.py scan` 与 `python -B -X utf8 skill/edit.py run`，默认 work/plan.json、output/。脚本位于本文件旁，按实际挂载改路径。平台默认 /input、/app/work、/app/output。也可在命令后显式给 `--input DIR --work DIR --output DIR`。

**节省执行时间**　已有坐标时先完成交付再核对图像。一次 scan 后在同一命令中写计划并运行工具，或将完整 JSON 传入 `edit.py run -` 的标准输入，自动留存计划、出图和回读。以上两次调用覆盖通常的文件操作。无需先读说明附录、示例、源代码或重复逐文件探查。

## 先区分底图与素材

1. 读全 task.md、case.json 指定材料、versions.json 及 capability_scope。只取任务允许的工具与数据。明确每轮的**父版 → 改动对象 → 保留对象**。以指定历史版作底，另一版只提供允许借用的部件。不要按文件名、时间或清晰度猜。用至少一个非目标差异（标志、箭头、顺序、标注）确认选版。底图或供体不确定时复读依据，不擅自拼合两个版本。
2. 未给像素位置时查看工作区 grid-*.png，对照原图确定目标与相邻禁改对象。无图像查看能力时用 `edit.py probe a.png --other b.png`，可加 `--box 40 20 360 180`。返回色组、墨迹范围、差异簇与字符图。用局部二次探查收紧边界，簇框仅供定位。遇到相似图例，核对上下行、色序、符号和文字。图例只换标记时排除标题、文字、说明、邻行和比例尺。
3. 若有可用且允许的生图/局部重绘工具，遵照案例调用，尤其材质、形变及复杂替换。按下文给模型父版裁片、遮罩和授权素材，严格回贴。精确供体或纯色变换在允许时直接用原像素复制或选区改色，避免重画标签。若要求模型但工具缺失，如实说明，能做的确定性修订按范围交付，不能声称调用成功。

## 写简短计划，执行 run

以下只是语法示例，文件名、坐标、颜色、文字与轮次都须来自当前案例。像素原点在左上，box、crop 均为 [左,上,右,下]，右下不含。全局 protect 为绝对锁（框或白色保护遮罩），也可在单轮写 protect。其余每轮自动保护选区外及既有修改。

```json
{
  "base":"a.png","why":"版本表指定 A，B 只借图例。","keep":"底图标题、邻行和全部连线",
  "protect":[[210,86,211,118]],
  "steps":[
    {"id":"A1","op":"copy","box":[190,80,240,120],"src":"b.png","crop":[30,20,80,60],"note":"移入指定图例，保留纵线。"},
    {"id":"A2","op":"color","box":[191,82,208,118],"from":"#008080","to":"#2857bc","seed":[199,90],"revisit":["A1"],"note":"仅将新图例中的青色连通标记改蓝。"}
  ]
}
```

- 单轮只写一项。每步自动以上一步为父版，首轮基于 base。可写 parent 为实际父文件名或前一步 id。不相干的分支另开工作目录、以指定版本重做。禁止悄悄退回初稿。仅当本轮明确允许再次修改旧目标，列出 `revisit` 旧步骤 id 并缩紧本轮遮罩。例中第二轮仅复改第一轮移入的标记，其余仍必须原样继承。总变化数按底版与终版实测，重叠部分不能重复相加。保护框优先，锁内即使同色也保留。
- `copy` 按原像素移入，供体与底图同尺寸且同位置可省 crop。不同位置分别定位，先量外框、中心和留白。只在允许等比缩放时加 `"resize":"fit"`。透明贴层用 `"over":true`。新旧图例只占纯色纸面小块可用 `"op":"legend","paper":"#ffffff"`，保留共同纸面。遇复杂背景务必扣好新旧轮廓并避开邻物。避免把整幅参考图当成成品。
- `color` 保留透明度，from 精确匹配，可加 tol（各通道差上限）和原图 seed 限四连通。明暗渐变用 `tint`，可用 `"hue":[190,230],"sat":60`（色相度数、饱和度下限 0–255）替代 from。准确切图可用 `"mask":"work/cut.png"`（白改黑锁，原图或框尺寸的灰度图）或 `"poly":[[4,5],[7,12],[3,15]]`。多种选择取交集。简洁平面示意标记支持 `symbol` 加 shape、paper、to。
- 未指定颜色、配准或形变细节时保守匹配原图，说明判据。不得补造实验数据、显微细节或遮挡内容。

## 调用局部生图工具

复杂材质或造型写末步 `{"id":"R2","op":"model","box":[40,60,130,150],"mask":"work/cut.png","src":"work/proposal.png","note":"按任务描述写对象、材质和来源"}`。先运行 `edit.py prepare`，从实际父版生成 work/context.png 和 work/editable.png。确认工具的蒙版极性，必要时转换白改黑锁。将二者与所需供体一起传给当前能力清单允许的编辑工具，可用以下提示，按任务补齐：

> 编辑输入裁片中遮罩许可的〔唯一对象〕，把〔旧属性〕换成〔指定属性/素材〕。严格沿用〔锚点、相邻线条、比例、轮廓限制〕，匹配原光向、质感、边缘软硬与透视。保持输出画布和坐标一致，不新增实验细节、符号、文字或其他对象，不修改遮罩外及〔明确保护项〕。

回看同尺寸候选并对齐锚点，保存为 work/proposal.png 后 run。调整形状要覆盖新旧轮廓并保护背景，精细文字禁羽化。模型整体漂移或裁切错位时缩小范围重试。更多选项及自测见 [GUIDE.md](GUIDE.md)。

## 验收实际文件

run 以 READBACK OK 结束才算文件检查通过。打开终图和对照，逐项核对目标、邻字、方向、材质、边缘、遮挡及之前每次确认的改动。比对供体原块，确认没有重影、错行、越界和样式漂移。看不到图片时用局部像素和形状统计复核并注明视觉局限。错误只改计划/遮罩，从原件重跑。可 `edit.py verify` 独立重放比对。范围检查不能替代语义核对。

交付以案例 output_contract 为准。默认生成真实终图、底版与终版并列及每轮同框细节、简明改动记录，result.json 顶层放原 case_id 和契约字段的相对路径。工具按实际契约取文件名。中间图、掩膜、proof.json 仅在 work/。成功后简述版本依据、修改结果、交付路径与实际局限。缺图、角色冲突、工具不足或未通过校验时明确卡在哪一步，不把旧输出或示例当本次成果。
