"""Check the case's result metadata and real files, then optionally write result.json."""

import argparse
import json
import math
import mimetypes
import os
from pathlib import Path, PurePosixPath
import re
import struct
import tempfile
import xml.etree.ElementTree as ET


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


TYPE_CHECKS = {
    "string": lambda x: isinstance(x, str), "object": lambda x: isinstance(x, dict),
    "array": lambda x: isinstance(x, list), "integer": lambda x: type(x) is int,
    "number": lambda x: type(x) in (int, float), "boolean": lambda x: type(x) is bool,
    "null": lambda x: x is None,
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
    if "const" in schema and value != schema["const"]:
        raise ValueError(f"{at} differs from the fixed value")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError(f"{at} is outside the allowed values")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for key in schema.get("required", []):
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


def check_contract(contract, result):
    if isinstance(contract, list):
        contract = {"required_fields": contract}
    if not isinstance(contract, dict) or not contract:
        raise ValueError("Open the case contract and confirm the result fields before writing")
    check_schema(result, contract)
    for key in ("json_schema", "result_schema", "schema"):
        if isinstance(contract.get(key), dict):
            check_schema(result, contract[key])
    for key in ("required_fields", "required_output_fields", "fields"):
        rows = contract.get(key, [])
        if isinstance(rows, dict):
            rows = [dict(desc, name=name) if isinstance(desc, dict) else {"name": name}
                    for name, desc in rows.items()]
        if not isinstance(rows, list):
            continue
        for row in rows:
            field = {"name": row} if isinstance(row, str) else row
            if not isinstance(field, dict):
                continue
            name = field.get("name", field.get("key", field.get("field")))
            if not isinstance(name, str):
                continue
            if name not in result:
                if field.get("required", True) is not False:
                    raise ValueError(f"Required field {name} is missing")
                continue
            check_schema(result[name], field, "$." + name)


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


def output_file(root, value):
    value = value.removeprefix("/app/output/")
    p = PurePosixPath(value)
    if p.is_absolute() or ".." in p.parts or "\\" in value or ":" in value:
        raise ValueError(f"Output must be inside the case output directory: {value}")
    file = root.joinpath(*p.parts)
    if not file.resolve().is_relative_to(root.resolve()) or file == root / "result.json":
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
        # On a minimal runner a PNG can still be checked structurally.
        with file.open("rb") as handle:
            header = handle.read(24)
            if header[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR" or len(header) != 24:
                raise ValueError(f"Install an available image decoder to inspect {file.name}")
            size = struct.unpack(">II", header[16:24])
            handle.seek(-12, os.SEEK_END)
            if handle.read(12) != b"\x00\x00\x00\x00IEND\xaeB`\x82" or min(size) <= 0:
                raise ValueError(f"Incomplete PNG: {file.name}")
        return "PNG", size
    with Image.open(file) as img:
        kind, size = img.format, img.size
        img.verify()
    with Image.open(file) as img:
        img.load()
        extrema = img.convert("RGB").getextrema()
        if all(lo == hi for lo, hi in extrema):
            raise ValueError(f"Image is a blank solid color: {file.name}")
    return kind, size


def verify_files(root, result, bindings):
    if not isinstance(bindings, list) or not bindings:
        raise ValueError("Declare the actual case artifact pointers")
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
            suffix_format = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".svg": "SVG",
                             ".webp": "WEBP", ".tif": "TIFF", ".tiff": "TIFF", ".gif": "GIF"}.get(file.suffix.lower())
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
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result_path = args.out / "result.json"
    try:
        case, plan = read(args.case), read(args.plan)
        result = plan["result"] if args.write else read(result_path)
        if not isinstance(result, dict):
            raise ValueError("result.json must contain an object")
        if not isinstance(case.get("case_id"), str) or not case["case_id"].strip():
            raise ValueError("Case has no case_id")
        if result.get("case_id", case["case_id"] if args.write else None) != case["case_id"]:
            raise ValueError("case_id does not match the fixed input")
        if args.write:
            result = {"case_id": case["case_id"], **result}
        check_contract(case.get("output_contract"), result)
        observations = verify_files(args.out, result, plan["files"])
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
    except (KeyError, ValueError, OSError, TypeError, ET.ParseError, struct.error) as exc:
        parser.exit(1, f"Contract or artifact check failed: {exc}\n")


if __name__ == "__main__":
    main()
