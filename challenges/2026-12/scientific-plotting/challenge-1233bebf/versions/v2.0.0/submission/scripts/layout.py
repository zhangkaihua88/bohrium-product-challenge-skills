"""Place nodes in ranks and route relation strokes through clear channels."""

from collections import defaultdict
from dataclasses import dataclass
from itertools import pairwise
from statistics import median


@dataclass(frozen=True)
class Box:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def center(self):
        return ((self.left + self.right) // 2, (self.top + self.bottom) // 2)

    def pad(self, n):
        return Box(self.left - n, self.top - n, self.right + n, self.bottom + n)

    def overlaps(self, other):
        return max(self.left, other.left) < min(self.right, other.right) and max(
            self.top, other.top
        ) < min(self.bottom, other.bottom)

    def contains(self, point):
        x, y = point
        return self.left <= x <= self.right and self.top <= y <= self.bottom

    def hits(self, a, b):
        if a[0] == b[0]:
            lo, hi = sorted((a[1], b[1]))
            return self.left < a[0] < self.right and lo < self.bottom and hi > self.top
        lo, hi = sorted((a[0], b[0]))
        return self.top < a[1] < self.bottom and lo < self.right and hi > self.left


DIRECTIONS = {"N": (0, -1), "S": (0, 1), "W": (-1, 0), "E": (1, 0)}


def distance(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def ordered_layers(nodes, edges, draft, vertical, locked_order=()):
    ids = [node["id"] for node in nodes]
    index = {key: n for n, key in enumerate(ids)}
    incoming, outgoing = defaultdict(set), defaultdict(set)
    adjacent = defaultdict(set)
    for edge in edges:
        src, dst = edge["source"], edge["target"]
        if src == dst:
            continue
        adjacent[src].add(dst)
        adjacent[dst].add(src)
        if (edge["start"] == "none") != (edge["end"] == "none") and not edge.get("feedback"):
            tail, head = (src, dst) if edge["start"] == "none" else (dst, src)
            outgoing[tail].add(head)
            incoming[head].add(tail)

    left = set(ids)
    ranks = {node["id"]: node["rank"] for node in nodes if "rank" in node}
    auto_rank = {}
    while left:
        # A cycle only affects placement. The display still uses the input endpoints.
        node = min(
            left, key=lambda key: (len(incoming[key] & left), -len(outgoing[key] & left), index[key])
        )
        auto_rank[node] = max((auto_rank[k] + 1 for k in incoming[node] if k in auto_rank), default=0)
        auto_rank[node] = ranks.get(node, auto_rank[node])
        left.remove(node)
    if not outgoing and not ranks and len(ids) > 3:
        span = max(2, round(len(ids) ** 0.5))
        auto_rank = {key: number // span for number, key in enumerate(ids)}

    rows = defaultdict(list)
    for key in ids:
        rows[auto_rank[key]].append(key)
    explicit = {node["id"]: node["order"] for node in nodes if "order" in node}
    explicit.update({key: i for i, key in enumerate(locked_order)})
    anchors = draft.get("anchors", {})
    hint = {k: anchors[k][0 if vertical else 1] for k in ids if k in anchors}
    layers = [rows[rank] for rank in sorted(rows)]
    for row in layers:
        if any(key in explicit for key in row):
            row.sort(key=lambda key: (explicit.get(key, index[key]), index[key]))
        elif all(key in hint for key in row):
            row.sort(key=lambda key: (hint[key], index[key]))
    for sweep in (layers, list(reversed(layers)), layers):
        order = {key: (j + 0.5) / len(row) for row in layers for j, key in enumerate(row)}
        for row in sweep:
            if any(key in explicit for key in row) or all(key in hint for key in row):
                continue
            row.sort(
                key=lambda key: (median([order[k] for k in adjacent[key]] or [order[key]]), order[key])
            )
            for j, key in enumerate(row):
                order[key] = (j + 0.5) / len(row)
    return layers


def distribute(sizes, start, end, preferred_gap, minimum_gap, center=None):
    remaining = end - start - sum(sizes)
    gaps = len(sizes) - 1
    if remaining < gaps * minimum_gap:
        raise ValueError("Canvas too small for complete labels and node spacing")
    gap = min(preferred_gap, remaining // gaps) if gaps else 0
    total = sum(sizes) + gap * gaps
    center = (start + end) / 2 if center is None else center
    if not gaps:
        return [min(end - (total - total // 2), max(start + total // 2, round(center)))]
    cursor = round(max(start, min(end - total, center - total / 2)))
    centers = []
    for size in sizes:
        centers.append(cursor + size // 2)
        cursor += size + gap
    return centers


def layer_orders(nodes, edges, draft, flow):
    vertical = flow in ("TB", "BT")
    layers = ordered_layers(nodes, edges, draft, vertical)
    yield layers
    fixed = {n["id"] for n in nodes if "order" in n} | draft.get("anchors", {}).keys()
    if len(edges) <= 24:
        unlocked = [i for i, row in enumerate(layers) if len(row) > 1 and fixed.isdisjoint(row)]
        for i in reversed(unlocked[-4:]):
            reverse = list(reversed(layers[i]))
            flipped = [*layers[:i], reverse, *layers[i + 1 :]]
            adjusted = ordered_layers(nodes, edges, draft, vertical, locked_order=reverse)
            yield adjusted
            if flipped != adjusted:
                yield flipped


def place(nodes, edges, draft, dims, region, flow, layers=None):
    vertical = flow in ("TB", "BT")
    if layers is None:
        layers = ordered_layers(nodes, edges, draft, vertical)
    u, v = (1, 0) if vertical else (0, 1)
    low, high = (region.left, region.top), (region.right, region.bottom)
    widths = [max(dims[node][u] for node in row) for row in layers]
    side = draft.get("feedback_side")
    cross_margin = 30 if any(edge.get("feedback") for edge in edges) else 0
    major = distribute(
        widths, low[u], high[u], max(68, (high[u] - low[u]) // max(2, len(widths)) - 55), 37
    )
    if flow in ("BT", "RL"):
        major = [low[u] + high[u] - value for value in major]
    boxes = {}
    cross_center = (low[v] + high[v]) / 2
    ratio = draft.get("cross_center")
    hints = draft.get("anchors", {})
    known_cross = [p[v] for p in hints.values()]
    reference_cross = median(known_cross) if known_cross else None
    if ratio is not None:
        width = high[v] - low[v]
        cross_center = low[v] + min(0.60, max(0.40, ratio)) * width
    elif vertical and side == "E":
        cross_center -= cross_margin
    elif vertical and side == "W":
        cross_center += cross_margin
    for position, layer in zip(major, layers, strict=True):
        row_center = cross_center
        if reference_cross is not None and all(key in hints for key in layer):
            offset = median(hints[key][v] for key in layer) - reference_cross
            if abs(offset) >= 0.08:
                row_center += (high[v] - low[v]) * min(0.18, max(-0.18, offset))
        values = distribute([dims[node][v] for node in layer], low[v], high[v], 92, 35, row_center)
        if reference_cross is not None and len(layer) > 1 and all(key in hints for key in layer):
            lane = min(range(len(layer)), key=lambda i: abs(hints[layer[i]][v] - reference_cross))
            if abs(hints[layer[lane]][v] - reference_cross) <= 0.04:
                span_left = values[0] - dims[layer[0]][v] // 2
                span_right = values[-1] - dims[layer[-1]][v] // 2 + dims[layer[-1]][v]
                shift = round(
                    max(low[v] - span_left, min(high[v] - span_right, cross_center - values[lane]))
                )
                values = [value + shift for value in values]
        for cross, key in zip(values, layer, strict=True):
            x, y = (cross, position) if vertical else (position, cross)
            w, h = dims[key]
            boxes[key] = Box(x - w // 2, y - h // 2, x - w // 2 + w, y - h // 2 + h)
    return boxes


def trim(points):
    path = []
    for point in points:
        if path and path[-1] == point:
            continue
        if len(path) >= 2:
            for axis in (0, 1):
                if path[-2][axis] == path[-1][axis] == point[axis] and min(
                    path[-2][1 - axis], point[1 - axis]
                ) <= path[-1][1 - axis] <= max(path[-2][1 - axis], point[1 - axis]):
                    path.pop()
                    break
        path.append(point)
    return tuple(path)


def conflict(a, b, c, d):
    """Distinguish intersections (1) from shared segments (2)."""
    vertical = a[0] == b[0]
    if vertical == (c[0] == d[0]):
        along = 1 if vertical else 0
        if a[1 - along] != c[1 - along]:
            return 0
        lo = max(min(a[along], b[along]), min(c[along], d[along]))
        hi = min(max(a[along], b[along]), max(c[along], d[along]))
        return 2 if lo < hi else int(lo == hi)
    if not vertical:
        a, b, c, d = c, d, a, b
    return int(min(c[0], d[0]) <= a[0] <= max(c[0], d[0]) and min(a[1], b[1]) <= c[1] <= max(a[1], b[1]))


def port(box, side, used, gap, reserved=None):
    x, y = box.center
    dx, dy = DIRECTIONS[side]
    along = 1 if dx else 0
    span = (box.bottom - box.top) if dx else (box.right - box.left)
    collar = min(span // 3, span // 2 - 8)
    centers = [reserved] if reserved is not None else []
    centers.append(0)
    for step in (26, 18, 16):
        for delta in range(step, collar + 1, step):
            centers.extend((-delta, delta))
    offset = next((k for k in centers if all(abs(k - p) >= 16 for p in used)), None)
    if offset is None:
        return None
    point = [
        box.right + gap if dx > 0 else box.left - gap if dx < 0 else x,
        box.bottom + gap if dy > 0 else box.top - gap if dy < 0 else y,
    ]
    point[along] += offset
    return tuple(point), (point[0] + 18 * dx, point[1] + 18 * dy), offset


def channels(a, b, obstacles, border, loop, preferred=None):
    ax, ay = a
    bx, by = b
    if not loop:
        if preferred is not None:
            axis, fraction = preferred
            mid = round(a[axis] + (b[axis] - a[axis]) * fraction)
            if axis == 1:
                yield (a, (ax, mid), (bx, mid), b)
            else:
                yield (a, (mid, ay), (mid, by), b)
        yield (a, (ax, by), b)
        yield (a, (bx, ay), b)
    midx, midy = (ax + bx) // 2, (ay + by) // 2
    outer = [min(o.left for o in obstacles) - 22, max(o.right for o in obstacles) + 22]
    upper = [min(o.top for o in obstacles) - 22, max(o.bottom for o in obstacles) + 22]
    xs = {midx, ax - 20, ax + 20, bx - 20, bx + 20, border.left, border.right, *outer}
    ys = {midy, ay - 20, ay + 20, by - 20, by + 20, border.top, border.bottom, *upper}
    for box in obstacles:
        xs.update((box.left - 5, box.right + 5))
        ys.update((box.top - 5, box.bottom + 5))
    xs = sorted((x for x in xs if border.left <= x <= border.right), key=lambda x: (abs(x - midx), x))
    ys = sorted((y for y in ys if border.top <= y <= border.bottom), key=lambda y: (abs(y - midy), y))
    for x in xs:
        yield (a, (x, ay), (x, by), b)
    for y in ys:
        yield (a, (ax, y), (bx, y), b)
    # Two changes of channel allow a route around a row or a column of obstacles.
    outer_x = [x for x in xs if x in outer or x in (border.left, border.right)]
    outer_y = [y for y in ys if y in upper or y in (border.top, border.bottom)]
    for x in outer_x + xs[:3]:
        for y in outer_y + ys[:3]:
            yield (a, (ax, y), (x, y), (x, by), b)
            yield (a, (x, ay), (x, y), (bx, y), b)


def plan_ports(edges, boxes, preferred):
    """Reserve ports before tracing any lines. Neighbours determine spatial order,
    even when a relation was encoded with a start arrow or listed last."""
    bundles = defaultdict(list)
    for seq, e in enumerate(edges):
        a, b = e["source"], e["target"]
        if a == b or e.get("feedback"):
            continue
        for role, node, other, side in zip(
            ("source", "target"), (a, b), (b, a), preferred(a, b, False, False)
        ):
            side = e.get("ports", {}).get(role, side)
            axis = 0 if side in "NS" else 1
            bundles[node, side].append((boxes[other].center[axis], seq, e["id"], role))
    reserve = {}
    for (node, side), links in bundles.items():
        count = len(links)
        if count == 1:
            continue
        box = boxes[node]
        span = box.right - box.left if side in "NS" else box.bottom - box.top
        reach = min(span // 2 - 17, max(40, (count - 1) * 34))
        if 2 * reach < 16 * (count - 1):
            continue
        for i, (_, _, key, role) in enumerate(sorted(links)):
            # Centered, distinct terminals. A wider branch turns closer to the shared
            # node, so its bend passes behind the shorter, inner branch.
            pos = 2 * i / (count - 1) - 1
            fraction = 0.5 if count <= 3 else 0.73 - 0.39 * abs(pos)
            reserve[key, role, side] = (round(reach * pos), fraction)
    return reserve


def route(edges, boxes, border, flow, draft, order="default"):
    blocks = [box.pad(10) for box in boxes.values()]
    occupied = defaultdict(set)
    drawn = []
    result = {}
    reverse_side = draft.get("feedback_side") or ("E" if flow in ("TB", "BT") else "S")

    def preferred(src, dst, is_feedback, loop):
        if loop or is_feedback:
            return reverse_side, reverse_side
        sx, sy = boxes[src].center
        tx, ty = boxes[dst].center
        if flow in ("LR", "RL") and abs(sx - tx) > 38:
            return ("E", "W") if tx > sx else ("W", "E")
        if flow in ("TB", "BT") and abs(sy - ty) > 38:
            return ("S", "N") if ty > sy else ("N", "S")
        if abs(sx - tx) > abs(sy - ty):
            return ("E", "W") if tx > sx else ("W", "E")
        return ("S", "N") if ty > sy else ("N", "S")

    def priority(edge):
        src, dst = edge["source"], edge["target"]
        return (
            edge.get("feedback", False),
            src == dst,
            edge["end"] == "none" or edge["start"] != "none",
            distance(boxes[src].center, boxes[dst].center),
        )

    def ordering(edge):
        is_feedback, loop, symmetric, length = priority(edge)
        if order == "feedback-first":
            return not is_feedback, loop, symmetric, -length
        if order == "long-first":
            return -length, loop, symmetric
        return is_feedback, loop, symmetric, length

    reserved = plan_ports(edges, boxes, preferred)
    for edge in sorted(edges, key=ordering):
        src, dst = edge["source"], edge["target"]
        loop = src == dst
        src_hint, dst_hint = preferred(src, dst, edge.get("feedback", False), loop)
        ports = edge.get("ports", {})
        source_sides = (
            (ports["source"],)
            if "source" in ports
            else (src_hint, *(side for side in DIRECTIONS if side != src_hint))
        )
        target_sides = (
            (ports["target"],)
            if "target" in ports
            else (dst_hint, *(side for side in DIRECTIONS if side != dst_hint))
        )
        best = None
        for s in source_sides:
            su = occupied[src, s]
            r1, f1 = reserved.get((edge["id"], "source", s), (None, None))
            start = port(boxes[src], s, su, 4 if edge["start"] == "bar" else 0, r1)
            if start is None:
                continue
            a, a_out, a_id = start
            for t in target_sides:
                tu = occupied[dst, t] | ({a_id} if loop and t == s else set())
                r2, f2 = reserved.get((edge["id"], "target", t), (None, None))
                end = port(boxes[dst], t, tu, 4 if edge["end"] == "bar" else 0, r2)
                if end is None:
                    continue
                b, b_out, b_id = end
                if not (border.contains(a_out) and border.contains(b_out)):
                    continue
                if any(box.hits(a, a_out) for key, box in boxes.items() if key != src):
                    continue
                if any(box.hits(b, b_out) for key, box in boxes.items() if key != dst):
                    continue
                bias = (int(s != src_hint) + int(t != dst_hint)) * 48
                if (s != src_hint or t != dst_hint) and not (loop or edge.get("feedback")):
                    if (edge["id"], "source", src_hint) in reserved or (
                        edge["id"],
                        "target",
                        dst_hint,
                    ) in reserved:
                        bias += 240
                if loop and s != t:
                    bias += 12
                if best and best[0][0] == 0 and best[0][1] <= distance(a, b) + bias:
                    continue
                preferred_lane = None
                if s + t in ("NS", "SN", "EW", "WE") and not loop and not edge.get("feedback"):
                    fractions = ([f1] if f1 is not None else []) + ([1 - f2] if f2 is not None else [])
                    preferred_lane = (
                        int(s in "NS"),
                        sum(fractions) / len(fractions) if fractions else 0.5,
                    )
                for middle in channels(a_out, b_out, blocks, border, loop, preferred_lane):
                    inner = trim(middle)
                    if len(inner) < 2 or any(
                        block.hits(i, j) for i, j in pairwise(inner) for block in blocks
                    ):
                        continue
                    points = trim((a, *inner, b))
                    spans = list(pairwise(points))
                    if any(
                        conflict(i, j, k, l) for n, (i, j) in enumerate(spans) for k, l in spans[n + 2 :]
                    ):
                        continue
                    if any(
                        distance(i, j) + distance(j, k) != distance(i, k)
                        for i, j, k in zip(points, points[1:], points[2:])
                        if i[0] == j[0] == k[0] or i[1] == j[1] == k[1]
                    ):
                        continue
                    score = sum(distance(i, j) for i, j in spans) + 27 * (len(points) - 2) + bias
                    if best and best[0][0] == 0 and score >= best[0][1]:
                        continue
                    level = [conflict(i, j, k, l) for i, j in spans for k, l in drawn]
                    if 2 in level:
                        continue
                    score = level.count(1), score
                    if best is None or score < best[0]:
                        best = (score, points, s, t, a_id, b_id)
        if best is None:
            raise ValueError(f"No clear stroke for {edge['id']}; give its nodes more room")
        (crossing, _), points, s, t, a_id, b_id = best
        occupied[src, s].add(a_id)
        occupied[dst, t].add(b_id)
        result[edge["id"]] = (points, crossing)
        drawn.extend(pairwise(points))
    return result


def label_boxes(edges, routes, boxes, border, size):
    result, leaders, by_edge = {}, {}, {}
    blocks = [node.pad(7) for node in boxes.values()]
    wires = [(key, a, b) for key, (path, _) in routes.items() for a, b in pairwise(path)]
    fan = defaultdict(int)
    for e in edges:
        line = routes[e["id"]][0]
        for node, marker, pt, adj in (
            (e["source"], e["start"], line[0], line[1]),
            (e["target"], e["end"], line[-1], line[-2]),
        ):
            if marker == "none":
                continue
            fan[node] += 1
            dx, dy = (adj[0] - pt[0]), (adj[1] - pt[1])
            scale = min(16 / (abs(dx) + abs(dy)), 1)
            x, y = round(pt[0] + scale * dx), round(pt[1] + scale * dy)
            blocks.append(Box(min(pt[0], x), min(pt[1], y), max(pt[0], x), max(pt[1], y)).pad(9))
    for edge in edges:
        key = edge["id"]
        if key not in size:
            continue
        w, h = size[key]
        options = []
        path, _ = routes[key]
        for a, b in sorted(pairwise(path), key=lambda ab: -distance(*ab)):
            vertical = a[0] == b[0]
            for frac in (0.5, 0.42, 0.58, 0.33, 0.67, 0.23, 0.77, 0.14, 0.86):
                x, y = [round(i + (j - i) * frac) for i, j in zip(a, b)]
                for gap in (5, 8, 12, 16, 22, 30, 42, 55, 75, 100):
                    locations = ((x + gap, y - h // 2), (x - gap - w, y - h // 2))
                    if not vertical:
                        locations = ((x - w // 2, y - gap - h), (x - w // 2, y + gap))
                    for px, py in locations:
                        box = Box(px, py, px + w, py + h)
                        if not (
                            border.contains((box.left, box.top))
                            and border.contains((box.right, box.bottom))
                        ):
                            continue
                        if any(box.pad(2).overlaps(block) for block in blocks):
                            continue
                        if any(box.pad(2).hits(c, d) for _, c, d in wires):
                            continue
                        attach = (
                            ((box.left if px > x else box.right), y)
                            if vertical
                            else (x, (box.top if py > y else box.bottom))
                        )
                        start = (x, y)
                        if any(block.hits(start, attach) for block in blocks):
                            continue
                        if any(
                            conflict(start, attach, c, d)
                            for owner, c, d in wires
                            if owner != key or (c, d) != (a, b)
                        ):
                            continue
                        leader = None
                        if gap > 16:
                            end = (
                                ((box.left - 3 if px > x else box.right + 3), y)
                                if vertical
                                else (x, (box.top - 3 if py > y else box.bottom + 3))
                            )
                            leader = (start, end)
                        score = 2 * gap + 18 * abs(0.5 - frac) - min(160, distance(a, b)) / 8
                        if any(box.pad(15).hits(c, d) for owner, c, d in wires if owner != key):
                            score += 42
                        for role, mark, corner in (
                            ("target", "end", path[0]),
                            ("source", "start", path[-1]),
                        ):
                            if fan[edge[role]] > 1 and edge[mark] != "none" and corner not in (a, b):
                                score += 27
                        options.append((score, box, leader))
        by_edge[key] = sorted(options, key=lambda option: option[0])

    placed = []
    for key, options in sorted(by_edge.items(), key=lambda entry: len(entry[1])):
        options = [
            option
            for option in options
            if not any(option[1].pad(5).overlaps(box) for box in placed)
            and not any(option[1].pad(3).hits(*line) for line in leaders.values())
            and (
                option[2] is None
                or (
                    not any(box.pad(3).hits(*option[2]) for box in placed)
                    and not any(conflict(*option[2], *line) for line in leaders.values())
                )
            )
        ]
        if not options:
            raise ValueError(f"No legible label position for {key}; expand its layout spacing")
        _, result[key], leader = options[0]
        placed.append(result[key])
        if leader:
            leaders[key] = leader
    return result, leaders
