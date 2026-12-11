"""Build a truthful preflight report from measurements of the real file."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .requirements import Requirements
from .inspect_file import inspect_file
from .jsonutil import to_jsonable


def _check(
    name: str,
    required: Any,
    measured: Any,
    passed: bool,
    *,
    label: str = "",
    applicable: bool = True,
    tolerance: Any = None,
    method: str = "",
    note: str = "",
) -> dict[str, Any]:
    return {
        "name": name,
        "label": label or name,
        "required": required,
        "measured": measured,
        "pass": bool(passed),
        "applicable": bool(applicable),
        "tolerance": tolerance,
        "method": method or "read from exported file",
        "note": note,
    }


def _within(value: float, target: float, tolerance: float) -> bool:
    return abs(float(value) - float(target)) <= tolerance


def _color_name(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in ("rgb", "srgb", "rgba"):
        return "rgb"
    if text == "cmyk":
        return "cmyk"
    if text in ("gray", "grey", "grayscale", "greyscale", "l"):
        return "gray"
    return text


def _compression_matches(required: str | None, measured: Any, fmt: str) -> tuple[bool, str]:
    if required is None:
        return True, "not required"
    req = str(required).lower()
    if measured is None:
        return False, "compression not reported by the file"
    if isinstance(measured, list):
        values = [str(x).lower() for x in measured]
    else:
        values = [str(measured).lower()]
    if req in ("none", "raw", "uncompressed"):
        if fmt == "eps":
            return True, "EPS is an ASCII PostScript program"
        return (not values or all(v in ("none", "raw", "uncompressed") for v in values)), ""
    if req in ("lzw",):
        return any("lzw" in v for v in values), ""
    if req in ("deflate", "flate", "zip"):
        return any("deflate" in v or "flate" in v or "zip" in v for v in values), ""
    if req in ("jpeg", "jpg"):
        return any("jpeg" in v or "dct" in v for v in values), ""
    if req in ("packbits", "rle"):
        return any("packbits" in v or "rle" in v for v in values), ""
    if req in ("ccitt", "group4"):
        return any("ccitt" in v or "group4" in v for v in values), ""
    return any(req in v for v in values), ""


def build_checks(req: Requirements, metrics: dict[str, Any]) -> list[dict[str, Any]]:
    fmt = (req.fmt or metrics.get("format") or "").lower()
    checks: list[dict[str, Any]] = []

    # File identity.
    expected_name = req.file_name
    if expected_name:
        expected_path = Path(expected_name)
        if not expected_path.suffix:
            expected_path = Path(str(expected_path) + "." + fmt)
        checks.append(_check(
            "file_name", expected_path.as_posix(), Path(str(metrics.get("file", ""))).name,
            Path(str(metrics.get("file", ""))).name == expected_path.name,
            label="file_name", method="basename of the file on disk",
        ))
    checks.append(_check(
        "format", fmt, metrics.get("format"), (metrics.get("format") or "").lower() == fmt,
        label="file format", method="extension and file header/reader",
    ))

    # Readability.
    checks.append(_check(
        "readable", True, bool(metrics.get("readable")),
        bool(metrics.get("readable")), label="file can be opened",
        method="format reader",
    ))
    render_ok = metrics.get("render_ok")
    checks.append(_check(
        "render_ok", True, render_ok, bool(render_ok),
        label="file can be rendered", method="renderer/reader open",
        note="" if render_ok else "renderer could not open the file",
    ))
    if metrics.get("is_blank") is not None:
        checks.append(_check(
            "non_blank", True, not bool(metrics.get("is_blank")),
            not bool(metrics.get("is_blank")),
            label="figure is not blank", method="non-background pixel fraction",
            note=f"content_fraction={metrics.get('content_fraction')}",
        ))

    # Physical size.
    if req.width_in is not None and req.height_in is not None:
        measured_w = metrics.get("width_in")
        measured_h = metrics.get("height_in")
        tol_w = max(0.02, abs(req.width_in) * 0.005)
        tol_h = max(0.02, abs(req.height_in) * 0.005)
        ok = (
            measured_w is not None and measured_h is not None
            and _within(measured_w, req.width_in, tol_w)
            and _within(measured_h, req.height_in, tol_h)
        )
        checks.append(_check(
            "physical_size",
            {"width_in": round(req.width_in, 4), "height_in": round(req.height_in, 4)},
            {
                "width_in": round(measured_w, 4) if measured_w is not None else None,
                "height_in": round(measured_h, 4) if measured_h is not None else None,
            },
            ok,
            label="physical size (inches)",
            tolerance={"width_in": round(tol_w, 4), "height_in": round(tol_h, 4)},
            method="TIFF pixel size/DPI, PDF MediaBox, or EPS BoundingBox",
        ))

    # Pixel dimensions and resolution.
    if req.fmt == "tiff":
        target = req.target_pixels
        if target:
            px = (metrics.get("width_px"), metrics.get("height_px"))
            ok = px[0] is not None and px[1] is not None and abs(px[0] - target[0]) <= 2 and abs(px[1] - target[1]) <= 2
            checks.append(_check(
                "pixel_size", {"width_px": target[0], "height_px": target[1]},
                {"width_px": px[0], "height_px": px[1]}, ok,
                label="pixel dimensions", tolerance=2,
                method="PIL image size; expected round(inches * dpi)",
            ))
        if req.dpi:
            measured_dpi = metrics.get("effective_dpi")
            if measured_dpi is None:
                measured_dpi = metrics.get("declared_dpi")
                if isinstance(measured_dpi, list):
                    measured_dpi = min(x for x in measured_dpi if x) if any(measured_dpi) else None
            tol = max(1.0, float(req.dpi) * 0.015)
            checks.append(_check(
                "resolution_dpi", float(req.dpi), round(float(measured_dpi), 2) if measured_dpi else None,
                measured_dpi is not None and _within(float(measured_dpi), float(req.dpi), tol),
                label="effective resolution (dpi)", tolerance=round(tol, 2),
                method="pixels / requested physical size (not the header tag alone)",
            ))
    else:
        # Vector formats have no intrinsic resolution.  If the case asks for a
        # raster resolution, only embedded images can be checked.
        if req.dpi:
            checks.append(_check(
                "resolution_dpi", float(req.dpi), "n/a (vector format)", True,
                label="raster resolution (dpi)", applicable=False,
                note="PDF/EPS are vector; the value is not a page property",
            ))

    # Color mode.
    if req.color_mode:
        measured_color = _color_name(metrics.get("color_mode"))
        color_note = ""
        if fmt == "eps" and req.color_mode == "cmyk" and metrics.get("image_color_hint") == "colorimage":
            color_note = "vector operators were converted to CMYK; embedded raster image data may still be RGB"
        checks.append(_check(
            "color_mode", req.color_mode, measured_color,
            measured_color == req.color_mode,
            label="color mode", method="TIFF mode / PDF color operators / EPS color operators",
            note=color_note,
        ))
        if fmt == "eps" and req.color_mode == "cmyk" and metrics.get("image_color_hint") == "colorimage":
            checks.append(_check(
                "embedded_image_colorspace", "CMYK image data",
                "RGB colorimage data (not converted)",
                False,
                label="embedded raster colour space",
                method="EPS image operator and converted PDF color space",
                note="the EPS vector operators are CMYK but the embedded bitmap remains RGB",
            ))
        if fmt == "eps" and req.color_mode == "cmyk" and metrics.get("image_color_hint") == "colorimage":
            checks.append(_check(
                "embedded_image_colorspace", "CMYK image data",
                "RGB colorimage (not converted)", False,
                label="embedded raster colour space",
                method="EPS colorimage scan",
                note="vector operators were converted; the embedded raster remains RGB",
            ))

    # Compression.
    if req.compression is not None:
        ok, note = _compression_matches(req.compression, metrics.get("compression"), fmt)
        checks.append(_check(
            "compression", req.compression, metrics.get("compression"), ok,
            label="compression", method="TIFF compression tag / PDF stream filters / EPS encoding",
            note=note,
        ))

    # Fonts.
    if req.fmt in ("pdf", "eps") and req.font_mode != "none":
        measured_embedded = metrics.get("fonts_embedded")
        font_count = int(metrics.get("font_count") or 0)
        if font_count == 0:
            checks.append(_check(
                "font_embedded", True, "n/a (no text/fonts)", True,
                label="fonts embedded", applicable=False,
                note="the figure contains no text or font resources",
            ))
        elif req.font_mode == "outline":
            ok = bool(metrics.get("vector", False)) and not metrics.get("missing_glyphs")
            checks.append(_check(
                "font_embedded", "outlined or embedded", {
                    "fonts_embedded": measured_embedded,
                    "missing_glyphs": metrics.get("missing_glyphs", []),
                }, ok,
                label="font preservation", method="text outlined to paths or embedded font program",
                note="outline mode is accepted as preservation of glyph shapes",
            ))
        else:
            checks.append(_check(
                "font_embedded", True, measured_embedded,
                measured_embedded is True,
                label="fonts embedded", method="PDF FontFile/Type3 / EPS font resources",
                note="" if measured_embedded is not None else "no text/fonts found",
            ))
    elif req.fmt == "tiff" and req.font_embedded:
        checks.append(_check(
            "font_embedded", True, "n/a (raster format)", True,
            label="fonts embedded", applicable=False,
            note="TIFF contains pixels, not font programs",
        ))

    # Transparency.
    if req.transparent is not None:
        measured_transparent = metrics.get("transparent")
        checks.append(_check(
            "transparency", bool(req.transparent), measured_transparent,
            bool(measured_transparent) == bool(req.transparent),
            label="transparency", method="TIFF alpha band / PDF ExtGState / EPS transparency operators",
        ))

    # Vector preservation.
    if req.keep_vector is not None:
        checks.append(_check(
            "vector", bool(req.keep_vector), bool(metrics.get("vector")),
            bool(metrics.get("vector")) == bool(req.keep_vector),
            label="vector graphics preserved", method="format capability and raster image scan",
        ))

    # Line width.
    if req.min_line_width_pt is not None:
        vector_elements = metrics.get("vector_element_count")
        if vector_elements == 0:
            checks.append(_check(
                "min_line_width_pt", float(req.min_line_width_pt), "n/a (no stroked vector elements)",
                True, label="minimum line width (pt)", applicable=False,
                note="the figure has no lines, patches or collections to measure",
            ))
        else:
            measured_lw = metrics.get("min_line_width_pt")
            tol = 0.02
            checks.append(_check(
                "min_line_width_pt", float(req.min_line_width_pt),
                round(float(measured_lw), 4) if measured_lw is not None else None,
                measured_lw is not None and float(measured_lw) >= float(req.min_line_width_pt) - tol,
                label="minimum line width (pt)", tolerance=tol,
                method=metrics.get("line_width_source") or "content stream / applied line widths",
                note="" if measured_lw is not None else "line width could not be measured from this format",
            ))

    # Embedded raster resolution.
    if req.min_raster_dpi is not None:
        images = int(metrics.get("raster_image_count") or 0)
        measured_raster = metrics.get("min_raster_dpi")
        if images == 0:
            checks.append(_check(
                "min_raster_dpi", float(req.min_raster_dpi), "n/a (no embedded raster)",
                True, label="embedded raster resolution (dpi)", applicable=False,
                note="no embedded raster images",
            ))
        else:
            checks.append(_check(
                "min_raster_dpi", float(req.min_raster_dpi),
                round(float(measured_raster), 2) if measured_raster else None,
                measured_raster is not None and float(measured_raster) >= float(req.min_raster_dpi) * 0.99,
                label="embedded raster resolution (dpi)", tolerance="1%",
                method="image pixels / placed size",
            ))

    # File size.
    if req.max_file_size_mb is not None:
        measured_mb = float(metrics.get("file_size_mb") or 0)
        checks.append(_check(
            "max_file_size_mb", float(req.max_file_size_mb), round(measured_mb, 6),
            measured_mb <= float(req.max_file_size_mb) + 1e-6,
            label="file size (MiB)", method="os.stat of the final file",
        ))

    # Visual completeness.
    clipping = metrics.get("text_clipping")
    checks.append(_check(
        "text_clipping", False, clipping, clipping is not True,
        label="no clipped text", applicable=clipping is not None,
        method="text bounding boxes against page/figure bounds",
        note="" if clipping is not None else "text bounds not available without a PDF text engine",
    ))
    missing = metrics.get("missing_glyphs") or []
    checks.append(_check(
        "missing_glyphs", [], missing, not missing,
        label="no missing glyphs", method="matplotlib draw warnings and font coverage",
    ))
    if fmt == "tiff" and metrics.get("edge_content"):
        checks.append(_check(
            "edge_content", False, True, True,
            label="content touches outer pixel", applicable=False,
            method="pixel scan of the outermost row/column",
            note="possible full-bleed image or a tight crop; inspect visually",
        ))

    return checks


def build_preflight(path: Path, req: Requirements, prep: dict[str, Any] | None = None) -> dict[str, Any]:
    metrics = inspect_file(path, req, prep)
    checks = build_checks(req, metrics)
    applicable = [c for c in checks if c.get("applicable", True)]
    all_pass = all(c["pass"] for c in applicable)
    by_name = {c["name"]: c for c in checks}
    aliases = {
        "size": "physical_size",
        "physical_size_in": "physical_size",
        "dpi": "resolution_dpi",
        "resolution": "resolution_dpi",
        "colorspace": "color_mode",
        "colour_mode": "color_mode",
        "font_embedding": "font_embedded",
        "fonts_embedded": "font_embedded",
        "alpha": "transparency",
        "line_width": "min_line_width_pt",
        "min_linewidth": "min_line_width_pt",
        "line_width_pt": "min_line_width_pt",
        "file_size": "max_file_size_mb",
        "file_size_mb": "max_file_size_mb",
        "size_limit": "max_file_size_mb",
        "renderable": "render_ok",
        "readable_file": "readable",
        "no_clipping": "text_clipping",
        "glyphs": "missing_glyphs",
    }
    for alias, target in aliases.items():
        if target in by_name and alias not in by_name:
            by_name[alias] = by_name[target]
    return {
        "schema_version": "figure-export-preflight/v1",
        "file": path.name,
        "file_path": str(path),
        "format": req.fmt,
        "case_id": req.case_id,
        "required": {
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
        },
        "metrics": metrics,
        "checks": checks,
        "checks_by_name": by_name,
        "all_pass": all_pass,
        "pass": all_pass,
        "ok": all_pass,
        "applicable_check_count": len(applicable),
        "passed_check_count": sum(1 for c in applicable if c["pass"]),
        "failed_checks": [c["name"] for c in applicable if not c["pass"]],
        "summary": {
            c["name"]: {
                "required": c["required"],
                "measured": c["measured"],
                "pass": c["pass"],
                "applicable": c["applicable"],
            }
            for c in checks
        },
        "requirements_raw": req.raw,
        "notes": list(req.notes),
    }


def write_preflight(report: dict[str, Any], path: Path) -> None:
    path.write_text(json.dumps(to_jsonable(report), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
