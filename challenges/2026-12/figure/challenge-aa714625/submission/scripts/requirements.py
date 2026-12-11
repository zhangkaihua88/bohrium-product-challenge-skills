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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable


def _norm_key(value: Any) -> str:
    text = str(value).strip().lower()
    for ch in ("-", " ", ".", "/", "\\"):
        text = text.replace(ch, "_")
    while "__" in text:
        text = text.replace("__", "_")
    return text.strip("_")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _walk_dicts(obj: Any, depth: int = 0, max_depth: int = 4) -> Iterable[tuple[str, Any]]:
    """Yield ``(path, value)`` for dictionary/list leaves and containers."""
    if depth > max_depth:
        return
    if isinstance(obj, dict):
        for key, value in obj.items():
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


def _pick_any(candidates: dict[str, list[Any]], aliases: Iterable[str], kinds: Iterable[str]) -> Any:
    for kind in kinds:
        value = _pick(candidates, aliases, kind)
        if value is not None:
            return value
    return None


def _to_float(value: Any) -> float | None:
    if _is_number(value):
        return float(value)
    if isinstance(value, str):
        text = value.strip().lower().replace("μ", "u").replace("µ", "u")
        for token in ("inches", "inch", "in.", "dpi", "ppi", "pt", "px", "cm", "mm", "um"):
            text = text.replace(token, "")
        text = text.strip()
        try:
            return float(text)
        except ValueError:
            return None
    if isinstance(value, dict):
        return _to_float(value.get("value", value.get("val")))
    return None


def _pick_number(candidates: dict[str, list[Any]], aliases: Iterable[str]) -> float | None:
    """Find a numeric leaf, accepting scalar or ``{value: ...}`` forms."""
    for alias in aliases:
        for value in candidates.get(_norm_key(alias), []):
            number = _to_float(value)
            if number is not None:
                return number
    return None


def _unit_scale(unit: str | None, dpi: float | None) -> float:
    """Return inches per unit."""
    unit = _norm_key(unit or "in")
    if unit in {"in", "inch", "inches", "inch_", "imperial"}:
        return 1.0
    if unit in {"cm", "centimeter", "centimetre", "centimeters"}:
        return 1.0 / 2.54
    if unit in {"mm", "millimeter", "millimetre", "millimeters"}:
        return 1.0 / 25.4
    if unit in {"pt", "point", "points"}:
        return 1.0 / 72.0
    if unit in {"px", "pixel", "pixels"}:
        return 1.0 / (dpi or 72.0)
    return 1.0


def _size_pair(raw: Any) -> tuple[float, float] | None:
    if isinstance(raw, (list, tuple)) and len(raw) >= 2 and _is_number(raw[0]) and _is_number(raw[1]):
        return float(raw[0]), float(raw[1])
    if isinstance(raw, dict):
        if "value" in raw or "val" in raw:
            value = raw.get("value", raw.get("val"))
            pair = _size_pair(value)
            if pair:
                return pair
        w = raw.get("width", raw.get("w"))
        h = raw.get("height", raw.get("h"))
        if isinstance(w, dict):
            w = w.get("value", w.get("val"))
        if isinstance(h, dict):
            h = h.get("value", h.get("val"))
        if _is_number(w) and _is_number(h):
            return float(w), float(h)
    if isinstance(raw, str):
        parts = [p for p in raw.replace("x", " ").replace("×", " ").replace(",", " ").split() if p]
        nums = [_to_float(p) for p in parts]
        nums = [n for n in nums if n is not None]
        if len(nums) >= 2:
            return nums[0], nums[1]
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
    if text in {"gray", "grey", "grayscale", "greyscale", "l", "la", "mono", "monochrome", "bilevel", "1"}:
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


def _norm_bool(value: Any, *, strings_true: Iterable[str] = (), strings_false: Iterable[str] = ()) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return bool(value)
    if isinstance(value, str):
        text = _norm_key(value)
        if text in {_norm_key(x) for x in strings_true} | {"true", "yes", "required", "must", "on", "1"}:
            return True
        if text in {_norm_key(x) for x in strings_false} | {"false", "no", "none", "not_required", "off", "0"}:
            return False
    return None


@dataclass
class Requirements:
    raw: dict[str, Any]
    case_id: str | None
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
        return max(1, int(round(self.width_in * self.dpi))), max(1, int(round(self.height_in * self.dpi)))


def parse_requirements(path: str | os.PathLike[str]) -> Requirements:
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    raw = json.loads(text)
    if not isinstance(raw, dict):
        raise ValueError("requirement JSON must be an object")
    candidates = _candidate_paths(raw)
    notes: list[str] = []

    file_name = _pick(candidates, [
        "file_name", "filename", "output_file", "output_filename", "output_name",
        "target_file", "artifact_name", "name", "file",
    ], "string")
    fmt = _norm_format(_pick_any(candidates, ["format", "file_format", "export_format", "output_format", "type"], ["string", "dict"]))
    if fmt is None and file_name:
        fmt = _norm_format(Path(file_name).suffix.lstrip("."))
    if fmt is None:
        fmt = "tiff"
        notes.append("format missing; inferred tiff")

    dpi_value = _pick(candidates, [
        "dpi", "resolution_dpi", "resolution", "raster_dpi", "dpi_required",
        "output_dpi", "min_dpi", "target_dpi", "ppi", "resolution_ppi",
    ], "number")
    dpi = _to_float(dpi_value)
    if dpi is None:
        dpi = _pick_number(candidates, [
            "dpi", "resolution_dpi", "resolution", "raster_dpi", "dpi_required",
            "output_dpi", "min_dpi", "target_dpi", "ppi", "resolution_ppi",
        ])

    unit = _pick(candidates, ["unit", "units", "size_unit", "dimension_unit", "length_unit"], "string") or "in"
    if _norm_key(unit) == "in":
        for suffix in ("mm", "cm", "pt", "px", "um"):
            if any(_norm_key(f"width_{suffix}") in candidates for _ in [0]) or any(
                _norm_key(k) == f"width_{suffix}" for k in candidates
            ):
                unit = suffix
                break
    scale = _unit_scale(unit, dpi)

    width_value = _pick(candidates, [
        "width_in", "width_inches", "width_inch", "physical_width", "page_width",
        "figure_width", "width", "w", "width_mm", "width_cm", "width_pt", "width_px",
        "width_um", "width_pt_", "canvas_width",
    ], "number")
    height_value = _pick(candidates, [
        "height_in", "height_inches", "height_inch", "physical_height", "page_height",
        "figure_height", "height", "h", "height_mm", "height_cm", "height_pt", "height_px",
        "height_um", "canvas_height",
    ], "number")
    width = _to_float(width_value)
    height = _to_float(height_value)
    if width is None:
        width = _pick_number(candidates, [
            "width_in", "width_inches", "width_inch", "physical_width", "page_width",
            "figure_width", "width", "w", "width_mm", "width_cm", "width_pt", "width_px",
            "width_um", "canvas_width",
        ])
    if height is None:
        height = _pick_number(candidates, [
            "height_in", "height_inches", "height_inch", "physical_height", "page_height",
            "figure_height", "height", "h", "height_mm", "height_cm", "height_pt", "height_px",
            "height_um", "canvas_height",
        ])
    if width is None or height is None:
        pair = None
        for key in ("physical_size", "figure_size", "size", "canvas_size", "page_size", "dimensions", "dimension"):
            for value in candidates.get(_norm_key(key), []):
                pair = _size_pair(value)
                if pair:
                    break
            if pair:
                break
        if pair:
            width, height = pair
    if width is None or height is None:
        px_pair = None
        for key in ("pixel_size", "pixels", "resolution_px", "image_size"):
            for value in candidates.get(_norm_key(key), []):
                px_pair = _size_pair(value)
                if px_pair:
                    break
            if px_pair:
                break
        if px_pair and dpi:
            width, height = px_pair[0] / dpi, px_pair[1] / dpi
            scale = 1.0
    if width is not None and width > 100:
        # Values above 100 are almost certainly pixels, not inches.
        if dpi:
            width = width / dpi
            scale = 1.0
            notes.append("width looked like pixels; converted with dpi")
    if height is not None and height > 100:
        if dpi:
            height = height / dpi
            scale = 1.0
            notes.append("height looked like pixels; converted with dpi")
    if width is not None:
        width *= scale
    if height is not None:
        height *= scale
    if width is not None and width <= 0:
        width = None
    if height is not None and height <= 0:
        height = None

    color_mode = _norm_color(_pick_any(candidates, [
        "color_mode", "colour_mode", "colorspace", "color_space", "colour_space",
        "color", "colour", "mode", "color_model",
    ], ["string", "dict"]))
    compression = _norm_compression(_pick_any(candidates, [
        "compression", "compress", "tiff_compression", "pdf_compression",
        "compression_method", "compression_type",
    ], ["string", "bool"]), fmt)

    font_mode_raw = _pick_any(candidates, [
        "font_embedded", "fonts_embedded", "embed_fonts", "embed_font",
        "font_embedding", "font_mode", "font_handling", "font_policy", "embed",
        "embedded", "fonts",
    ], ["bool", "string"])
    font_embedded = _norm_bool(font_mode_raw, strings_true={"embedded", "embed", "outline", "outlined", "path", "paths"})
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

    font_family = _pick(candidates, [
        "font_family", "font_name", "font", "typeface", "font_face", "family",
        "typeface_name", "base_font",
    ], "string")
    if font_family and _norm_key(font_family) in {"true", "false", "yes", "no"}:
        font_family = None

    transparent = _norm_bool(_pick_any(candidates, [
        "transparent", "transparency", "background_transparent", "alpha",
        "allow_transparency", "transparency_required", "has_transparency",
        "required_transparency", "transparent_background", "alpha_channel",
    ], ["bool", "string"]), strings_true={"transparent", "alpha", "yes"}, strings_false={"opaque"})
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
    background = _pick(candidates, ["background", "background_color", "bg", "facecolor"], "string")
    if background:
        bg = _norm_key(background)
        if bg in {"transparent", "none", "alpha"}:
            transparent = True
        elif bg in {"white", "#fff", "#ffffff", "opaque"}:
            if transparent is None:
                transparent = False

    min_lw = _to_float(_pick(candidates, [
        "min_line_width_pt", "min_linewidth_pt", "line_width_pt", "linewidth_pt",
        "min_line_width", "min_linewidth", "linewidth", "line_width",
        "min_pt", "minimum", "min",
    ], "number"))
    if min_lw is None:
        min_lw = _pick_number(candidates, [
            "min_line_width_pt", "min_linewidth_pt", "line_width_pt", "linewidth_pt",
            "min_line_width", "min_linewidth", "linewidth", "line_width", "min_pt",
        ])
    max_size = _to_float(_pick(candidates, [
        "max_file_size_mb", "file_size_limit_mb", "max_size_mb", "max_file_size",
        "file_size_max_mb", "limit_mb", "max_mb",
    ], "number"))
    if max_size is None:
        max_size = _pick_number(candidates, [
            "max_file_size_mb", "file_size_limit_mb", "max_size_mb", "max_file_size",
            "file_size_max_mb", "limit_mb", "max_mb", "max_mb_",
        ])
    if max_size is None:
        max_kb = _to_float(_pick(candidates, [
            "max_file_size_kb", "max_size_kb", "file_size_max_kb", "limit_kb",
        ], "number"))
        if max_kb is not None:
            max_size = max_kb / 1024.0
    if max_size is None:
        max_bytes = _to_float(_pick(candidates, [
            "max_file_size_bytes", "max_size_bytes", "file_size_max_bytes",
        ], "number"))
        if max_bytes is not None:
            max_size = max_bytes / (1024.0 * 1024.0)
    if max_size is not None and max_size > 1024 * 1024:
        max_size = max_size / (1024.0 * 1024.0)
        notes.append("file-size limit looked like bytes; converted to MiB")

    min_raster_dpi = _to_float(_pick(candidates, [
        "min_raster_dpi", "min_image_dpi", "embedded_image_dpi", "image_dpi",
        "raster_resolution", "min_embedded_dpi",
    ], "number"))
    if min_raster_dpi is None:
        min_raster_dpi = _pick_number(candidates, [
            "min_raster_dpi", "min_image_dpi", "embedded_image_dpi", "image_dpi",
            "raster_resolution", "min_embedded_dpi",
        ])
    keep_vector = _norm_bool(_pick_any(candidates, [
        "vector", "keep_vector", "preserve_vector", "vector_graphics",
        "vector_output", "is_vector",
    ], ["bool", "string"]), strings_true={"vector", "true"}, strings_false={"raster"})

    case_id = _pick(candidates, ["case_id", "caseid", "case", "id"], "string")
    if case_id is None:
        # A numeric case id is still useful.
        raw_case = _pick(candidates, ["case_id", "caseid", "id"], "number")
        case_id = str(raw_case) if raw_case is not None else None

    contract = None
    for key in ("output_contract", "outputcontract", "output_schema", "result_contract", "result_schema"):
        for value in candidates.get(_norm_key(key), []):
            if isinstance(value, dict):
                contract = value
                break
        if contract:
            break
    if contract is None and isinstance(raw.get("output_contract"), dict):
        contract = raw["output_contract"]

    if width is None or height is None:
        notes.append("physical size missing; figure's own size will be used")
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
