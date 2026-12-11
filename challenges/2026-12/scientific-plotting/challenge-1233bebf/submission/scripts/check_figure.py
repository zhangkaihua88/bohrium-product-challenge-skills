"""Read emitted SVG geometry and optionally check raster paint at the same coordinates."""

import argparse
from itertools import combinations, pairwise
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET


NS = "{http://www.w3.org/2000/svg}"
PATTERNS = {"solid": None, "dashed": "13 8", "dotted": "3 8"}


def must(condition, detail):
    if not condition:
        raise ValueError(detail)


def points(element):
    return [tuple(map(float, p.split(","))) for p in element.attrib["points"].split()]


def groups(root, key, declared):
    matching = root.findall(f"{NS}g[@{key}]")
    index = {g.get(key): g for g in matching}
    must(len(index) == len(matching) and set(index) == set(declared),
         f"Unexpected, repeated or missing {key} group")
    return index


def box(rect):
    l, t, w, h = (float(rect.attrib[k]) for k in ("x", "y", "width", "height"))
    return l, t, l + w, t + h


def hit(a, b, r):
    x, y = a
    u, v = b
    l, t, right, bottom = r
    if x == u:
        return l < x < right and min(y, v) < bottom and max(y, v) > t
    return t < y < bottom and min(x, u) < right and max(x, u) > l


def on_port(p, previous, r, gap):
    x, y = p
    u, v = previous
    l, t, right, bottom = r
    if y == v and t < y < bottom:
        return (u < x and abs(x + gap - l) < 0.01) or (u > x and abs(x - gap - right) < 0.01)
    if x == u and l < x < right:
        return (v < y and abs(y + gap - t) < 0.01) or (v > y and abs(y - gap - bottom) < 0.01)
    return False


def visible_text(group, expected):
    rows = [line.text or "" for line in group.findall(NS + "text")]
    return rows and re.fullmatch(r"\s*".join(map(re.escape, rows)), expected) is not None


def marker_probes(shape, kind, tip, previous):
    x, y = tip
    length = abs(x - previous[0]) + abs(y - previous[1])
    ux, uy = (x - previous[0]) / length, (y - previous[1]) / length

    def projection(point):
        a, b = x - point[0], y - point[1]
        return a * ux + b * uy, -a * uy + b * ux

    def witness(back, lateral):
        return x - back * ux - lateral * uy, y - back * uy + lateral * ux

    if kind == "circle":
        center = float(shape.attrib["cx"]), float(shape.attrib["cy"])
        r = float(shape.attrib["r"])
        must(shape.tag == NS + "circle" and r > 3 and projection(center) == (r, 0),
             "Circle does not end at the port")
        return [witness(r, r)]
    coords = points(shape)
    vectors = [projection(p) for p in coords]
    if kind == "bar":
        must(shape.tag == NS + "polyline" and len(coords) == 2, "T bar must be a transverse stroke")
        must(all(back == 0 for back, _ in vectors) and vectors[0][1] * vectors[1][1] < 0,
             "T bar is missing or skewed at the target")
        return [witness(0, -5), witness(0, 5)]
    if kind == "open":
        must(shape.tag == NS + "polyline" and len(coords) == 3 and coords[1] == tip,
             "Open tip missing at the port")
        wings = [vectors[0], vectors[2]]
        probes = [witness(8, -4), witness(8, 4)]
    else:
        vertex_count = 4 if kind == "diamond" else 3
        must(shape.tag == NS + "polygon" and len(coords) == vertex_count and coords[0] == tip,
             "Filled tip missing at the port")
        wings = [vectors[1], vectors[-1]]
        probes = [witness(7, -2), witness(7, 2)]
    must(all(back > 0 for back, _ in wings) and wings[0][1] * wings[1][1] < 0,
         "Tip wings point in the wrong direction")
    return probes


def stroke_probes(path, dash):
    period = sum(dash) if dash else 1
    traveled = 0
    for (ax, ay), (bx, by) in pairwise(path):
        length = abs(bx - ax) + abs(by - ay)
        local = range(6, int(length) - 5, max(5, int(length) // 13))
        visible = [step for step in local if not dash or 2 <= (traveled + step) % period <= dash[0] - 2]
        if dash and dash[0] == 3:
            visible = [step for step in range(6, int(length) - 5)
                       if 1 <= (traveled + step) % period <= 2]
        for step in visible[::max(1, len(visible) // 4)]:
            at = step / length
            yield ax + (bx - ax) * at, ay + (by - ay) * at
        traveled += length


def verify_raster(path, size, witnesses):
    try:
        from PIL import Image
    except ImportError as exc:
        raise ValueError("Pixel checks require Pillow; inspect the final raster with the available viewer") from exc
    with Image.open(path) as loaded:
        must(loaded.size == size, f"Raster is {loaded.size}, expected {size}")
        image = loaded.convert("RGB")
    for loc, color, reason in witnesses:
        r, g, b = bytes.fromhex(color.lstrip("#"))
        x, y = map(round, loc)
        matches = []
        for px in range(max(0, x - 1), min(size[0], x + 2)):
            for py in range(max(0, y - 1), min(size[1], y + 2)):
                rgb = image.getpixel((px, py))
                matches.append(max(abs(rgb[0] - r), abs(rgb[1] - g), abs(rgb[2] - b)) <= 58)
        must(any(matches), f"Raster paint missing at {x},{y} ({reason})")


def inspect_scope(source, revised, editable_mask):
    try:
        from PIL import Image, ImageChops
    except ImportError as exc:
        raise ValueError("Protected-area comparison requires an image decoder with Pillow") from exc
    with Image.open(source) as original, Image.open(revised) as edited, Image.open(editable_mask) as mask:
        must(original.size == edited.size == mask.size,
             "Protected-area comparison needs matching canvas coordinates")
        delta = ImageChops.difference(original.convert("RGBA"), edited.convert("RGBA"))
        r, g, b, a = delta.split()
        change = ImageChops.lighter(ImageChops.lighter(r, g), ImageChops.lighter(b, a))
        editable = mask.convert("L").point(lambda x: 255 if x == 255 else 0)
        outside = ImageChops.multiply(change, ImageChops.invert(editable))
        count = sum(outside.histogram()[1:])
        must(count == 0, f"{count} changed pixels outside the editable mask")
        return {"protected_pixels": editable.histogram()[0],
                "changed_pixels": sum(change.histogram()[1:])}


def inspect(graph, svg, raster=None):
    root = ET.parse(svg).getroot()
    must(root.tag == NS + "svg", "Expected SVG proof")
    w, h = (int(root.attrib[key]) for key in ("width", "height"))
    layout = graph["layout"]
    expect = layout["orientation"]
    actual = "portrait" if h > w else "landscape" if w > h else "square"
    must(actual == expect and (w, h) == (layout.get("width", w), layout.get("height", h)),
         "Wrong canvas orientation or dimensions")
    if layout.get("title"):
        must(visible_text(root, layout["title"]), "Visible title changed")
    node_groups = groups(root, "data-node", [n["id"] for n in graph["nodes"]])
    regions = {}
    witnesses = []
    for n in graph["nodes"]:
        group = node_groups[n["id"]]
        must(visible_text(group, n["label"]), f"Node {n['id']} visible text changed")
        rect = group.find(NS + "rect")
        l, t, r, b = box(rect)
        must(0 < l < r < w and 0 < t < b < h, f"Node {n['id']} extends outside canvas")
        regions[n["id"]] = (l, t, r, b)
        witnesses.append(((l + 13, (t + b) / 2), rect.attrib["fill"], f"box {n['id']}"))
    for a, b in combinations(regions.values(), 2):
        must(max(a[0], b[0]) >= min(a[2], b[2]) or max(a[1], b[1]) >= min(a[3], b[3]),
             "Node boxes overlap")

    edges = groups(root, "data-edge", [edge["id"] for edge in graph["edges"]])
    label_groups = groups(root, "data-edge-label", [edge["id"] for edge in graph["edges"] if edge.get("label")])
    for edge in graph["edges"]:
        key = edge["id"]
        group = edges[key]
        source, target = edge["source"], edge["target"]
        must(group.get("data-source") == source and group.get("data-target") == target,
             f"{key} changed endpoint IDs")
        paths = [c for c in group.findall(NS + "polyline") if not c.get("data-marker")]
        must(len(paths) == 1, f"{key} needs one continuous stroke")
        path = points(paths[0])
        must(len(path) >= 2 and all((a[0] == b[0]) != (a[1] == b[1]) for a, b in pairwise(path))
             and all(0 < x < w and 0 < y < h for x, y in path), f"{key} path invalid")
        marks = [m for m in group if m.get("data-marker")]
        expected_marks = {s for s in ("start", "end") if edge[s] != "none"}
        must(len(marks) == len(expected_marks) and {m.get("data-marker") for m in marks} == expected_marks,
             f"{key} incorrect number or side of markers")
        for side, port, prior, node in (("start", path[0], path[1], source),
                                        ("end", path[-1], path[-2], target)):
            kind = edge[side]
            must(on_port(port, prior, regions[node], 4 if kind == "bar" else 0),
                 f"{key} {side} does not connect to {node}")
            if kind == "none":
                continue
            shape = next(m for m in marks if m.get("data-marker") == side)
            must(shape.get("data-kind") == kind, f"{key} {side} changed marker type")
            for xy in marker_probes(shape, kind, port, prior):
                witnesses.append((xy, shape.attrib["stroke"], f"{key} {side} {kind}"))
        must(not any(hit(a, b, region) for a, b in pairwise(path) for region in regions.values()),
             f"{key} runs through a node")
        pattern = PATTERNS[edge.get("style", "solid")]
        must(paths[0].get("stroke-dasharray") == pattern, f"{key} changed line style")
        dash = list(map(int, pattern.split())) if pattern else None
        for xy in stroke_probes(path, dash):
            witnesses.append((xy, paths[0].attrib["stroke"], f"{key} stroke"))
        if key in label_groups:
            must(visible_text(label_groups[key], edge["label"]), f"{key} visible edge label changed")
    if raster:
        verify_raster(raster, (w, h), witnesses)
    return {"canvas": [w, h], "nodes": len(regions), "edges": len(edges),
            "edge_labels": len(label_groups), "raster_pixels_checked": len(witnesses) if raster else 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path)
    parser.add_argument("--svg", type=Path)
    parser.add_argument("--raster", type=Path)
    parser.add_argument("--protected-source", type=Path)
    parser.add_argument("--editable-mask", type=Path)
    args = parser.parse_args()
    try:
        report = {}
        if args.graph or args.svg:
            must(args.graph and args.svg, "Provide both the authoritative graph and SVG proof")
            graph = json.loads(args.graph.read_text(encoding="utf-8-sig"))
            report.update(inspect(graph, args.svg, args.raster))
        if args.protected_source or args.editable_mask:
            must(args.protected_source and args.editable_mask and args.raster,
                 "Provide the source, aligned editable mask and revised image")
            report["scope"] = inspect_scope(args.protected_source, args.raster, args.editable_mask)
        must(report, "Choose geometry or protected-area verification")
        print(json.dumps(report, ensure_ascii=False))
    except (ValueError, KeyError, AttributeError, OSError, ET.ParseError) as exc:
        parser.exit(1, f"Figure check failed: {exc}\n")


if __name__ == "__main__":
    main()
