"""Offline pixel triage and calibrated, bounded digitization. Image origin = top left."""
import csv
import hashlib
import io
import math
import shutil
import subprocess

def open_image(path):
    from PIL import Image
    with Image.open(path) as im:
        if im.width * im.height > 40000000:
            raise ValueError("Image exceeds 40MP safety limit. Inspect manually with a reduced preview.")
        im.seek(0)
        canvas = Image.new("RGB", im.size, "white")
        rgba = im.convert("RGBA")
        canvas.paste(rgba, mask=rgba.getchannel("A"))
        return canvas

def inspect_image(root, spec, work, i, preprocess):
    f = spec["file"]
    data = {"file": f, "pixel_origin": "top-left, x right, y down, zero based"}
    try:
        path = (root / f).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError("File outside input")
        data["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        if spec.get("sha256") and data["sha256"] != spec["sha256"].lower():
            raise ValueError("SHA-256 mismatch")
        im = open_image(path)
        data["size_px"] = list(im.size)
        if preprocess:
            preview(im, work / f"image{i}")
    except (ValueError, OSError, ImportError, KeyError, RuntimeError) as exc:
        data["error"] = str(exc)
    return data

def preview(im, dest):
    w, h = im.size
    glyphs = "@#%*+=-:. "
    tw = min(w, 140)
    th = min(120, max(1, round(h * tw / w * .46)))
    tiny = im.convert("L").resize((tw, th))
    shade = ["".join(glyphs[tiny.getpixel((x, y)) * len(glyphs) // 256] for x in range(tw)) for y in range(th)]
    dest.with_suffix(".txt").write_text("\n".join(shade), encoding="utf-8")
    summary = {"size": [w, h], "ocr": [], "ocr_status": "tesseract unavailable"}
    try:
        import numpy as np
        rgb = np.asarray(im)
        dark = rgb.max(axis=2) < 125
        chroma = rgb.max(axis=2) - rgb.min(axis=2) > 65
        summary.update(dark_fraction=round(float(dark.mean()), 6),
                       chromatic_fraction=round(float(chroma.mean()), 6))
        for name, axis in (("dark_rows", 1), ("dark_cols", 0)):
            frac = dark.mean(axis=axis)
            indices = np.where(frac > .20)[0]
            bands = np.split(indices, np.where(np.diff(indices) > 1)[0] + 1)
            summary[name] = [[int(b[0]), int(b[-1]), round(float(max(frac[b])), 4)] for b in bands if len(b)]
    except ImportError:
        pass
    if shutil.which("tesseract"):
        tmp = io.BytesIO()
        zoom = 2 if max(w, h) < 1700 else 1
        im.resize((w * zoom, h * zoom)).save(tmp, format="PNG")
        try:
            proc = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "11", "tsv"], input=tmp.getvalue(),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=35)
            summary["ocr_status"] = "candidate only" if proc.returncode == 0 else "OCR failed"
            for row in csv.DictReader(io.StringIO(proc.stdout.decode("utf-8", "replace")), delimiter="\t", quoting=csv.QUOTE_NONE):
                if row["text"] and row["text"].strip():
                    x, y, a, b = (int(row[k]) / zoom for k in ("left", "top", "width", "height"))
                    summary["ocr"].append([row["text"], row["conf"], x, y, x+a, y+b])
        except (subprocess.TimeoutExpired, ValueError, KeyError, OSError):
            summary["ocr_status"] = "OCR failed or timed out"
    import json
    dest.with_suffix(".json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")


def check_box(box, dimensions):
    if not isinstance(box, (list,tuple)) or len(box) != 4 or any(type(v) is not int for v in box):
        raise ValueError(f"Pixel region needs four integer edges: {box}")
    l, t, r, b = box
    if not (0 <= l < r <= dimensions[0] and 0 <= t < b <= dimensions[1]):
        raise ValueError(f"Invalid region {box} in {dimensions}")

def trace(im, box, color, tolerance, step):
    """Candidates only. Preserve gaps and multiplicity instead of bridging intersections."""
    check_box(box, im.size)
    l, t, r, b = box
    rgb = tuple(bytes.fromhex(color.lstrip("#")))
    if len(rgb) != 3 or not 0 < tolerance <= 150 or step < 1:
        raise ValueError("Provide RGB hex, 0<tolerance<=150 and positive integer step")
    pixels = im.load()
    out = []
    for x in range(l, r, step):
        groups = []
        for y in range(t, b):
            if math.dist(rgb, pixels[x, y]) <= tolerance:
                if not groups or y > groups[-1][1]+1:
                    groups.append([y, y])
                else:
                    groups[-1][1] = y
        out.append({"x": x, "candidate_y_ranges": groups})
    return out

def number(value):
    if isinstance(value, bool):
        raise ValueError("Boolean is not a measurement")
    v = float(value)
    if not math.isfinite(v):
        raise ValueError("Non-finite readout")
    return v

def fit_axis(axis, start, stop):
    ticks = sorted((number(px), number(value)) for px, value in axis["ticks"])
    if len(ticks) < 2 or ticks[0][0] < start or ticks[-1][0] >= stop:
        raise ValueError("At least two in-panel tick anchors required")
    if len({p for p, _ in ticks}) != len(ticks):
        raise ValueError("Duplicate tick positions")
    mode = axis["scale"]
    if mode not in ("linear", "log10"):
        raise ValueError("Require an explicit, visually confirmed linear or log10 scale")
    unit = axis["unit"]
    if not unit or not axis.get("label"):
        raise ValueError("State label and unit or mark as unreported")
    v = [math.log10(z) if mode == "log10" else z for _, z in ticks]
    if not all((p - q) * (v[0] - v[-1]) > 0 for p, q in zip(v, v[1:])):
        raise ValueError("Tick values must be strictly monotone")
    x0 = sum(p for p, _ in ticks) / len(ticks)
    y0 = sum(v) / len(v)
    slope = sum((p-x0)*(y-y0) for (p, _), y in zip(ticks, v)) / sum((p-x0)**2 for p, _ in ticks)
    residual = max(abs((y-y0)/slope + x0 - p) for (p, _), y in zip(ticks, v))
    anchor = number(axis.get("tick_radius_px", 1))
    if anchor < 0.5 or residual > anchor*1.5 + 1e-8:
        raise ValueError("Tick residual too large for declared uncertainty; check log, split axis or transcription")
    def read(px, radius):
        px = number(px)
        if not ticks[0][0] <= px <= ticks[-1][0]:
            raise ValueError("No extrapolation outside outer tick marks")
        def convert(p):
            z = y0 + (p-x0) * slope
            return number(10 ** z if mode == "log10" else z)
        delta = max(.5, number(radius)) + anchor + residual
        return {"approx": float(f"{convert(px):.6g}"), "unit": unit,
                "reading_interval": sorted(float(f"{convert(p):.6g}") for p in (px-delta, px+delta)),
                "pixel_budget": round(delta, 4)}
    fit = {"slope_transformed_per_pixel": slope, "intercept": y0-x0*slope, "max_residual_px": residual,
           "anchors": len(ticks), "scale_test": "two anchors, scale unverified by residual" if len(ticks) == 2 else "tick residual checked"}
    return read, fit

def measure(plot, size):
    box = plot["box"]
    check_box(box, size)
    left, top, right, bottom = box
    funcs, fits, values = {}, {}, []
    for name, axis in plot["axes"].items():
        if name not in ("x", "y", "y2"):
            raise ValueError("Use x/y/y2 axes")
        funcs[name], fits[name] = fit_axis(axis, *( (left,right) if name == "x" else (top,bottom) ))
    if not {"x", "y"}.issubset(funcs) or not plot["points"]:
        raise ValueError("Each calibrated plot requires x, y and readable points")
    by_series = {}
    for point in plot["points"]:
        if "y2" in funcs and "axis" not in point:
            raise ValueError("Dual-axis plot: explicitly bind every point to y or y2")
        x, y = map(number, point["pixel"])
        if not (left <= x < right and top <= y < bottom) or not point["series"]:
            raise ValueError("Point outside plot or unlabelled series")
        name = point.get("axis", "y")
        if name not in ("y", "y2") or name not in funcs:
            raise ValueError("Invalid ordinate binding")
        if by_series.setdefault(point["series"], name) != name:
            raise ValueError("Series changes ordinate. Disambiguate the legend and series identity.")
        radius = number(point.get("radius_px", 1))
        if radius < .5:
            raise ValueError("Pixel uncertainty must be at least 0.5 px")
        row = {**point, "x": funcs["x"](x, radius), "y": funcs[name](y, radius)}
        if "bar_y_px" in point:
            a, b = sorted(map(number, point["bar_y_px"]))
            if not a <= y <= b:
                raise ValueError("Vertical error bar does not enclose point")
            row["bar_endpoints"] = [funcs[name](p, radius) for p in (a,b)]
            row["bar_semantics"] = point.get("bar_semantics") or "未报告，不解释为 SD/SE/CI"
        values.append(row)
    return {**plot, "calibration": fits, "points": values,
            "method": "approximate; interval = transform of center ± (mark radius + tick radius + maximum tick residual), not a confidence interval"}

