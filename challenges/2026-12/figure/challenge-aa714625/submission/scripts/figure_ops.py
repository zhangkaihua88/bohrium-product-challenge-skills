"""Load a user figure, apply export requirements, fit the layout and save."""

from __future__ import annotations

import importlib.util
import io
import math
import os
import sys
import warnings
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager, rcParams  # noqa: E402
from matplotlib.axes import Axes  # noqa: E402
from matplotlib.collections import Collection  # noqa: E402
from matplotlib.colorbar import Colorbar  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.image import AxesImage  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from matplotlib.text import Text  # noqa: E402
from matplotlib.transforms import Transform  # noqa: E402

from .requirements import Requirements


def load_figure(script_path: str | os.PathLike[str]) -> tuple[Figure, Any]:
    """Import the case script and call ``make_figure``.

    Returns the figure and the module so callers can find case metadata.
    """
    script_path = Path(script_path).resolve()
    if not script_path.exists():
        raise FileNotFoundError(f"figure script not found: {script_path}")
    module_name = f"_case_figure_{abs(hash(str(script_path)))}"
    spec = importlib.util.spec_from_file_location(module_name, str(script_path))
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot import figure script: {script_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    sys.path.insert(0, str(script_path.parent))
    spec.loader.exec_module(module)
    if not hasattr(module, "make_figure"):
        raise AttributeError("figure script does not define make_figure()")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        result = module.make_figure()
    if isinstance(result, tuple):
        figure = next((item for item in result if isinstance(item, Figure)), None)
        if figure is None:
            raise TypeError("make_figure() returned a tuple without a Figure")
    else:
        figure = result
    if not isinstance(figure, Figure):
        raise TypeError("make_figure() must return a matplotlib Figure")
    if not hasattr(figure.canvas, "get_renderer"):
        from matplotlib.backends.backend_agg import FigureCanvasAgg

        FigureCanvasAgg(figure)
    figure._export_warnings = [str(w.message) for w in caught]  # type: ignore[attr-defined]
    return figure, module


def _pick_font(requested: str | None) -> tuple[list[str], str | None]:
    """Return a font family fallback chain and an optional note."""
    installed = {name.lower(): name for name in {f.name for f in font_manager.fontManager.ttflist}}
    fallbacks = [
        "DejaVu Sans",
        "Microsoft YaHei",
        "SimHei",
        "Noto Sans CJK SC",
        "Noto Sans CJK JP",
        "Arial Unicode MS",
        "Segoe UI Symbol",
        "Segoe UI Emoji",
        "Apple Color Emoji",
    ]
    families: list[str] = []
    note = None
    if requested:
        requested_name = installed.get(requested.strip().lower())
        if requested_name is None:
            try:
                found = font_manager.findfont(
                    font_manager.FontProperties(family=[requested]),
                    fallback_to_default=False,
                )
                if found and Path(found).exists():
                    families.append(requested)
                else:
                    note = f"font {requested!r} not installed; used a fallback chain"
            except Exception:
                note = f"font {requested!r} not installed; used a fallback chain"
        else:
            families.append(requested_name)
    for name in fallbacks:
        installed_name = installed.get(name.lower())
        if installed_name and installed_name not in families:
            families.append(installed_name)
    if not families:
        families = ["DejaVu Sans"]
    return families, note


def _iter_axes(fig: Figure):
    yield from fig.axes
    for artist in fig.findobj():
        if isinstance(artist, Colorbar):
            yield artist.ax


def _set_line_width(artist: Any, width: float) -> None:
    try:
        current = artist.get_linewidth()
    except Exception:
        return
    if isinstance(current, (list, tuple)):
        try:
            artist.set_linewidth([max(float(x), width) for x in current] or width)
        except Exception:
            pass
    else:
        try:
            artist.set_linewidth(max(float(current), width))
        except Exception:
            pass


def _apply_line_widths(fig: Figure, minimum: float) -> None:
    for artist in fig.findobj():
        if isinstance(artist, Line2D):
            _set_line_width(artist, minimum)
            if artist.get_markeredgewidth() and artist.get_marker() not in ("None", None, "", " "):
                artist.set_markeredgewidth(max(minimum, artist.get_markeredgewidth()))
        elif isinstance(artist, Patch):
            if artist.get_linewidth() > 0:
                _set_line_width(artist, minimum)
        elif isinstance(artist, Collection):
            widths = artist.get_linewidths()
            if widths is None or len(widths) == 0:
                continue
            else:
                try:
                    artist.set_linewidth([max(float(x), minimum) if x > 0 else 0 for x in widths])
                except Exception:
                    pass
    for ax in _iter_axes(fig):
        for spine in ax.spines.values():
            _set_line_width(spine, minimum)
        for axis in (ax.xaxis, ax.yaxis):
            for which in ("major", "minor"):
                ticks = axis.get_major_ticks() if which == "major" else axis.get_minor_ticks()
                if ticks:
                    axis.set_tick_params(
                        which=which, width=max(minimum, ticks[0].tick1line.get_markeredgewidth())
                    )
            for tick in axis.get_major_ticks() + axis.get_minor_ticks():
                _set_line_width(tick.tick1line, minimum)
                _set_line_width(tick.tick2line, minimum)
            for line in axis.get_gridlines():
                _set_line_width(line, minimum)
        legend = ax.get_legend()
        if legend is not None and legend.get_frame() is not None:
            _set_line_width(legend.get_frame(), minimum)


def _apply_font(fig: Figure, families: list[str]) -> None:
    rcParams["font.family"] = families
    try:
        rcParams["mathtext.fontset"] = "custom"
        rcParams["mathtext.rm"] = families[0]
        rcParams["mathtext.it"] = f"{families[0]}:italic"
        rcParams["mathtext.bf"] = f"{families[0]}:bold"
    except Exception:
        rcParams["mathtext.fontset"] = "dejavusans"
    for text in fig.findobj(Text):
        try:
            text.set_fontfamily(families)
        except Exception:
            pass


def _composite_image(artist: AxesImage) -> None:
    try:
        array = artist.get_array()
        if array is None:
            return
        import numpy as np

        data = np.asarray(array)
        if data.ndim == 3 and data.shape[-1] == 4:
            if np.issubdtype(data.dtype, np.integer):
                data = data.astype(float) / np.iinfo(data.dtype).max
            alpha = data[..., 3:4]
            if artist.get_alpha() is not None:
                alpha = alpha * np.asarray(artist.get_alpha())[..., None]
            rgb = data[..., :3] * alpha + (1.0 - alpha)
            artist.set_data(rgb)
            artist.set_alpha(1.0)
    except Exception:
        pass


def _apply_opacity(fig: Figure, transparent: bool | None) -> None:
    if transparent is None:
        return
    if transparent:
        fig.patch.set_alpha(0.0)
        fig.patch.set_facecolor("none")
        for ax in fig.axes:
            ax.patch.set_alpha(0.0)
        return
    fig.patch.set_alpha(1.0)
    fig.patch.set_facecolor("white")
    for artist in fig.findobj():
        try:
            if isinstance(artist, AxesImage):
                _composite_image(artist)
            elif (
                isinstance(artist, (Line2D, Patch, Collection, Text))
                and artist.get_alpha() is not None
            ):
                from matplotlib.colors import to_rgba

                alpha = artist.get_alpha()
                if isinstance(alpha, (float, int)) and alpha < 1:
                    # Approximate flat semi-transparent paints over white in vector modes.
                    def white(c):
                        r, g, b, _ = to_rgba(c)
                        return tuple(1 - alpha * (1 - v) for v in (r, g, b))

                    if isinstance(artist, (Line2D, Text)):
                        artist.set_color(white(artist.get_color()))
                    elif isinstance(artist, Patch) and artist.get_facecolor()[-1] > 0:
                        artist.set_facecolor(white(artist.get_facecolor()))
                    elif isinstance(artist, Collection) and artist.get_array() is None:
                        colors = artist.get_facecolors()
                        if len(colors):
                            artist.set_facecolor([white(c) for c in colors])
                    artist.set_alpha(1.0)
        except Exception:
            pass
    for ax in fig.axes:
        ax.patch.set_alpha(1.0)
        ax.patch.set_facecolor("white")


def _bbox_inches(fig: Figure, artist: Any) -> Any:
    renderer = fig.canvas.get_renderer()
    return artist.get_window_extent(renderer).transformed(fig.dpi_scale_trans.inverted())


def _nudge_texts(fig: Figure, width_in: float, height_in: float) -> list[str]:
    """Move texts that stick out of the canvas back inside.

    Returns a list of human-readable notes.  Tick labels are included: a tick
    label clipped by the figure edge is exactly the kind of failure this Skill
    is meant to prevent.
    """
    notes: list[str] = []
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    canvas = fig.bbox_inches
    margin = 0.06
    moved = 0
    for text in list(fig.findobj(Text)):
        try:
            if not text.get_visible() or not text.get_text().strip():
                continue
            if text.axes is not None and text.get_transform() == text.axes.transData:
                continue
            bbox = text.get_window_extent(renderer).transformed(fig.dpi_scale_trans.inverted())
            dx = 0.0
            dy = 0.0
            if bbox.x0 < canvas.x0 + margin:
                dx = (canvas.x0 + margin) - bbox.x0
            elif bbox.x1 > canvas.x1 - margin:
                dx = (canvas.x1 - margin) - bbox.x1
            if bbox.y0 < canvas.y0 + margin:
                dy = (canvas.y0 + margin) - bbox.y0
            elif bbox.y1 > canvas.y1 - margin:
                dy = (canvas.y1 - margin) - bbox.y1
            if abs(dx) < 1e-6 and abs(dy) < 1e-6:
                continue
            transform = text.get_transform()
            x, y = text.get_position()
            display = transform.transform((x, y))
            display = (display[0] + dx * fig.dpi, display[1] + dy * fig.dpi)
            try:
                inverse = transform.inverted()
                new_position = inverse.transform(display)
                text.set_position(new_position)
            except Exception:
                # Figure- or axes-fraction transforms are easy to update directly.
                if transform == fig.transFigure:
                    text.set_position((x + dx / width_in, y + dy / height_in))
                else:
                    parent = text.axes
                    if parent is not None:
                        bbox_px = parent.bbox
                        text.set_position(
                            (
                                x + dx * fig.dpi / max(bbox_px.width, 1),
                                y + dy * fig.dpi / max(bbox_px.height, 1),
                            )
                        )
                    else:
                        continue
            moved += 1
            if moved >= 60:
                break
        except Exception:
            continue
    if moved:
        notes.append(f"nudged {moved} text artist(s) inside the canvas")
    return notes


def _detect_clipped_texts(fig: Figure) -> dict[str, Any]:
    """Find clip_on text whose rendered bbox crosses its clip box."""
    count = 0
    examples: list[str] = []
    try:
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        for text in fig.findobj(Text):
            try:
                if not text.get_visible() or not text.get_text().strip() or not text.get_clip_on():
                    continue
                clip_path = text.get_clip_path()
                if clip_path is not None:
                    clip_box = clip_path.get_fully_transformed_path().get_extents()
                else:
                    clip_box = text.get_clip_box()
                if clip_box is None:
                    continue
                box = text.get_window_extent(renderer)
                intersects = not (
                    box.x1 <= clip_box.x0
                    or box.x0 >= clip_box.x1
                    or box.y1 <= clip_box.y0
                    or box.y0 >= clip_box.y1
                )
                if not intersects or (
                    box.x0 < clip_box.x0 - 1
                    or box.x1 > clip_box.x1 + 1
                    or box.y0 < clip_box.y0 - 1
                    or box.y1 > clip_box.y1 + 1
                ):
                    count += 1
                    if len(examples) < 10:
                        examples.append(text.get_text()[:60])
            except Exception:
                continue
    except Exception:
        pass
    return {"clipped_text_count": count, "clipped_text_examples": examples}


def fit_layout(
    fig: Figure, width_in: float | None = None, height_in: float | None = None
) -> dict[str, Any]:
    """Reduce clipping while keeping the figure's physical size fixed.

    Strategy: first add subplot margins for content that belongs to an Axes,
    then nudge individual text artists that still cross the canvas edge.
    """
    if width_in is None or height_in is None:
        width_in, height_in = fig.get_size_inches()
    width_in, height_in = float(width_in), float(height_in)
    notes: list[str] = []
    fig.canvas.draw()
    try:
        fig.set_layout_engine("none")
    except Exception:
        pass
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    before = fig.get_tightbbox(renderer)
    canvas = fig.bbox_inches
    overflow_before = {
        "left": max(0.0, canvas.x0 - before.x0),
        "right": max(0.0, before.x1 - canvas.x1),
        "bottom": max(0.0, canvas.y0 - before.y0),
        "top": max(0.0, before.y1 - canvas.y1),
    }
    # Keep free margin notes out of the data area. Group only figure-level
    # texts originating outside the canvas, never change data coordinates.
    rows = [[], []]
    if fig.axes:
        for t in fig.texts:
            if (
                not t.get_visible()
                or not t.get_text().strip()
                or t.get_transform() != fig.transFigure
            ):
                continue
            x, y = t.get_position()
            if not (0 <= x <= 1 and 0 <= y <= 1):
                rows[int(y >= 0.5)].append(t)
    if any(rows):
        reserves = [0.0, 0.0]
        for k, row in enumerate(rows):
            row.sort(key=lambda t: t.get_position()[0])
            if not row:
                continue
            widths = [max(1, t.get_window_extent(renderer).width) for t in row]
            factor = min(1.0, 0.88 * fig.bbox.width / sum(widths))
            x = 0.04
            for t, w in zip(row, widths):
                fraction = 0.92 * w / sum(widths)
                t.set_fontsize(max(6, t.get_fontsize() * factor))
                t.set_ha("center")
                t.set_va("top" if k else "bottom")
                t.set_position((x + fraction / 2, 0.975 if k else 0.025))
                reserves[k] = max(
                    reserves[k], t.get_window_extent(renderer).height / fig.bbox.height + 0.045
                )
                x += fraction
        try:
            fig.tight_layout(rect=(0, reserves[0], 1, 1 - reserves[1]), pad=0.65)
            notes.append("allocated figure margin rows for external labels")
        except ValueError:
            notes.append("insufficient space for margin rows")
    for _ in range(5):
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        tight = fig.get_tightbbox(renderer)
        overflow = {
            "left": max(0.0, canvas.x0 - tight.x0),
            "right": max(0.0, tight.x1 - canvas.x1),
            "bottom": max(0.0, canvas.y0 - tight.y0),
            "top": max(0.0, tight.y1 - canvas.y1),
        }
        if max(overflow.values()) < 0.001:
            break
        if fig.axes:
            current = fig.subplotpars
            left = min(0.45, current.left + overflow["left"] / width_in + 0.01)
            right = max(0.55, current.right - overflow["right"] / width_in - 0.01)
            bottom = min(0.45, current.bottom + overflow["bottom"] / height_in + 0.01)
            top = max(0.55, current.top - overflow["top"] / height_in - 0.01)
            if left < right and bottom < top:
                try:
                    fig.subplots_adjust(left=left, right=right, bottom=bottom, top=top)
                except Exception:
                    pass
        notes.extend(_nudge_texts(fig, width_in, height_in))
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    after = fig.get_tightbbox(renderer)
    overflow_after = {
        "left": max(0.0, canvas.x0 - after.x0),
        "right": max(0.0, after.x1 - canvas.x1),
        "bottom": max(0.0, canvas.y0 - after.y0),
        "top": max(0.0, after.y1 - canvas.y1),
    }
    clipped = _detect_clipped_texts(fig)
    return {
        "overflow_before_in": {k: round(v, 4) for k, v in overflow_before.items()},
        "overflow_after_in": {k: round(v, 4) for k, v in overflow_after.items()},
        "fits": max(overflow_after.values()) < 0.01,
        "clipped_text_count": clipped["clipped_text_count"],
        "clipped_text_examples": clipped["clipped_text_examples"],
        "notes": notes,
    }


def prepare_figure(fig: Figure, req: Requirements) -> tuple[dict[str, Any], list[str]]:
    info: dict[str, Any] = {}
    notes: list[str] = []

    if req.width_in and req.height_in:
        fig.set_size_inches(req.width_in, req.height_in, forward=True)
    width_in, height_in = fig.get_size_inches()

    if not all(math.isfinite(v) and v > 0 for v in (width_in, height_in)):
        raise ValueError("invalid physical dimensions")
    if req.dpi and req.fmt == "tiff":
        fig.set_dpi(float(req.dpi))

    family, font_note = _pick_font(req.font_family)
    if font_note:
        notes.append(font_note)
    _apply_font(fig, family)
    info["font_family"] = family[0]
    info["font_fallbacks"] = family

    if req.min_line_width_pt and req.fmt == "tiff":
        # Round UP to at least one whole device pixel for a hard raster minimum.
        dpi = float(req.dpi or 300)
        minimum = math.ceil(req.min_line_width_pt * dpi / 72 - 1e-10) * 72 / dpi
        _apply_line_widths(fig, minimum)
        info["min_line_width_pt_applied"] = minimum
    elif req.min_line_width_pt:
        _apply_line_widths(fig, float(req.min_line_width_pt))
        info["min_line_width_pt_applied"] = float(req.min_line_width_pt)

    try:
        from matplotlib.collections import Collection
        from matplotlib.lines import Line2D
        from matplotlib.patches import Patch

        info["vector_element_count"] = sum(
            1 for a in fig.findobj() if isinstance(a, (Line2D, Patch, Collection))
        )
    except Exception:
        info["vector_element_count"] = 0

    # For raster output composite all layers during painting. Preserve translucent
    # confidence bands and overlapping marks instead of making them solid.
    if req.fmt != "tiff" or req.transparent:
        _apply_opacity(fig, False if req.fmt == "eps" else req.transparent)
    info["transparent"] = req.transparent

    fit = fit_layout(fig, width_in, height_in)
    fit.update(_detect_clipped_texts(fig))
    info["layout_fit"] = fit
    if req.fmt == "tiff" and req.min_line_width_pt:
        from .strokes import locate

        info["stroke_coordinates"] = locate(fig)
    info["source_images"] = []
    for im in fig.findobj(AxesImage):
        if not im.get_visible():
            continue
        h, w = im.get_array().shape[:2]
        rect = im.get_window_extent().transformed(fig.dpi_scale_trans.inverted())
        if abs(rect.width * rect.height) > 0:
            info["source_images"].append(
                dict(
                    width_px=w,
                    height_px=h,
                    width_in=abs(rect.width),
                    height_in=abs(rect.height),
                    native_ppi_before_placement=min(w / abs(rect.width), h / abs(rect.height)),
                )
            )
    if req.min_line_width_pt:
        _apply_line_widths(fig, info["min_line_width_pt_applied"])
    info["text_count"] = sum(
        1 for t in fig.findobj(Text) if t.get_visible() and t.get_text().strip()
    )
    info["requested_font_available"] = not bool(font_note)
    info["source_has_visible_vectors"] = any(
        ax.get_visible()
        and (
            ax.axison
            or any(
                a.get_visible()
                for a in [*ax.lines, *ax.texts, *ax.patches, *ax.collections]
                if not a.get_rasterized()
            )
        )
        for ax in fig.axes
    ) or any(t.get_visible() for t in fig.texts)
    notes.extend(fit.get("notes", []))
    info["warnings"] = list(getattr(fig, "_export_warnings", []))
    return info, notes


def configure_backend(req: Requirements) -> None:
    embed = True
    rcParams.update(
        {
            "pdf.fonttype": 42,
            "ps.fonttype": 42 if embed else 3,
            "pdf.use14corefonts": False,
            "ps.useafm": False,
            "pdf.compression": 0 if req.compression == "none" else 9,
            "savefig.bbox": None,
            "savefig.pad_inches": 0,
            "savefig.transparent": bool(req.transparent),
            "svg.fonttype": "path",
        }
    )


def _save_tiff(fig: Figure, path: Path, req: Requirements) -> list[str]:
    notes: list[str] = []
    from PIL import Image

    dpi = float(req.dpi or fig.dpi or 300)
    compression_map = {
        "lzw": "tiff_lzw",
        "deflate": "tiff_adobe_deflate",
        "flate": "tiff_adobe_deflate",
        "zip": "tiff_adobe_deflate",
        "none": "raw",
        "raw": "raw",
        "packbits": "packbits",
        "rle": "packbits",
        "jpeg": "jpeg",
        "ccitt": "group4",
        "group4": "group4",
        "lzma": None,
        "zstd": None,
    }
    compression = compression_map.get((req.compression or "").lower(), "tiff_lzw")
    tmp = path.with_suffix(".tmp.png")
    try:
        # Lossless intermediate. Apply lossy compression only once to each candidate.
        fig.savefig(
            tmp,
            format="png",
            dpi=dpi,
            facecolor="none" if req.transparent else "white",
            edgecolor="none",
            transparent=bool(req.transparent),
            bbox_inches=None,
        )
        with Image.open(tmp) as raw:
            rgba = raw.convert("RGBA")
        mode = (req.color_mode or "rgb").lower()
        if req.transparent:
            image = rgba
        else:
            image = Image.new("RGB", rgba.size, "white")
            image.paste(rgba, mask=rgba.getchannel("A"))
        if mode == "cmyk":
            image = image.convert("CMYK")
        elif mode == "gray" and not req.transparent:
            image = image.convert("1" if compression == "group4" else "L")

        target = req.target_pixels
        if target and image.size != target:
            notes.append(f"render {image.size} placed on exact canvas {target}")
            image = _fit_canvas(image, target, req.transparent)
        if mode == "gray" and req.transparent:
            image = image.convert("LA")
        image.save(
            path,
            format="TIFF",
            dpi=(dpi, dpi),
            compression=compression or "raw",
            **({"quality": 95} if compression == "jpeg" else {}),
        )
        notes.append(f"tiff compression={compression or 'raw'} mode={image.mode} size={image.size}")

        # If the case gives only a size budget (no fixed compression), try the
        # lossless TIFF encoders and keep the smallest file.
        limit = (req.max_file_size_mb or 0) * 1024 * 1024
        if limit and path.stat().st_size > limit and req.compression is None:
            best = path
            best_size = path.stat().st_size
            for candidate in ("tiff_adobe_deflate", "tiff_lzw", "packbits"):
                alt = path.with_suffix(f".{candidate}.tiff")
                try:
                    image.save(alt, format="TIFF", dpi=(dpi, dpi), compression=candidate)
                    size = alt.stat().st_size
                    if size < best_size:
                        best_size = size
                        best = alt
                except Exception:
                    pass
            if best != path:
                os.replace(best, path)
                notes.append(f"chose smaller lossless TIFF encoding ({best_size} bytes)")
            for alt in path.parent.glob(f"{path.stem}.*.tiff"):
                alt.unlink(missing_ok=True)
        elif limit and path.stat().st_size > limit and compression == "jpeg":
            for quality in (90, 80, 70, 60):
                alt = path.with_suffix(f".q{quality}.tiff")
                try:
                    image.save(
                        alt, format="TIFF", dpi=(dpi, dpi), compression="jpeg", quality=quality
                    )
                    if alt.stat().st_size < path.stat().st_size:
                        os.replace(alt, path)
                    else:
                        alt.unlink(missing_ok=True)
                    if path.stat().st_size <= limit:
                        break
                except Exception:
                    alt.unlink(missing_ok=True)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
    return notes


def _fit_canvas(image: Any, target: tuple[int, int], transparent: bool | None) -> Any:
    from PIL import Image

    tw, th = target
    scale = min(tw / image.width, th / image.height, 1.0)
    if scale < 1.0:
        image = image.resize(
            (max(1, int(round(image.width * scale))), max(1, int(round(image.height * scale)))),
            Image.Resampling.LANCZOS,
        )
    if image.mode == "RGBA":
        canvas = Image.new("RGBA", (tw, th), (255, 255, 255, 0))
        canvas.alpha_composite(image, ((tw - image.width) // 2, (th - image.height) // 2))
        return canvas
    if image.mode == "LA":
        image = image.convert("RGBA")
        canvas = Image.new("RGBA", (tw, th), (255, 255, 255, 0))
        canvas.alpha_composite(image, ((tw - image.width) // 2, (th - image.height) // 2))
        return canvas
    if image.mode == "CMYK":
        canvas = Image.new("CMYK", (tw, th), (0, 0, 0, 0))
        mask = None
    elif image.mode in ("L", "1"):
        image = image.convert("L")
        canvas = Image.new("L", (tw, th), 255)
        mask = None
    else:
        if image.mode != "RGB":
            image = image.convert("RGB")
        canvas = Image.new("RGB", (tw, th), "white")
        mask = None
    canvas.paste(image, ((tw - image.width) // 2, (th - image.height) // 2), mask)
    return canvas


def _save_pdf(fig: Figure, path: Path, req: Requirements, fit: dict[str, Any]) -> list[str]:
    notes: list[str] = []
    tmp = path.with_suffix(".tmp.pdf")
    # Only use the tight-render + page-wrap path when PyMuPDF is available.
    # The pure-Python fallback was found to produce a blank page on some
    # matplotlib PDFs; an exact-size export is safer than a blank page.
    use_tight = _has_fitz() and not fit.get("fits", False)
    try:
        fig.savefig(
            tmp,
            format="pdf",
            dpi=max(float(req.dpi or 300), float(req.min_raster_dpi or 0)),
            facecolor="none" if req.transparent else "white",
            edgecolor="none",
            transparent=bool(req.transparent),
            bbox_inches="tight" if use_tight else None,
            pad_inches=0.0,
            metadata={
                "Title": str(req.case_id or path.stem),
                "Creator": "export_artwork.py",
                "Producer": "matplotlib",
                "Subject": "scientific figure export",
            },
        )
        source = tmp
        notes.append("PDF encoded by Matplotlib with native device operators")
        if use_tight:
            try:
                _place_pdf_on_canvas(source, path, req)
                notes.append("tight PDF placed on exact-size page (PyMuPDF)")
            except Exception as exc:
                notes.append(f"PDF canvas placement failed: {exc}; using exact canvas")
                fig.savefig(
                    path,
                    format="pdf",
                    dpi=max(float(req.dpi or 300), float(req.min_raster_dpi or 0)),
                    facecolor="none" if req.transparent else "white",
                    edgecolor="none",
                    transparent=bool(req.transparent),
                    bbox_inches=None,
                    pad_inches=0.0,
                )
        else:
            path.write_bytes(source.read_bytes())

        # Try a stronger compression pass when PyMuPDF is present.
        if (
            req.compression != "none"
            and req.max_file_size_mb
            and path.stat().st_size > req.max_file_size_mb * 1024 * 1024
            and _has_fitz()
        ):
            try:
                import fitz  # type: ignore

                doc = fitz.open(str(path))
                doc.save(str(path) + ".opt.pdf", garbage=4, deflate=True, clean=True)
                doc.close()
                os.replace(str(path) + ".opt.pdf", str(path))
                notes.append("re-saved PDF with maximum deflate/garbage collection")
            except Exception:
                pass
    finally:
        for leftover in (tmp,):
            try:
                leftover.unlink(missing_ok=True)
            except Exception:
                pass
    return notes


def _has_fitz() -> bool:
    if os.environ.get("EXPORT_DISABLE_PYMUPDF"):
        return False
    try:
        import fitz  # noqa: F401

        return True
    except Exception:
        return False


def _place_pdf_on_canvas(source: Path, target: Path, req: Requirements) -> None:
    import fitz  # type: ignore

    src = fitz.open(str(source))
    out = fitz.open()
    width_pt = float(req.width_in) * 72.0
    height_pt = float(req.height_in) * 72.0
    page = out.new_page(width=width_pt, height=height_pt)
    src_rect = src[0].rect
    pad = 4.3  # about 0.06 inch
    avail_w = max(1.0, width_pt - 2 * pad)
    avail_h = max(1.0, height_pt - 2 * pad)
    scale = min(1.0, avail_w / src_rect.width, avail_h / src_rect.height)
    draw_w = src_rect.width * scale
    draw_h = src_rect.height * scale
    rect = fitz.Rect(
        (width_pt - draw_w) / 2,
        (height_pt - draw_h) / 2,
        (width_pt + draw_w) / 2,
        (height_pt + draw_h) / 2,
    )
    page.show_pdf_page(rect, src, 0)
    save_kwargs = {"garbage": 4, "deflate": req.compression != "none"}
    if req.compression == "none":
        save_kwargs["expand"] = 255
    temp_target = target.with_suffix(target.suffix + ".place.pdf")
    out.save(str(temp_target), **save_kwargs)
    out.close()
    src.close()
    os.replace(str(temp_target), str(target))


def _save_eps(fig: Figure, path: Path, req: Requirements, fit: dict[str, Any]) -> list[str]:
    notes: list[str] = []
    tmp = path.with_suffix(".tmp.eps")
    try:
        fig.savefig(
            tmp,
            format="eps",
            dpi=max(float(req.dpi or 300), float(req.min_raster_dpi or 0)),
            facecolor="none" if req.transparent else "white",
            edgecolor="none",
            transparent=bool(req.transparent),
            bbox_inches="tight" if not fit.get("fits") else None,
            pad_inches=0.0,
            metadata={
                "Title": str(req.case_id or path.stem),
                "Creator": "export_artwork.py",
            },
        )
        data = tmp.read_bytes()
        if req.color_mode in ("cmyk", "gray", "rgb"):
            data = _convert_eps_color(data, req.color_mode)
            notes.append(f"converted EPS color operators to {req.color_mode}")
        try:
            data = _place_eps_on_canvas(data, req, pad=0 if fit.get("fits") else 4.3)
            notes.append("EPS wrapped to exact-size page")
        except Exception as exc:
            notes.append(f"EPS canvas placement failed: {exc}")
        path.write_bytes(data)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
    return notes


def _convert_eps_color(data: bytes, mode: str) -> bytes:
    """Rewrite RGB/gray painting operators in an EPS to CMYK or gray.

    Vector operators and Matplotlib RGB image samples are converted separately.
    """
    import re

    text = data.decode("latin-1", errors="replace")

    def rgb_to_cmyk(match: re.Match) -> str:
        r, g, b = (float(match.group(i)) for i in (1, 2, 3))
        k = 1.0 - max(r, g, b)
        if k >= 0.999999:
            return "0 0 0 1 setcmykcolor"
        c = (1.0 - r - k) / (1.0 - k)
        m = (1.0 - g - k) / (1.0 - k)
        y = (1.0 - b - k) / (1.0 - k)
        return f"{c:.6f} {m:.6f} {y:.6f} {k:.6f} setcmykcolor"

    def rgb_to_gray(match: re.Match) -> str:
        r, g, b = (float(match.group(i)) for i in (1, 2, 3))
        return f"{0.299 * r + 0.587 * g + 0.114 * b:.6f} setgray"

    if mode == "cmyk":
        text = re.sub(r"([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+setrgbcolor", rgb_to_cmyk, text)
        text = re.sub(
            r"([\d.]+)\s+setgray",
            lambda m: f"0 0 0 {1.0 - float(m.group(1)):.6f} setcmykcolor",
            text,
        )
        text = re.sub(
            r"%%DocumentProcessColors:.*",
            "%%DocumentProcessColors: Cyan Magenta Yellow Black",
            text,
        )
    elif mode == "gray":
        text = re.sub(r"([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+setrgbcolor", rgb_to_gray, text)
        text = re.sub(r"%%DocumentProcessColors:.*", "%%DocumentProcessColors: Black", text)
    elif mode == "rgb":
        text = re.sub(
            r"([\d.]+)\s+setgray",
            lambda m: f"{float(m.group(1)):.6f} {float(m.group(1)):.6f} {float(m.group(1)):.6f} setrgbcolor",
            text,
        )
        text = re.sub(r"%%DocumentProcessColors:.*", "", text)
    from .eps_images import convert

    return convert(text, mode).encode("latin-1")


def _place_eps_on_canvas(data: bytes, req: Requirements, pad: float) -> bytes:
    text = data.decode("latin-1")
    import re

    match = re.search(r"%%HiResBoundingBox:\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)", text)
    if not match:
        match = re.search(r"%%BoundingBox:\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)", text)
    if not match:
        return data
    llx, lly, urx, ury = (float(x) for x in match.groups())
    cw, ch = urx - llx, ury - lly
    tw, th = (float(req.width_in) * 72.0, float(req.height_in) * 72.0)
    pad = min(pad, tw / 8, th / 8)
    scale = min(1.0, (tw - 2 * pad) / cw, (th - 2 * pad) / ch)
    tx = (tw - cw * scale) / 2 - llx * scale
    ty = (th - ch * scale) / 2 - lly * scale

    text = re.sub(
        r"%%BoundingBox:.*",
        f"%%BoundingBox: 0 0 {int(math.ceil(tw))} {int(math.ceil(th))}",
        text,
        count=1,
    )
    text = re.sub(
        r"%%HiResBoundingBox:.*", f"%%HiResBoundingBox: 0 0 {tw:.4f} {th:.4f}", text, count=1
    )
    page_match = re.search(r"^%%Page:.*$", text, flags=re.MULTILINE)
    if page_match:
        insert_at = page_match.end()
    else:
        insert_at = None
        for marker in ("%%EndSetup", "%%EndProlog", "%%EndComments"):
            marker_match = re.search(r"^" + re.escape(marker) + r".*$", text, flags=re.MULTILINE)
            if marker_match:
                insert_at = marker_match.end()
                break
        if insert_at is None:
            insert_at = 0
    if scale < 1 and req.min_line_width_pt:
        tail = re.sub(
            r"([\d.]+)\s+setlinewidth",
            lambda m: (
                f"{max(float(m[1]),req.min_line_width_pt/scale):.6f} setlinewidth"
                if float(m[1]) > 0
                else m[0]
            ),
            text[insert_at:],
        )
        text = text[:insert_at] + tail
    prefix = f"\ngsave\n[{scale:.8f} 0 0 {scale:.8f} {tx:.8f} {ty:.8f}] concat\n"
    text = text[:insert_at] + prefix + text[insert_at:]
    show = text.rfind("showpage")
    if show >= 0:
        text = text[:show] + "grestore\n" + text[show:]
    return text.encode("latin-1", errors="replace")


def save_figure(fig: Figure, path: Path, req: Requirements, prep: dict[str, Any]) -> list[str]:
    configure_backend(req)
    fmt = (req.fmt or path.suffix.lstrip(".")).lower()
    fit = prep.get("layout_fit", {})
    if fmt == "tiff":
        return _save_tiff(fig, path, req)
    if fmt in {"eps", "pdf"}:

        def save(fig, path, req, fit):
            if fmt == "eps":
                return _save_eps(fig, path, req, fit)
            from .pdf_device import device_colors

            with device_colors(req.color_mode):
                return _save_pdf(fig, path, req, fit)

        if req.font_mode == "outline":
            # RendererBase uses TextToPath, respecting the backend coordinate system.
            from matplotlib.backend_bases import RendererBase
            from matplotlib.backends.backend_pdf import RendererPdf
            from matplotlib.backends.backend_ps import RendererPS
            from unittest.mock import patch

            with patch.object(
                RendererPdf if fmt == "pdf" else RendererPS, "draw_text", RendererBase.draw_text
            ):
                notes = save(fig, path, req, fit)
            prep["outlines_requested"] = True
            return notes + ["text drawn as vector paths via Matplotlib RendererBase"]
        return save(fig, path, req, fit)
    raise ValueError(f"unsupported export format: {fmt}")
