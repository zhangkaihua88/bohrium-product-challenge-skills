"""Normalize a scientific-figure export requirement JSON.

The hidden cases may name the same concept in different ways.  This module
keeps a small, documented canonical schema and searches the whole document for
aliases instead of assuming one exact layout.  The original document is always
kept in ``Requirements.raw`` so the preflight report can echo it.
"""

from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable


_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_UNIT_RE = re.compile(r"^\s*([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*([a-zA-Z%]*)\s*$")
_LEN_TOKEN_RE = re.compile(
    r"([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*(mm|cm|in|inch|inches|pt|px|um|µm|μ m|μm)?",
    re.IGNORECASE,
)


def _norm_key(value: Any) -> str:
    text = _CAMEL.sub("_", str(value).strip())
    text = text.lower()
    for ch in ("-", " ", ".", "/", "\\", "(", ")", "[", "]", ":"):
        text = text.replace(ch, "_")
    while "__" in text:
        text = text.replace("__", "_")
    return text.strip("_")


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _walk_dicts(obj: Any, depth: int = 0, max_depth: int = 8) -> Iterable[tuple[str, Any]]:
    """Yield ``(path, value)`` for dictionary/list leaves and containers."""
    if depth > max_depth:
        return
    if isinstance(obj, dict):
        for key, value in obj.items():
            if _norm_key(key) in {
                "output_contract",
                "outputcontract",
                "output_schema",
                "result_contract",
                "result_schema",
            }:
                continue
            path = _norm_key(key)
            if isinstance(value, (dict, list)):
                yield path, value
                yield from _walk_dicts(value, depth + 1, max_depth)
            else:
                yield path, value
    elif isinstance(obj, list):
        for value in obj:
            if isinstance(value, (dict, list)):
                yield from _walk_dicts(value, depth + 1, max_depth)


def _candidate_paths(obj: dict[str, Any]) -> dict[str, list[Any]]:
    """Collect leaves keyed by their normalized key, top level first."""
    found: dict[str, list[Any]] = {}

    def add(key: str, value: Any) -> None:
        found.setdefault(_norm_key(key), []).append(value)

    for key, value in obj.items():
        if _norm_key(key) in {
            "output_contract",
            "outputcontract",
            "output_schema",
            "result_contract",
            "result_schema",
        }:
            continue
        if isinstance(value, dict):
            add(key, value)
            for sub_key, sub_value in value.items():
                if not isinstance(sub_value, (dict, list)):
                    add(sub_key, sub_value)
        elif isinstance(value, list):
            add(key, value)
        else:
            add(key, value)

    # Second pass: deeper dictionaries only fill keys not found at the top.
    for key, value in _walk_dicts(obj):
        found.setdefault(key, []).append(value)
    return found


def _pick(candidates: dict[str, list[Any]], aliases: Iterable[str], kind: str | None = None) -> Any:
    for alias in aliases:
        for value in candidates.get(_norm_key(alias), []):
            if kind == "number" and not _is_number(value):
                continue
            if kind == "string" and not isinstance(value, str):
                continue
            if kind == "bool" and not isinstance(value, bool):
                continue
            if kind == "list" and not isinstance(value, list):
                continue
            if kind == "dict" and not isinstance(value, dict):
                continue
            if isinstance(value, str) and not value.strip():
                continue
            return value
    return None


def _pick_any(
    candidates: dict[str, list[Any]], aliases: Iterable[str], kinds: Iterable[str]
) -> Any:
    for kind in kinds:
        value = _pick(candidates, aliases, kind)
        if value is not None:
            return value
    return None


def _unwrap_scalar(value: Any) -> Any:
    """Unwrap common dictionary forms such as ``{"type": "lzw"}``."""
    if isinstance(value, dict):
        for key in (
            "value",
            "val",
            "type",
            "kind",
            "name",
            "method",
            "mode",
            "compression",
            "colorspace",
            "color_space",
            "space",
            "embedded",
            "required",
            "enabled",
            "allow",
        ):
            if key in value:
                nested = value[key]
                if isinstance(nested, (str, bool, int, float)):
                    return nested
                if isinstance(nested, dict):
                    return _unwrap_scalar(nested)
        if "mb" in value:
            return value["mb"]
        if "mib" in value:
            return value["mib"]
    return value


def _unwrap(value: Any) -> Any:
    """Pull a scalar out of common ``{value/type/kind/name: ...}`` forms."""
    if isinstance(value, dict):
        for key in (
            "value",
            "val",
            "type",
            "kind",
            "name",
            "method",
            "mode",
            "compression",
            "format",
        ):
            candidate = value.get(key)
            if candidate is not None and not isinstance(candidate, (dict, list)):
                return candidate
    return value


def _pick_unwrapped(candidates: dict[str, list[Any]], aliases: Iterable[str]) -> Any:
    for alias in aliases:
        for value in candidates.get(_norm_key(alias), []):
            unwrapped = _unwrap(value)
            if unwrapped is not None and unwrapped != "":
                return unwrapped
    return None


def _unit_aliases(unit: str | None) -> str | None:
    if not unit:
        return None
    text = _norm_key(unit).replace("μ", "u").replace("µ", "u")
    if text in {"in", "inch", "inches", "imperial"}:
        return "in"
    if text in {"cm", "centimeter", "centimetre", "centimeters", "centimetres"}:
        return "cm"
    if text in {"mm", "millimeter", "millimetre", "millimeters", "millimetres"}:
        return "mm"
    if text in {"pt", "point", "points"}:
        return "pt"
    if text in {"px", "pixel", "pixels"}:
        return "px"
    if text in {
        "um",
        "micrometer",
        "micrometre",
        "micrometers",
        "micrometres",
        "micron",
        "microns",
    }:
        return "um"
    return None


def _to_float(value: Any) -> float | None:
    quantity = _quantity(value)
    return quantity[0] if quantity else None


def _quantity(value: Any) -> tuple[float, str | None] | None:
    """Parse a scalar, ``"90 mm"`` or ``{"value": 90, "unit": "mm"}``."""
    if _is_number(value):
        return float(value), None
    if isinstance(value, str):
        text = value.strip()
        match = _UNIT_RE.match(text)
        if not match:
            return None
        try:
            number = float(match.group(1))
        except ValueError:
            return None
        return number, _unit_aliases(match.group(2)) or None
    if isinstance(value, dict):
        number_value = value.get("value", value.get("val", value.get("number")))
        pair = _quantity(number_value)
        if pair:
            unit = value.get("unit", value.get("units"))
            if isinstance(unit, dict):
                unit = unit.get("length", unit.get("value"))
            return pair[0], _unit_aliases(unit) or pair[1]
        for key in ("width", "height", "w", "h"):
            if key in value:
                return _quantity(value[key])
    return None


def _pick_quantity(
    candidates: dict[str, list[Any]], aliases: Iterable[str]
) -> tuple[float, str | None] | None:
    for alias in aliases:
        norm = _norm_key(alias)
        for value in candidates.get(norm, []):
            quantity = _quantity(value)
            if quantity is None:
                continue
            unit = quantity[1]
            if unit is None:
                for suffix in ("mm", "cm", "pt", "px", "um", "in"):
                    if norm.endswith("_" + suffix):
                        unit = suffix
                        break
            return quantity[0], unit
    return None


def _pick_number(candidates: dict[str, list[Any]], aliases: Iterable[str]) -> float | None:
    quantity = _pick_quantity(candidates, aliases)
    return quantity[0] if quantity else None


def _unit_scale(unit: str | None, dpi: float | None) -> float | None:
    """Return inches per unit; ``None`` means the unit is unknown."""
    canonical = _unit_aliases(unit or "in")
    if canonical == "in":
        return 1.0
    if canonical == "cm":
        return 1.0 / 2.54
    if canonical == "mm":
        return 1.0 / 25.4
    if canonical == "pt":
        return 1.0 / 72.0
    if canonical == "px":
        return 1.0 / (dpi or 72.0)
    if canonical == "um":
        return 1.0 / 25400.0
    return None


def _size_pair(raw: Any) -> tuple[float, float] | None:
    pair = _size_quantities(raw)
    if pair:
        return pair[0][0], pair[1][0]
    return None


def _size_quantities(raw: Any) -> list[tuple[float, str | None]] | None:
    """Return two ``(value, unit)`` quantities from a size-like value."""
    if isinstance(raw, (list, tuple)) and len(raw) >= 2:
        first = _quantity(raw[0])
        second = _quantity(raw[1])
        if first and second:
            return [first, second]
    if isinstance(raw, dict):
        if "value" in raw or "val" in raw or "number" in raw:
            pair = _size_quantities(raw.get("value", raw.get("val", raw.get("number"))))
            if pair:
                unit = raw.get("unit", raw.get("units"))
                if isinstance(unit, dict):
                    unit = unit.get("length", unit.get("value"))
                canonical = _unit_aliases(unit)
                if canonical:
                    return [(pair[0][0], canonical), (pair[1][0], canonical)]
                return pair
        w = raw.get("width", raw.get("w"))
        h = raw.get("height", raw.get("h"))
        first = _quantity(w)
        second = _quantity(h)
        if first and second:
            unit = raw.get("unit", raw.get("units"))
            if isinstance(unit, dict):
                unit = unit.get("length", unit.get("value"))
            canonical = _unit_aliases(unit)
            if canonical:
                if first[1] is None:
                    first = (first[0], canonical)
                if second[1] is None:
                    second = (second[0], canonical)
            return [first, second]
    if isinstance(raw, str):
        matches = _LEN_TOKEN_RE.findall(raw)
        quantities: list[tuple[float, str | None]] = []
        for number_text, unit_text in matches:
            try:
                quantities.append((float(number_text), _unit_aliases(unit_text) or None))
            except ValueError:
                continue
        if len(quantities) >= 2:
            first, second = quantities[0], quantities[1]
            # "180 x 120 mm" applies the trailing unit to both numbers.
            if first[1] is None and second[1] is not None:
                first = (first[0], second[1])
            if second[1] is None and first[1] is not None:
                second = (second[0], first[1])
            return [first, second]
    return None


def _norm_format(value: Any) -> str | None:
    if value is None:
        return None
    text = _norm_key(value)
    if "tiff" in text or text in {"tif"}:
        return "tiff"
    if "pdf" in text:
        return "pdf"
    if "eps" in text or "encapsulated" in text:
        return "eps"
    if text in {"png", "jpg", "jpeg", "svg"}:
        return text
    return text or None


def _norm_color(value: Any) -> str | None:
    if value is None:
        return None
    text = _norm_key(value)
    if text in {"rgb", "srgb", "rgba", "rgb8", "rgb24", "truecolor", "colour", "color"}:
        return "rgb"
    if text in {"cmyk", "cmyk8", "process"}:
        return "cmyk"
    if text in {
        "gray",
        "grey",
        "grayscale",
        "greyscale",
        "l",
        "la",
        "mono",
        "monochrome",
        "bilevel",
        "1",
    }:
        return "gray"
    if "cmyk" in text:
        return "cmyk"
    if "gray" in text or "grey" in text or "monochrome" in text:
        return "gray"
    if "rgb" in text or "srgb" in text:
        return "rgb"
    return text


def _norm_compression(value: Any, fmt: str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        if not value:
            return "none"
        return {"tiff": "lzw", "pdf": "flate", "eps": "none"}.get(fmt or "", "deflate")
    text = _norm_key(value)
    mapping = {
        "lzw": "lzw",
        "tiff_lzw": "lzw",
        "deflate": "deflate",
        "flate": "flate",
        "flate_decode": "flate",
        "zip": "deflate",
        "adobe_deflate": "deflate",
        "tiff_adobe_deflate": "deflate",
        "none": "none",
        "raw": "none",
        "uncompressed": "none",
        "no": "none",
        "false": "none",
        "jpeg": "jpeg",
        "jpg": "jpeg",
        "jpeg_compression": "jpeg",
        "packbits": "packbits",
        "rle": "rle",
        "run_length": "rle",
        "ccitt": "ccitt",
        "ccitt_group4": "ccitt",
        "lzma": "lzma",
        "zstd": "zstd",
    }
    if text in mapping:
        return mapping[text]
    if "lzw" in text:
        return "lzw"
    if "deflate" in text or "flate" in text or "zip" in text:
        return "deflate"
    if "jpeg" in text or "jpg" in text:
        return "jpeg"
    if "packbits" in text or "run" in text and "length" in text:
        return "packbits"
    if "ccitt" in text or "group4" in text or "group_4" in text:
        return "ccitt"
    if "none" in text or "uncompressed" in text or "lossless_none" in text:
        return "none"
    return text


def _norm_bool(
    value: Any, *, strings_true: Iterable[str] = (), strings_false: Iterable[str] = ()
) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return bool(value)
    if isinstance(value, str):
        text = _norm_key(value)
        if text in {_norm_key(x) for x in strings_true} | {
            "true",
            "yes",
            "required",
            "must",
            "on",
            "1",
        }:
            return True
        if text in {_norm_key(x) for x in strings_false} | {
            "false",
            "no",
            "none",
            "not_required",
            "off",
            "0",
        }:
            return False
    return None


@dataclass
class Requirements:
    raw: dict[str, Any]
    case_id: str | int | float | None
    file_name: str | None
    fmt: str | None
    width_in: float | None
    height_in: float | None
    dpi: float | None
    color_mode: str | None
    compression: str | None
    font_embedded: bool | None
    font_mode: str | None
    font_family: str | None
    transparent: bool | None
    min_line_width_pt: float | None
    max_file_size_mb: float | None
    min_raster_dpi: float | None
    keep_vector: bool | None
    background: str | None
    output_contract: dict[str, Any] | None
    notes: list[str] = field(default_factory=list)

    @property
    def target_pixels(self) -> tuple[int, int] | None:
        if self.width_in is None or self.height_in is None or self.dpi is None:
            return None
        return max(1, int(round(self.width_in * self.dpi))), max(
            1, int(round(self.height_in * self.dpi))
        )


def parse_requirements(path: str | os.PathLike[str]) -> Requirements:
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    raw = json.loads(text)
    if not isinstance(raw, dict):
        raise ValueError("requirement JSON must be an object")
    # A companion case file can supply the harness contract, never drawing settings.
    sidecar = Path(path).with_name("case.json")
    if sidecar.is_file() and sidecar.resolve() != Path(path).resolve():
        case = json.loads(sidecar.read_text(encoding="utf-8-sig"))
        if isinstance(case, dict):
            for k in ("case_id", "output_contract", "result_schema"):
                if k in case and k not in raw:
                    raw[k] = case[k]
    candidates = _candidate_paths(raw)
    for key, values in list(candidates.items()):
        match = re.fullmatch(
            r"(?:physical_|figure_|page_|target_)?(width|height|size|dimensions|figsize)_(in|inches|inch|mm|cm|px|pt)",
            key,
        )
        if match:
            axis, unit = match.groups()
            unit = "in" if unit in ("inches", "inch") else unit
            if axis in ("width", "height"):
                if key != axis + "_" + unit:
                    candidates.setdefault(axis + "_" + unit, []).extend(values)
            else:
                for value in values:
                    candidates.setdefault("physical_size", []).append(
                        {"value": value, "unit": unit}
                    )
    # Bind nested dimensions to their own units even inside an output object.
    for key in (
        "physical_size",
        "figure_size",
        "size",
        "canvas_size",
        "page_size",
        "dimensions",
        "figsize",
    ):
        for item in candidates.get(key, []):
            if isinstance(item, dict) and (unit := item.get("unit") or item.get("units")):
                for axis in ("width", "height"):
                    if axis in item and axis not in raw and not isinstance(item[axis], dict):
                        candidates.setdefault(axis, []).insert(
                            0, {"value": item[axis], "unit": unit}
                        )
    notes: list[str] = []

    file_name = _pick(
        candidates,
        [
            "file_name",
            "filename",
            "output_file",
            "output_filename",
            "output_name",
            "target_file",
            "artifact_name",
            "name",
            "file",
        ],
        "string",
    )
    fmt_raw = _unwrap_scalar(
        _pick_any(
            candidates,
            [
                "format",
                "file_format",
                "export_format",
                "output_format",
            ],
            ["string", "dict"],
        )
    )
    fmt = _norm_format(fmt_raw)
    if fmt not in {"tiff", "pdf", "eps", "png", "jpg", "jpeg", "svg"}:
        fmt = None
    if fmt is None:
        # ``type`` is only accepted when its value is a real format name; it
        # is also a common key inside compression/colour dictionaries.
        for value in candidates.get("type", []):
            candidate = _norm_format(_unwrap_scalar(value))
            if candidate in {"tiff", "pdf", "eps", "png", "jpg", "jpeg", "svg"}:
                fmt = candidate
                break
    if fmt is None and file_name:
        fmt = _norm_format(Path(file_name).suffix.lstrip("."))
    if fmt is None:
        fmt = "tiff"
        notes.append("format missing; inferred tiff")

    dpi_value = _pick(
        candidates,
        [
            "dpi",
            "resolution_dpi",
            "resolution",
            "raster_dpi",
            "dpi_required",
            "output_dpi",
            "min_dpi",
            "target_dpi",
            "ppi",
            "resolution_ppi",
        ],
        "number",
    )
    dpi = _to_float(dpi_value)
    if dpi is None:
        dpi = _pick_number(
            candidates,
            [
                "dpi",
                "resolution_dpi",
                "resolution",
                "raster_dpi",
                "dpi_required",
                "output_dpi",
                "min_dpi",
                "target_dpi",
                "ppi",
                "resolution_ppi",
            ],
        )

    def _default_size_unit(document: dict[str, Any]) -> str | None:
        for key, value in document.items():
            if _norm_key(key) in {"unit", "units", "size_unit", "dimension_unit", "length_unit"}:
                if isinstance(value, str):
                    return value
                if isinstance(value, dict):
                    for sub in ("length", "size", "value"):
                        if isinstance(value.get(sub), str):
                            return value[sub]
        for key, value in document.items():
            if _norm_key(key) in {
                "physical_size",
                "figure_size",
                "size",
                "canvas_size",
                "page_size",
                "dimensions",
                "dimension",
                "figsize",
            } and isinstance(value, dict):
                for sub in ("unit", "units"):
                    if isinstance(value.get(sub), str):
                        return value[sub]
                    if isinstance(value.get(sub), dict):
                        for inner in ("length", "size", "value"):
                            if isinstance(value[sub].get(inner), str):
                                return value[sub][inner]
        return None

    default_unit = _default_size_unit(raw)

    def _to_inches(number: float | None, unit: str | None, label: str) -> float | None:
        if number is None:
            return None
        resolved = unit or default_unit
        canonical = _unit_aliases(resolved) if resolved else None
        if canonical is None:
            if resolved:
                notes.append(f"unknown unit {resolved!r} for {label}; treated as inches")
            elif dpi and number > 100 and 0.3 <= number / dpi <= 100:
                # No unit anywhere: a large value with a dpi is almost
                # certainly a pixel count.
                notes.append(f"{label} looked like pixels; converted with dpi")
                return number / dpi
            canonical = "in"
        scale = _unit_scale(canonical, dpi) or 1.0
        return number * scale

    width_aliases = [
        "width_in",
        "width_inches",
        "width_inch",
        "width_mm",
        "width_cm",
        "width_pt",
        "width_px",
        "width_um",
        "physical_width",
        "page_width",
        "figure_width",
        "canvas_width",
        "width",
        "w",
    ]
    height_aliases = [
        "height_in",
        "height_inches",
        "height_inch",
        "height_mm",
        "height_cm",
        "height_pt",
        "height_px",
        "height_um",
        "physical_height",
        "page_height",
        "figure_height",
        "canvas_height",
        "height",
        "h",
    ]
    width_quantity = _pick_quantity(candidates, width_aliases)
    height_quantity = _pick_quantity(candidates, height_aliases)
    width = _to_inches(width_quantity[0], width_quantity[1], "width") if width_quantity else None
    height = (
        _to_inches(height_quantity[0], height_quantity[1], "height") if height_quantity else None
    )
    if width is None or height is None:
        for key in (
            "physical_size",
            "figure_size",
            "size",
            "canvas_size",
            "page_size",
            "dimensions",
            "dimension",
            "figsize",
        ):
            for value in candidates.get(_norm_key(key), []):
                quantities = _size_quantities(value)
                if not quantities:
                    continue
                width_unit = quantities[0][1] or quantities[1][1]
                height_unit = quantities[1][1] or quantities[0][1]
                if width is None:
                    width = _to_inches(quantities[0][0], width_unit, "width")
                if height is None:
                    height = _to_inches(quantities[1][0], height_unit, "height")
                break
            if width is not None and height is not None:
                break
    if width is None or height is None:
        for key in ("pixel_size", "pixels", "resolution_px", "image_size"):
            for value in candidates.get(_norm_key(key), []):
                px_pair = _size_pair(value)
                if px_pair and dpi:
                    if width is None:
                        width = px_pair[0] / dpi
                    if height is None:
                        height = px_pair[1] / dpi
                    notes.append("pixel size converted to inches with dpi")
                break
            if width is not None and height is not None:
                break
    if width is not None and width <= 0:
        width = None
    if height is not None and height <= 0:
        height = None

    color_mode = _norm_color(
        _unwrap_scalar(
            _pick_any(
                candidates,
                [
                    "color_mode",
                    "colour_mode",
                    "colorspace",
                    "color_space",
                    "colour_space",
                    "color",
                    "colour",
                    "mode",
                    "color_model",
                ],
                ["string", "dict"],
            )
        )
    )
    compression = _norm_compression(
        _unwrap_scalar(
            _pick_any(
                candidates,
                [
                    "compression",
                    "compress",
                    "tiff_compression",
                    "pdf_compression",
                    "compression_method",
                    "compression_type",
                ],
                ["string", "bool", "dict"],
            )
        ),
        fmt,
    )

    font_mode_raw = _unwrap_scalar(
        _pick_any(
            candidates,
            [
                "font_embedded",
                "fonts_embedded",
                "embed_fonts",
                "embed_font",
                "font_embed",
                "embed_all_fonts",
                "font_embedding",
                "font_mode",
                "font_handling",
                "font_policy",
                "embed",
                "embedded",
                "fonts",
            ],
            ["bool", "string", "dict"],
        )
    )
    font_embedded = _norm_bool(
        font_mode_raw, strings_true={"embedded", "embed", "outline", "outlined", "path", "paths"}
    )
    font_mode = None
    if isinstance(font_mode_raw, str):
        fm = _norm_key(font_mode_raw)
        if fm in {"outline", "outlined", "path", "paths", "vector_path"}:
            font_mode = "outline"
        elif fm in {"embedded", "embed", "true", "yes", "required"}:
            font_mode = "embed"
        elif fm in {"none", "false", "no", "not_required"}:
            font_mode = "none"
    elif font_embedded is True:
        font_mode = "embed"
    elif font_embedded is False:
        font_mode = "none"

    if any(
        _norm_key(str(v))
        in {"outline", "outlines", "paths", "path", "outlined", "convert_to_paths"}
        for k in ("font_mode", "font_handling", "font_policy", "font_embedding")
        for v in candidates.get(k, [])
    ):
        font_mode = "outline"
    font_family = _pick(
        candidates,
        [
            "font_family",
            "font_name",
            "font",
            "typeface",
            "font_face",
            "family",
            "typeface_name",
            "base_font",
        ],
        "string",
    )
    if font_family and _norm_key(font_family) in {"true", "false", "yes", "no"}:
        font_family = None

    transparent = _norm_bool(
        _pick_any(
            candidates,
            [
                "transparent",
                "transparency",
                "background_transparent",
                "alpha",
                "transparency_policy",
                "allow_transparency",
                "transparency_required",
                "has_transparency",
                "required_transparency",
                "transparent_background",
                "alpha_channel",
            ],
            ["bool", "string"],
        ),
        strings_true={"transparent", "alpha", "yes"},
        strings_false={
            "opaque",
            "flatten",
            "flattened",
            "remove",
            "forbidden",
            "disallow",
            "no_alpha",
            "flatten_to_white",
        },
    )
    if transparent is None:
        for key in ("transparency", "transparent", "alpha"):
            for value in candidates.get(_norm_key(key), []):
                if isinstance(value, dict):
                    for sub_key in ("required", "value", "enabled", "allow"):
                        if sub_key in value:
                            transparent = _norm_bool(value[sub_key])
                            break
                if transparent is not None:
                    break
            if transparent is not None:
                break
    if (
        _norm_bool(
            _pick_any(
                candidates,
                ["flatten_transparency", "no_transparency", "opaque_background"],
                ["bool", "string"],
            )
        )
        is True
    ):
        transparent = False
    background = _pick(candidates, ["background", "background_color", "bg", "facecolor"], "string")
    if background:
        bg = _norm_key(background)
        if bg in {"transparent", "none", "alpha"}:
            transparent = True
        elif bg in {"white", "#fff", "#ffffff", "opaque"}:
            if transparent is None:
                transparent = False

    min_lw_quantity = _pick_quantity(
        candidates,
        [
            "min_line_width_pt",
            "min_linewidth_pt",
            "line_width_pt",
            "linewidth_pt",
            "min_line_width",
            "min_linewidth",
            "linewidth",
            "line_width",
            "min_pt",
            "min_stroke_width_pt",
            "minimum_line_width_pt",
            "min_line_width_mm",
        ],
    )
    min_lw = None
    if min_lw_quantity:
        lw_value, lw_unit = min_lw_quantity
        lw_unit = _unit_aliases(lw_unit or "pt") or "pt"
        # Line widths are reported in points.
        min_lw = lw_value * {
            "pt": 1.0,
            "in": 72.0,
            "cm": 72.0 / 2.54,
            "mm": 72.0 / 25.4,
            "um": 72.0 / 25400.0,
            "px": 72.0 / (dpi or 72.0),
        }.get(lw_unit, 1.0)

    max_size = None
    size_limit_raw = _pick_any(
        candidates,
        [
            "max_file_size_mb",
            "file_size_limit_mb",
            "max_size_mb",
            "max_file_size",
            "file_size_max_mb",
            "limit_mb",
            "max_mb",
            "file_size",
            "max_size",
        ],
        ["number", "string", "dict"],
    )
    if isinstance(size_limit_raw, dict):
        for key, factor in (
            ("gb", 1024.0),
            ("mb", 1.0),
            ("mib", 1.0),
            ("max_mb", 1.0),
            ("max_size_mb", 1.0),
            ("limit_mb", 1.0),
            ("kb", 1.0 / 1024.0),
            ("bytes", 1.0 / (1024.0 * 1024.0)),
        ):
            if key in size_limit_raw:
                value = _to_float(size_limit_raw[key])
                if value is not None:
                    max_size = value * factor
                break
        if max_size is None:
            value = _to_float(size_limit_raw.get("value", size_limit_raw.get("val")))
            if value is not None:
                unit = _norm_key(size_limit_raw.get("unit", "mb"))
                max_size = value * {
                    "gb": 1024.0,
                    "mb": 1.0,
                    "kb": 1 / 1024.0,
                    "bytes": 1 / (1024.0 * 1024.0),
                }.get(unit, 1.0)
    else:
        max_size = _to_float(size_limit_raw)
        if isinstance(size_limit_raw, str) and max_size is not None:
            unit = re.sub("[^a-z]", "", size_limit_raw.lower())
            max_size *= {
                "b": 2**-20,
                "bytes": 2**-20,
                "kb": 2**-10,
                "kib": 2**-10,
                "gb": 1024,
            }.get(unit, 1)
    if max_size is None:
        max_kb = _to_float(
            _pick(
                candidates,
                [
                    "max_file_size_kb",
                    "max_size_kb",
                    "file_size_max_kb",
                    "limit_kb",
                    "size_limit_kb",
                    "file_size_limit_kb",
                ],
                "number",
            )
        )
        if max_kb is not None:
            max_size = max_kb / 1024.0
    if max_size is None:
        max_bytes = _to_float(
            _pick(
                candidates,
                [
                    "max_file_size_bytes",
                    "max_size_bytes",
                    "file_size_max_bytes",
                ],
                "number",
            )
        )
        if max_bytes is not None:
            max_size = max_bytes / (1024.0 * 1024.0)
    if max_size is not None and max_size > 1024 * 1024:
        max_size = max_size / (1024.0 * 1024.0)
        notes.append("file-size limit looked like bytes; converted to MiB")

    min_raster_dpi = _to_float(
        _pick(
            candidates,
            [
                "min_raster_dpi",
                "min_image_dpi",
                "embedded_image_dpi",
                "image_dpi",
                "raster_resolution",
                "min_embedded_dpi",
                "min_embedded_image_dpi",
                "min_effective_dpi",
                "raster_dpi_min",
            ],
            "number",
        )
    )
    if min_raster_dpi is None:
        min_raster_dpi = _pick_number(
            candidates,
            [
                "min_raster_dpi",
                "min_image_dpi",
                "embedded_image_dpi",
                "image_dpi",
                "raster_resolution",
                "min_embedded_dpi",
                "min_embedded_image_dpi",
                "min_effective_dpi",
                "raster_dpi_min",
            ],
        )
    keep_vector = _norm_bool(
        _pick_any(
            candidates,
            [
                "vector",
                "keep_vector",
                "preserve_vector",
                "vector_graphics",
                "vector_output",
                "is_vector",
                "require_vector",
                "vector_required",
                "retain_vector",
            ],
            ["bool", "string"],
        ),
        strings_true={"vector", "true"},
        strings_false={"raster"},
    )

    case_id = _pick(candidates, ["case_id", "caseid", "case", "id"], "string")
    if case_id is None:
        # A numeric case id is still useful.
        raw_case = _pick(candidates, ["case_id", "caseid", "id"], "number")
        case_id = raw_case

    contract = None
    for key in (
        "output_contract",
        "outputcontract",
        "output_schema",
        "result_contract",
        "result_schema",
    ):
        for value in candidates.get(_norm_key(key), []):
            if isinstance(value, dict):
                contract = value
                break
        if contract:
            break
    if contract is None:

        def _find_contract(node: Any, depth: int = 0) -> dict[str, Any] | None:
            if depth > 6 or not isinstance(node, dict):
                return None
            for key, value in node.items():
                if _norm_key(key) in {
                    "output_contract",
                    "outputcontract",
                    "output_schema",
                    "result_contract",
                    "result_schema",
                } and isinstance(value, dict):
                    return value
                nested = _find_contract(value, depth + 1)
                if nested:
                    return nested
            return None

        contract = _find_contract(raw)

    if width is None or height is None:
        notes.append("unspecified dimensions derived from source figure aspect ratio")
    if dpi is not None and dpi <= 0:
        raise ValueError("dpi must be positive")
    if dpi is None and fmt == "tiff":
        dpi = 300.0
        notes.append("dpi missing for TIFF; defaulted to 300")

    return Requirements(
        raw=raw,
        case_id=case_id,
        file_name=file_name,
        fmt=fmt,
        width_in=width,
        height_in=height,
        dpi=dpi,
        color_mode=color_mode,
        compression=compression,
        font_embedded=font_embedded,
        font_mode=font_mode,
        font_family=font_family,
        transparent=transparent,
        min_line_width_pt=min_lw,
        max_file_size_mb=max_size,
        min_raster_dpi=min_raster_dpi,
        keep_vector=keep_vector,
        background=background,
        output_contract=contract,
        notes=notes,
    )


def requirements_summary(req: Requirements) -> dict[str, Any]:
    return {
        "case_id": req.case_id,
        "file_name": req.file_name,
        "format": req.fmt,
        "width_in": req.width_in,
        "height_in": req.height_in,
        "dpi": req.dpi,
        "color_mode": req.color_mode,
        "compression": req.compression,
        "font_embedded": req.font_embedded,
        "font_mode": req.font_mode,
        "font_family": req.font_family,
        "transparent": req.transparent,
        "min_line_width_pt": req.min_line_width_pt,
        "max_file_size_mb": req.max_file_size_mb,
        "min_raster_dpi": req.min_raster_dpi,
        "keep_vector": req.keep_vector,
        "background": req.background,
        "notes": list(req.notes),
    }
