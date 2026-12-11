"""Complete the structured redraw path from case.json to checked deliverables."""

import argparse
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tempfile
import xml.etree.ElementTree as ET
import zlib

from case_data import check_transcription, first, normalize
from check_figure import inspect
from check_result import at_field, check_contract, verify_files
from render import draw, read_json, validate_graph


IMAGE_FIELDS = {"image", "image_path", "figure", "figure_path", "revised_figure",
                "delivered_figure", "figure_file", "png", "svg"}
NOTE_FILES = {"notes_path", "change_notes", "revision_notes", "notes_file", "change_log"}
INLINE_NOTES = {"change_note", "change_summary", "revision_summary"}


def json_file(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                    encoding="utf-8")


def field_spec(contract):
    if isinstance(contract, list):
        contract = {"required_fields": contract}
    if not isinstance(contract, dict):
        raise ValueError("Read output_contract and provide an explicit --plan")
    schema = first(contract, "json_schema", "result_schema", "schema", default=contract)
    required = dict.fromkeys(schema.get("required", []), {})
    properties = schema.get("properties", {})
    required.update({key: properties[key] for key in required if key in properties})
    for key in ("required_fields", "required_output_fields", "fields"):
        fields = contract.get(key, [])
        if isinstance(fields, dict):
            fields = [dict(spec, name=name) if isinstance(spec, dict) else {"name": name}
                      for name, spec in fields.items()]
        for row in fields:
            row = {"name": row} if isinstance(row, str) else row
            if row.get("required", True) is not False:
                name = first(row, "name", "key", "field")
                if name:
                    required[name] = row | properties.get(name, {}) | required.get(name, {})
    if not required:
        raise ValueError("This contract needs an explicit --plan with its output artifact bindings")
    return required


def safe_relative(value):
    path = PurePosixPath(value.removeprefix("/app/output/"))
    if not path.parts or path.is_absolute() or ".." in path.parts or "\\" in value or ":" in value:
        raise ValueError(f"Artifact path must stay in the output directory: {value!r}")
    if path.suffix == "" or path == PurePosixPath("result.json"):
        raise ValueError(f"Invalid output filename: {value!r}")
    return Path(*path.parts)


def automatic_plan(case, graph, notes, observations):
    bindings = []

    def value_for(key, schema, pointer):
        if key == "case_id":
            return case["case_id"]
        if key in IMAGE_FIELDS:
            default = "revised.svg" if key == "svg" else "revised.png"
            name = schema.get("const", default)
            fmt = {".svg": "SVG", ".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
            bindings.append({"field": pointer, "kind": "image",
                             "format": fmt[safe_relative(name).suffix.lower()]})
            return name
        if key in NOTE_FILES or key == "notes" and pointer.startswith(("/artifacts/", "/files/")):
            bindings.append({"field": pointer, "kind": "notes"})
            return schema.get("const", "changes.md")
        if key in INLINE_NOTES or key == "notes":
            bindings.append({"field": pointer, "kind": "inline-notes"})
            return notes
        if key in {"result", "artifacts", "files", "review"}:
            return build(field_spec(schema), pointer)
        if key == "orientation":
            return graph["layout"]["orientation"]
        if key == "status":
            allowed = schema.get("enum", ("answered", "completed", "success", "ok"))
            fixed = schema.get("const")
            offered = (fixed,) if fixed is not None else allowed
            return next((value for value in ("answered", "completed", "success", "ok") if value in offered), None)
        if key in ("nodes", "edges"):
            if schema.get("type") == "integer" or pointer.startswith("/review/"):
                return len(graph[key])
            return graph[key]
        if key == "compliance_checks":
            return observations
        if key == "exceptions":
            return []
        if "const" in schema:
            return schema["const"]
        raise ValueError(f"Bind the required field {pointer} in --plan")

    def build(fields, prefix=""):
        return {key: value_for(key, schema, prefix + "/" + key.replace("~", "~0").replace("/", "~1"))
                for key, schema in fields.items()}

    result = {"case_id": case["case_id"]} | build(field_spec(case["output_contract"]))
    return {"result": result, "files": bindings}


def change_summary(graph):
    layout = graph["layout"]
    labels = {node["id"]: node["label"] for node in graph["nodes"]}
    lines = [
        "# 关系图修改说明",
        "",
        f"按给定节点和端点重画，目标版面为 {layout['orientation']}，主流向为 {layout['flow']}。",
        f"保留 {len(labels)} 个节点、{len(graph.get('legend', []))} 项图例。校正后的关系逐条列出如下。",
        "",
    ]
    for edge in graph["edges"]:
        source, target = (labels[edge[side]] for side in ("source", "target"))
        style = edge.get("style", "solid")
        text = f"- {edge['id']} · {source}（{edge['start']}）— {target}（{edge['end']}），{style}"
        detail = " / ".join(dict.fromkeys(edge[k] for k in ("label", "meaning") if edge.get(k)))
        lines.append(f"{text} · {detail}。" if detail else f"{text}。")
    lines.extend(("", "交付图按清单重绘。图元和交付文件已经回读。"))
    return "\n".join(lines) + "\n"


def binding_paths(plan):
    outputs = {}
    for binding in plan["files"]:
        kind = binding["kind"]
        if kind == "inline-notes":
            continue
        if kind not in {"image", "notes"} or kind in outputs:
            raise ValueError("The integrated renderer writes one figure and one optional notes file. "
                             "Prepare additional outputs using the case instructions")
        outputs[kind] = safe_relative(at_field(plan["result"], binding["field"]))
    if "image" not in outputs or len(set(outputs.values())) != len(outputs):
        raise ValueError("Bind a distinct image path and notes path")
    return outputs


def replace_output(source, target):
    pending = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
            pending = Path(handle.name)
            with source.open("rb") as incoming:
                shutil.copyfileobj(incoming, handle)
        os.replace(pending, target)
    finally:
        if pending:
            pending.unlink(missing_ok=True)


def run(case, graph, args):
    args.work.mkdir(parents=True, exist_ok=True)
    json_file(args.work / "graph.json", graph)
    notes = args.notes.read_text(encoding="utf-8-sig") if args.notes else change_summary(graph)
    plan = read_json(args.plan) if args.plan else automatic_plan(case, graph, notes, {})
    plan["result"].setdefault("case_id", case["case_id"])
    outputs = binding_paths(plan)
    draft = read_json(args.draft) if args.draft else None
    proof, geometry = args.work / "geometry.svg", args.work / "layout.json"
    with tempfile.TemporaryDirectory(dir=args.work, prefix="delivery-") as temporary:
        stage = Path(temporary)
        figure = stage / outputs["image"]
        layout = draw(graph, figure, draft, args.font, geometry, proof)
        observations = inspect(graph, proof, figure if figure.suffix.lower() != ".svg" else None)
        if layout["crossings"] != observations["edge_crossings"]:
            raise ValueError("Inconsistent edge intersection count in the exported figure")
        if args.plan is None:
            plan = automatic_plan(case, graph, notes, observations)
        if "notes" in outputs:
            changes = stage / outputs["notes"]
            changes.parent.mkdir(parents=True, exist_ok=True)
            changes.write_text(notes, encoding="utf-8")
        if plan["result"].get("case_id") != case["case_id"]:
            raise ValueError("Case ID does not match")
        check_contract(case["output_contract"], plan["result"])
        files = verify_files(stage, plan["result"], plan["files"])
        json_file(stage / "result.json", plan["result"])
        json_file(args.work / "delivery-plan.json", plan)
        json_file(args.work / "inspection.json", observations)
        for relative in (*outputs.values(), Path("result.json")):
            target = args.out / relative
            if not target.resolve().is_relative_to(args.out.resolve()):
                raise ValueError(f"Invalid output destination {relative}")
        for relative in (*outputs.values(), Path("result.json")):
            target = args.out / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            replace_output(stage / relative, target)
    return {"case_id": case["case_id"], "figure_readback": observations, "artifacts": files}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("case", "work"):
        parser.add_argument(f"--{flag}", type=Path, required=True)
    for flag in ("out", "graph", "draft", "plan", "font", "notes"):
        parser.add_argument(f"--{flag}", type=Path)
    parser.add_argument("--redraw", action="store_true", help="Use after confirming redraw is allowed")
    args = parser.parse_args()
    try:
        case = read_json(args.case)
        if args.graph:
            graph = read_json(args.graph)
            validate_graph(graph)
            check_transcription(case, graph)
        else:
            graph = normalize(case)
        if args.out:
            if not args.redraw:
                raise ValueError("Confirm whether the case permits redraw before using --out")
            if not isinstance(case.get("case_id"), str) or not case["case_id"].strip():
                raise ValueError("Missing case_id")
            print(json.dumps(run(case, graph, args), ensure_ascii=False))
        else:
            json_file(args.work / "graph.json", graph)
            print(json.dumps({"graph": str(args.work / "graph.json"), "nodes": len(graph["nodes"]),
                              "edges": len(graph["edges"])}, ensure_ascii=False))
    except (AttributeError, KeyError, TypeError, ValueError, OSError, ET.ParseError, zlib.error) as error:
        parser.exit(1, f"Case revision stopped: {error}\n")


if __name__ == "__main__":
    main()
