"""Read emitted SVG geometry and optionally check raster paint at the same coordinates."""

import argparse
from itertools import combinations, pairwise
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zlib

from layout import conflict
from artwork import crop_rgb, read_crops, read_pixels
from raster import read_png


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
    must(
        len(index) == len(matching) and set(index) == set(declared),
        f"Unexpected, repeated or missing {key} group",
    )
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


def text_regions(group, size, description):
    width, height = size
    for text in group.findall(NS + "text"):
        if not (text.text or "").strip():
            continue
        x, y, font = (float(text.attrib[key]) for key in ("x", "y", "font-size"))
        if text.get("data-center-y") is not None:
            y -= round(font * 0.34, 2)
        measured = float(text.get("data-check-width", font * 0.62 * len(text.text)))
        row_height = float(text.get("data-check-height", font * 1.31))
        left, top = round(x - measured / 2) - 2, round(y - row_height / 2)
        right, bottom = round(x + measured / 2) + 3, round(y + row_height / 2) + 1
        must(
            0 <= left < right <= width and 0 <= top < bottom <= height,
            f"{description} extends beyond the canvas",
        )
        yield (left, top, right, bottom), text.attrib["fill"], description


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
        must(
            shape.tag == NS + "circle" and r > 3 and projection(center) == (r, 0),
            "Circle does not end at the port",
        )
        return [witness(r, r)]
    coords = points(shape)
    vectors = [projection(p) for p in coords]
    if kind == "bar":
        must(shape.tag == NS + "polyline" and len(coords) == 2, "T bar must be a transverse stroke")
        must(
            all(back == 0 for back, _ in vectors) and vectors[0][1] * vectors[1][1] < 0,
            "T bar is missing or skewed at the target",
        )
        return [witness(0, -5), witness(0, 5)]
    if kind == "open":
        must(
            shape.tag == NS + "polyline" and len(coords) == 3 and coords[1] == tip,
            "Open tip missing at the port",
        )
        wings = [vectors[0], vectors[2]]
        probes = [witness(8, -4), witness(8, 4)]
    else:
        vertex_count = 4 if kind == "diamond" else 3
        must(
            shape.tag == NS + "polygon" and len(coords) == vertex_count and coords[0] == tip,
            "Filled tip missing at the port",
        )
        wings = [vectors[1], vectors[-1]]
        # Sample the wings outside the stem's paint, including the raster probe's tolerance.
        back = 8 if kind == "diamond" else 12
        probes = [witness(back, -4), witness(back, 4)]
    must(
        all(back > 0 for back, _ in wings) and wings[0][1] * wings[1][1] < 0,
        "Tip wings point in the wrong direction",
    )
    return probes


def stroke_probes(path, dash):
    period = sum(dash) if dash else 1
    traveled = 0
    for (ax, ay), (bx, by) in pairwise(path):
        length = abs(bx - ax) + abs(by - ay)
        local = range(6, int(length) - 5, max(5, int(length) // 13))
        visible = [step for step in local if not dash or 2 <= (traveled + step) % period <= dash[0] - 2]
        if dash and dash[0] == 3:
            visible = [step for step in range(6, int(length) - 5) if 1 <= (traveled + step) % period <= 2]
        for step in visible[:: max(1, len(visible) // 4)]:
            at = step / length
            yield ax + (bx - ax) * at, ay + (by - ay) * at
        traveled += length


def stroke_gaps(path, dash):
    traveled = 0
    period = sum(dash)
    for a, b in pairwise(path):
        length = abs(b[0] - a[0]) + abs(b[1] - a[1])
        samples = [
            step
            for step in range(18, int(length) - 17)
            if abs((traveled + step) % period - (dash[0] + dash[1] // 2)) < 0.51
        ]
        for step in samples[:: max(1, len(samples) // 6)]:
            at = step / length
            yield (a[0] + (b[0] - a[0]) * at, a[1] + (b[1] - a[1]) * at), (a, b)
        traveled += length


def near_segment(loc, segment, radius=6):
    (a, b), (x, y) = segment, loc
    return (
        min(a[0], b[0]) - radius <= x <= max(a[0], b[0]) + radius
        and min(a[1], b[1]) - radius <= y <= max(a[1], b[1]) + radius
    )


def color_matches(pixel, target, tolerance):
    return max(abs(actual - expected) for actual, expected in zip(pixel, target)) <= tolerance


def verify_raster(path, size, witnesses, gaps, text_rows, color_witnesses, terminals, lines):
    try:
        from PIL import Image
    except ImportError:
        image = read_png(path)
        lossless = True
    else:
        with Image.open(path) as loaded:
            lossless = loaded.format == "PNG"
            image = loaded.convert("RGB")
    must(image.size == size, f"Raster is {image.size}, expected {size}")
    for loc, color, reason in witnesses:
        target = bytes.fromhex(color.lstrip("#"))
        x, y = map(round, loc)
        matches = []
        for px in range(max(0, x - 1), min(size[0], x + 2)):
            for py in range(max(0, y - 1), min(size[1], y + 2)):
                matches.append(color_matches(image.getpixel((px, py)), target, 58))
        must(any(matches), f"Raster paint missing at {x},{y} ({reason})")
    for (x, y), color, reason in gaps:
        target = bytes.fromhex(color.lstrip("#"))
        must(
            not color_matches(image.getpixel((round(x), round(y))), target, 35),
            f"Raster dash gap filled at {x:g},{y:g} ({reason})",
        )
    for (x, y), color, name in terminals:
        target = bytes.fromhex(color.lstrip("#"))
        must(
            color_matches(image.getpixel((round(x), round(y))), target, 58),
            f"Raster paint missing at {x:g},{y:g} ({name} connected terminal stem)",
        )
    # Trace the center of every solid segment, beyond the painted terminals.
    # Long blank runs between sparse witnesses otherwise escape detection.
    continuous = 0
    for key, path, dash, ink in lines:
        if dash:
            continue
        target = bytes.fromhex(ink.lstrip("#"))
        for j, (start, end) in enumerate(pairwise(path)):
            span = round(sum(abs(a - b) for a, b in zip(start, end)))
            left = 12 if j == 0 else 2
            right = 12 if j == len(path) - 2 else 2
            missing = 0
            for point in range(left, span - right):
                x, y = (round(a + (b - a) * point / span) for a, b in zip(start, end))
                missing = 0 if color_matches(image.getpixel((x, y)), target, 69) else missing + 1
                must(missing < 3, f"Broken solid stroke {key} near {x},{y}")
                continuous += 1
    for area, color, reason in text_rows:
        target = bytes.fromhex(color.lstrip("#"))
        left, top, right, bottom = area
        matches = 0
        for flat in range((right - left) * (bottom - top)):
            row, col = divmod(flat, right - left)
            if color_matches(image.getpixel((left + col, top + row)), target, 38):
                matches += 1
                if matches == 2:
                    break
        must(matches >= 2, f"Raster text missing in {reason}")
    if lossless:
        for name, (color, locations) in color_witnesses.items():
            target = tuple(bytes.fromhex(color.lstrip("#")))
            matched = any(
                tuple(image.getpixel((x, y))) == target
                for cx, cy in locations
                for x in range(max(0, round(cx) - 1), min(size[0], round(cx) + 2))
                for y in range(max(0, round(cy) - 1), min(size[1], round(cy) + 2))
            )
            must(matched, f"Raster stroke core does not match specified color {color} for {name}")
    return len(color_witnesses) if lossless else 0, continuous


def inspect_scope(source, revised, editable_mask):
    try:
        from PIL import Image, ImageChops
    except ImportError as exc:
        raise ValueError("Protected-area comparison requires an image decoder with Pillow") from exc
    with Image.open(source) as original, Image.open(revised) as edited, Image.open(editable_mask) as mask:
        must(
            original.size == edited.size == mask.size,
            "Protected-area comparison needs matching canvas coordinates",
        )
        delta = ImageChops.difference(original.convert("RGBA"), edited.convert("RGBA"))
        r, g, b, a = delta.split()
        change = ImageChops.lighter(ImageChops.lighter(r, g), ImageChops.lighter(b, a))
        editable = mask.convert("L").point(lambda x: 255 if x == 255 else 0)
        outside = ImageChops.multiply(change, ImageChops.invert(editable))
        count = sum(outside.histogram()[1:])
        must(count == 0, f"{count} changed pixels outside the editable mask")
        return {
            "protected_pixels": editable.histogram()[0],
            "changed_pixels": sum(change.histogram()[1:]),
        }


def inspect_stroke(group, edge, default_color, size, witnesses, color_witnesses, terminals, regions=None):
    key = edge["id"]
    w, h = size
    paths = [c for c in group.findall(NS + "polyline") if not c.get("data-marker")]
    must(len(paths) == 1, f"{key} needs one continuous stroke")
    path = points(paths[0])
    must(
        len(path) >= 2
        and all((a[0] == b[0]) != (a[1] == b[1]) for a, b in pairwise(path))
        and all(0 < x < w and 0 < y < h for x, y in path),
        f"{key} path invalid",
    )
    ink = edge.get("color", default_color).lower()
    must(paths[0].get("stroke", "").lower() == ink, f"{key} visible stroke color changed")
    pattern = PATTERNS[edge.get("style", "solid")]
    must(paths[0].get("stroke-dasharray") == pattern, f"{key} changed line style")
    dash = list(map(int, pattern.split())) if pattern else None
    marks = [m for m in group if m.get("data-marker")]
    expected_marks = {s for s in ("start", "end") if edge[s] != "none"}
    must(
        len(marks) == len(expected_marks) and {m.get("data-marker") for m in marks} == expected_marks,
        f"{key} incorrect number or side of markers",
    )
    for side, port, prior in (("start", path[0], path[1]), ("end", path[-1], path[-2])):
        kind = edge[side]
        if regions is not None:
            role = "source" if side == "start" else "target"
            node = edge[role]
            must(
                on_port(port, prior, regions[node], 4 if kind == "bar" else 0),
                f"{key} {side} does not connect to {node}",
            )
            expected_port = edge.get("ports", {}).get(role)
            out = (
                ("N" if prior[1] < port[1] else "S")
                if prior[0] == port[0]
                else ("W" if prior[0] < port[0] else "E")
            )
            must(expected_port is None or expected_port == out, f"{key} uses the wrong {role} port")
        if kind == "none":
            continue
        shape = next(m for m in marks if m.get("data-marker") == side)
        must(
            shape.get("data-kind") == kind and shape.get("stroke", "").lower() == ink,
            f"{key} {side} changed marker type or color",
        )
        if shape.tag == NS + "polygon":
            must(shape.get("fill", "").lower() == ink, f"{key} {side} changed marker fill")
        for xy in marker_probes(shape, kind, port, prior):
            witnesses.append((xy, ink, f"{key} {side} {kind}"))
    samples = list(stroke_probes(path, dash))
    for xy in samples:
        witnesses.append((xy, ink, f"{key} stroke"))
    if dash and edge["end"] in {"bar", "open", "none"}:
        a, b = path[-2:]
        length = abs(a[0] - b[0]) + abs(a[1] - b[1])
        if length >= 12:
            # Verify ink along the approach to the terminal, beyond the marker's own paint.
            probe = tuple(y + 3 * (x - y) / length for x, y in zip(a, b))
            terminals.append((probe, ink, key))
    if "color" in edge and samples:
        name = f"edge {key}" if regions is not None else f"legend {key}"
        color_witnesses[name] = ink, samples
    return path, dash, ink


def inspect_rank_order(nodes, regions, flow):
    vertical = flow in ("TB", "BT")
    primary, cross = (1, 0) if vertical else (0, 1)
    direction = 1 if flow in ("TB", "LR") else -1

    def center(node, axis):
        extent = regions[node["id"]]
        return (extent[axis] + extent[axis + 2]) // 2

    ranked = [node for node in nodes if "rank" in node]
    for a, b in combinations(ranked, 2):
        delta = a["rank"] - b["rank"]
        physical = (center(a, primary) - center(b, primary)) * direction
        must(
            delta * physical > 0 if delta else physical == 0,
            f"Rank placement changed for {a['id']} and {b['id']}",
        )
        if not delta and "order" in a and "order" in b and a["order"] != b["order"]:
            must(
                (a["order"] - b["order"]) * (center(a, cross) - center(b, cross)) > 0,
                f"Same-rank order changed for {a['id']} and {b['id']}",
            )


def check_text_clearance(rows, regions, lines, leaders):
    """Check visible line boxes, including externally moved SVG labels."""

    def intersect(a, b):
        return min(a[2], b[2]) - max(a[0], b[0]) > 1 and min(a[3], b[3]) - max(a[1], b[1]) > 1

    for i, (r, _, owner) in enumerate(rows):
        is_node = owner.startswith("node ")
        if is_node:
            frame = regions[owner[5:]]
            must(
                frame[0] <= r[0] and frame[1] <= r[1] and frame[2] >= r[2] and frame[3] >= r[3],
                f"Clipped text in {owner}",
            )
        else:
            must(not any(intersect(r, b) for b in regions.values()), f"{owner} text overlaps a node")
            for key, path, _, _ in lines:
                must(
                    not any(hit(a, b, r) for a, b in pairwise(path)), f"{owner} text covers stroke {key}"
                )
            must(not any(hit(a, b, r) for a, b in leaders), f"{owner} text covers a leader line")
        for other, _, label in rows[:i]:
            must(not intersect(r, other), f"Text collision between {owner} and {label}")


def inspect(graph, svg, raster=None, artwork=None):
    artwork = artwork or {}
    root = ET.parse(svg).getroot()
    must(root.tag == NS + "svg", "Expected SVG proof")
    w, h = (int(root.attrib[key]) for key in ("width", "height"))
    layout = graph["layout"]
    expect = layout["orientation"]
    actual = "portrait" if h > w else "landscape" if w > h else "square"
    must(
        actual == expect and (w, h) == (layout.get("width", w), layout.get("height", h)),
        "Wrong canvas orientation or dimensions",
    )
    witnesses, texts, lines, leaders, terminals = [], [], [], [], []
    color_witnesses = {}
    if layout.get("title"):
        must(visible_text(root, layout["title"]), "Visible title changed")
        texts.extend(text_regions(root, (w, h), "title"))
    node_groups = groups(root, "data-node", [n["id"] for n in graph["nodes"]])
    regions = {}
    for n in graph["nodes"]:
        group = node_groups[n["id"]]
        key = n["id"]
        picture = group.find(NS + "image")
        if key in artwork:
            crop = artwork[key]
            must(
                picture is not None
                and picture.get("data-source-pixels") == crop.sha256
                and picture.get("{http://www.w3.org/1999/xlink}href") == crop.uri,
                f"Cropped node {key} does not match the original pixels",
            )
            must(
                group.findtext(NS + "title") == n["label"], f"Cropped node {key} label inventory changed"
            )
        else:
            must(picture is None, f"Provide the source crop evidence for node {key}")
            must(visible_text(group, n["label"]), f"Node {key} visible text changed")
            texts.extend(text_regions(group, (w, h), f"node {key}"))
        rect = group.find(NS + "rect")
        l, t, r, b = box(rect)
        must(0 < l < r < w and 0 < t < b < h, f"Node {n['id']} extends outside canvas")
        regions[key] = (l, t, r, b)
        if key in artwork:
            display = tuple(int(picture.get(name)) for name in ("x", "y", "width", "height"))
            must(
                display == (l, t, r - l, b - t) and display[2:] == artwork[key].size,
                f"Cropped node {key} moved outside its box or was rescaled",
            )
        else:
            witnesses.append(((l + 13, (t + b) / 2), rect.attrib["fill"], f"box {key}"))
    for a, b in combinations(regions.values(), 2):
        must(
            max(a[0], b[0]) >= min(a[2], b[2]) or max(a[1], b[1]) >= min(a[3], b[3]), "Node boxes overlap"
        )
    inspect_rank_order(graph["nodes"], regions, layout["flow"])

    edges = groups(root, "data-edge", [edge["id"] for edge in graph["edges"]])
    label_groups = groups(
        root, "data-edge-label", [edge["id"] for edge in graph["edges"] if edge.get("label")]
    )
    default_color = graph.get("style", {}).get("edge", "#2b4357")
    for edge in graph["edges"]:
        key = edge["id"]
        group = edges[key]
        source, target = edge["source"], edge["target"]
        must(
            group.get("data-source") == source and group.get("data-target") == target,
            f"{key} changed endpoint IDs",
        )
        path, dash, ink = inspect_stroke(
            group, edge, default_color, (w, h), witnesses, color_witnesses, terminals, regions
        )
        lines.append((key, path, dash, ink))
        must(
            not any(hit(a, b, region) for a, b in pairwise(path) for region in regions.values()),
            f"{key} runs through a node",
        )
        if key in label_groups:
            label = label_groups[key]
            must(visible_text(label, edge["label"]), f"{key} visible edge label changed")
            texts.extend(text_regions(label, (w, h), f"edge {key}"))
            leaders.extend(
                segment
                for leader in label.findall(NS + "polyline")
                for segment in pairwise(points(leader))
            )
    crossings = 0
    for (first, a, _, _), (second, b, _, _) in combinations(lines, 2):
        intersections = [conflict(*one, *two) for one in pairwise(a) for two in pairwise(b)]
        must(2 not in intersections, f"{first} and {second} share overlapping strokes")
        crossings += intersections.count(1)
    legend = graph.get("legend", [])
    legend_groups = groups(root, "data-legend", [entry["id"] for entry in legend])
    graph_y = [y for region in regions.values() for y in (region[1], region[3])]
    graph_y.extend(y for _, path, _, _ in lines for _, y in path)
    for entry in legend:
        key = entry["id"]
        group = legend_groups[key]
        must(visible_text(group, entry["label"]), f"{key} visible legend text changed")
        legend_text = list(text_regions(group, (w, h), f"legend {key}"))
        texts.extend(legend_text)
        path, dash, ink = inspect_stroke(
            group, entry, default_color, (w, h), witnesses, color_witnesses, terminals
        )
        legend_y = [y for _, y in path]
        legend_y.extend(y for area, _, _ in legend_text for y in (area[1], area[3]))
        correct_side = (
            max(legend_y) < min(graph_y)
            if layout.get("legend_position") == "top"
            else min(legend_y) > max(graph_y)
        )
        must(correct_side, f"Legend {key} overlaps the graph or is on the wrong side")
        lines.append((f"legend {key}", path, dash, ink))
    check_text_clearance(texts, regions, lines, leaders)
    gaps, exact_colors, continuous = [], 0, 0
    if raster:
        segments = [(i, segment) for i, (_, path, _, _) in enumerate(lines) for segment in pairwise(path)]
        segments += [(-1, segment) for segment in leaders]
        for i, (key, path, dash, ink) in enumerate(lines):
            if dash:
                for loc, own in stroke_gaps(path, dash):
                    if not any(near_segment(loc, seg) for j, seg in segments if (i, own) != (j, seg)):
                        gaps.append((loc, ink, key))
        exact_colors, continuous = verify_raster(
            raster, (w, h), witnesses, gaps, texts, color_witnesses, terminals, lines
        )
    if raster and artwork:
        image = read_pixels(raster)
        for key, crop in artwork.items():
            coords = tuple(map(int, regions[key]))
            must(crop_rgb(image, coords) == crop.rgb, f"Delivered raster changed source pixels for {key}")
    return {
        "canvas": [w, h],
        "nodes": len(regions),
        "edges": len(edges),
        "solid_center_pixels": continuous,
        "text_boxes_checked": len(texts),
        "source_artwork_nodes": len(artwork),
        "source_artwork_pixels_rechecked": (
            sum(crop.size[0] * crop.size[1] for crop in artwork.values()) if raster else 0
        ),
        "edge_labels": len(label_groups),
        "legend_entries": len(legend),
        "edge_crossings": crossings,
        "raster_pixels_checked": len(witnesses) if raster else 0,
        "raster_gap_checks": len(gaps),
        "raster_text_rows": len(texts) if raster else 0,
        "raster_exact_stroke_colors": exact_colors,
        "raster_terminal_checks": len(terminals) if raster else 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path)
    parser.add_argument("--svg", type=Path)
    parser.add_argument("--raster", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--node-crops", type=Path)
    parser.add_argument("--protected-source", type=Path)
    parser.add_argument("--editable-mask", type=Path)
    args = parser.parse_args()
    try:
        report = {}
        if args.graph or args.svg:
            must(args.graph and args.svg, "Provide both the authoritative graph and SVG proof")
            graph = json.loads(args.graph.read_text(encoding="utf-8-sig"))
            artwork = read_crops(args.source, args.node_crops, graph)
            report.update(inspect(graph, args.svg, args.raster, artwork))
        if args.protected_source or args.editable_mask:
            must(
                args.protected_source and args.editable_mask and args.raster,
                "Provide the source, aligned editable mask and revised image",
            )
            report["scope"] = inspect_scope(args.protected_source, args.raster, args.editable_mask)
        must(report, "Choose geometry or protected-area verification")
        print(json.dumps(report, ensure_ascii=False))
    except (ValueError, KeyError, AttributeError, OSError, ET.ParseError, zlib.error) as exc:
        parser.exit(1, f"Figure check failed: {exc}\n")


if __name__ == "__main__":
    main()
