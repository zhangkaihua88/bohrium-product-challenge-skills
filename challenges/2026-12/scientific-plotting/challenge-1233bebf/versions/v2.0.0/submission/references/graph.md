# 图稿清单及交付绑定

## 图稿清单

`graph.json` 是从当前案例抄录的绘图参数。端点与标签均来自案例。

```json
{
  "layout": {"orientation": "portrait", "flow": "TB", "width": 900, "height": 1260},
  "nodes": [
    {"id": "input", "label": "输入样本"},
    {"id": "read", "label": "读数"},
    {"id": "ref", "label": "参考值", "rank": 1, "order": 1}
  ],
  "edges": [
    {"id": "e1", "source": "input", "target": "read", "start": "none", "end": "arrow"},
    {"id": "e2", "source": "read", "target": "ref", "start": "arrow", "end": "arrow",
     "style": "dashed", "label": "交叉校验", "color": "#3b5771"}
  ],
  "legend": [
    {"id": "peer", "label": "双向校验", "start": "arrow", "end": "arrow",
     "style": "dashed", "color": "#3b5771"}
  ]
}
```

- `orientation` 选 `portrait`、`landscape` 或 `square`。主轴 `flow` 选 `TB`、`BT`、`LR` 或 `RL`。一起给定 `width` 和 `height` 才固定尺寸。案例确有主标题或 DPI 时填写 `layout.title` 或 `layout.dpi`。
- 边始、末记号显式选择 `none`、`arrow`、`open`、`bar`、`circle`、`diamond`。画在 `source` 或 `target` 的一端取决于输入图例。前端是第一个字段 `start`。确属布局反馈的边可加 `feedback: true`，箭头方向始终由这条边的实际端点和记号决定。
- `style` 可选 `solid`、`dashed`、`dotted`。未知记号、复杂汇接、复合节点、图片内嵌图案及按像素锁定的版式由图像编辑处理，并逐项回看。脚本主绘图元是圆角矩形、直角连线及显式端记号。
- `meaning` 可记录输入给出的关系含义，`label` 用于实际图上的文字。虚线结束处留短线段贴住规定端记号，主线仍保留间断。PNG 验收抽查连接处中心像素。
- `rank` 指主流向上的阶段，`order` 指同层内从左到右或从上到下的次序。按案例具体要求设置，有变化时可协商留白和层间距。支持多条并行关系及自环，各自用独立的边 ID。
- 用 `"ports":{"source":"N","target":"E"}` 等字段指定连线从节点哪一侧发出、到达。可单独约束一端，值为 `N/E/S/W`。草稿中主列节点所在位置接近时，渲染器对齐主列并保留侧支顺序。
- 如案例要求保留特定颜色，使用 `style` 对象中的 `background`、`node_fill`、`node_border`、`ink`、`edge`，值为 `#RRGGBB`。个别节点可覆写 `fill` 和 `border`。
- 当原图或案例给出图例时，使用可选的 `legend` 保留其文字、顺序、线型和两端记号。每条边和图例色标可用 `color` 保留指定线色。图例默认放底部，`layout.legend_position` 支持 `top` 或 `bottom`。画布为图例留出独立空间。
- 生图草稿的可选 `draft.json` 示例为 `{"anchors":{"input":[0.34,0.16],"read":[0.34,0.46],"ref":[0.62,0.48]},"cross_center":0.40,"feedback_side":"E"}`。位置是原图或草稿观察的单位画布坐标，反馈通道用 `N/E/S/W`。草稿不会覆盖图稿清单中的关系及文字。
- 稀疏布局的标签紧邻关系线。空间不足时，较远的文字用细引线指回来源线，并避开节点和其他关系。几何回读逐条核对实际端记号和线段。像素回读抽查虚线间隙和逐行文字是否存在，PNG 还核对显式指定的边和图例线芯色值。打开图稿逐字确认文字。掩膜检查要求源图、可编辑掩膜和成图使用同一坐标。

## 交付绑定

根据本案例的 `output_contract` 指定真实字段名、类型、路径、尺寸和文件格式。例子中的字段名只服务于这个示例。

```json
{
  "result": {"files": {"figure": "revised.png"}, "notes": "已复核 3 个节点和 2 条边。"},
  "files": [
    {"field": "/files/figure", "kind": "image", "format": "PNG", "size": [900, 1260]},
    {"field": "/notes", "kind": "inline-notes"}
  ]
}
```

文件型修改说明用 `"kind":"notes"`，附属工件可用 `"kind":"file"`。字段使用 JSON Pointer 表达，包括嵌套对象或数组元素。结果写到案例根输出目录，`case_id` 直接从案例复制。绑定可检查普通必填字段列表、常见 JSON Schema 字段类型和实际产物。自由文本契约和复杂 Schema 条件继续按案例人工或用提供的验证工具核对。

`revise.py` 可从结构化 `target_layout`、节点与关系清单自动准备图稿，并从常见必填字段和文件名约束写出完整结果。复杂输入用 `--graph`，复杂绑定用 `--plan`。能解析的权威清单会用于核对 `--graph` 的节点标签、端点、记号、线型和图例。若已有文件型说明，传 `--notes`。独立的 `check_result.py` 可处理案例要求的额外工件。

Python 3.10 或以上运行。PNG 优先用 Pillow。没有 Pillow 时可使用已安装的 librsvg、rsvg-convert、Inkscape 或 Chromium 系浏览器，成功生成后使用标准库复核 8 位 RGB 或 RGBA PNG 的像素。PNG 经不同渲染器导出的指纹可不同。运行环境仍要提供覆盖输入标签的字体。

## 分文件输入与独立图件校验

`revise.py` 默认读取 `/input/case.json`，依 `input_files` 找同一挂载下的 `relations.json`，并核对清单记录的 SHA-256。可指定 `--relations`。只有任务书提供目标方向时，传 `--orientation portrait` 等实读值。对于官方风格的 `{"figure":{"type":"path","required":true,"value":"figure.png"}}`，`value` 是固定落盘名，最终字段是 `"figure":"figure.png"`。同名的文件必须真实存在。`check_result.py` 在已有图和说明时，可省略 `--plan`，用 `--write` 校验并生成映射。旧的字段列表、嵌套 JSON Schema 和显式绑定也可以照常使用。

允许移动原节点画面时，将节点 ID 对应到无旧箭头的源图矩形，如 `{"input":[60,80,244,160]}`。在 `revise.py` 重画时加 `--source 原图.png --node-crops 矩形.json`。选区宽高作为新节点框尺寸。用 PNG 或 SVG 交付以保留源像素。独立复查可向 `check_figure.py` 同时提供 `--graph`、`--svg`、`--raster`、`--source` 和 `--node-crops`。脚本校验移后像素及该区域使用的节点 ID，确认框内文字代表该节点和没有旧标记仍由看图的人负责。源图需要可读且选区不透明。画布无法容纳原尺寸选区时按案例允许的变换修订，重新核验固定元素。

若关系表的某一端为列表，脚本将这一端逐项展开。例如 `{"id":"feed","sources":["x","y"],"target":"z"}` 表示两条独立的线，边 ID 为 `feed-1` 和 `feed-2`。两端都是列表时需给出明确配对。单条关系也可写成三元素数组（起点、终点、边标签）或只含一个方向符号的字符串。保留并行边，不能按节点对去重。

检查任务书的层序、源图范围和显式方向。`A ← B` 可记为起点字段 A 带箭头、终点字段 B 无端记号。排版时 B 在上一层。若同层汇聚目标在下排，记号所在的 A 应从北面接入，B 从南面引出，端口键跟随字段。`source.json` 保留原图尺寸、取样色板、已声明的节点矩形和框旁的疑似实心尖端。朝向、文字和含义只能由原图核查和权威清单确认。

仅在缺少固定尺寸时可按内容扩大画布。先安排层次和文字，再为共享框边的箭头按邻居位置分配接点，给外侧折线单独留通道。标签优先靠近各支路独占的线段，避免紧贴另一条线。`layout.json` 可查看折线顶点和文字框。`inspection.json` 中的实线检查沿实际栅格线芯取样，虚线分别抽查墨迹与间隙。脚本无法替代人工阅读文字和辨认复杂图案。
