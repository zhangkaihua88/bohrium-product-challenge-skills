# 操作手册

## 运行演示

从技能目录执行，换到新工作路径可以重复试验。演示水力测试完全合成，三次水头读数与阀门开度没有物理推论。

```sh
python -B -X utf8 series.py scan example/input demo/plan.json
python -B -X utf8 series.py build example/input demo/plan.json demo/out
python -B -X utf8 series.py verify example/input demo/plan.json demo/out
```

预期两幅图，每图有独立 SVG 和 PNG。drop 是竖图，阀门在前。flume 是横图，两个表盘对应不同读数。打开预览，核对所有阀门均为同一轮廓，读数依次仍为 6.90 mm、12.50 mm、7.25 mm。编辑器里应能单独选中文字、框、箭头、表盘指针。把 `plan.json` 的 `theme.radius` 改成 4 再 build，检查所有新圆角及不变的素材与标注。

PNG 优先选已安装浏览器的 Playwright Python 离线渲染，其次 rsvg-convert、Inkscape、CairoSVG、PyMuPDF。指定后端可用顶层 `engine` 取 chromium、rsvg-convert、inkscape、cairosvg 或 fitz。fitz 仅适合简单图元，有复杂绘制会拒绝。渲染结果受字体影响，检查实际替代字体和缺字。需要指定分辨率时在每张图设 `pixels:[宽,高]`，保持原宽高比。字宽估计可选 Pillow 与系统字体。jsonschema 可选，缺失时只帮查顶层必填键。工具不安装依赖。

## 核实计划

- `scan` 不改源图，依据文字基线落入图框的位置和常见样式键提供草案，图标无文字时通常排除。打开 inventory 与源图核实选择，尤其注意跨栏、反向箭头、复杂变换、嵌套图框、标签在框外、参考图有文字的场景。允许手写计划。
- `theme` 的 `weight,title_weight` 是 SVG font-weight。`gap,padding` 是内部间距，尺寸按 viewBox 单位，若源图缩放不一致，按最终物理尺寸换算后复核。未指定的值采用工具默认值，见 extract.py 的 DEFAULT。案例给定风格优先。保留 `style_source` 能让导出配置也带上源 JSON。`style_extra` 可补充案例所需键。
- 每个 `stage` 值应取有来源的规范键。按角色从 `assets` 取素材，`stages` 只放样式差异，例如 `{"sensor":{"fill":"#fff4df"}}`。同键同素材。指定只有部分角色需要图标时才显式设 `require_assets:false`，逐个检查要求的数量。素材以输入根目录为基准，保持自包含。多文件共享 ID 时脚本自动前缀化并重写局部引用。如果 CSS 依赖外部字体、外链、事件或无法解析的结构，停止自动处理并在工作区转成获准的静态内联样式，保留原始来源。
- `nodes[].text` 与 `extras[].text` 取源 SVG 文档顺序的 text 下标，从 0 开始。`extras` 示例为 `[{"text":0,"at":[40,36],"anchor":"start","role":"title"}]`，角色另有 label 与 note。片段替换先检查词边界、大小写、保护词和单位，再把完整授权结果写入 `replace`，如 `{"2":"Optical gate"}`。未确认的内容不要猜。脚本不作全局子串或数字替换。
- 新增图若只有描述，先按给定对象、顺序及原文在工作区画一张简洁的源 SVG，明确标记为本次新建。运行时将获准的输入副本和新图放在同一工作输入目录。复用已导出配置，例如 `plan.update({k:profile[k] for k in ("theme","terms","stages")})` 和 `plan["assets"]=mapping["assets"]`，核对原件摘要及新增 stage 是否有授权映射，按实际材料修改。另存新输出后核对保留各图。
- 线性模式只适用于能完整表达为顺序框、普通箭头及独立文字的图。所有原图结构信息须由操作者核验。复杂图采用原位模式或独立处理。术语冲突、缺素材、源稿有数值歧义时应指出对应位置和欠缺条件。

若原组有 data-stage，脚本校验分组和阶段对应。仅在来源明确授权改键时使用顶层 `stage_aliases`，例如 `{"s1":"probe"}`。指定素材数量可用 `expected_uses` 检查总次数，例如 `{"probe":3,"valve":2}`。给 build 和 verify 末尾都加 `--reuse demo/out/style_config.json demo/out/asset_map.json` 即从另一个输出目录读入已确认样式、术语和素材绑定。新输入保留原素材的相对路径，工具会逐一复核文件摘要并阻止未确认的替换。新增阶段有新的指定素材时另建扩展计划，核对旧键和旧摘要后再生成整组。

## 原位模式

将图项的 `mode` 设为 `preserve`。以原 XML 为底稿，只改明确的属性、词条和允许替换的占位对象。`patch` 键可为 `#源ID`、`text:文字序号`、`@元素序号`（从根元素 0 按 root.iter() 排）。属性值 `$ink` 等指向主题。节点 `target` 指向原组合，`slot` 必须是其中可删除的直接子元素，`asset_box` 使用该组合的局部坐标。单节点写法如下，其余节点按源图分别登记。无需图标时去掉 slot 和 asset_box，使用空 assets。

```json
{
  "source":"flume.svg", "name":"flume", "direction":"LR", "mode":"preserve",
  "svg":"flume.svg", "png":"flume.png",
  "patch":{"text:1":{"fill":"$ink","font-family":"$font","font-size":"$size"}},
  "nodes":[{"stage":"probe","text":[1,2],"target":"#s1","slot":"#s1-dot","asset_box":[72,67,46,46]}]
}
```

不允许插图时只改许可样式。原位模式不会自动避让，检查 CSS 优先级与父组变换，核对未选路径、线端、节点次序、保留区和文本实际边界。带 tspan、上下标、旋转、多重图层或有明确几何保护要求时，先做小范围试改，再比较结构与渲染差异。

## 按契约交付

以下是一次自定义契约适配，与默认交付不同。不要照搬键名。已有模型环境内使用 `python -B -X utf8` 执行修改计划的脚本。

```python
import json
from pathlib import Path
p = Path("plan.json")
plan = json.loads(p.read_text("utf-8"))
rows = []
for f in plan["figures"]:
    f["count"] = len(f["nodes"])  # 此前逐图和源稿核过数
    f["svg"] = "art/" + f["name"] + ".svg"
    f["png"] = "art/" + f["name"] + ".png"
    rows.append({"vector":f["svg"],"image":f["png"]})
plan["result"] = dict(case_id=plan["case_id"], pages=rows,
                      rules=plan["style_file"], usage=plan["map_file"])
p.write_text(json.dumps(plan,ensure_ascii=False,indent=2),"utf-8")
```

build 在全部草稿通过基础检查后写入，最后写 result.json。verify 根据相同计划、源文件、字体及后端逐字节重建对比。更换平台或渲染器时请另建目录对比内容和像素。检查器只能证明计划执行情况，不能单独判定计划与原稿一致或自然语言契约已满足。真实交付目录不得混入示例或旧结果。

## 图像模型流程

如果案例明确给了生图工具，按其说明和预算调用。先锁定不可修改区域。优先将一张指定参考图与一个获准的目标区域交给图像编辑模型，先做一处再横向核对。输入包含原始局部、参考样式和蒙版，保留外部像素。提示可用以下结构，括号内必须据本案替换。

> 使用附件中的〔参考对象〕作为唯一造型依据。仅编辑〔区域和对象〕，保持〔角度、轮廓、数量、尺寸比例〕，采用〔允许的色值、描边和材质〕。输出〔尺寸和背景〕的无字素材。不得添加文字、标尺、数值、箭头、物种或器材，不得修改掩膜外像素。

对照原图检查身份、姿态以及遮挡，失败时缩小蒙版或改用获准原件。通过后冻结这一个母版并跨图复用，既有指定图标直接使用，文字、测量图层、连接关系始终从源文件独立合成。SVG 需要完全可编辑时使用原始矢量或经许可逐件矢量化并复核轮廓，禁止用整页位图冒充编辑稿。另记实际工具、编辑区域和未通过的检查，未发生的调用不要记录为已完成。
