"""Conservative adapters for separate inputs and directed relation records."""

from pathlib import PurePosixPath
import hashlib
import json
import re


def entries(case):
    records = case.get("input_files", [])
    if isinstance(records, dict):
        records = list(records.values())
    for item in records:
        if isinstance(item, str):
            yield {"path": item}
        elif isinstance(item, dict) and isinstance(item.get("path"), str):
            yield item


def local_file(root, name):
    if not isinstance(name, str) or "\\" in name or ":" in name:
        raise ValueError(f"Invalid input name {name!r}")
    rel = PurePosixPath(name.removeprefix("/input/"))
    path = root.joinpath(*rel.parts).resolve()
    if not rel.parts or rel.is_absolute() or ".." in rel.parts or not path.is_relative_to(root):
        raise ValueError(f"Input path outside the case directory: {name!r}")
    return path


def supporting_files(case, root):
    """Do not mistake an input manifest or the permissions document for a graph."""
    files = {}
    for entry in sorted(
        entries(case), key=lambda item: PurePosixPath(item["path"]).name != "relations.json"
    ):
        name = entry["path"]
        path = local_file(root, name)
        if entry.get("required") is False and not path.exists():
            continue
        if not path.is_file():
            if path.name == "relations.json":
                raise ValueError("Authoritative relation table is missing: " + name)
            raise ValueError("Missing declared input: " + name)
        if (
            entry.get("sha256")
            and hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"].lower()
        ):
            raise ValueError(f"{path.name} differs from the declared SHA-256")
        files[name] = path

    def by_name(field, default, suffixes):
        value = case.get(field)
        if isinstance(value, str):
            return local_file(root, value)
        matched = [p for p in files.values() if p.name == default]
        if not matched and (root / default).is_file():
            matched = [local_file(root, default)]
        if not matched:
            matched = [p for p in files.values() if p.suffix.lower() in suffixes]
        return matched[0] if len(matched) == 1 else None

    src = by_name("source_image", "original.png", (".png", ".jpg", ".jpeg"))
    scope = by_name("capability_scope", "capability_scope.json", ())
    task = by_name("task_file", "task.md", (".md",))
    data = case.get("capability_scope", {})
    if scope:
        data = json.loads(scope.read_bytes())
    if not isinstance(data, dict):
        data = {}
    if "target_layout" in data:
        case.setdefault("target_layout", data["target_layout"])
    instruction = task.read_text("utf-8-sig") if task else case.get("task", "")
    return src, data, instruction if isinstance(instruction, str) else ""


ORIENT = {
    "竖排": "portrait",
    "竖版": "portrait",
    "竖向": "portrait",
    "纵向": "portrait",
    "纵版": "portrait",
    "纵排": "portrait",
    "portrait": "portrait",
    "vertical": "portrait",
    "横排": "landscape",
    "横版": "landscape",
    "横向": "landscape",
    "landscape": "landscape",
    "horizontal": "landscape",
    "square": "square",
    "方图": "square",
    "正方形": "square",
}


def from_text(text):
    """Accept explicit destinations, never infer a direction from source orientation alone."""
    text = text.lower()
    terms = "(?:" + "|".join(ORIENT) + ")"
    matched = re.findall(
        r"(?:改为|改成|转为|换为|变为|排为|转成|重排成|目标|输出|要求|重排为|to\b|into\b)"
        r"[^。，；;\n]{0,28}?(" + terms + ")",
        text,
    )
    if not matched:
        matched = re.findall(
            r"(" + terms + r")(?=布局|排版|版式|输出|重排|画布| layout| format| canvas)", text
        )
    values = {ORIENT[k] for k in matched}
    if len(values) != 1:
        return None
    orientation = values.pop()
    result = {"orientation": orientation}
    sizes = set(re.findall(r"(\d{3,4})\s*[x×*]\s*(\d{3,4})\s*(?:px|像素|pixels?)", text))
    if len(sizes) == 1:
        w, h = map(int, sizes.pop())
        if ("portrait" if h > w else "landscape" if w > h else "square") == orientation:
            result.update(width=w, height=h)
    return result


def as_row(raw):
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, (tuple, list)) and len(raw) in (2, 3):
        return {"source": raw[0], "target": raw[1], "label": raw[2] if len(raw) == 3 else ""}
    if isinstance(raw, str):
        parts = re.split(r"\s*(<->|->|<-|↔|⇢|⊣|⊢|→|←|—)\s*", raw.strip())
        if len(parts) == 3 and parts[0] and parts[2]:
            return {"source": parts[0], "target": parts[2], "mark": parts[1]}
    raise ValueError(f"Transcribe this relation explicitly in --graph: {str(raw)[:120]}")


def unpack(rows):
    """Only expand explicitly many-to-one or one-to-many edges. Never guess a Cartesian product."""
    for issue, raw in enumerate(rows, 1):
        row = as_row(raw)
        for field, aliases in (
            (
                "source",
                (
                    "correct_source",
                    "correct_from",
                    "source",
                    "from",
                    "tail",
                    "src",
                    "source_id",
                    "from_id",
                    "sources",
                    "起点",
                    "源节点",
                    "来源",
                ),
            ),
            (
                "target",
                (
                    "correct_target",
                    "correct_to",
                    "target",
                    "to",
                    "head",
                    "dst",
                    "target_id",
                    "to_id",
                    "targets",
                    "终点",
                    "目标节点",
                    "指向",
                ),
            ),
        ):
            row[field] = next((row[k] for k in aliases if k in row), None)
        row["id"] = str(row.get("id", row.get("key", row.get("edge_id", f"relation-{issue}"))))
        if "direction" not in row:
            row["direction"] = row.get("arrow_direction", row.get("方向"))
        if "correct_direction" in row:
            row["direction"] = row["correct_direction"]
        if "arrow_type" in row and not any(k in row for k in ("symbol", "mark", "arrow", "arrowhead")):
            row["mark"] = row["arrow_type"]
        if isinstance(row.get("direction"), str) and re.search("→|←|↔|->|<-", row["direction"]):
            parts = re.split(r"\s*(<->|->|<-|↔|→|←)\s*", row["direction"].strip())
            if len(parts) == 3 and parts[0] and parts[2]:
                if None not in (row["source"], row["target"]) and sorted(
                    map(str, (row["source"], row["target"]))
                ) != sorted([parts[0], parts[2]]):
                    raise ValueError(f"Conflicting direction and endpoints on {row['id']}")
                row["source"], row["direction"], row["target"] = parts
        groups = [side for side in ("source", "target") if isinstance(row[side], list)]
        if not groups:
            yield row
            continue
        if len(groups) > 1 or not row[groups[0]]:
            raise ValueError(f"Specify exact pairs for grouped relation {row['id']}")
        side = groups[0]
        for index, point in enumerate(row[side], 1):
            yield row | {side: point, "id": f"{row['id']}-{index}"}
