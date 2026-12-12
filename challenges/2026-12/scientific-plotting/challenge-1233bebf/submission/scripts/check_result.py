"""Check the case's result metadata and real files, then optionally write result.json."""

import argparse
import json
import math
import mimetypes
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
import xml.etree.ElementTree as ET
import zlib

from raster import read_png


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


TYPE_CHECKS = {
    "string": lambda x: isinstance(x, str), "object": lambda x: isinstance(x, dict),
    "array": lambda x: isinstance(x, list), "integer": lambda x: type(x) is int,
    "number": lambda x: type(x) in (int, float), "boolean": lambda x: type(x) is bool,
    "null": lambda x: x is None, "path": lambda x: isinstance(x, str) and bool(x.strip()),
}


def check_schema(value, schema, at="$"):
    if not isinstance(schema, dict):
        return
    expected = schema.get("type")
    if expected:
        types = [expected] if isinstance(expected, str) else expected
        if any(x in TYPE_CHECKS for x in types) and not any(
            TYPE_CHECKS[x](value) for x in types if x in TYPE_CHECKS
        ):
            raise ValueError(f"{at} must be {expected}")
    if expected == "path":
        relative_path(value)
        if "value" in schema and value != schema["value"]:
            raise ValueError(f"{at} must use the case-declared filename {schema['value']!r}")
    if "const" in schema and value != schema["const"]:
        raise ValueError(f"{at} differs from the fixed value")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError(f"{at} is outside the allowed values")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        required = schema.get("required", [])
        for key in required if isinstance(required, list) else ():
            if key not in value:
                raise ValueError(f"Required field {at}.{key} is missing")
        for key, item in value.items():
            if key in properties:
                check_schema(item, properties[key], f"{at}.{key}")
            elif schema.get("additionalProperties") is False:
                raise ValueError(f"Unexpected field {at}.{key}")
    if isinstance(value, list):
        for i, item in enumerate(value):
            check_schema(item, schema.get("items"), f"{at}[{i}]")
    for ending, bad in (("min", lambda a, b: a < b), ("max", lambda a, b: a > b)):
        if isinstance(value, (str, list)):
            limit = schema.get(ending + ("Length" if isinstance(value, str) else "Items"))
            if limit is not None and bad(len(value), limit):
                raise ValueError(f"{at} violates the {ending} length")
    if "pattern" in schema and isinstance(value, str) and not re.search(schema["pattern"], value):
        raise ValueError(f"{at} does not match the required pattern")


def named_fields(contract):
    """Read organizer path descriptors and older named-field contract forms."""
    if isinstance(contract, list):
        contract = {"required_fields": contract}
    if not isinstance(contract, dict) or not contract:
        raise ValueError("Open the case contract and confirm the result fields before writing")
    fields = {key: spec for key, spec in contract.items()
              if isinstance(spec, dict) and spec.get("type") == "path"}
    for container in ("required_fields", "required_output_fields", "fields"):
        rows = contract.get(container, [])
        if isinstance(rows, dict):
            rows = [dict(spec, name=key) if isinstance(spec, dict) else {"name": key}
                    for key, spec in rows.items()]
        if not isinstance(rows, list):
            continue
        for row in rows:
            spec = {"name": row} if isinstance(row, str) else row
            if not isinstance(spec, dict):
                continue
            name = spec.get("name", spec.get("key", spec.get("field")))
            if isinstance(name, str):
                fields[name] = fields.get(name, {}) | spec
    return fields


def check_contract(contract, result):
    fields = named_fields(contract)
    check_schema(result, contract)
    if isinstance(contract, dict):
        for key in ("json_schema", "result_schema", "schema"):
            check_schema(result, contract.get(key))
    for name, spec in fields.items():
        if name in result:
            check_schema(result[name], spec, "$." + name)
        elif spec.get("required", True) is not False:
            raise ValueError(f"Required field {name} is missing")


def field_pointer(key):
    return "/" + key.replace("~", "~0").replace("/", "~1")


ARTIFACT_FORMATS = {".png": "PNG", ".svg": "SVG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP",
                    ".tif": "TIFF", ".tiff": "TIFF", ".gif": "GIF"}


def path_binding(name, value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"$.{name} must be path")
    suffix = relative_path(value).suffix.lower()
    binding = {"field": field_pointer(name), "kind": "file"}
    if suffix in ARTIFACT_FORMATS:
        binding.update(kind="image", format=ARTIFACT_FORMATS[suffix])
    elif suffix in {".md", ".txt"}:
        binding["kind"] = "notes"
    return binding


def declared_path_plan(case, result=None):
    """Bind already generated files to exact filenames in a mapped path contract."""
    fields = named_fields(case["output_contract"])
    if result is None:
        result = {"case_id": case["case_id"]}
        for name, spec in fields.items():
            if spec.get("required", True) is False or name == "case_id":
                continue
            value = spec.get("value", spec.get("const"))
            if spec.get("type") != "path" or not isinstance(value, str):
                raise ValueError(f"Bind {name} with an explicit --plan")
            result[name] = value
    if not isinstance(result, dict):
        raise ValueError("result.json must contain an object")
    files = [path_binding(name, result[name]) for name, spec in fields.items()
             if spec.get("type") == "path" and name in result]
    if not files:
        raise ValueError("This contract needs an explicit --plan with artifact bindings")
    return {"result": result, "files": files}


def at_field(result, pointer):
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        raise ValueError("Artifact fields must use absolute JSON pointers, e.g. /artifacts/image")
    value = result
    for key in pointer[1:].split("/"):
        key = key.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list) and key.isdecimal() and int(key) < len(value):
            value = value[int(key)]
        elif isinstance(value, dict) and key in value:
            value = value[key]
        else:
            raise ValueError(f"Artifact pointer {pointer} does not exist")
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Artifact pointer {pointer} needs a nonempty string")
    return value


def relative_path(value):
    relative = value.removeprefix("/app/output/")
    path = PurePosixPath(relative)
    if (not path.parts or path.is_absolute() or ".." in path.parts or "\\" in relative
            or ":" in relative or path == PurePosixPath("result.json")):
        raise ValueError(f"Invalid artifact path: {value}")
    return path


def output_file(root, value):
    file = root.joinpath(*relative_path(value).parts)
    if not file.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Invalid artifact path: {value}")
    if not file.is_file() or file.stat().st_size == 0:
        raise ValueError(f"Required artifact missing or empty: {value}")
    return file


def has_svg_content(element):
    tag = element.tag.rsplit("}", 1)[-1]
    style = element.get("style", "").replace(" ", "").lower()
    if (tag in {"defs", "mask", "clipPath", "style", "title", "desc", "metadata", "symbol"}
        or element.get("display") == "none" or element.get("visibility") == "hidden"
        or element.get("opacity") == "0" or "display:none" in style or "opacity:0;" in style):
        return False
    if tag in {"rect", "circle", "ellipse", "image", "path", "polygon", "polyline", "line", "use"}:
        needed = {"rect": ("width", "height"), "circle": ("r",), "ellipse": ("rx", "ry"),
                  "image": ("width", "height"), "path": ("d",), "polygon": ("points",),
                  "polyline": ("points",), "line": ("x2", "y2")}.get(tag, ())
        return any(element.get(key) not in (None, "", "0", "0px") for key in needed) or (
            tag == "use" and bool(element.get("href") or element.get("{http://www.w3.org/1999/xlink}href")))
    if tag == "text":
        return bool("".join(element.itertext()).strip())
    return any(has_svg_content(child) for child in element)


def inspect_image(file):
    if file.suffix.lower() == ".svg":
        root = ET.parse(file).getroot()
        if root.tag != "{http://www.w3.org/2000/svg}svg" or not has_svg_content(root):
            raise ValueError(f"No drawable SVG: {file.name}")
        sizes = (root.get("width", ""), root.get("height", ""))
        if all(re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(?:px)?", item) for item in sizes):
            sizes = tuple(float(x.removesuffix("px")) for x in sizes)
        else:
            sizes = tuple(map(float, root.get("viewBox", "").replace(",", " ").split()[2:]))
        if len(sizes) != 2 or any(not math.isfinite(s) or s <= 0 for s in sizes):
            raise ValueError(f"No readable SVG dimensions: {file.name}")
        return "SVG", sizes
    try:
        from PIL import Image
    except ImportError:
        image = read_png(file)
        pixel = image.rows[0][:image.channels]
        total = pixel * image.size[0]
        if all(row == total for row in image.rows):
            raise ValueError(f"Image is a blank solid color: {file.name}")
        return "PNG", image.size
    with Image.open(file) as img:
        kind, size = img.format, img.size
        img.verify()
    with Image.open(file) as img:
        img.load()
        extrema = img.convert("RGB").getextrema()
        if all(lo == hi for lo, hi in extrema):
            raise ValueError(f"Image is a blank solid color: {file.name}")
    return kind, size


def verify_files(root, result, bindings, contract=None):
    if not isinstance(bindings, list) or not bindings:
        raise ValueError("Declare the actual case artifact pointers")
    if contract is not None:
        expected = [path_binding(name, result[name]) for name, spec in named_fields(contract).items()
                    if spec.get("type") == "path" and name in result]
        for artifact in expected:
            matches = [row for row in bindings if row["field"] == artifact["field"]]
            if len(matches) != 1 or matches[0]["kind"] != artifact["kind"]:
                raise ValueError(f"Verify the actual declared artifact {artifact['field']}")
    observations = []
    for binding in bindings:
        value = at_field(result, binding["field"])
        kind = binding["kind"]
        if kind == "inline-notes":
            observations.append({"field": binding["field"], "chars": len(value.strip()), "kind": kind})
            continue
        file = output_file(root, value)
        evidence = {"path": value, "bytes": file.stat().st_size, "kind": kind}
        if kind == "image":
            mime = mimetypes.guess_type(file.name)[0]
            fmt, size = inspect_image(file)
            suffix_format = ARTIFACT_FORMATS.get(file.suffix.lower())
            if (suffix_format and suffix_format != fmt) or ("format" in binding and fmt != binding["format"].upper()):
                raise ValueError(f"{value} does not contain the declared image format")
            if "size" in binding and list(size) != binding["size"]:
                raise ValueError(f"{value} has size {size}, expected {binding['size']}")
            evidence.update(format=fmt, size=list(size), mime=mime)
        elif kind == "notes":
            if not file.read_text(encoding="utf-8-sig").strip():
                raise ValueError(f"Empty notes in {value}")
        elif kind != "file":
            raise ValueError(f"Unknown artifact kind {kind}")
        observations.append(evidence)
    received = {o["kind"] for o in observations}
    if "image" not in received or not received.intersection({"notes", "inline-notes"}):
        raise ValueError("Verify the modified image and the actual change notes")
    return observations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result_path = args.out / "result.json"
    try:
        case = read(args.case)
        result = None if args.write else read(result_path)
        if args.plan:
            plan = read(args.plan)
        else:
            plan = declared_path_plan(case, result)
        if args.write:
            result = plan["result"]
        if not isinstance(result, dict):
            raise ValueError("result.json must contain an object")
        if not isinstance(case.get("case_id"), str) or not case["case_id"].strip():
            raise ValueError("Case has no case_id")
        if result.get("case_id", case["case_id"] if args.write else None) != case["case_id"]:
            raise ValueError("case_id does not match the fixed input")
        if args.write:
            result = {"case_id": case["case_id"], **result}
        check_contract(case.get("output_contract"), result)
        observations = verify_files(args.out, result, plan["files"], case["output_contract"])
        if args.write:
            pending = None
            try:
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                                 dir=args.out, delete=False) as handle:
                    pending = Path(handle.name)
                    json.dump(result, handle, ensure_ascii=False, indent=2, allow_nan=False)
                    handle.write("\n")
                os.replace(pending, result_path)
            finally:
                if pending and pending.exists():
                    pending.unlink()
        print(json.dumps({"case_id": case["case_id"], "observations": observations}, ensure_ascii=False))
    except (KeyError, ValueError, OSError, TypeError, ET.ParseError, zlib.error) as exc:
        parser.exit(1, f"Contract or artifact check failed: {exc}\n")


if __name__ == "__main__":
    main()
