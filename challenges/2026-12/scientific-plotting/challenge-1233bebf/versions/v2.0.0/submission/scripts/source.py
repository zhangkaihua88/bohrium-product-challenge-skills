"""Read source pixels, optional original endpoint observations and verified node regions."""

from collections import Counter
import hashlib
import json
from itertools import combinations
from artwork import read_pixels
from inputs import local_file
from render import read_json


SIDES = {"W": "左", "E": "右", "N": "上", "S": "下"}


def color_at(image, pt):
    return tuple(image.getpixel(pt))[:3]


def candidate_tips(img, rect, backdrop):
    """Look for tapering filled heads just outside the frame. Report local
    evidence only. No inference of a remote endpoint, no OCR."""
    x0, y0, x1, y1 = rect
    width, height = img.size
    tips = []
    for side, length, point in (
        ("W", y1 - y0, lambda u, d: (x0 - 1 - d, y0 + u)),
        ("E", y1 - y0, lambda u, d: (x1 + d, y0 + u)),
        ("N", x1 - x0, lambda u, d: (x0 + u, y0 - 1 - d)),
        ("S", x1 - x0, lambda u, d: (x0 + u, y1 + d)),
    ):
        bands = []
        for d in range(44):
            row = []
            for i in range(length):
                x, y = point(i, d)
                if not (0 <= x < width and 0 <= y < height):
                    break
                rgb = color_at(img, (x, y))
                row.append(max(abs(a - b) for a, b in zip(rgb, backdrop)) > 78)
            if len(row) < length:
                break
            runs = {}
            start = None
            for i, flag in enumerate([*row, False]):
                if flag and start is None:
                    start = i
                elif not flag and start is not None:
                    if 1 <= i - start <= 42:
                        for j in range(start, i):
                            runs[j] = (i - start, (i + start - 1) / 2)
                    start = None
            bands.append(runs)
        candidates = []
        for peak in range(9, len(bands) - 4):
            for i, (broad, center) in bands[peak].items():
                if not 9 <= broad <= 40 or abs(i - center) > 0.51 or not 5 < i < length - 5:
                    continue
                # Peak, immediate fall-off to the shaft, narrowing toward the frame.
                if not 1 <= bands[peak + 3].get(i, (0,))[0] <= min(7, broad * 0.47):
                    continue
                for first in range(0, min(peak - 7, 14)):
                    profile = [row.get(i, (0, center)) for row in bands[first : peak + 1]]
                    sizes = [item[0] for item in profile]
                    if not (0 < sizes[0] <= broad * 0.4 and max(sizes) == broad):
                        continue
                    if any(s == 0 or abs(c - center) > 2.5 for s, c in profile):
                        continue
                    if any(x > y + 2 for x, y in zip(sizes, sizes[1:])):
                        continue
                    if not broad * 0.23 <= sizes[len(sizes) // 2] <= broad * 0.8:
                        continue
                    if any(abs(i - j) < 8 for j in candidates):
                        break
                    candidates.append(i)
                    tips.append({"side": side, "near_xy": list(point(i, first)), "width_px": broad})
                    break
    return tips


def source_record(case, graph, args):
    scope = case.get("_permissions", {})
    if args.redraw and (scope.get("allow_redraw") is False or scope.get("redraw_allowed") is False):
        raise ValueError("This scope forbids redraw. Use the source-editing workflow")
    root = args.case.resolve().parent
    src = args.source or case.get("_source")
    mapping = args.node_crops
    if mapping is None:
        declared = case.get("node_crops", scope.get("node_crops"))
        if isinstance(declared, str):
            mapping = local_file(root, declared)
        elif isinstance(declared, dict) and declared:
            mapping = args.work / "declared-crops.json"
            mapping.write_text(json.dumps(declared, ensure_ascii=False), "utf-8")
    if mapping and not src:
        raise ValueError("Supply the original image with --source for node preservation")
    if not src:
        return {}, None, None
    if not src.is_file():
        raise ValueError("Source image does not exist: " + src.name)
    if args.source and case.get("_source") and case["_source"].read_bytes() != src.read_bytes():
        raise ValueError("The selected original differs from the declared source")
    img = read_pixels(src)
    w, h = img.size
    sample = Counter(
        color_at(img, (x, y)) for y in range(0, h, max(1, h // 94)) for x in range(0, w, max(1, w // 94))
    )
    backdrop = sample.most_common(1)[0][0]
    metadata = {
        "name": src.name,
        "size": [w, h],
        "sha256": hashlib.sha256(src.read_bytes()).hexdigest(),
        "palette_sample": ["#%02x%02x%02x" % rgb for rgb, n in sample.most_common(8)],
    }
    if mapping:
        crops = read_json(mapping)
        if not isinstance(crops, dict) or set(crops) - {n["id"] for n in graph["nodes"]}:
            raise ValueError("Unknown node record in source regions")
        for key, rect in crops.items():
            if not isinstance(rect, list) or len(rect) != 4 or not all(type(n) == int for n in rect):
                raise ValueError("Need [left,top,right,bottom] pixels for " + key)
            l, t, r, b = rect
            if not (0 <= l < r <= w and 0 <= t < b <= h):
                raise ValueError("Node crop extends beyond the source for " + key)
        for (key, a), (other, b) in combinations(crops.items(), 2):
            if min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1]):
                raise ValueError(
                    f"Overlapping source crops {key!r}, {other!r}. Confirm each node independently"
                )
        metadata["regions"] = crops
        metadata["possible_inward_tips"] = {
            k: found for k, rect in crops.items() if (found := candidate_tips(img, rect, backdrop))
        }
        if scope.get("preserve_all_nodes") is True and len(crops) != len(graph["nodes"]):
            raise ValueError("Missing protected node crops")
    elif scope.get("preserve_all_nodes") is True:
        raise ValueError("Confirm the protected node regions with --node-crops")
    return metadata, src if mapping else None, mapping


def observed_records(args, case, graph):
    data = (
        read_json(args.observed)
        if args.observed
        else case.get("observed_edges", case.get("original_edges", {}))
    )
    if isinstance(data, list):
        if not all(isinstance(row, dict) and "id" in row for row in data):
            return {}
        data = {row["id"]: row for row in data}
    if not isinstance(data, dict):
        raise ValueError("--observed needs an edge ID to observation mapping")
    if args.observed and set(data) - {e["id"] for e in graph["edges"]}:
        raise ValueError("Check the edge IDs in --observed")
    return data


def report(graph, source, observed, measure, geo):
    names = {n["id"]: n["label"] for n in graph["nodes"]}
    counts = Counter(e[k] for e in graph["edges"] for k in ("source", "target"))

    def name(k):
        text = names[k].replace("\n", " ")
        return text if list(names.values()).count(names[k]) == 1 else f"{text} ({k})"

    def show(row):
        key = row["id"]
        s, t = row["source"], row["target"]
        left, right = row["start"], row["end"]
        if left != "none" and right == "none":
            s, t, left, right = t, s, right, left
        symbol = {
            ("none", "arrow"): "→",
            ("arrow", "arrow"): "↔",
            ("none", "bar"): "⊣",
            ("none", "none"): "—",
            ("none", "open"): "⇢",
        }.get((left, right), f"[{left}] — [{right}]")
        style = {"solid": "实线", "dashed": "虚线", "dotted": "点线"}[row.get("style", "solid")]
        term = "开放箭头" if right == "open" else "T 端" if right == "bar" else ""
        detail = "，".join(dict.fromkeys(str(row[k]) for k in ("label", "meaning") if row.get(k)))
        detail = "，".join(x for x in (style, term, detail) if x)
        path = geo["routes"][key]
        end = path[-1] if t == row["target"] else path[0]
        note = f"**{name(s)} {symbol} {name(t)}**（{detail}）"
        if right != "none":
            note += f"，{name(t)} 端在 ({end[0]}, {end[1]})"
        old = observed.get(key)
        if isinstance(old, str) and old.strip():
            note = f"原图{old.strip()}。定稿为" + note
        elif isinstance(old, dict):
            a, b = old.get("source", old.get("from")), old.get("target", old.get("to"))
            if a in names and b in names and old.get("direction", "→") in ("→", "forward", "->"):
                before = f"{name(a)} → {name(b)}"
                note = f"原图{before}。定稿为" + note
        elif left == "none" and right in ("arrow", "open") and counts[s] == 1:
            candidates = source.get("possible_inward_tips", {}).get(s, [])
            if len(candidates) == 1:
                tip = candidates[0]
                note = (
                    f"原图 {name(s)} {SIDES[tip['side']]}侧 {tuple(tip['near_xy'])} 附近检测到"
                    f"朝向该节点的疑似反向箭头。已按清单改为" + note
                )
        return "- " + key + " · " + note + "。"

    title = graph["layout"].get("title", "")
    legends = "、".join(l["label"] for l in graph.get("legend", []))
    width, height = geo["canvas"]
    orientation = {"portrait": "竖版", "landscape": "横版", "square": "方图"}[
        graph["layout"]["orientation"]
    ]
    flow = {"TB": "从上到下", "BT": "从下到上", "LR": "从左到右", "RL": "从右到左"}[geo["flow"]]
    original = f"原图 {source['size'][0]}×{source['size'][1]}，" if source else ""
    lines = [
        "## 版面和内容",
        "",
        f"{original}按关系清单重排为 {width}×{height} 像素的{orientation}，"
        f"主线{flow}。共 {len(names)} 个节点、{len(graph['edges'])} 条关系。",
    ]
    rows = {}
    for k, b in geo["nodes"].items():
        x = (b["left"] + b["right"]) // 2
        y = (b["top"] + b["bottom"]) // 2
        first, other = (y, x) if geo["flow"] in ("TB", "BT") else (x, y)
        rows.setdefault(first, []).append((other, k))
    for i, primary in enumerate(sorted(rows, reverse=geo["flow"] in ("BT", "RL")), 1):
        lines.append(f"- 第 {i} 层　" + "、".join(name(k) for _, k in sorted(rows[primary])))
    if title:
        lines.append(f"- 图题　{title}")
    if legends:
        lines.append(f"- 图例　{legends}")
    lines += ["", "## 连线核对", "", "端点坐标从成图左上角量起，单位为像素。"]
    lines.extend(show(e) for e in graph["edges"])
    lines += [
        "",
        "## 文件检查",
        "",
        f"按清单重排并重新绘制连线。回读图元，确认两端位置和端记号，"
        f"检出 {measure['edge_crossings']} 处线段交叉。",
    ]
    if measure["source_artwork_pixels_rechecked"]:
        lines.append(
            f"原尺寸搬移 {measure['source_artwork_nodes']} 个源图节点，重开成图逐像素核对，"
            f"{measure['source_artwork_pixels_rechecked']:,} 个像素一致。"
        )
    if measure["raster_pixels_checked"]:
        lines.append(f"重开栅格图检查画布、端部和线身，抽查 {measure['raster_pixels_checked']} 个位置。")
    if source.get("possible_inward_tips") and not observed:
        lines.append("原图尖端提示来自节点旁的像素轮廓，只用于定位。最终方向按关系表确定。")
    return "\n".join(lines) + "\n"
