# 从已确认的图稿续作

Python 3.9+。解压后在入口所在目录运行各自独立的演示。示例均为自造数据。

```sh
python -B -X utf8 series.py apply example/filter work/filter
python -B -X utf8 series.py apply example/circuit work/link
python -B -X utf8 series.py apply example/chart work/chart
python -B -X utf8 series.py apply example/chart work/chart --check
python -B -X utf8 series.py apply example/input work/flow --flow
python -B -X utf8 series.py apply example/margins work/fit --fit-legends
```

circuit 图没有角色属性和图标占位符，文字层从右向左排列。左端 3.00 V、右端 2.98 V 对应同一种继电器。按 terms.csv 把 Switch 统一为 Relay，按 stage_to_asset 和 assets 字典查到唯一原件。检查两个继电器的开关方向和比例相同，中央时钟仍对应 50.0 µs。以 `asset_map.json` 中的 text_ids 在 SVG 定位文字，original 和 labels 可核查改名前后的精确值。

节点需要唯一可识别的角色。优先用标明的槽，其次按文字的坐标预留上下间距，找可容下图标的区域。给出 icon_size 时保留指定边长，原件的完整 viewBox 等比居中。非像素坐标、旋转、歧义和空间不足时核对具体节点。自动留白按文字锚点及常用形状估计，任意路径、跨层覆盖和字体差异要对照成图检查。没有新素材需求时仅传需采用的样式和术语。

mesh 图的两行图例与曲线绘制顺序不同。按 fine、coarse 的身份核对实线与虚线，检查灰色原样式是否仍有干扰。水力横竖图分别有 3、2 个节点，读数和开度原样保留。用 `--reuse work/flow/style_config.json work/flow/asset_map.json` 重绘同类单链，保留 `--flow`。替换图的原始数据不会从旧图复制。

## 只改指定图

以下例子先生成左图，再以新稿续作，最后重建校验。新稿同主名替换、异名追加，原顺序不变。输出必须是独立目录。

```sh
python -B -X utf8 series.py apply example/relay/start work/base
python -B -X utf8 series.py apply example/relay/change work/all --update work/base
python -B -X utf8 series.py apply example/relay/change work/all --update work/base --check
```

左图的 SVG 和 PNG 原样保留，右图两个阶段分别有 2 个和 1 个 I/O 模块。每个模块独立可编辑。全组 port 阶段为 3，图标为 4。若用户指定数量，可把 `{"expected_icons":{"port":4},"files":{"right.svg":{"count":2,"expected_icons":{"port":3}}}}` 作为 --config 的内容。顶层为整组，files 项为单图。其他编辑任务不要照搬这组数。

--update 使用前一次原位交付的样式与对应表。以本次 case.json、图稿及保护要求为准。变更稿目录保留所需原件与先前相同的相对路径和内容。只有未改图要用的原件可不再提供。旧表中的 source_sha256 属于作图前的原始材料，svg_sha256 和 png_sha256 才用于交付件回读。旧版本没有成品摘要时，依托用户给定的已批准文件，核实对应关系并原样带入。原样式和映射不匹配、换用新角色或要求顺序重排时，先明确新规则再按完整输入重建。

同一 data-stage 组可设置多个 data-slot="icon"。位置记录为局部坐标，各槽保留自身变换和 ID。补偿父级横纵缩放，居中、等比例放入原槽，保留素材内部可编辑文字及常用填色与描边。检查 placements 中每个槽的 asset_id、asset、asset_box 和 sha256。斜切、CSS 变换、嵌套视窗或未解析的素材样式需单独复核，不接受无法安全定位的槽。带有复杂特效或外部资源时先取得合规的自包含矢量。

## 术语、图例和上下标

filter 示例在原有圆和六边形里替换全称。右侧的 Frequency counter 对应左边的图例，129 Hz 仍属于该计数器。按阶段名在 stage_colors 中取色。常规图例用一项一组的 `g class="legend"`，或用 `g id="legend"` 包住各项，每项内保留色块和名称。核对对应表的 uses、usage_counts 与 legend_counts。图例不计入节点总数。

经许可使用 --fit-labels 或样式中的 `"wrap_labels":true` 时，需要本机 Playwright Chromium。工具在实际轮廓内测量居中名称，先保留一行，必要时按空格或连续汉字的字间位置试排两到三行。每行保留为可编辑 tspan，折行后的完整 text 仍是原全称。检查 viewport_check.wrapped、读数及图标间距。配置会随 --update 或 --reuse 沿用到下一张图。单词无法拆分、与测量文字冲突、旋转、结构化标签、凹多边形或需移动数值时，请保留原件，另行确认可调整范围。

margins 例中两项边界条件的全称比源稿缩写宽，旧 CSS 还会把上标和下标拉回正文基线。原位模式尊重带显式字号、baseline-shift 的 tspan，保留其他位置属性。打开预览检查下标 r、上标 −1 和两个完整图例词条。

有图例时通过已安装的 Playwright Chromium 离线测量，记录到映射表中每幅图的 viewport_check。legend_shift_px 以预览像素记录，before_outside 为移动前越界的组，outside_text、overlap_candidates 和 script_conflicts 指出仍需复核的文字、图例外框碰撞和基线冲突。外框可能比实际字迹大，曲线包围盒内也可能存在留白，警报需对照成图。自动检查仅覆盖显式绑定的图例和相应画布。

允许调整图例时才用 --fit-legends。给每项图例一个独立的 g 组，文字与示例线同组。程序对整套图例寻找同一画布位移，换算到各父组局部坐标，再测量并确认。无法安全平移、受保护、图例行互相覆盖、没有可用浏览器或空间不足时，停止自动移动并报告原因。不得为了适配而删除单位、缩小数据区或改动数据。

## 最小改动

脚本在输入目录递归寻找图稿和引用素材。源目录只读，输出另建。默认按文件主名输出。style.json 常用键有 font_family、font_size、title_size、text_color、node_fill、node_stroke、stroke_width、rx、arrow_color。只把来源明确的样式写到原对象。CSV 用 source,target 或 alias,canonical 表示完整词条对照。不要把术语规则扩展到未经许可的数值与单位。

- 原位方式保持曲线、剪切区、平移、坐标轴和图序。series 下按系列键给出 stroke、stroke_width、dash（none 或数组）。图例与曲线共用配置。data-role="title" 或 id="title" 表示标题。data-protect="true" 整组跳过。已有 ID 保留，供映射使用的无名图元会分配未占用的 ID。
- 对照表 assets_map.json 支持 `{"stage_key":"parts/dial.svg"}` 或在 stage_to_asset 下作同类声明，文件路径可相对映射表或输入根。重复阶段重复嵌入、等比缩放、局部 ID 分离。原位槽为同一 data-stage 组内标明的圆、椭圆或矩形。素材本身应为独立的静态 SVG。图标已有内置样式表、与宿主全局 CSS 互相影响或原件带外链时，先在获准副本中转为自包含矢量并复核。
- `asset_map.json` 里 usage_counts 统计阶段或数据系列出现次数。legend_counts 单列图例，不重复计入样本。figures/uses 给出源 ID、图形或文字 ID、角色、术语变化，有素材时含位置和摘要。style_config.json 记录主题及实际系列规则。复用时保留原件的相对路径，工具会复查摘要。新增系列须有已确认的规则。

## 只补差异

缺显式角色的图按图中已有 ID 绑定。以下为 `--config edit.json` 的示例，按实际原件挑需要的键。放在工作区，禁止填入与本案无关的字段。

```json
{
  "only":["paper/a.svg"],
  "files":{"paper/a.svg":{"bind":{"blue-curve":"series:run","key-a":"legend:run"},"protect":["calibration"],"svg":"a.svg","png":"a.png"}},
  "series":{"run":{"stroke":"#006970","stroke_width":2,"dash":"none"}},
  "theme":{"font":"Arial","size":16,"ink":"#1c3042"},
  "expected_legends":{"run":1}
}
```

bind 的另外一种值为 `stage:角色键`。指定阶段颜色可用 style.json 中的 stage_colors。每张图支持 pixels:[宽,高]、count、name、replace（键为零基文字序号，值为完整授权新标签），不需要 PNG 时将 png 设为 null。顶层 map_file、style_file 和每张图的文件名用输出目录相对路径。可用 result 给完整交付对象，例如外部案例只收 `{"case_id":"...","vectors":["a.svg"],"previews":["a.png"]}` 时需要在 config 中写明该值。遇到固定子字段、扩展数据或额外合同，按案例另行适配并回读，不能复制 schema 当结果。

## 原稿较复杂时

需要反向单链、人工挑选节点或精确逐元素调整，可沿用下列接口。

```sh
python -B -X utf8 series.py scan input work/plan.json
python -B -X utf8 series.py build input work/plan.json output
python -B -X utf8 series.py verify input work/plan.json output
```

在 build 前核对 `plan.inventory.json`。单链按事件先后填 nodes，direction 可 LR、RL、TB、BT，反向也要反排节点。每个节点设 stage、text（源 text 零基序号，名称在前，注释在后）、box（x,y,宽,高）。其余文字归 extras，含 text 序号、at 坐标和 role。调整 icon_size 或 layout 为 left 留出空间。原位手调可将图项的 mode 设为 preserve，patch 用 `{"#轴名":{"fill":"$ink"},"text:2":{"font-size":15}}`。nodes 项有 target:"#组ID"、stage、text 序号列表，替换时补 slot:"#占位ID" 和 asset_box。原位手调模式遇复杂 CSS 务必检查真实优先级。

PNG 优先采用本机 Playwright Chromium 离线静态图像渲染，依次尝试 rsvg-convert、Inkscape、CairoSVG、PyMuPDF。轻量后端对复杂绘制会拒绝。清点不执行外部引用或原稿脚本。缺渲染器时保存能独立完成的矢量，明确列出未完成项。Pillow、jsonschema 可帮助检查图像及标准契约。自定义合同、复杂 CSS、旋转标注、字体回退和非等比物理尺寸仍需人工复核。

## 图像模型

当案例要求使用可用的图像模型编辑获准素材时，把参考原件和局部掩膜作为约束，先完成一处。提示可按下述内容填写。

> 按给定参考对象修改指定区域。保留轮廓、数量、观察角度和尺度，仅按指定颜色与描边调整外观，生成指定尺寸的无字素材。保持掩膜外像素不变。不得生成科学文字、箭头或数据。

核对后冻结该母版并在各图复用。文字、坐标、数据和连接关系从原稿保留。要求可编辑时需保留原始矢量或逐件授权矢量化，禁止把整页位图当成编辑稿。有已指定原图标时按要求直接用原件。说明实际调用及未完成的检查。
