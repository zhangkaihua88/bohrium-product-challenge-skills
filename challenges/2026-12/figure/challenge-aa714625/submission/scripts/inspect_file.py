"""Measure the actual exported file.

Every number in ``preflight.json`` comes from this module reading the final
file on disk.  No header value is trusted when it can be checked against the
pixel dimensions or the PDF page geometry.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import subprocess
import zlib
from pathlib import Path
from typing import Any

from .requirements import Requirements


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _norm_compression(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().lower()
    mapping = {
        "raw": "none",
        "1": "none",
        "none": "none",
        "uncompressed": "none",
        "tiff_lzw": "lzw",
        "lzw": "lzw",
        "5": "lzw",
        "tiff_adobe_deflate": "deflate",
        "adobe_deflate": "deflate",
        "deflate": "deflate",
        "zip": "deflate",
        "8": "deflate",
        "32946": "deflate",
        "packbits": "packbits",
        "32773": "packbits",
        "rle": "packbits",
        "jpeg": "jpeg",
        "7": "jpeg",
        "group4": "ccitt",
        "tiff_ccitt": "ccitt",
        "4": "ccitt",
        "flate": "flate",
        "flatedecode": "flate",
        "dctdecode": "jpeg",
        "lzwdecode": "lzw",
        "ccittfaxdecode": "ccitt",
    }
    return mapping.get(text, text)


def _read_pdf_filters(data: bytes) -> list[str]:
    filters: list[str] = []
    for match in re.finditer(rb"/Filter\s*(?:\[\s*)?/([A-Za-z0-9]+)", data):
        name = match.group(1).decode("latin-1")
        if name not in filters:
            filters.append(name)
    return filters


def _pdf_streams(data: bytes) -> list[bytes]:
    """Return decompressed PDF streams where possible."""
    streams: list[bytes] = []
    pattern = re.compile(rb"stream\r?\n")
    pos = 0
    while True:
        match = pattern.search(data, pos)
        if not match:
            break
        start = match.end()
        end = data.find(b"endstream", start)
        if end < 0:
            break
        chunk = data[start:end]
        # Trim the EOL that precedes endstream.
        # A deflate checksum can itself end in a CR or LF. zlib accepts the
        # trailing PDF delimiter. Never rstrip arbitrary binary stream bytes.
        # Look backwards for the object dictionary to see the filter.
        header_start = max(0, match.start() - 2000)
        header = data[header_start : match.start()]
        if b"FlateDecode" in header:
            try:
                chunk = zlib.decompress(chunk)
            except Exception:
                pass
        elif b"ASCII85Decode" in header:
            try:
                import base64

                chunk = base64.a85decode(chunk, adobe=True)
            except Exception:
                pass
        if b"FlateDecode" not in header:
            chunk = chunk.removesuffix(b"\n").removesuffix(b"\r")
        streams.append(chunk)
        pos = end + 9
    return streams


def _pdf_media_box(data: bytes) -> tuple[float, float, float, float] | None:
    match = re.search(
        rb"/MediaBox\s*\[\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*\]",
        data,
    )
    if not match:
        return None
    return tuple(float(x) for x in match.groups())  # type: ignore[return-value]


def _pdf_fonts(data: bytes) -> dict[str, Any]:
    # PDF output from Matplotlib stores descriptors separately and CID fonts
    # as children of composite Type0 fonts. Follow links inside each object.
    objects = {
        m[1]: m[2].split(b"stream", 1)[0]
        for m in re.finditer(rb"(?m)^(\d+)\s+\d+\s+obj\b(.*?)endobj", data, re.S)
    }

    def embedded(obj, seen):
        if re.search(rb"/FontFile[23]?\b|/CharProcs\b", obj):
            return True
        refs = re.findall(rb"/(?:FontDescriptor|DescendantFonts)\s*\[?\s*(\d+)\s+\d+\s+R", obj)
        return any(embedded(objects[n], seen | {n}) for n in refs if n in objects and n not in seen)

    fonts = []
    for number, obj in objects.items():
        if not re.search(rb"/Type\s*/Font\b", obj):
            continue
        st = re.search(rb"/Subtype\s*/([A-Za-z0-9]+)", obj)
        base = re.search(rb"/BaseFont\s*/([^\s/<>\[\]()]+)", obj)
        fonts.append(
            {
                "subtype": st[1].decode() if st else "unknown",
                "base_font": re.sub(r"^[A-Z]{6}\+", "", base[1].decode("latin-1")) if base else "",
                "embedded": embedded(obj, {number}),
            }
        )
    merged: dict[str, dict[str, Any]] = {}
    for font in fonts:
        base = font["base_font"] or f"<{font['subtype']}>"
        if base not in merged:
            merged[base] = {
                "subtype": font["subtype"],
                "base_font": font["base_font"],
                "embedded": font["embedded"],
            }
        else:
            merged[base]["embedded"] = merged[base]["embedded"] or font["embedded"]
    values = list(merged.values())
    if values:
        all_embedded = all(f["embedded"] for f in values)
    else:
        all_embedded = None
    return {
        "count": len(values),
        "embedded_count": sum(1 for f in values if f["embedded"]),
        "all_embedded": all_embedded,
        "fonts": values[:50],
    }


def _pdf_color_mode(data: bytes) -> str | None:
    cmyk = len(re.findall(rb"/DeviceCMYK\b|/ICCBased\b[^>]{0,200}/N\s*4\b", data))
    rgb = len(re.findall(rb"/DeviceRGB\b", data))
    gray = len(re.findall(rb"/DeviceGray\b", data))
    # Matplotlib often relies on the default DeviceRGB/DeviceGray colour
    # spaces and writes only the ``rg``/``g`` operators.  Count those too.
    stream_rgb = stream_gray = stream_cmyk = 0
    for stream in _pdf_streams(data):
        if not re.search(rb"(?:^|\s)(?:BT|re|m|rg|k|K|RG|G|g)\s", stream):
            continue
        stream_rgb += len(re.findall(rb"(?<![\w.])(?:rg|RG)(?:\s|$)", stream))
        stream_gray += len(re.findall(rb"(?<![\w.])(?:g|G)(?:\s|$)", stream))
        stream_cmyk += len(re.findall(rb"(?<![\w.])(?:k|K)(?:\s|$)", stream))
    cmyk += stream_cmyk
    rgb += stream_rgb
    gray += stream_gray
    if cmyk and cmyk >= max(rgb, gray):
        return "cmyk"
    if rgb:
        return "rgb"
    if gray:
        return "gray"
    return None


def _pdf_transparency(data: bytes) -> bool:
    """Detect transparency without treating unused ExtGState definitions as use."""
    used_states: set[bytes] = set()
    for stream in _pdf_streams(data):
        for match in re.finditer(rb"/([A-Za-z0-9]+)\s+gs\b", stream):
            used_states.add(match.group(1))
    for name in used_states:
        pattern = re.compile(
            rb"/" + re.escape(name) + rb"\s*<<(.{0,800}?)>>",
            re.DOTALL,
        )
        for match in pattern.finditer(data):
            for opacity in re.finditer(rb"/(?:ca|CA)\s+([\d.]+)", match.group(1)):
                try:
                    if float(opacity.group(1)) < 0.999:
                        return True
                except ValueError:
                    pass
    # A soft mask is meaningful only when actually referenced by an object.
    if re.search(rb"/SMask\s+\d+\s+\d+\s+R\b", data):
        return True
    return False


def _pdf_line_widths(data: bytes) -> list[float]:
    widths: list[float] = []
    for stream in _pdf_streams(data):
        if b" w" not in stream:
            continue
        for match in re.finditer(rb"(?<![\w.])(\d*\.?\d+)\s+w(?:\s|$)", stream):
            try:
                value = float(match.group(1))
                if 0.0 < value < 1000.0:
                    widths.append(value)
            except ValueError:
                pass
    return sorted(set(round(w, 4) for w in widths))


def _pdf_image_info(data: bytes) -> list[dict[str, Any]]:
    images: list[dict[str, Any]] = []
    for match in re.finditer(rb"/Subtype\s*/Image\b", data):
        window = data[max(0, match.start() - 800) : match.start() + 1200]
        width = re.search(rb"/Width\s+(\d+)", window)
        height = re.search(rb"/Height\s+(\d+)", window)
        if width and height:
            images.append({"width_px": int(width.group(1)), "height_px": int(height.group(1))})
    # In native Matplotlib PDFs image XObjects are placed by a local cm/Do pair.
    assigned = {}
    for key, n in re.findall(rb"/(I\d+)\s+(\d+)\s+0\s+R", data):
        obj = re.search(rb"(?m)^" + n + rb"\s+0\s+obj\b(.*?)stream", data, re.S)
        if not obj:
            continue
        w = re.search(rb"/Width\s+(\d+)", obj[1])
        h = re.search(rb"/Height\s+(\d+)", obj[1])
        if w and h:
            assigned[key] = int(w[1]), int(h[1])
    placed = []
    for stream in _pdf_streams(data):
        for m in re.finditer(rb"((?:[-.\d]+\s+){6})cm\s+/(I\d+)\s+Do\b", stream):
            if m[2] not in assigned:
                continue
            w, h = assigned[m[2]]
            a, b, c, d, _, _ = map(float, m[1].split())
            if math.hypot(a, b) * math.hypot(c, d):
                placed.append(
                    dict(
                        width_px=w,
                        height_px=h,
                        effective_dpi=min(w * 72 / math.hypot(a, b), h * 72 / math.hypot(c, d)),
                    )
                )
    return placed if placed and len(placed) >= len(assigned) else images


def _pdf_pymupdf_metrics(path: Path) -> dict[str, Any] | None:
    if os.environ.get("EXPORT_DISABLE_PYMUPDF", "").lower() in {"1", "true", "yes", "on"}:
        return None
    try:
        import fitz  # type: ignore
    except Exception:
        return None
    try:
        doc = fitz.open(str(path))
        page = doc[0]
        rect = page.rect
        result: dict[str, Any] = {
            "page_count": doc.page_count,
            "page_width_pt": rect.width,
            "page_height_pt": rect.height,
            "render_ok": True,
        }
        # Fonts: PyMuPDF reports ext, type and embedded flag.
        fonts = []
        for font in page.get_fonts(full=True):
            # (xref, ext, type, basefont, name, encoding, referencer)
            embedded = None
            try:
                extracted = doc.extract_font(font[0])
                embedded = bool(extracted and extracted[3])
            except Exception:
                embedded = None
            fonts.append(
                {
                    "xref": font[0],
                    "ext": font[1],
                    "type": font[2],
                    "base_font": font[3],
                    "embedded": embedded,
                }
            )
        result["fonts"] = fonts
        result["embedded_font_count"] = sum(1 for f in fonts if f.get("embedded"))
        result["font_count"] = len(fonts)
        result["all_fonts_embedded"] = all(f.get("embedded") for f in fonts) if fonts else None

        images = []
        for info in page.get_image_info(xrefs=True):
            bbox = fitz.Rect(info["bbox"])
            width_px, height_px = info.get("width"), info.get("height")
            dpi_x = dpi_y = None
            tr = info.get("transform")
            dims = (math.hypot(*tr[:2]), math.hypot(*tr[2:4])) if tr else (bbox.width, bbox.height)
            if width_px and dims[0] > 0:
                dpi_x = width_px / (dims[0] / 72.0)
            if height_px and dims[1] > 0:
                dpi_y = height_px / (dims[1] / 72.0)
            images.append(
                {
                    "width_px": width_px,
                    "height_px": height_px,
                    "bbox": [bbox.x0, bbox.y0, bbox.x1, bbox.y1],
                    "colorspace": info.get("cs-name"),
                    "effective_dpi": (
                        min(x for x in (dpi_x, dpi_y) if x) if (dpi_x or dpi_y) else None
                    ),
                }
            )
        result["images"] = images

        # Text clipping: a text block's bbox outside the page is a hard signal.
        clipped = []
        for block in page.get_text("dict", clip=fitz.INFINITE_RECT(), flags=0).get("blocks", []):
            if block.get("type") != 0:
                continue
            bbox = fitz.Rect(block.get("bbox"))
            if (
                bbox.x0 < -1
                or bbox.y0 < -1
                or bbox.x1 > rect.width + 1
                or bbox.y1 > rect.height + 1
            ):
                clipped.append([bbox.x0, bbox.y0, bbox.x1, bbox.y1])
        result["text_blocks_outside_page"] = clipped
        result["text_clipping"] = bool(clipped)
        try:
            pix = page.get_pixmap(dpi=90)
            alpha_page = page.get_pixmap(dpi=54, alpha=True)
            import numpy as np

            alpha = np.frombuffer(alpha_page.samples, dtype=np.uint8).reshape(
                alpha_page.height, alpha_page.width, 4
            )[:, :, 3]
            interior = alpha[1:-1, 1:-1] if min(alpha.shape) > 2 else alpha
            result["transparent_background"] = bool(interior.min() < 250)
            samples = pix.samples
            if samples:
                non_white = sum(1 for value in samples if value < 245)
                result["content_fraction"] = round(non_white / max(1, len(samples)), 6)
                result["is_blank"] = result["content_fraction"] < 0.0005
        except Exception:
            pass

        # Line widths from vector drawings.
        widths: list[float] = []
        transparency_used = False
        try:
            drawings = page.get_drawings()
            result["drawing_count"] = len(drawings)
            result["stroke_count"] = sum(d.get("type") in ("s", "fs") for d in drawings)
            result["painted_vector_count"] = sum(
                not (
                    d.get("type") == "f"
                    and d.get("fill") in ((1.0, 1.0, 1.0), (1.0,), (0.0, 0.0, 0.0, 0.0))
                    and d["rect"].get_area() >= rect.get_area() * 0.98
                )
                for d in drawings
            )
            for drawing in drawings:
                width = drawing.get("width")
                if width is not None and width > 0:
                    widths.append(float(width))
                for key in ("fill_opacity", "stroke_opacity"):
                    opacity = drawing.get(key)
                    if opacity is not None and float(opacity) < 0.999:
                        transparency_used = True
        except Exception:
            result["drawing_count"] = 0
        result["transparent"] = transparency_used
        try:
            result["text_chars"] = len(page.get_text("text").strip())
        except Exception:
            result["text_chars"] = 0
        if widths:
            result["line_widths_pt"] = sorted(set(round(w, 4) for w in widths))
        doc.close()
        return result
    except Exception:
        return None


def _tiff_content_fraction(image: Any) -> float:
    try:
        from PIL import Image

        if image.mode in ("RGBA", "LA"):
            # Composite onto white first: an RGBA image with alpha=255 and a
            # white RGB plane is still blank.  Counting alpha visibility alone
            # misclassified it as content.
            rgba = image.convert("RGBA")
            background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            gray = Image.alpha_composite(background, rgba).convert("L")
        else:
            gray = image.convert("L")
        hist = gray.histogram()
        total = max(1, sum(hist))
        dark = sum(hist[:250]) if len(hist) > 250 else sum(hist)
        return dark / total
    except Exception:
        return 1.0


def inspect_tiff(
    path: Path, req: Requirements, prep: dict[str, Any] | None = None
) -> dict[str, Any]:
    from PIL import Image

    metrics: dict[str, Any] = {"readable": False, "render_ok": False}
    try:
        image = Image.open(path)
        image.load()
        metrics.update(
            {
                "readable": True,
                "render_ok": True,
                "width_px": image.width,
                "height_px": image.height,
                "mode": image.mode,
                "bits_per_sample": image.tag_v2.get(258, [1] if image.mode == "1" else None),
                "frames": getattr(image, "n_frames", 1),
            }
        )
        dpi = image.info.get("dpi")
        if isinstance(dpi, (tuple, list)) and len(dpi) >= 2:
            dpi_x, dpi_y = float(dpi[0]), float(dpi[1])
        elif isinstance(dpi, (int, float)):
            dpi_x = dpi_y = float(dpi)
        else:
            dpi_x = dpi_y = None
        metrics["declared_dpi"] = [dpi_x, dpi_y]
        if dpi_x and dpi_y:
            metrics["declared_width_in"] = image.width / dpi_x
            metrics["declared_height_in"] = image.height / dpi_y
            # The DPI tag defines the physical size of a TIFF.  Keep this
            # independent from the requested size so a doctored header cannot
            # make the physical-size check pass by construction.
            metrics["width_in"] = metrics["declared_width_in"]
            metrics["height_in"] = metrics["declared_height_in"]
        if req.width_in and req.height_in:
            metrics["effective_dpi_x"] = image.width / req.width_in
            metrics["effective_dpi_y"] = image.height / req.height_in
            metrics["effective_dpi"] = min(metrics["effective_dpi_x"], metrics["effective_dpi_y"])
        elif dpi_x and dpi_y:
            metrics["effective_dpi_x"] = dpi_x
            metrics["effective_dpi_y"] = dpi_y
            metrics["effective_dpi"] = min(dpi_x, dpi_y)
        metrics["color_mode"] = _mode_to_color(image.mode)
        metrics["has_alpha"] = image.mode in ("RGBA", "LA") or "transparency" in image.info
        metrics["transparent"] = bool(
            "transparency" in image.info and image.mode not in ("RGBA", "LA")
        )
        if metrics["has_alpha"]:
            try:
                alpha = image.convert("RGBA").getchannel("A")
                lo, hi = alpha.getextrema()
                center = alpha.getpixel((image.width // 2, image.height // 2))
                metrics["alpha_min"] = int(lo)
                metrics["alpha_max"] = int(hi)
                metrics["alpha_center"] = int(center)
                # An alpha band that is fully opaque is not transparency.
                metrics["transparent"] = bool(int(lo) < 255)
            except Exception:
                pass
        metrics["compression"] = _norm_compression(image.info.get("compression"))
        metrics["compression_raw"] = image.info.get("compression")
        metrics["band_count"] = len(image.getbands())
        metrics["bands"] = list(image.getbands())
        content_fraction = _tiff_content_fraction(image)
        metrics["content_fraction"] = round(float(content_fraction), 6)
        metrics["is_blank"] = bool(content_fraction < 0.001)
        if metrics["is_blank"]:
            metrics["vector_element_count"] = 0
        # An edge check catches content that reaches the outermost pixel.  It
        # is a warning signal, not proof of text clipping.
        metrics["edge_content"] = _tiff_edge_content(image)
        metrics["vector"] = False
        metrics["raster_image_count"] = 1
        metrics["min_raster_dpi"] = metrics.get("effective_dpi")
        if prep:
            from .strokes import estimate

            sample = estimate(image, prep.get("stroke_coordinates"), dpi_x)
            metrics["stroke_sample"] = sample
            metrics["min_line_width_pt"] = sample.get("sample_p10_pt")
            metrics["line_width_source"] = sample.get("method", "no reliable stroke profile")
            metrics["vector_element_count"] = sample.get("sample_count", 0)
            metrics["missing_glyphs"] = [
                w for w in prep.get("warnings", []) if "glyph" in w.lower()
            ]
            layout = prep.get("layout_fit") or {}
            if layout.get("fits") is not None:
                if layout.get("fits"):
                    metrics["text_clipping"] = False
                    metrics["text_clipping_source"] = "text artist bounds fit before rasterization"
                else:
                    metrics["text_clipping"] = bool(metrics.get("edge_content"))
                    metrics["text_clipping_source"] = "edge pixel scan after canvas fit"
        image.close()
    except Exception as exc:
        metrics["error"] = str(exc)
    return metrics


def _mode_to_color(mode: str) -> str:
    mode = mode.upper()
    if "CMYK" in mode:
        return "cmyk"
    if mode in ("L", "LA", "1", "I", "F"):
        return "gray"
    return "rgb"


def _tiff_edge_content(image: Any) -> bool:
    try:
        from PIL import Image

        thumb = image.convert("L")
        width, height = thumb.size
        if width < 4 or height < 4:
            return False
        pixels = thumb.load()
        threshold = 245
        border = []
        for x in range(width):
            border.append(pixels[x, 0])
            border.append(pixels[x, height - 1])
        for y in range(height):
            border.append(pixels[0, y])
            border.append(pixels[width - 1, y])
        dark = sum(1 for value in border if value < threshold)
        return dark > max(2, len(border) // 500)
    except Exception:
        return False


def inspect_pdf(
    path: Path, req: Requirements, prep: dict[str, Any] | None = None
) -> dict[str, Any]:
    data = path.read_bytes()
    metrics: dict[str, Any] = {"readable": data.startswith(b"%PDF-"), "render_ok": False}
    box = _pdf_media_box(data)
    if box:
        llx, lly, urx, ury = box
        metrics["page_width_pt"] = urx - llx
        metrics["page_height_pt"] = ury - lly
        metrics["width_in"] = (urx - llx) / 72.0
        metrics["height_in"] = (ury - lly) / 72.0
    fonts = _pdf_fonts(data)
    metrics.update(
        {
            "font_count": fonts["count"],
            "embedded_font_count": fonts["embedded_count"],
            "fonts_embedded": fonts["all_embedded"],
            "fonts": fonts["fonts"],
        }
    )
    metrics["color_mode"] = _pdf_color_mode(data)
    metrics["filters"] = _read_pdf_filters(data)
    metrics["compression"] = (
        "flate"
        if "FlateDecode" in metrics["filters"]
        else ("none" if not metrics["filters"] else metrics["filters"][0].lower())
    )
    metrics["transparent"] = _pdf_transparency(data)
    metrics["has_alpha"] = metrics["transparent"]
    widths = _pdf_line_widths(data)
    metrics["line_widths_pt"] = widths
    if widths:
        metrics["min_line_width_pt"] = min(widths)
        metrics["line_width_source"] = "PDF content stream w operator"
    images = _pdf_image_info(data)
    metrics["raster_image_count"] = len(images)
    metrics["images"] = images
    if images:
        metrics["min_raster_dpi"] = min(
            (im["effective_dpi"] for im in images if "effective_dpi" in im), default=None
        )
    # Without a PDF renderer, look for vector painting/text operators in the
    # content streams.  A file that only draws image XObjects is a raster page.
    vector_ops = 0
    for stream in _pdf_streams(data):
        vector_ops += len(re.findall(rb"(?<![\w.])(?:m|l|c|v|y|re|S|s|f|F|B|b)(?:\s|$)", stream))
        if b"BT" in stream:
            vector_ops += 1
    metrics["vector_ops"] = vector_ops
    metrics["vector"] = bool(vector_ops) or bool(re.search(rb"/FontFile[23]?\b", data))
    metrics["vector_element_count"] = vector_ops
    metrics["page_count"] = len(re.findall(rb"/Type\s*/Page\b(?!s)", data)) or 1
    structural_ok = bool(
        data.startswith(b"%PDF-")
        and b"%%EOF" in data
        and (b"startxref" in data or b"/Type /Catalog" in data or b"/Type/Catalog" in data)
    )
    metrics["structure_ok"] = structural_ok
    metrics["readable"] = structural_ok
    metrics["render_ok"] = None
    metrics["render_ok_source"] = (
        "PDF structure (header, xref/catalog, EOF); no rasterizer available"
    )
    metrics["is_blank"] = vector_ops == 0 and int(metrics.get("raster_image_count") or 0) == 0
    metrics["content_fraction"] = None

    if prep:
        metrics["missing_glyphs"] = [w for w in prep.get("warnings", []) if "glyph" in w.lower()]
        if not prep.get("source_has_visible_vectors") and images:
            metrics["vector"] = False
            metrics["vector_element_count"] = 0

    mu = _pdf_pymupdf_metrics(path)
    if mu:
        metrics["render_ok"] = "content_fraction" in mu
        metrics["render_ok_source"] = "PyMuPDF opened and rasterized the page"
        metrics["pymupdf"] = mu
        if mu.get("transparent") is not None:
            metrics["transparent"] = bool(mu["transparent"]) or bool(metrics.get("transparent"))
            metrics["has_alpha"] = metrics["transparent"]
        if mu.get("page_width_pt"):
            metrics["page_width_pt"] = mu["page_width_pt"]
            metrics["page_height_pt"] = mu["page_height_pt"]
            metrics["width_in"] = mu["page_width_pt"] / 72.0
            metrics["height_in"] = mu["page_height_pt"] / 72.0
        if mu.get("font_count"):
            metrics["font_count"] = mu["font_count"]
            metrics["fonts"] = mu["fonts"]
            if mu.get("all_fonts_embedded") is not None:
                metrics["fonts_embedded"] = mu["all_fonts_embedded"]
                metrics["embedded_font_count"] = mu["embedded_font_count"]
        elif fonts.get("all_embedded") is not None:
            metrics["fonts_embedded"] = fonts["all_embedded"]
            metrics["embedded_font_count"] = fonts["embedded_count"]
        metrics["raster_image_count"] = len(mu.get("images", []))
        if mu.get("images"):
            metrics["images"] = mu["images"]
            dpi_values = [img["effective_dpi"] for img in mu["images"] if img.get("effective_dpi")]
            metrics["min_raster_dpi"] = min(dpi_values) if dpi_values else None
        if "text_clipping" in mu:
            metrics["text_clipping"] = mu["text_clipping"]
            metrics["text_blocks_outside_page"] = mu.get("text_blocks_outside_page", [])
        if mu.get("line_widths_pt"):
            metrics["line_widths_pt"] = mu["line_widths_pt"]
            metrics["min_line_width_pt"] = min(mu["line_widths_pt"])
            metrics["line_width_source"] = "PyMuPDF vector drawings"
        if mu.get("drawing_count") is not None:
            metrics["vector_element_count"] = mu.get("stroke_count", 0)
            metrics["vector"] = bool(mu.get("painted_vector_count") or mu.get("text_chars"))
            if (
                prep
                and prep.get("source_has_visible_vectors") is False
                and mu.get("images")
                and not mu.get("text_chars")
                and not mu.get("stroke_count")
            ):
                metrics["vector"] = False
            metrics["transparent_background"] = mu.get("transparent_background")
            metrics["transparent"] = bool(
                metrics.get("transparent") or mu.get("transparent_background")
            )
            metrics["has_alpha"] = metrics["transparent"]
            metrics["text_chars"] = mu.get("text_chars", 0)
        if mu.get("content_fraction") is not None:
            metrics["content_fraction"] = mu["content_fraction"]
            metrics["is_blank"] = mu.get("is_blank", False)
        if mu.get("content_fraction") is not None:
            metrics["content_fraction"] = mu["content_fraction"]
            metrics["is_blank"] = mu.get("is_blank")
    elif structural_ok and not os.environ.get("EXPORT_DISABLE_PYMUPDF"):
        try:
            import fitz

            metrics["render_ok"] = False
            metrics["render_ok_source"] = "PyMuPDF failed to inspect PDF"
        except ImportError:
            pass
    if "text_clipping" not in metrics:
        if prep and (prep.get("layout_fit") or {}).get("fits") is not None:
            metrics["text_clipping"] = not bool((prep.get("layout_fit") or {}).get("fits"))
            metrics["text_clipping_source"] = "text artist bounds before export"
        else:
            metrics["text_clipping"] = None
    return metrics


def inspect_eps(
    path: Path, req: Requirements, prep: dict[str, Any] | None = None
) -> dict[str, Any]:
    data = path.read_bytes()
    text = data.decode("latin-1", errors="replace")
    metrics: dict[str, Any] = {
        "readable": text.startswith("%!PS-Adobe"),
        "render_ok": ("showpage" in text or "%%Page:" in text) and "%!PS-Adobe" in text,
        "vector": False,
        "raster_image_count": len(re.findall(r"\b(?:color)?image\b", text)),
    }
    match = re.search(r"%%HiResBoundingBox:\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)", text)
    if not match:
        match = re.search(r"%%BoundingBox:\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)", text)
    if match:
        llx, lly, urx, ury = (float(x) for x in match.groups())
        metrics["bottom_left_pt"] = [llx, lly]
        metrics["top_right_pt"] = [urx, ury]
        metrics["page_width_pt"] = urx - llx
        metrics["page_height_pt"] = ury - lly
        metrics["width_in"] = (urx - llx) / 72.0
        metrics["height_in"] = (ury - lly) / 72.0

    # Color mode.
    process = re.search(r"%%DocumentProcessColors:\s*(.*)", text)
    color_mode = None
    if process:
        line = process.group(1).lower()
        if any(word in line for word in ("cyan", "magenta", "yellow")):
            color_mode = "cmyk"
        elif "black" in line:
            color_mode = "gray"
    if color_mode is None:
        cmyk = len(re.findall(r"setcmykcolor", text))
        rgb = len(re.findall(r"setrgbcolor", text))
        gray = len(re.findall(r"setgray", text))
        if cmyk and cmyk >= max(rgb, gray):
            color_mode = "cmyk"
        elif rgb:
            color_mode = "rgb"
        elif gray:
            color_mode = "gray"
        elif re.search(r"\bcolorimage\b", text):
            color_mode = "rgb"
        elif re.search(r"\bimage\b", text):
            color_mode = "gray"
    metrics["color_mode"] = color_mode
    metrics["image_color_hint"] = (
        "colorimage"
        if re.search(r"\bcolorimage\b", text)
        else ("image" if re.search(r"\bimage\b", text) else None)
    )

    # Fonts.
    begin_fonts = len(re.findall(r"%%BeginFont:", text)) + len(
        re.findall(r"%%BeginResource:\s*font", text)
    )
    font_types = [int(x) for x in re.findall(r"/FontType\s+(\d+)", text)]
    findfont = len(re.findall(r"\bfindfont\b", text))
    has_text = bool(re.search(r"\b(?:show|TJ|Tj)\b", text))
    metrics["font_count"] = max(begin_fonts, len(font_types), 1 if findfont else 0)
    metrics["embedded_font_count"] = max(begin_fonts, sum(1 for t in font_types if t in (3, 42)))
    if metrics["font_count"] == 0:
        metrics["fonts_embedded"] = None
    else:
        # All fonts must be embedded, not merely one of several.
        metrics["fonts_embedded"] = metrics["embedded_font_count"] >= metrics["font_count"]
    metrics["font_types"] = font_types

    metrics["transparent"] = bool(re.search(r"\bsetalpha\b|/SMask|/ca\s+0?\.[0-9]", text))
    metrics["has_alpha"] = metrics["transparent"]
    metrics["compression"] = (
        "flate" if "FlateDecode" in text else ("ascii85" if "ASCII85Decode" in text else "none")
    )
    metrics["filters"] = [metrics["compression"]] if metrics["compression"] != "none" else []

    vector_ops = len(
        re.findall(r"\b(?:moveto|lineto|curveto|closepath|fill|stroke|show|glyphshow)\b", text)
    )
    metrics["vector_ops"] = vector_ops
    metrics["vector"] = vector_ops > 0
    metrics["vector_element_count"] = len(re.findall(r"\b(?:stroke|fill|show|glyphshow)\b", text))
    metrics["is_blank"] = vector_ops == 0 and int(metrics.get("raster_image_count") or 0) == 0
    metrics["content_fraction"] = None

    widths = []
    for value in re.findall(r"([\d.]+)\s+setlinewidth", text):
        try:
            widths.append(float(value))
        except ValueError:
            pass
    if widths:
        metrics["line_widths_pt"] = sorted(set(round(w, 4) for w in widths))
        metrics["min_line_width_pt"] = min(widths)
        metrics["line_width_source"] = "EPS setlinewidth operator"
    from .eps_images import read_images, render

    body = text.split("%%EndProlog")[-1]
    images, scale = read_images(body)
    metrics["images"] = images
    metrics["raster_image_count"] = max(len(images), len(re.findall(r"\b(?:color)?image\b", body)))
    metrics["min_raster_dpi"] = min((im["effective_dpi"] for im in images), default=None)
    metrics["image_modes"] = sorted({im["color_mode"] for im in images})
    metrics["placement_scale"] = scale
    strokes = len(re.findall(r"(?m)^\s*stroke\s*$", body))
    metrics["vector_element_count"] = strokes
    metrics["vector"] = bool(
        strokes
        or re.search(r"\b(?:show|glyphshow)\b", body)
        or len(re.findall(r"(?m)^\s*fill\s*$", body)) > 1
    )
    metrics["line_widths_pt"] = sorted(set(round(v * scale, 5) for v in widths if v > 0))
    metrics["min_line_width_pt"] = min(metrics["line_widths_pt"], default=None)
    metrics["line_width_source"] = "positive EPS setlinewidth operators times placement scale"
    metrics["structure_ok"] = metrics["render_ok"] and "%%BoundingBox:" in text
    metrics["readable"] = metrics["structure_ok"]
    if prep and prep.get("source_has_visible_vectors") is False and images and not strokes:
        metrics["vector"] = False
    metrics.update(render(path))
    if metrics.get("render_ok") is False:
        metrics["readable"] = False
    if prep:
        metrics["missing_glyphs"] = [w for w in prep.get("warnings", []) if "glyph" in w.lower()]
        if (prep.get("layout_fit") or {}).get("fits") is not None:
            metrics["text_clipping"] = not bool((prep.get("layout_fit") or {}).get("fits"))
            metrics["text_clipping_source"] = "text artist bounds before export"
        else:
            metrics["text_clipping"] = None
    else:
        metrics["text_clipping"] = None
    return metrics


def _detect_format(path: Path) -> str | None:
    try:
        with open(path, "rb") as fh:
            head = fh.read(16)
    except OSError:
        return None
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"%!PS-Adobe") or head.startswith(b"%!PS"):
        return "eps"
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    if head.startswith(b"\x89PNG"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    return None


def inspect_file(
    path: Path, req: Requirements, prep: dict[str, Any] | None = None
) -> dict[str, Any]:
    fmt = (req.fmt or path.suffix.lstrip(".")).lower()
    try:
        if fmt == "tiff":
            metrics = inspect_tiff(path, req, prep)
        elif fmt == "pdf":
            metrics = inspect_pdf(path, req, prep)
        elif fmt == "eps":
            metrics = inspect_eps(path, req, prep)
        else:
            metrics = {"readable": False, "render_ok": False, "error": f"unsupported format {fmt}"}
    except Exception as exc:
        metrics = {"readable": False, "render_ok": False, "error": f"{type(exc).__name__}: {exc}"}
    metrics["format"] = _detect_format(path)
    metrics["requested_format"] = fmt
    metrics["file"] = (prep or {}).get("relative_file") or path.name
    if prep:
        native = prep.get("source_images") or []
        metrics["source_images"] = native
        metrics["source_visible_vectors"] = prep.get("source_has_visible_vectors")
        metrics["source_min_ppi"] = min(
            (i["native_ppi_before_placement"] for i in native), default=None
        )
        metrics["source_font_available"] = prep.get("requested_font_available")
        if native and metrics.get("min_raster_dpi"):
            metrics["resampled_above_source"] = (
                metrics["min_raster_dpi"] > metrics["source_min_ppi"] * 1.02
            )
    metrics["file_path"] = str(path)
    if prep:
        clipped = int((prep.get("layout_fit") or {}).get("clipped_text_count") or 0)
        metrics["clipped_text_count"] = clipped
        if clipped:
            metrics["text_clipping"] = True
            metrics["text_clipping_source"] = (
                f"{clipped} text artist(s) cross their clip box before export"
            )
    try:
        metrics["file_size_bytes"] = path.stat().st_size
        metrics["file_size_mb"] = round(path.stat().st_size / (1024.0 * 1024.0), 6)
        metrics["sha256"] = sha256_file(path)
    except OSError as exc:
        metrics["file_size_bytes"] = 0
        metrics["file_size_mb"] = 0.0
        metrics["sha256"] = None
        metrics["readable"] = False
        metrics["render_ok"] = False
        metrics["error"] = str(exc)
    return metrics
