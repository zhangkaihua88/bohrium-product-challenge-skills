"""Transcribe common structured case formats to the shared graph representation."""

from collections import Counter
import hashlib
import json
from pathlib import PurePosixPath

from render import read_json, validate_graph


FLOWS = {
    "tb": "TB", "td": "TB", "top-to-bottom": "TB", "从上到下": "TB",
    "bt": "BT", "bottom-to-top": "BT", "从下到上": "BT",
    "lr": "LR", "left-to-right": "LR", "从左到右": "LR",
    "rl": "RL", "right-to-left": "RL", "从右到左": "RL",
}
ORIENTATIONS = {
    "portrait": "portrait", "vertical": "portrait", "竖版": "portrait", "纵向": "portrait",
    "landscape": "landscape", "horizontal": "landscape", "横版": "landscape", "横向": "landscape",
    "square": "square", "方图": "square",
}
SYMBOLS = {
    "→": ("none", "arrow", "solid"), "->": ("none", "arrow", "solid"),
    "←": ("arrow", "none", "solid"), "<-": ("arrow", "none", "solid"),
    "↔": ("arrow", "arrow", "solid"), "<->": ("arrow", "arrow", "solid"),
    "—": ("none", "none", "solid"), "⇢": ("none", "arrow", "dashed"),
    "⊣": ("none", "bar", "solid"), "⊢": ("bar", "none", "solid"),
    "open end": ("none", "open", "solid"), "bidirectional": ("arrow", "arrow", "solid"),
    "undirected": ("none", "none", "solid"), "reverse": ("arrow", "none", "solid"),
    "forward": ("none", "arrow", "solid"), "双向": ("arrow", "arrow", "solid"),
    "无向": ("none", "none", "solid"),
}


def first(row, *keys, default=None):
    return next((row[key] for key in keys if row.get(key) is not None), default)


def copy_fields(row, keys):
    return {key: row[key] for key in keys if key in row}


def load_case(path, relations=None, orientation=None):
    """Load the case envelope and its separate, authoritative relation table."""
    case = read_json(path)
    if not isinstance(case, dict):
        raise ValueError("case.json must contain an object")
    root = path.resolve().parent
    declared = first(case, "relations_file", "relation_file")
    if declared is None and isinstance(case.get("relations"), str):
        declared = case["relations"]
    entries = []
    for item in case.get("input_files", []):
        entry = {"path": item} if isinstance(item, str) else item
        name = entry.get("path") if isinstance(entry, dict) else None
        if isinstance(name, str) and (name == declared or PurePosixPath(name).name == "relations.json"):
            entries.append(entry)
    matches = [entry for entry in entries if entry["path"] == declared] if declared else entries
    if len(matches) > 1:
        raise ValueError("Multiple authoritative relation tables are declared. Specify the source in case.json")
    entry = matches[0] if matches else {}
    declared = declared or entry.get("path")
    if relations is None and declared:
        relative = PurePosixPath(declared.removeprefix("/input/"))
        if (not relative.parts or relative.is_absolute() or ".." in relative.parts
                or "\\" in declared or ":" in declared):
            raise ValueError(f"Invalid case input path: {declared!r}")
        relations = root.joinpath(*relative.parts).resolve()
        if not relations.is_relative_to(root):
            raise ValueError(f"Relation table resolves outside the case input: {declared}")
    if relations is None and (root / "relations.json").is_file() and not any(
            field in case for field in ("correct_relations", "authoritative_edges", "relations", "edges", "graph")):
        relations = root / "relations.json"
    if relations is not None:
        if not relations.is_file():
            raise ValueError(f"Authoritative relation table is missing: {declared or relations.name}")
        content = relations.read_bytes()
        digest = entry.get("sha256")
        if digest and hashlib.sha256(content).hexdigest() != digest.lower():
            raise ValueError(f"Relation table differs from the declared SHA-256: {relations.name}")
        data = json.loads(content)
        if isinstance(data, list):
            data = {"relations": data}
        if not isinstance(data, dict):
            raise ValueError("The authoritative relation table needs JSON nodes and edges")
        for field in ("nodes", "entities", "vertices", "objects", "graph", "correct_relations",
                      "authoritative_edges", "relations", "edges", "links", "arrows", "connections"):
            if field in data:
                if field in case and not isinstance(case[field], str) and case[field] != data[field]:
                    raise ValueError(f"Conflicting {field} in the case and authoritative relation table")
                case[field] = data[field]
        for key in ("target_layout", "layout_change", "canvas", "layout", "orientation", "style",
                    "legend", "original_legend"):
            if key in data:
                case.setdefault(key, data[key])
    if orientation:
        base = case.get("graph", {})
        layout = requested_layout(case, base) or {}
        known = first(layout, "orientation", "aspect", "kind")
        if known and ORIENTATIONS.get(str(known).strip().lower()) != orientation:
            raise ValueError(f"The requested orientation conflicts with case orientation {known!r}")
        case["target_layout"] = layout | {"orientation": orientation}
    return case


def requested_layout(case, base):
    request = first(case, "target_layout", "layout_change", "canvas", "layout", default=base.get("layout"))
    if isinstance(request, str):
        return {"orientation": request}
    if request is None and case.get("orientation") is not None:
        return {"orientation": case["orientation"]}
    return request


def layout_for(case, base):
    request = requested_layout(case, base)
    if not isinstance(request, dict):
        raise ValueError("Read the target layout and supply its structured orientation and flow")
    width, height = request.get("width"), request.get("height")
    if width is None and height is None and "size" in request:
        width, height = request["size"]
    orientation = first(request, "orientation", "aspect", "kind")
    flow = first(request, "flow", "main_direction", "direction")
    if orientation is None and isinstance(width, int) and isinstance(height, int):
        orientation = "portrait" if height > width else "landscape" if width > height else "square"
    orientation = ORIENTATIONS.get(str(orientation).strip().lower())
    if not orientation:
        raise ValueError("Unknown target orientation. Supply the case-defined layout in --graph")
    flow = ("LR" if orientation == "landscape" else "TB") if flow is None else FLOWS.get(
        str(flow).strip().lower().replace(" ", "-")
    )
    if not flow:
        raise ValueError("Unknown main flow. Supply the case-defined layout in --graph")
    result = {"orientation": orientation, "flow": flow}
    if width is not None or height is not None:
        result.update(width=width, height=height)
    return result | copy_fields(request, ("dpi", "title", "legend_position"))


def stroke_spec(row, key, infer_directed):
    token = first(row, "mark", "symbol", "arrowhead")
    if token is None and isinstance(row.get("type"), str):
        token = {"activation": "→", "inhibition": "⊣", "bidirectional": "↔",
                 "undirected": "—"}.get(row["type"].strip().lower())
    direction = row.get("direction")
    symbolic = SYMBOLS.get(str(token).lower()) if token is not None else SYMBOLS.get(str(direction).lower())
    if token is not None and symbolic is None:
        raise ValueError(f"Unrecognized arrow symbol {token!r} on {key}")
    if "start" in row or "end" in row:
        if "start" not in row or "end" not in row:
            raise ValueError(f"Specify both endpoint markers on {key}")
        if symbolic and (row["start"], row["end"]) != symbolic[:2]:
            raise ValueError(f"Conflicting endpoint markers on {key}")
        start, end = row["start"], row["end"]
    elif symbolic is not None:
        start, end, _ = symbolic
    elif infer_directed:
        # Source and target explicitly denote the directed endpoints in this input shape.
        if isinstance(direction, str) and any(ch in direction for ch in "→←↔"):
            raise ValueError(f"Review the compound direction on {key}: {direction}")
        if direction is not None and not isinstance(direction, str):
            raise ValueError(f"Review the direction on {key}: {direction!r}")
        start, end = "none", "arrow"
    else:
        raise ValueError(f"Specify the endpoint markers for {key}")
    style = "dashed" if row.get("dashed") is True else symbolic[2] if symbolic else "solid"
    return {"start": start, "end": end, "style": row.get("style", style)}


def normalize(case):
    if not isinstance(case, dict):
        raise ValueError("case.json must contain an object")
    base = case.get("graph", {})
    node_fields = ("nodes", "entities", "vertices", "objects")
    edge_fields = ("correct_relations", "authoritative_edges", "relations", "edges", "links", "arrows", "connections")
    nodes = first(case, *node_fields, default=first(base, *node_fields))
    edges = first(case, *edge_fields, default=first(base, *edge_fields))
    if isinstance(nodes, dict):
        nodes = [dict(value, id=key) if isinstance(value, dict) else {"id": key, "label": value}
                 for key, value in nodes.items()]
    if not isinstance(nodes, list) or not isinstance(edges, list):
        raise ValueError("Structured nodes and authoritative relations are needed. Transcribe them into --graph")
    normalized = []
    for row in nodes:
        if isinstance(row, str):
            row = {"id": row, "label": row}
        key = first(row, "id", "key")
        label = first(row, "label", "name", "text")
        if not isinstance(key, str) or not isinstance(label, str) or not key.strip() or not label.strip():
            raise ValueError("Each source node needs an ID and its visible label")
        normalized.append({"id": key, "label": label} | copy_fields(row, ("rank", "order", "fill", "border")))
    aliases = {}
    for row in normalized:
        aliases.setdefault(row["label"], []).append(row["id"])
    ids = {row["id"] for row in normalized}

    def endpoint(value):
        if isinstance(value, str):
            if value in ids:
                return value
            if len(aliases.get(value, ())) == 1:
                return aliases[value][0]
        raise ValueError(f"Missing or ambiguous endpoint: {value!r}")

    active = []
    for index, row in enumerate(edges, 1):
        key = first(row, "id", "key", default=f"relation-{index}")
        source = endpoint(first(row, "source", "from", "tail"))
        target = endpoint(first(row, "target", "to", "head"))
        semantic = first(row, "meaning", "relation", "type", "direction")
        data = {
            "id": key, "source": source, "target": target,
            "label": first(row, "label", "text", default=""),
        } | stroke_spec(row, key, infer_directed=True)
        data.update(copy_fields(row, ("color", "feedback", "ports")))
        if isinstance(semantic, str) and semantic.lower() not in SYMBOLS:
            data["meaning"] = semantic
        active.append(data)
    graph = {"layout": layout_for(case, base), "nodes": normalized, "edges": active}
    palette = case.get("style", base.get("style"))
    if palette is not None:
        graph["style"] = palette
    legends = first(case, "original_legend", "legend", default=base.get("legend"))
    if legends is not None:
        graph["legend"] = []
        for index, row in enumerate(legends, 1):
            key = first(row, "id", "key", default=f"legend-{index}")
            graph["legend"].append({"id": key, "label": first(row, "label", "text", "name")}
                                   | stroke_spec(row, key, infer_directed=False)
                                   | copy_fields(row, ("color",)))
    validate_graph(graph)
    return graph


def check_transcription(case, graph):
    """Compare a supplied graph against all source constraints we can parse."""
    proposed = graph["layout"]
    explicit = requested_layout(case, case.get("graph", {}))
    source = case
    if explicit is None:
        source = case | {"target_layout": proposed}
    try:
        inferred = normalize(source)
    except (AttributeError, KeyError, TypeError, ValueError):
        return False
    explicit = explicit or {}
    for field, value in inferred["layout"].items():
        if not explicit:
            break
        if field == "flow" and first(explicit, "flow", "main_direction", "direction") is None:
            continue
        if proposed.get(field) != value:
            raise ValueError(f"Graph changed the case layout field {field!r}")
    for field in ("nodes", "legend"):
        if field == "legend" and field not in inferred:
            continue
        rows = {row["id"]: row for row in graph.get(field, [])}
        original = inferred.get(field, [])
        if {row["id"] for row in original} != rows.keys():
            raise ValueError(f"Graph changed the case {field} inventory")
        for source in original:
            target = rows[source["id"]]
            if any(target.get(k) != v for k, v in source.items() if k not in ("id", "style")):
                raise ValueError(f"Graph changed preserved fields on {source['id']!r}")
            if target.get("style", "solid") != source.get("style", "solid"):
                raise ValueError(f"Graph changed line style on {source['id']!r}")

    def facts(edge):
        ends = tuple(sorted(((edge["source"], edge["start"]), (edge["target"], edge["end"]))))
        return ends, edge.get("style", "solid"), edge.get("label", "")

    if Counter(map(facts, inferred["edges"])) != Counter(map(facts, graph["edges"])):
        raise ValueError("Graph changed case endpoints, their markers, edge labels or line styles")
    for field in ("color", "meaning"):
        required = Counter((facts(row), row[field]) for row in inferred["edges"] if field in row)
        actual = Counter((facts(row), row[field]) for row in graph["edges"] if field in row)
        if required - actual:
            raise ValueError(f"Graph changed a case-specified edge {field}")
    for row in inferred["edges"]:
        if "ports" in row and not any(
                edge["source"] == row["source"] and edge["target"] == row["target"]
                and facts(edge) == facts(row) and all(edge.get("ports", {}).get(k) == v
                                                     for k, v in row["ports"].items())
                for edge in graph["edges"]):
            raise ValueError(f"Graph changed case-specified endpoint ports on {row['id']!r}")
    return True
