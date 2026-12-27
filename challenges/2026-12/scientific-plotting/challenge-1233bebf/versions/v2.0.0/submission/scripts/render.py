"""Build an auditable raster or SVG from an explicit relation list."""

import argparse
from functools import lru_cache
import json
import math
from pathlib import Path
import re
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from itertools import pairwise

from layout import Box, distance, label_boxes, layer_orders, ordered_layers, place, route
from raster import export_png

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    Image = ImageDraw = ImageFont = None


MARKERS = {"none", "arrow", "open", "bar", "circle", "diamond"}
DASHES = {"solid": (), "dashed": (13, 8), "dotted": (3, 8)}
COLORS = {
    "background": "#ffffff",
    "node_fill": "#eaf3fc",
    "node_border": "#436683",
    "ink": "#182c3d",
    "edge": "#2b4357",
}
BASE_SIZES = {"portrait": (1152, 1536), "landscape": (1536, 1152), "square": (1200, 1200)}
FONTS = (
    "C:/Windows/Fonts/msyh.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.otf",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
    "/usr/share/fonts/truetype/arphic/ukai.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "C:/Windows/Fonts/segoeui.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    "DejaVuSans.ttf",
)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def color(value):
    return isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value)


def validate_stroke(row, name):
    if any(not isinstance(row.get(side), str) or row[side] not in MARKERS for side in ("start", "end")):
        raise ValueError(f"Explicit start and end markers are required on {name}")
    if row.get("style", "solid") not in DASHES:
        raise ValueError(f"Unknown line style on {name}")
    if "color" in row and not color(row["color"]):
        raise ValueError(f"Invalid stroke color on {name}")


def validate_graph(graph):
    if not isinstance(graph, dict):
        raise ValueError("Graph must be an object")
    for group in ("nodes", "edges", "legend"):
        rows = graph.get(group, [] if group == "legend" else None)
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError(f"{group} must be an array of objects")
        ids = [row.get("id") for row in rows]
        if any(not isinstance(k, str) or not k.strip() for k in ids) or len(set(ids)) != len(ids):
            raise ValueError(f"{group} ids must be unique nonempty strings")
    nodes = graph["nodes"]
    if not nodes:
        raise ValueError("Provide at least one node")
    known = {n["id"] for n in nodes}
    palette = dict(COLORS)
    style = graph.get("style", {})
    if not isinstance(style, dict):
        raise ValueError("style must be an object")
    for key, value in style.items():
        if key not in COLORS or not color(value):
            raise ValueError(f"Invalid palette entry {key}")
        palette[key] = value.lower()
    for node in nodes:
        if not isinstance(node.get("label"), str) or not node["label"].strip():
            raise ValueError(f"Missing label on {node['id']}")
        for key in ("rank", "order"):
            if key in node and type(node[key]) is not int:
                raise ValueError(f"{node['id']} {key} must be an integer")
        for key in ("fill", "border"):
            if key in node and not color(node[key]):
                raise ValueError(f"{node['id']} {key} must be #RRGGBB")
    for edge in graph["edges"]:
        key = edge["id"]
        if any(not isinstance(edge.get(k), str) or edge[k] not in known for k in ("source", "target")):
            raise ValueError(f"Unknown endpoint on {key}")
        validate_stroke(edge, key)
        ports = edge.get("ports", {})
        if (
            not isinstance(ports, dict)
            or ports.keys() - {"source", "target"}
            or any(side not in ("N", "E", "S", "W") for side in ports.values())
        ):
            raise ValueError(f"Invalid connector ports on {key}")
        if not isinstance(edge.get("label", ""), str) or type(edge.get("feedback", False)) is not bool:
            raise ValueError(f"Invalid label or feedback flag on {key}")
    for entry in graph.get("legend", []):
        validate_stroke(entry, f"legend {entry['id']}")
        if not isinstance(entry.get("label"), str) or not entry["label"].strip():
            raise ValueError(f"Missing text on legend {entry['id']}")
    layout = graph.get("layout", {})
    if not isinstance(layout, dict):
        raise ValueError("layout must be an object")
    ratio = layout.get("orientation")
    flow = layout.get("flow")
    if ratio not in BASE_SIZES or flow not in {"TB", "BT", "LR", "RL"}:
        raise ValueError("Explicit orientation and flow (TB/BT/LR/RL) are required")
    dims = tuple(layout.get(key, base) for key, base in zip(("width", "height"), BASE_SIZES[ratio]))
    if "width" not in layout and "height" not in layout:
        vertical = flow in ("TB", "BT")
        ranks = ordered_layers(nodes, graph["edges"], {}, vertical)
        breadth, depth = max(map(len, ranks)), len(ranks)
        w, h = dims
        w = max(w, (breadth if vertical else depth) * (285 if vertical else 270) + 110)
        h = max(h, (depth if vertical else breadth) * (166 if vertical else 118) + 115)
        if ratio == "portrait":
            h = max(h, round(w * 1.26))
        elif ratio == "landscape":
            w = max(w, round(h * 1.26))
        else:
            w = h = max(w, h)
        dims = w, h
    if ("width" in layout) != ("height" in layout) or any(
        type(n) is not int or n < 240 or n > 6000 for n in dims
    ):
        raise ValueError("Provide both canvas dimensions between 240 and 6000 px, or omit both")
    w, h = dims
    if ratio != ("landscape" if w > h else "portrait" if h > w else "square"):
        raise ValueError("Canvas dimensions contradict orientation")
    if not isinstance(layout.get("title", ""), str):
        raise ValueError("An explicit canvas title must be a string")
    if layout.get("legend_position", "bottom") not in ("top", "bottom"):
        raise ValueError("Legend must be above or below the diagram")
    dpi = layout.get("dpi", 300)
    if type(dpi) is not int or not 1 <= dpi <= 2400:
        raise ValueError("Invalid DPI")
    return dims, flow, palette


def validate_draft(draft, nodes):
    if not isinstance(draft, dict) or set(draft) - {"anchors", "cross_center", "feedback_side"}:
        raise ValueError("Draft hints are limited to anchors, cross_center and feedback_side")
    anchors = draft.get("anchors", {})
    ids = {n["id"] for n in nodes}

    def ratio(n):
        return type(n) in (int, float) and 0 <= n <= 1

    if not isinstance(anchors, dict) or any(
        key not in ids or not isinstance(p, list) or len(p) != 2 or not all(map(ratio, p))
        for key, p in anchors.items()
    ):
        raise ValueError("Draft anchors need known node IDs mapped to [x,y] fractions")
    if "cross_center" in draft and not ratio(draft["cross_center"]):
        raise ValueError("Draft cross_center must be between 0 and 1")
    if "feedback_side" in draft and draft["feedback_side"] not in {"N", "E", "S", "W"}:
        raise ValueError("Unknown draft feedback side")
    return draft


class Typefaces:
    def __init__(self, faces, assignments):
        self.faces = faces
        self.assignments = assignments
        self.families = ", ".join(face[1] for face in faces) or "sans-serif"

    @lru_cache(maxsize=16)
    def fonts(self, size):
        return [ImageFont.truetype(path, size) for path, _ in self.faces]

    def text_runs(self, word, size):
        fonts = self.fonts(size)
        runs = []
        for char in word:
            font = fonts[self.assignments.get(char, 0)]
            if runs and runs[-1][0] == font:
                runs[-1][1] += char
            else:
                runs.append([font, char])
        return runs

    def measure(self, size):
        if self.faces:
            return lambda word: math.ceil(
                sum(font.getlength(run) for font, run in self.text_runs(word, size))
            )

        def estimate(char):
            if unicodedata.east_asian_width(char) in "WF" or char in "MWmw%@":
                return 1.04
            if char in " ilI.,:;!'|":
                return 0.43
            return 0.8 if char.isupper() else 0.68

        return lambda word: math.ceil(size * sum(estimate(c) for c in word))


def choose_fonts(labels, path):
    if ImageFont is None:
        return Typefaces([], {})
    chars = set("".join(labels)) - set(" \n\r\t")
    installed = []
    if sys.platform.startswith("linux"):
        from shutil import which
        import subprocess

        if which("fc-list"):
            try:
                result = subprocess.run(
                    ["fc-list", ":lang=zh", "file", "--format=%{file}\n"], capture_output=True, timeout=3
                )
                installed = sorted(set(result.stdout.decode("utf-8", "replace").splitlines()))[:18]
            except (OSError, subprocess.TimeoutExpired):
                pass
    candidates = tuple(dict.fromkeys(((str(path),) if path else ()) + FONTS + tuple(installed)))
    faces, assignments = [], {}
    for candidate in candidates:
        try:
            probe = ImageFont.truetype(candidate, 28)
        except OSError:
            if path and candidate == str(path):
                raise ValueError(f"Cannot load requested font {path}") from None
            continue
        tofu = bytes(probe.getmask("\U0010ffff"))
        supported = {char for char in chars - assignments.keys() if bytes(probe.getmask(char)) != tofu}
        if supported or not faces:
            assignments.update({char: len(faces) for char in supported})
            faces.append((str(probe.path), probe.getname()[0]))
        if len(assignments) == len(chars):
            return Typefaces(faces, assignments)
    missing = "".join(sorted(chars - assignments.keys()))
    raise ValueError(f"No installed font covers these glyphs: {missing!r}; add a suitable --font")


def wrap(text, width, measure_text):
    lines = []
    for raw in text.split("\n"):
        rest = raw
        while measure_text(rest) > width:
            cut = next((j for j in range(len(rest) - 1, 0, -1) if measure_text(rest[:j]) <= width), 0)
            if not cut:
                raise ValueError("A label glyph is wider than its allotted space")
            word = rest.rfind(" ", 0, cut + 1)
            if word > 0:
                lines.append(rest[:word])
                rest = rest[word + 1 :]
            else:
                lines.append(rest[:cut])
                rest = rest[cut:]
        lines.append(rest)
    return lines


def place_legend(entries, width, height, margin, top, leading, measure, position):
    if not entries:
        return {}, 0
    swatch_width, gap = 58, 17
    usable = width - 2 * margin
    longest = max(measure(entry["label"]) for entry in entries)
    columns = 2 if len(entries) > 1 and usable // 2 >= swatch_width + 2 * gap + longest else 1
    column_width = min(usable // columns, max(210, longest + swatch_width + 2 * gap))
    block_left = (width - columns * column_width) // 2
    words = [wrap(entry["label"], column_width - swatch_width - 2 * gap, measure) for entry in entries]
    row_heights = [
        max(map(len, words[i : i + columns])) * leading + 10 for i in range(0, len(words), columns)
    ]
    reserve = sum(row_heights) + 28
    y = top + 8 if position == "top" else height - margin - reserve + 24
    placements = {}
    for i, row_height in enumerate(row_heights):
        center = y + row_height // 2
        for j, rows in enumerate(words[i * columns : (i + 1) * columns]):
            left = block_left + j * column_width
            start, end = (left, center), (left + swatch_width, center)
            text_left = end[0] + gap
            text_height = len(rows) * leading
            label = Box(
                text_left,
                center - text_height // 2,
                text_left + max(map(measure, rows)) + 4,
                center - text_height // 2 + text_height,
            )
            placements[entries[i * columns + j]["id"]] = ((start, end), label, rows)
        y += row_height
    return placements, reserve


def readable_routes(edges, boxes, border, flow, draft, edge_sizes):
    best, last_error = None, None
    for order in ("default", "feedback-first", "long-first"):
        try:
            paths = route(edges, boxes, border, flow, draft, order=order)
            labels, leaders = label_boxes(edges, paths, boxes, border, edge_sizes)
        except ValueError as exc:
            last_error = exc
            continue
        crossings = sum(value[1] for value in paths.values())
        if best is None or crossings < best[0]:
            best = crossings, paths, labels, leaders
        if crossings == 0:
            break
    if best is None:
        raise last_error
    return best


def geometry(graph, draft, dims, flow, typefaces, artwork):
    w, h = dims
    nodes, edges = graph["nodes"], graph["edges"]
    title = graph["layout"].get("title", "")
    margin = max(26, min(62, round(min(w, h) * 0.062)))
    max_width = min(288, max(104, int(w * (0.40 if flow in ("TB", "BT") else 0.155))))
    preferred_font = max(17, min(35, round(min(w, h) * 0.036)))
    vertical = flow in {"TB", "BT"}
    ranks = ordered_layers(nodes, edges, draft, vertical)
    row_width = {}
    if vertical:
        for row in ranks:
            free = [key for key in row if key not in artwork]
            room = w - 2 * margin - 37 * (len(row) - 1)
            room -= sum(artwork[k].size[0] for k in row if k in artwork)
            for key in free:
                row_width[key] = max(74, room // len(free))
    padding = {n["id"]: (28 if row_width.get(n["id"], w) < 174 else 38) for n in nodes}
    widths = {n["id"]: min(max_width, row_width.get(n["id"], w) - padding[n["id"]]) for n in nodes}
    best, last_error = None, None
    scales = (1, 0.87, 0.74, 0.68, 0.63, 0.58, 0.53)

    def line_break_cost(scale):
        size = max(15, round(preferred_font * scale))
        measure = typefaces.measure(size)
        breaks = sum(
            measure(word) > widths[n["id"]]
            for n in nodes
            if n["id"] not in artwork
            for word in re.findall(r"[A-Za-z0-9_]{3,}", n["label"])
        )
        return breaks, -size

    for scale in sorted(scales, key=line_break_cost):
        fs = max(15, round(preferred_font * scale))
        es = max(13, round(fs * 0.72))
        text_width = typefaces.measure(fs)
        edge_width = typefaces.measure(es)
        title_lines = wrap(title, w - 2 * margin, text_width) if title else []
        title_space = 20 + len(title_lines) * round(fs * 1.31) if title else 0
        legend_position = graph["layout"].get("legend_position", "bottom")
        legend, reserve = place_legend(
            graph.get("legend", []),
            w,
            h,
            margin,
            margin + title_space,
            round(es * 1.28),
            edge_width,
            legend_position,
        )
        top_space = title_space + (reserve if legend_position == "top" else 0)
        bottom_space = reserve if legend_position == "bottom" else 0
        outer_top, outer_bottom = 13 + top_space, h - 13 - bottom_space
        if legend and legend_position == "top":
            outer_top = max(outer_top, max(item[1].bottom for item in legend.values()) + 10)
        if legend and legend_position == "bottom":
            outer_bottom = min(outer_bottom, min(item[1].top for item in legend.values()) - 10)
        outer = Box(13, outer_top, w - 13, outer_bottom)
        inner = Box(margin, margin + top_space, w - margin, h - margin - bottom_space)
        node_lines = {
            n["id"]: wrap(n["label"], widths[n["id"]], text_width)
            for n in nodes
            if n["id"] not in artwork
        }
        edge_lines = {
            e["id"]: wrap(e["label"], min(190, w // 4), edge_width) for e in edges if e.get("label")
        }
        min_node_width = round(
            (min(255, w * 0.29) if flow in ("TB", "BT") else min(154, w * 0.15)) * scale
        )
        sizes = {
            k: (
                max(min(min_node_width, row_width.get(k, w)), max(map(text_width, lines)) + padding[k]),
                max(46, len(lines) * round(fs * 1.31) + 26),
            )
            for k, lines in node_lines.items()
        }
        if vertical:
            # Same-stage peers share a baseline and frame height. Never distort an original panel.
            for row in ranks:
                redraw = [k for k in row if k in node_lines]
                if not redraw:
                    continue
                rh = max(sizes[k][1] for k in redraw)
                rw = max(sizes[k][0] for k in redraw)
                for k in redraw:
                    sizes[k] = rw, rh
        sizes.update({key: crop.size for key, crop in artwork.items()})
        edge_sizes = {
            k: (max(map(edge_width, lines)) + 10, len(lines) * round(es * 1.28) + 4)
            for k, lines in edge_lines.items()
        }
        for layers in layer_orders(nodes, edges, draft, flow):
            try:
                boxes = place(nodes, edges, draft, sizes, inner, flow, layers)
            except ValueError as exc:
                last_error = exc
                break  # Reordering within a rank cannot change the space it needs.
            try:
                crossings, paths, labels, leaders = readable_routes(
                    edges, boxes, outer, flow, draft, edge_sizes
                )
            except ValueError as exc:
                last_error = exc
                continue
            diagram = boxes, paths, labels, leaders, node_lines, edge_lines, title_lines, fs, es, legend
            if best is None or crossings < best[0]:
                best = crossings, diagram
            if crossings == 0:
                return diagram
    if best is not None:
        return best[1]
    raise last_error


def marker(kind, tip, prior):
    if kind == "none":
        return None
    x, y = tip
    length = distance(tip, prior)
    dx, dy = (x - prior[0]) / length, (y - prior[1]) / length

    def point(back, side):
        return x - dx * back - dy * side, y - dy * back + dx * side

    if kind == "bar":
        return "line", (point(0, -9), point(0, 9))
    if kind == "open":
        return "line", (point(14, -7), tip, point(14, 7))
    if kind == "circle":
        return "oval", (point(5, 0), 5)
    if kind == "diamond":
        return "polygon", (tip, point(8, -5), point(16, 0), point(8, 5))
    return "polygon", (tip, point(15, -7), point(15, 7))


def strokes(points, dash):
    if not dash:
        yield from pairwise(points)
        return
    remaining = dash[0]
    on = True
    for a, b in pairwise(points):
        length = distance(a, b)
        at = 0
        while at < length:
            step = min(length - at, remaining)
            if on:
                yield tuple(
                    tuple(x + (y - x) * v / length for x, y in zip(a, b)) for v in (at, at + step)
                )
            at += step
            remaining -= step
            if not remaining:
                on = not on
                remaining = dash[0 if on else 1]


def terminal_stem(points, dash):
    if not dash:
        return None
    painted, gap = dash
    period = painted + gap
    phase = sum(distance(a, b) for a, b in pairwise(points)) % period or period
    if phase > painted:
        needed = phase - painted + 2
    elif phase < 6:
        needed = phase + gap + 2
    else:
        return None
    a, b = points[-2:]
    length = distance(a, b)
    start = tuple(y + (x - y) * min(needed, length) / length for x, y in zip(a, b))
    return start, b


def shape_parts(edge, points):
    for end, a, b in (("start", points[0], points[1]), ("end", points[-1], points[-2])):
        part = marker(edge[end], a, b)
        if part:
            yield end, edge[end], part


def write_svg(path, graph, dims, palette, typefaces, geom, artwork):
    boxes, paths, labels, leaders, node_text, edge_text, title_text, fs, es, legend = geom
    w, h = dims
    root = ET.Element(
        "svg",
        xmlns="http://www.w3.org/2000/svg",
        width=str(w),
        height=str(h),
        attrib={"xmlns:xlink": "http://www.w3.org/1999/xlink"},
        viewBox=f"0 0 {w} {h}",
    )

    def element(parent, tag, **attrs):
        return ET.SubElement(parent, tag, {k.replace("_", "-"): str(v) for k, v in attrs.items()})

    def rect(parent, b, **attrs):
        return element(
            parent, "rect", x=b.left, y=b.top, width=b.right - b.left, height=b.bottom - b.top, **attrs
        )

    def lines(parent, words, x, y, size, leading):
        measure = typefaces.measure(size)
        for j, row in enumerate(words):
            baseline = y + (j - (len(words) - 1) / 2) * leading
            elt = element(
                parent,
                "text",
                x=x,
                y=baseline + round(size * 0.34, 2),
                font_size=size,
                data_center_y=baseline,
                text_anchor="middle",
                font_family=typefaces.families + ", 'Noto Sans CJK SC', sans-serif",
                fill=palette["ink"],
                data_check_width=measure(row),
                data_check_height=leading,
            )
            elt.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            elt.text = row

    def encoded(points):
        return " ".join(f"{x:g},{y:g}" for x, y in points)

    def relation(group, row, points):
        ink = row.get("color", palette["edge"])
        dash = DASHES[row.get("style", "solid")]
        attrs = {"stroke_dasharray": " ".join(map(str, dash))} if dash else {}
        element(
            group,
            "polyline",
            points=encoded(points),
            stroke=ink,
            stroke_width=3,
            stroke_linejoin="round",
            fill="none",
            **attrs,
        )
        stem = terminal_stem(points, dash)
        if stem:
            (x1, y1), (x2, y2) = stem
            element(
                group,
                "line",
                x1=x1,
                y1=y1,
                x2=x2,
                y2=y2,
                stroke=ink,
                stroke_width=3,
                data_terminal_stem="end",
            )
        for side, kind, (shape, coords) in shape_parts(row, points):
            attrs = {"data_marker": side, "data_kind": kind}
            if shape == "oval":
                (x, y), r = coords
                element(
                    group,
                    "circle",
                    cx=x,
                    cy=y,
                    r=r,
                    fill=palette["background"],
                    stroke=ink,
                    stroke_width=3,
                    **attrs,
                )
            else:
                tag = "polygon" if shape == "polygon" else "polyline"
                element(
                    group,
                    tag,
                    points=encoded(coords),
                    stroke=ink,
                    stroke_width=2,
                    fill=ink if tag == "polygon" else "none",
                    **attrs,
                )

    rect(root, Box(0, 0, w, h), fill=palette["background"])
    for edge in graph["edges"]:
        key = edge["id"]
        group = element(root, "g", data_edge=key, data_source=edge["source"], data_target=edge["target"])
        relation(group, edge, paths[key][0])
    for node in graph["nodes"]:
        key = node["id"]
        b = boxes[key]
        group = element(root, "g", data_node=key)
        element(group, "title").text = node["label"]
        if key in artwork:
            crop = artwork[key]
            rect(group, b, fill="none")
            picture = element(
                group,
                "image",
                x=b.left,
                y=b.top,
                width=crop.size[0],
                height=crop.size[1],
                data_source_pixels=crop.sha256,
            )
            picture.set("xlink:href", crop.uri)
            continue
        rect(
            group,
            b,
            rx=11,
            fill=node.get("fill", palette["node_fill"]),
            stroke=node.get("border", palette["node_border"]),
            stroke_width=2,
        )
        lines(group, node_text[key], *b.center, fs, round(fs * 1.31))
    for key, b in labels.items():
        group = element(root, "g", data_edge_label=key)
        if key in leaders:
            element(
                group,
                "polyline",
                points=encoded(leaders[key]),
                stroke=palette["edge"],
                stroke_width=1,
                stroke_opacity=0.65,
                fill="none",
            )
        lines(group, edge_text[key], *b.center, es, round(es * 1.28))
    if title_text:
        leading = round(fs * 1.31)
        lines(root, title_text, w // 2, 24 + len(title_text) * leading / 2, fs, leading)
    for entry in graph.get("legend", []):
        group = element(root, "g", data_legend=entry["id"])
        swatch, label, words = legend[entry["id"]]
        relation(group, entry, swatch)
        lines(group, words, *label.center, es, round(es * 1.28))
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def write_raster(path, graph, dims, palette, typefaces, geom, artwork):
    if Image is None:
        raise ValueError("Raster export needs Pillow. Use the available rasterizer on the verified SVG")
    boxes, paths, labels, leaders, node_text, edge_text, title_text, fs, es, legend = geom
    w, h = dims
    scale = 2 if max(w, h) <= 2500 else 1
    img = Image.new("RGB", (w * scale, h * scale), palette["background"])
    pen = ImageDraw.Draw(img)

    def points(seq):
        return [(round(x * scale), round(y * scale)) for x, y in seq]

    def stroke(seq, ink, width=3):
        pen.line(points(seq), fill=ink, width=width * scale, joint="curve")

    def lines(words, center, size, leading):
        x, y = center
        for j, row in enumerate(words):
            mid = y + (j - (len(words) - 1) / 2) * leading
            runs = typefaces.text_runs(row, size * scale)
            if len(runs) == 1:
                font, text = runs[0]
                pen.text((x * scale, mid * scale), text, font=font, anchor="mm", fill=palette["ink"])
                continue
            widths = [font.getlength(text) for font, text in runs]
            left = x * scale - sum(widths) / 2
            baseline = (mid + 0.33 * size) * scale
            for (font, text), width in zip(runs, widths, strict=True):
                pen.text((left, baseline), text, font=font, anchor="ls", fill=palette["ink"])
                left += width

    def relation(row, path_points):
        ink = row.get("color", palette["edge"])
        dash = DASHES[row.get("style", "solid")]
        if not dash:
            stroke(path_points, ink)
        else:
            for segment in strokes(path_points, dash):
                stroke(segment, ink)
            stem = terminal_stem(path_points, dash)
            if stem:
                stroke(stem, ink)
        for _, _, (shape, coords) in shape_parts(row, path_points):
            if shape == "polygon":
                pen.polygon(points(coords), fill=ink)
            elif shape == "line":
                stroke(coords, ink)
            else:
                (x, y), r = coords
                pen.ellipse(
                    points(((x - r, y - r), (x + r, y + r))),
                    fill=palette["background"],
                    outline=ink,
                    width=2 * scale,
                )

    for edge in graph["edges"]:
        relation(edge, paths[edge["id"]][0])
    for node in graph["nodes"]:
        key = node["id"]
        if key in artwork:
            continue
        b = boxes[key]
        pen.rounded_rectangle(
            points(((b.left, b.top), (b.right, b.bottom))),
            radius=11 * scale,
            fill=node.get("fill", palette["node_fill"]),
            outline=node.get("border", palette["node_border"]),
            width=2 * scale,
        )
        lines(node_text[key], b.center, fs, round(fs * 1.31))
    for key, b in labels.items():
        if key in leaders:
            edge_color = bytes.fromhex(palette["edge"][1:])
            ground = bytes.fromhex(palette["background"][1:])
            tint = tuple(round(e * 0.65 + g * 0.35) for e, g in zip(edge_color, ground))
            pen.line(points(leaders[key]), fill=tint, width=scale)
        lines(edge_text[key], b.center, es, round(es * 1.28))
    if title_text:
        leading = round(fs * 1.31)
        lines(title_text, (w // 2, 24 + len(title_text) * leading / 2), fs, leading)
    for entry in graph.get("legend", []):
        swatch, label, words = legend[entry["id"]]
        relation(entry, swatch)
        lines(words, label.center, es, round(es * 1.28))
    if scale != 1:
        img = img.resize(dims, Image.Resampling.BOX)
    for key, crop in artwork.items():
        b = boxes[key]
        img.paste(Image.frombytes("RGB", crop.size, crop.rgb), (b.left, b.top))
    img.save(path, dpi=(graph["layout"].get("dpi", 300),) * 2)


def draft_prompt(graph):
    layout = graph["layout"]
    w, h = validate_graph(graph)[0]
    labels = {n["id"]: n["label"] for n in graph["nodes"]}
    edges = "\n".join(
        f'- {e["id"]}: "{labels[e["source"]]}" [{e["start"]}] to '
        f'"{labels[e["target"]]}" [{e["end"]}], {e.get("style", "solid")}, '
        f'label {json.dumps(e.get("label", ""), ensure_ascii=False)}'
        f'{", color " + e["color"] if "color" in e else ""}.'
        for e in graph["edges"]
    )
    legend = "\n".join(
        f'- "{entry["label"]}": {entry["start"]} to {entry["end"]}, '
        f'{entry.get("style", "solid")}, color {entry.get("color", "as in source")}.'
        for entry in graph.get("legend", [])
    )
    title = layout.get("title")
    groups = ordered_layers(graph["nodes"], graph["edges"], {}, layout["flow"] in ("TB", "BT"))
    order = [[labels[k] for k in row] for row in groups]
    return (
        f"Edit the supplied raster diagram into a {layout['orientation']} figure ({w}x{h}), "
        f"main flow {layout['flow']}. Preserve original style and the allowed edit scope supplied "
        "with the image. Use the following exact labels once and use only the relations listed. "
        "Square brackets give markers beside each named node. An arrowhead points toward its "
        "adjacent node, a bar is perpendicular to its incident stroke, and none means a plain "
        "stroke at that end. Route feedback in a separate channel. Read labels verbatim.\n"
        "For converging branches draw a separate, fully visible arrowhead at each receiving port, "
        "in the same spatial order as the branches. Keep the shaft and both wings outside the "
        "receiving node. Preserve distinctive source artwork. Do not rotate text.\n"
        f"Layout by stage: {json.dumps(order, ensure_ascii=False)}\n"
        + (f"Keep the exact title {json.dumps(title,ensure_ascii=False)}.\n" if title else "")
        + f"Nodes: {json.dumps(list(labels.values()), ensure_ascii=False)}\nRelations:\n{edges}\n"
        + (
            f"Retain the exact legend labels and swatches at the {layout.get('legend_position', 'bottom')}:\n"
            f"{legend}\n"
            if legend
            else ""
        )
        + "Leave space around every box and line label. Keep crossings, broken connections, "
        "extra text and added nodes out of the figure.\n"
    )


def draw(graph, out, draft=None, font=None, audit=None, proof_svg=None, artwork=None):
    dims, flow, palette = validate_graph(graph)
    artwork = artwork or {}
    if artwork and "width" not in graph["layout"]:
        vertical = flow in ("TB", "BT")
        layers = ordered_layers(graph["nodes"], graph["edges"], {}, vertical)
        sizes = {
            n["id"]: artwork[n["id"]].size if n["id"] in artwork else (280, 105) for n in graph["nodes"]
        }
        across, depth = (0, 1) if vertical else (1, 0)
        breadth = max(sum(sizes[k][across] + 45 for k in row) + 100 for row in layers)
        extent = sum(max(sizes[k][depth] for k in row) + 90 for row in layers) + 160
        w, h = max(dims[0], breadth if vertical else extent), max(
            dims[1], extent if vertical else breadth
        )
        orient = graph["layout"]["orientation"]
        if orient == "portrait":
            h = max(h, round(1.25 * w))
        elif orient == "landscape":
            w = max(w, round(1.25 * h))
        else:
            w = h = max(w, h)
        if max(w, h) > 6000:
            raise ValueError(
                "Source panels need a larger canvas. Review permitted scaling before drawing"
            )
        dims = (w, h)
    if artwork and out.suffix.lower() not in {".png", ".svg"}:
        raise ValueError("Use PNG or SVG to preserve original node artwork losslessly")
    draft = validate_draft(draft, graph["nodes"]) if draft is not None else {}
    extension = out.suffix.lower()
    if extension not in {".png", ".jpg", ".jpeg", ".webp", ".svg"}:
        raise ValueError("Pass --out with a supported image filename")
    texts = [n["label"] for n in graph["nodes"] if n["id"] not in artwork]
    texts.extend(e.get("label", "") for e in graph["edges"])
    texts.extend(entry["label"] for entry in graph.get("legend", []))
    texts.append(graph["layout"].get("title", ""))
    typefaces = choose_fonts(texts, font)
    geom = geometry(graph, draft, dims, flow, typefaces, artwork)
    boxes, paths, labels, leaders, _, _, _, fs, es, legend = geom
    for destination in (out, proof_svg, audit):
        if destination:
            destination.parent.mkdir(parents=True, exist_ok=True)
    if extension == ".svg":
        write_svg(out, graph, dims, palette, typefaces, geom, artwork)
    elif Image is not None:
        write_raster(out, graph, dims, palette, typefaces, geom, artwork)
    elif extension == ".png":
        with tempfile.TemporaryDirectory(prefix="relation-export-") as directory:
            vector = Path(directory) / "figure.svg"
            write_svg(vector, graph, dims, palette, typefaces, geom, artwork)
            export_png(vector, out, dims, dpi=graph["layout"].get("dpi", 300))
    else:
        raise ValueError("JPEG and WebP export need Pillow")
    if proof_svg:
        write_svg(proof_svg, graph, dims, palette, typefaces, geom, artwork)
    report = {
        "canvas": list(dims),
        "flow": flow,
        "node_font_px": fs,
        "edge_font_px": es,
        "font": typefaces.families,
        "draft_hints_used": draft,
        "crossings": sum(p[1] for p in paths.values()),
        "nodes": {key: vars(b) for key, b in boxes.items()},
        "edge_labels": {key: vars(b) for key, b in labels.items()},
        "legend_labels": {key: vars(item[1]) for key, item in legend.items()},
        "label_leaders": leaders,
        "routes": {key: points for key, (points, _) in paths.items()},
    }
    if audit:
        audit.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("graph", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--draft", type=Path)
    parser.add_argument("--font", type=Path)
    parser.add_argument("--audit", type=Path)
    parser.add_argument("--proof-svg", type=Path)
    parser.add_argument("--prompt", action="store_true")
    arg = parser.parse_args()
    try:
        graph = read_json(arg.graph)
        if arg.prompt:
            print(draft_prompt(graph), end="")
            return
        if not arg.out:
            raise ValueError("Pass --out with an image filename")
        draft = read_json(arg.draft) if arg.draft else None
        report = draw(graph, arg.out, draft, arg.font, arg.audit, arg.proof_svg)
        print(
            json.dumps(
                {
                    "nodes": len(report["nodes"]),
                    "edges": len(report["routes"]),
                    "canvas": report["canvas"],
                    "crossings": report["crossings"],
                },
                ensure_ascii=False,
            )
        )
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(1, f"Render failed: {exc}\n")


if __name__ == "__main__":
    main()
