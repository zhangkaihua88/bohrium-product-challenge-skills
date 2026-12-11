#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""digitize.py -- recover data from a 2D curve image and redraw it as an editable SVG.

Usage:
    digitize.py <image> <meta.json> <output_dir>

Writes into <output_dir>:
    data.csv     header fixed to: series,x,y
    figure.svg   editable text + real vector data objects (no embedded raster)
    result.json  platform-facing summary

Design constraints (see the challenge statement):
    * Supported inputs: 2D line charts and vertical bar charts.
    * x axis is linear; y axis may be linear, log10, or proportional to the
      plot-box height ("ratio").
    * Pixel->value calibration is done from the plot box and the axis
      description in meta.json (min/max, or the extreme tick values).
    * The recovered data is an estimate read off the picture, not the original
      measurements.

The script is intentionally self-contained: PNG images are decoded with the
standard library only. JPEG decoding needs Pillow when it is available.
"""

import csv
import json
import math
import os
import struct
import sys
import zlib

# ---------------------------------------------------------------------------
# image loading
# ---------------------------------------------------------------------------

RGB = tuple


class Img(object):
    __slots__ = ("w", "h", "px")

    def __init__(self, w, h, px):
        self.w = w
        self.h = h
        self.px = px  # bytearray length w*h*3

    def get(self, x, y):
        i = (y * self.w + x) * 3
        p = self.px
        return p[i], p[i + 1], p[i + 2]


def _paeth(a, b, c):
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _load_png(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos = 8
    w = h = bit = ctype = interlace = None
    plte = None
    idat = bytearray()
    while pos + 8 <= len(data):
        ln = struct.unpack(">I", data[pos:pos + 4])[0]
        typ = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            w, h, bit, ctype, _comp, _flt, interlace = struct.unpack(">IIBBBBB", chunk)
        elif typ == b"PLTE":
            plte = chunk
        elif typ == b"IDAT":
            idat += chunk
        elif typ == b"IEND":
            break
    if interlace:
        raise ValueError("interlaced PNG not supported")
    raw = zlib.decompress(bytes(idat))
    nch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    if bit == 16:
        bpp = nch * 2
    elif bit == 8:
        bpp = nch
    elif bit in (1, 2, 4):
        bpp = 1
    else:
        raise ValueError("unsupported bit depth %r" % bit)
    stride = (w * nch * bit + 7) // 8
    out = bytearray(stride * h)
    prev = bytearray(stride)
    p = 0
    for y in range(h):
        f = raw[p]
        p += 1
        line = bytearray(raw[p:p + stride])
        p += stride
        if f == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif f == 3:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif f == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                c = prev[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + _paeth(a, prev[i], c)) & 0xFF
        out[y * stride:(y + 1) * stride] = line
        prev = line
    return _png_to_rgb(w, h, bit, ctype, nch, stride, out, plte)


def _png_to_rgb(w, h, bit, ctype, nch, stride, out, plte):
    px = bytearray(w * h * 3)
    if bit == 8:
        for y in range(h):
            row = y * stride
            base = y * w * 3
            if ctype == 2:
                px[base:base + w * 3] = out[row:row + w * 3]
            elif ctype == 6:
                for x in range(w):
                    i = row + x * 4
                    o = base + x * 3
                    a = out[i + 3]
                    if a == 255:
                        px[o] = out[i]; px[o + 1] = out[i + 1]; px[o + 2] = out[i + 2]
                    else:
                        inv = 255 - a
                        px[o] = (out[i] * a + 255 * inv) // 255
                        px[o + 1] = (out[i + 1] * a + 255 * inv) // 255
                        px[o + 2] = (out[i + 2] * a + 255 * inv) // 255
            elif ctype == 0:
                for x in range(w):
                    v = out[row + x]
                    o = base + x * 3
                    px[o] = px[o + 1] = px[o + 2] = v
            elif ctype == 4:
                for x in range(w):
                    i = row + x * 2
                    v = out[i]
                    o = base + x * 3
                    px[o] = px[o + 1] = px[o + 2] = v
            elif ctype == 3:
                for x in range(w):
                    idx = out[row + x] * 3
                    o = base + x * 3
                    px[o] = plte[idx]; px[o + 1] = plte[idx + 1]; px[o + 2] = plte[idx + 2]
    elif bit == 16:
        step = nch * 2
        for y in range(h):
            row = y * stride
            base = y * w * 3
            if ctype in (2, 6):
                for x in range(w):
                    i = row + x * step
                    o = base + x * 3
                    px[o] = out[i]; px[o + 1] = out[i + 2]; px[o + 2] = out[i + 4]
            else:
                for x in range(w):
                    i = row + x * step
                    v = out[i]
                    o = base + x * 3
                    px[o] = px[o + 1] = px[o + 2] = v
    else:  # bit-packed gray / palette
        per = 8 // bit
        mask = (1 << bit) - 1
        for y in range(h):
            row = y * stride
            base = y * w * 3
            for x in range(w):
                byte = out[row + x // per]
                shift = 8 - bit * ((x % per) + 1)
                val = (byte >> shift) & mask
                if bit < 8:
                    val = val * 255 // mask
                o = base + x * 3
                if ctype == 3:
                    idx = (byte >> shift) & mask
                    idx *= 3
                    px[o] = plte[idx]; px[o + 1] = plte[idx + 1]; px[o + 2] = plte[idx + 2]
                else:
                    px[o] = px[o + 1] = px[o + 2] = val
    return Img(w, h, px)


def load_image(path):
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return _load_png(data)
    # try Pillow for JPEG and exotic formats
    try:
        from PIL import Image
        im = Image.open(path).convert("RGB")
        w, h = im.size
        return Img(w, h, bytearray(im.tobytes()))
    except Exception as exc:  # pragma: no cover
        raise SystemExit("cannot decode %s (need Pillow for non-PNG): %s" % (path, exc))


# ---------------------------------------------------------------------------
# meta.json normalization  (liberal about key names)
# ---------------------------------------------------------------------------

def _first(d, keys, default=None):
    if not isinstance(d, dict):
        return default
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return default


def _num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return None
    return None


def _axis(raw, defaults):
    raw = raw if isinstance(raw, dict) else {}
    label = _first(raw, ["label", "name", "title", "axis_name", "unit", "text"], defaults.get("label", ""))
    typ = str(_first(raw, ["type", "scale", "axis_type", "kind", "mode"], defaults.get("type", "linear"))).lower()
    if typ in ("log", "log10", "logarithmic", "log-scale", "lg"):
        typ = "log"
    elif typ in ("ratio", "fraction", "proportional", "proportion", "height", "rel", "relative"):
        typ = "proportional"
    else:
        typ = "linear"
    rng = _first(raw, ["range", "limits", "lim", "limit"], None)
    mn = _first(raw, ["min", "minimum", "lower", "start", "from", "vmin", "value_min"], None)
    mx = _first(raw, ["max", "maximum", "upper", "end", "to", "vmax", "value_max"], None)
    if (mn is None or mx is None) and isinstance(rng, (list, tuple)) and len(rng) >= 2:
        mn = rng[0] if mn is None else mn
        mx = rng[1] if mx is None else mx
    ticks_raw = _first(raw, ["ticks", "tick_values", "tickvalues", "tick_values_list", "values",
                             "gradule", "labels"], None)
    tick_pixels = _first(raw, ["tick_pixels", "tick_positions", "ticks_px", "pixel_ticks",
                               "tick_xy", "tickpixels", "tick_px"], None)
    ticks = None
    pairs = None  # list of (value, pixel)
    if isinstance(ticks_raw, dict):
        ticks_raw = list(ticks_raw.values())
    if isinstance(ticks_raw, list) and ticks_raw:
        if all(isinstance(t, (int, float)) for t in ticks_raw):
            ticks = [float(t) for t in ticks_raw]
        elif all(isinstance(t, dict) for t in ticks_raw):
            pairs = [(_num(_first(t, ["value", "val", "v", "label", "tick"], None)),
                      _num(_first(t, ["pixel", "px", "pos", "position", "x", "y", "coord"], None)))
                     for t in ticks_raw]
        elif all(isinstance(t, (list, tuple)) and len(t) >= 2 for t in ticks_raw):
            pairs = [(_num(t[0]), _num(t[1])) for t in ticks_raw]
    if pairs is not None:
        pairs = [(v, p) for v, p in pairs if v is not None and p is not None]
        if len(pairs) >= 2:
            ticks = [v for v, _ in pairs]
            tick_pixels = [p for _, p in pairs]
        else:
            pairs = None
    if ticks is None and isinstance(tick_pixels, list) and tick_pixels and \
            all(isinstance(t, (int, float)) for t in tick_pixels):
        tick_pixels = None
    if isinstance(tick_pixels, list):
        tick_pixels = [_num(t) for t in tick_pixels]
        tick_pixels = [t for t in tick_pixels if t is not None]
        if not tick_pixels:
            tick_pixels = None
    else:
        tick_pixels = None
    if isinstance(ticks, list) and ticks and tick_pixels and len(tick_pixels) != len(ticks):
        tick_pixels = None
    cats = _first(raw, ["categories", "category", "labels", "tick_labels"], None)
    if not isinstance(cats, list):
        cats = None
    px = _first(raw, ["pixel", "pixels", "px"], None)
    return {"label": label, "type": typ, "min": mn, "max": mx, "ticks": ticks,
            "categories": cats, "pixel": px if isinstance(px, dict) else None,
            "tick_pixels": tick_pixels}


def _parse_color(c):
    if c is None:
        return None
    if isinstance(c, (list, tuple)) and len(c) >= 3:
        return (int(c[0]), int(c[1]), int(c[2]))
    if isinstance(c, str):
        s = c.strip().lstrip("#")
        if len(s) == 6:
            try:
                return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
            except ValueError:
                return None
        for name, rgb in {
            "red": (255, 0, 0), "green": (0, 128, 0), "blue": (0, 0, 255),
            "black": (0, 0, 0), "gray": (128, 128, 128), "grey": (128, 128, 128),
            "orange": (255, 165, 0), "purple": (128, 0, 128), "brown": (165, 42, 42),
            "pink": (255, 192, 203), "cyan": (0, 255, 255), "magenta": (255, 0, 255),
            "yellow": (255, 255, 0), "navy": (0, 0, 128), "teal": (0, 128, 128),
        }.items():
            if s.lower() == name:
                return rgb
    return None


def load_meta(path):
    with open(path, "r", encoding="utf-8") as f:
        m = json.load(f)
    axes = _first(m, ["axes", "axis"], None)
    if isinstance(axes, dict):
        raw_x = _first(m, ["x_axis", "xaxis", "xAxis", "x", "horizontal", "haxis"], None) or \
            _first(axes, ["x", "x_axis", "xaxis", "horizontal"], {})
        raw_y = _first(m, ["y_axis", "yaxis", "yAxis", "y", "vertical", "vaxis"], None) or \
            _first(axes, ["y", "y_axis", "yaxis", "vertical"], {})
    else:
        raw_x = _first(m, ["x_axis", "xaxis", "xAxis", "x", "horizontal", "haxis"], {})
        raw_y = _first(m, ["y_axis", "yaxis", "yAxis", "y", "vertical", "vaxis"], {})
    x = _axis(raw_x, {"label": "x", "type": "linear"})
    y = _axis(raw_y, {"label": "y", "type": "linear"})
    raw_series = _first(m, ["series", "data_series", "lines", "curves", "bars", "datasets",
                            "plots", "data", "groups"], None)
    if raw_series is None:
        raw_series = []
    if isinstance(raw_series, dict):
        raw_series = [dict(v, name=k) if isinstance(v, dict) else {"name": k}
                      for k, v in raw_series.items()]
    series = []
    for i, s in enumerate(raw_series):
        if not isinstance(s, dict):
            s = {"name": str(s)}
        name = _first(s, ["name", "label", "legend", "title", "key", "id"], "S%d" % (i + 1))
        color = _parse_color(_first(s, ["color", "colour", "hex", "rgb", "stroke", "line_color",
                                        "fill", "marker_color"], None))
        styp = str(_first(s, ["type", "chart_type", "kind", "style", "plot_type", "geometry"],
                          "line")).lower()
        if any(w in styp for w in ("bar", "column", "hist")):
            styp = "bar"
        else:
            styp = "line"
        width = _first(s, ["width", "line_width", "lw", "stroke_width", "size"], None)
        series.append({"name": str(name), "color": color, "type": styp, "width": width,
                       "values": _first(s, ["values", "y", "data", "points"], None),
                       "x_values": _first(s, ["x", "x_values", "positions"], None)})
    plot_area = _first(m, ["plot_area", "plotbox", "plot_box", "axes_box", "box", "frame",
                           "plot_rect", "roi"], None)
    box = None
    if isinstance(plot_area, dict):
        box = {
            "left": _first(plot_area, ["left", "x0", "xmin", "x_min", "x1", "l"], None),
            "top": _first(plot_area, ["top", "y0", "ymin", "y_min", "y1", "t"], None),
            "right": _first(plot_area, ["right", "x1", "xmax", "x_max", "x2", "r"], None),
            "bottom": _first(plot_area, ["bottom", "y1", "ymax", "y_max", "y2", "b"], None),
        }
    elif isinstance(plot_area, (list, tuple)) and len(plot_area) >= 4:
        box = {"left": plot_area[0], "top": plot_area[1], "right": plot_area[2], "bottom": plot_area[3]}
    info = {
        "x": x, "y": y, "series": series, "box": box,
        "title": _first(m, ["title", "figure_title", "caption", "name"], ""),
        "case_id": _first(m, ["case_id", "caseId", "id", "case", "name_id"], None),
        "raw": m,
    }
    # axis-level pixel calibration, e.g. x_axis.pixel = {left:..,right:..} or {min_px,max_px}.
    # Image y grows downward, so the pixel of the y-axis minimum value is at the BOTTOM.
    xp = x.get("pixel"); yp = y.get("pixel")
    if xp or yp:
        b = dict(box) if box else {}
        if xp:
            b.setdefault("left", _first(xp, ["left", "min_px", "x0", "pixel_min", "start", "l"], None))
            b.setdefault("right", _first(xp, ["right", "max_px", "x1", "pixel_max", "end", "r"], None))
        if yp:
            b.setdefault("top", _first(yp, ["top", "max_px", "y0", "pixel_max", "end", "t"], None))
            b.setdefault("bottom", _first(yp, ["bottom", "min_px", "y1", "pixel_min", "start", "b"], None))
        info["box"] = b
    return info


def normalize_box(box):
    """Return (box, swapped) ensuring left<right and top<bottom.

    Tolerates both readings of {min_px,max_px}: the pixel of the min/max value,
    or the smaller/larger pixel coordinate. Either way, top is the smaller image y.
    """
    if not box or any(box.get(k) is None for k in ("left", "top", "right", "bottom")):
        return box, False
    b = {k: float(box[k]) for k in ("left", "top", "right", "bottom")}
    swapped = False
    if b["left"] > b["right"]:
        b["left"], b["right"] = b["right"], b["left"]
        swapped = True
    if b["top"] > b["bottom"]:
        b["top"], b["bottom"] = b["bottom"], b["top"]
        swapped = True
    return b, swapped


# ---------------------------------------------------------------------------
# plot box detection
# ---------------------------------------------------------------------------

def _gray(img):
    g = bytearray(img.w * img.h)
    px = img.px
    for i in range(0, len(px), 3):
        g[i // 3] = (px[i] * 299 + px[i + 1] * 587 + px[i + 2] * 114) // 1000
    return g


def _longest_runs_1d(flags, min_len):
    """Return (start, end, length) of the longest consecutive True run of each index sweep."""
    runs = []
    n = len(flags)
    i = 0
    while i < n:
        if flags[i]:
            j = i
            while j < n and flags[j]:
                j += 1
            if j - i >= min_len:
                runs.append((i, j - 1, j - i))
            i = j
        else:
            i += 1
    return runs


def detect_box(img, thresh=128):
    """Detect plot box (left, top, right, bottom) in image pixels."""
    w, h = img.w, img.h
    g = _gray(img)
    dark = bytearray(1 if v < thresh else 0 for v in g)
    minv = max(8, int(0.40 * h))
    minh = max(8, int(0.40 * w))
    # longest vertical dark run per column, and its extent
    vcand = []
    for x in range(w):
        flags = dark[x::w] if False else None
        # build column flags
        col = [dark[y * w + x] for y in range(h)]
        runs = _longest_runs_1d(col, minv)
        if runs:
            y0, y1, ln = max(runs, key=lambda r: r[2])
            vcand.append((x, y0, y1, ln))
    # longest horizontal dark run per row
    hcand = []
    for y in range(h):
        row = dark[y * w:(y + 1) * w]
        runs = _longest_runs_1d(row, minh)
        if runs:
            x0, x1, ln = max(runs, key=lambda r: r[2])
            hcand.append((y, x0, x1, ln))
    if not vcand or not hcand:
        # retry with a looser threshold (lighter frame)
        if thresh < 210:
            return detect_box(img, thresh + 40)
        return None
    # cluster candidate columns that are adjacent
    def cluster(cands):
        cands = sorted(cands)
        groups = [[cands[0]]]
        for c in cands[1:]:
            if c[0] - groups[-1][-1][0] <= 3:
                groups[-1].append(c)
            else:
                groups.append([c])
        return groups
    vgroups = cluster(vcand)
    hgroups = cluster(hcand)
    # representative of a vertical group: median x, union y extent, max length
    vs = []
    for grp in vgroups:
        xs = sorted(c[0] for c in grp)
        x = xs[len(xs) // 2]
        y0 = min(c[1] for c in grp)
        y1 = max(c[2] for c in grp)
        ln = max(c[3] for c in grp)
        vs.append((x, y0, y1, ln))
    hs = []
    for grp in hgroups:
        ys = sorted(c[0] for c in grp)
        y = ys[len(ys) // 2]
        x0 = min(c[1] for c in grp)
        x1 = max(c[2] for c in grp)
        ln = max(c[3] for c in grp)
        hs.append((y, x0, x1, ln))
    # keep the strongest lines (spines span most of the box)
    vmax = max(v[3] for v in vs)
    hmax = max(v[3] for v in hs)
    vs = [v for v in vs if v[3] >= 0.6 * vmax]
    hs = [v for v in hs if v[3] >= 0.6 * hmax]
    left = min(min(v[0] for v in vs), min(h[1] for h in hs))
    right = max(max(v[0] for v in vs), max(h[2] for h in hs))
    top = min(min(v[1] for v in vs), min(h[0] for h in hs))
    bottom = max(max(v[2] for v in vs), max(h[0] for h in hs))
    if right - left < 0.2 * w or bottom - top < 0.2 * h:
        if thresh < 210:
            return detect_box(img, thresh + 40)
    return {"left": float(left), "top": float(top), "right": float(right), "bottom": float(bottom)}


# ---------------------------------------------------------------------------
# calibration
# ---------------------------------------------------------------------------

def make_calibration(meta, box):
    x = meta["x"]; y = meta["y"]
    bx = (box["left"], box["right"])
    by = (box["top"], box["bottom"])
    # x range
    xmn, xmx = x.get("min"), x.get("max")
    if xmn is None or xmx is None:
        xt = x.get("ticks") or []
        if len(xt) >= 2:
            xmn = xt[0] if xmn is None else xmn
            xmx = xt[-1] if xmx is None else xmx
    if xmn is None:
        xmn = 0.0
    if xmx is None:
        xmx = 1.0
    ymn, ymx = y.get("min"), y.get("max")
    if y.get("type") == "proportional":
        if ymn is None:
            ymn = 0.0
        if ymx is None:
            ymx = 1.0
    else:
        if (ymn is None or ymx is None):
            yt = y.get("ticks") or []
            if len(yt) >= 2:
                ymn = yt[0] if ymn is None else ymn
                ymx = yt[-1] if ymx is None else ymx
        if ymn is None:
            ymn = 0.0
        if ymx is None:
            ymx = 1.0

    # optional precise calibration from per-tick pixel positions
    def _linfit(pxs, vs):
        n = len(pxs)
        sx = sum(pxs); sy = sum(vs)
        sxx = sum(p * p for p in pxs); sxy = sum(p * v for p, v in zip(pxs, vs))
        den = n * sxx - sx * sx
        if den == 0:
            return None
        a = (n * sxy - sx * sy) / den
        b = (sy - a * sx) / n
        return a, b

    xfit = None
    xp = x.get("tick_pixels")
    if xp and x.get("ticks") and len(xp) == len(x["ticks"]) and len(xp) >= 2:
        xfit = _linfit([float(p) for p in xp], [float(t) for t in x["ticks"]])
    yfit = None
    yp = y.get("tick_pixels")
    is_log = y.get("type") == "log"
    if yp and y.get("ticks") and len(yp) == len(y["ticks"]) and len(yp) >= 2:
        tv = [float(t) for t in y["ticks"]]
        if is_log and all(v > 0 for v in tv):
            tv = [math.log10(v) for v in tv]
        yfit = _linfit([float(p) for p in yp], tv)

    def x_of(px):
        if xfit:
            return xfit[0] * px + xfit[1]
        return xmn + (px - bx[0]) / (bx[1] - bx[0]) * (xmx - xmn)

    def px_of(val):
        if xfit:
            return (val - xfit[1]) / xfit[0] if xfit[0] != 0 else bx[0]
        return bx[0] + (val - xmn) / (xmx - xmn) * (bx[1] - bx[0]) if xmx != xmn else bx[0]

    def y_of(py):
        if yfit:
            v = yfit[0] * py + yfit[1]
            return 10.0 ** v if is_log else v
        t = (py - by[0]) / (by[1] - by[0])  # 0 at top, 1 at bottom
        if is_log:
            hi = math.log10(ymx) if ymx > 0 else 6.0   # value at the top edge
            lo = math.log10(ymn) if ymn > 0 else -6.0  # value at the bottom edge
            return 10.0 ** (hi + t * (lo - hi))
        return ymx + t * (ymn - ymx)

    def py_of(val):
        if yfit:
            v = math.log10(val) if (is_log and val > 0) else (val if not is_log else None)
            if v is None:
                return by[0]
            return (v - yfit[1]) / yfit[0] if yfit[0] != 0 else by[0]
        if is_log:
            hi = math.log10(ymx) if ymx > 0 else 6.0
            lo = math.log10(ymn) if ymn > 0 else -6.0
            lv = math.log10(val) if val > 0 else lo
            t = (lv - hi) / (lo - hi) if lo != hi else 0.0
        else:
            t = (ymx - val) / (ymx - ymn) if ymx != ymn else 0.0
        return by[0] + t * (by[1] - by[0])

    return {"x_of": x_of, "y_of": y_of, "px_of": px_of, "py_of": py_of,
            "xmn": xmn, "xmx": xmx, "ymn": ymn, "ymx": ymx, "box": box,
            "ytype": y.get("type", "linear"), "xfit": xfit, "yfit": yfit}


# ---------------------------------------------------------------------------
# color masking
# ---------------------------------------------------------------------------

def _to_hsv(r, g, b):
    mx = max(r, g, b); mn = min(r, g, b)
    if mx == mn:
        return 0.0, 0.0, mx / 255.0
    d = mx - mn
    if mx == r:
        h = ((g - b) / d) % 6
    elif mx == g:
        h = (b - r) / d + 2
    else:
        h = (r - g) / d + 4
    return h * 60.0, d / mx, mx / 255.0


def build_label_map(img, colors, box, tol_tight=65, tol_loose=200):
    """Assign each in-box pixel to the nearest declared series colour (competitive).

    Returns a bytearray of length w*h: 0 = background, i+1 = series i.

    Nearest-colour competition prevents overlapping hues (e.g. orange vs brown)
    from bleeding into each other's masks. A pixel is only claimed when it is
    either very close to a series colour, or clearly saturated (so grey axis
    lines and black text are never mistaken for a coloured curve).
    """
    labels = bytearray(img.w * img.h)
    if not colors:
        return labels
    cs = []
    for c in colors:
        cs.append(None if c is None else (c[0], c[1], c[2]))
    x0 = max(0, int(box["left"]) + 1); x1 = min(img.w - 1, int(math.ceil(box["right"])) - 1)
    y0 = max(0, int(box["top"]) + 1); y1 = min(img.h - 1, int(math.ceil(box["bottom"])) - 1)
    tt = tol_tight * tol_tight
    tl = tol_loose * tol_loose
    px = img.px
    n = len(cs)
    for y in range(y0, y1 + 1):
        row = y * img.w
        for x in range(x0, x1 + 1):
            i = (row + x) * 3
            r, g, b = px[i], px[i + 1], px[i + 2]
            best = tl + 1
            bi = 0
            for j in range(n):
                c = cs[j]
                if c is None:
                    continue
                dr = r - c[0]; dg = g - c[1]; db = b - c[2]
                d2 = dr * dr + dg * dg + db * db
                if d2 < best:
                    best = d2
                    bi = j + 1
            if bi == 0:
                continue
            if best <= tt:
                labels[row + x] = bi
                continue
            # allow blend-with-white edge pixels of saturated curves
            mx = r if r >= g and r >= b else (g if g >= b else b)
            mn = r if r <= g and r <= b else (g if g <= b else b)
            if mx > 0 and (mx - mn) / max(mx, 1) > 0.28 and mx > 40:
                labels[row + x] = bi
    return labels


def make_label_test(labels, img, index):
    def test(x, y):
        return labels[y * img.w + x] == index
    return test


def make_mask(img, target, box, tol=70, hue_tol=22):
    """Return a callable (x,y)->bool that selects pixels belonging to a series color."""
    if target is None:
        return None
    tr, tg, tb = target
    th, ts, tv = _to_hsv(tr, tg, tb)
    saturated = ts > 0.25 and tv > 0.2
    x0 = max(0, int(box["left"])); x1 = min(img.w - 1, int(math.ceil(box["right"])))
    y0 = max(0, int(box["top"])); y1 = min(img.h - 1, int(math.ceil(box["bottom"])))

    def test(x, y):
        if x < x0 or x > x1 or y < y0 or y > y1:
            return False
        i = (y * img.w + x) * 3
        p = img.px
        r, g, b = p[i], p[i + 1], p[i + 2]
        dr = r - tr; dg = g - tg; db = b - tb
        if dr * dr + dg * dg + db * db <= tol * tol:
            return True
        if saturated:
            h, s, v = _to_hsv(r, g, b)
            if s > 0.28 and v > 0.15:
                dh = abs(h - th)
                if dh > 180:
                    dh = 360 - dh
                if dh <= hue_tol:
                    return True
        return False

    return test


# ---------------------------------------------------------------------------
# series extraction
# ---------------------------------------------------------------------------

def extract_line(img, test, box, cal):
    x0 = max(0, int(box["left"]) + 1)
    x1 = min(img.w - 1, int(math.ceil(box["right"])) - 1)
    y0 = max(0, int(box["top"]) + 1)
    y1 = min(img.h - 1, int(math.ceil(box["bottom"])) - 1)
    pts = []
    prev_y = None
    for x in range(x0, x1 + 1):
        ys = [y for y in range(y0, y1 + 1) if test(x, y)]
        if not ys:
            continue
        # split into contiguous runs
        runs = []
        start = ys[0]; last = ys[0]
        for y in ys[1:]:
            if y - last <= 2:
                last = y
            else:
                runs.append((start, last)); start = y; last = y
        runs.append((start, last))
        if prev_y is None:
            a, b = max(runs, key=lambda r: r[1] - r[0])
            cy = (a + b) / 2.0
        else:
            def dist(r):
                c = (r[0] + r[1]) / 2.0
                return abs(c - prev_y)
            a, b = min(runs, key=dist)
            # merge nearby runs on the same side (thick lines)
            cy = (a + b) / 2.0
        prev_y = cy
        pts.append((cal["x_of"](x), cal["y_of"](cy), x, cy))
    return pts


def extract_bar(img, test, box, cal, x_of_category=None):
    """Find vertical bars of the given color; return list of (x_value, height, cx_px, top_px)."""
    x0 = max(0, int(box["left"]) + 1)
    x1 = min(img.w - 1, int(math.ceil(box["right"])) - 1)
    y0 = max(0, int(box["top"]) + 1)
    y1 = min(img.h - 1, int(math.ceil(box["bottom"])) - 1)
    height = y1 - y0 + 1
    colcount = {}
    coltop = {}
    for x in range(x0, x1 + 1):
        ys = [y for y in range(y0, y1 + 1) if test(x, y)]
        if not ys:
            continue
        cnt = len(ys)
        if cnt >= 0.04 * height:
            colcount[x] = cnt
            coltop[x] = min(ys)
    if not colcount:
        return []
    xs = sorted(colcount)
    bars = []
    start = xs[0]; prev = xs[0]
    group = [xs[0]]
    for x in xs[1:]:
        if x - prev <= max(1, int(0.02 * (x1 - x0))):
            group.append(x)
        else:
            bars.append(group); group = [x]
        prev = x
    bars.append(group)
    out = []
    for grp in bars:
        if len(grp) < 2:
            continue
        cxpix = (min(grp) + max(grp)) / 2.0
        toppix = min(coltop[x] for x in grp)
        xv = cal["x_of"](cxpix)
        if x_of_category is not None:
            xv = x_of_category(cxpix)
        out.append((xv, cal["y_of"](toppix), cxpix, toppix))
    return out


# ---------------------------------------------------------------------------
# SVG writer
# ---------------------------------------------------------------------------

def _fmt(v, nd=4):
    if v is None:
        return ""
    if isinstance(v, float):
        if abs(v - round(v)) < 1e-9:
            return str(int(round(v)))
        return ("%.*f" % (nd, v)).rstrip("0").rstrip(".")
    return str(v)


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def write_svg(path, img, meta, cal, ex_series):
    W, H = img.w, img.h
    box = cal["box"]
    L = box["left"]; R = box["right"]; T = box["top"]; B = box["bottom"]
    parts = []
    parts.append('<?xml version="1.0" encoding="UTF-8"?>')
    parts.append('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
                 'viewBox="0 0 %d %d" font-family="DejaVu Sans, Arial, Helvetica, sans-serif">' % (W, H, W, H))
    parts.append('<rect x="0" y="0" width="%d" height="%d" fill="#ffffff"/>' % (W, H))
    # plot frame
    parts.append('<g stroke="#000000" stroke-width="1.4" fill="none">')
    parts.append('<rect x="%s" y="%s" width="%s" height="%s" stroke="#000000"/>'
                 % (_fmt(L, 2), _fmt(T, 2), _fmt(R - L, 2), _fmt(B - T, 2)))
    parts.append('</g>')
    # ticks
    ticks_g = ['<g stroke="#000000" stroke-width="1.2" fill="none">']
    labels_g = ['<g fill="#000000" font-size="13">']
    xticks = meta["x"].get("ticks")
    cats = meta["x"].get("categories")
    if xticks and not cats:
        for t in xticks:
            try:
                t = float(t)
            except (TypeError, ValueError):
                continue
            px = cal["px_of"](t)
            if px < L - 1 or px > R + 1:
                continue
            ticks_g.append('<line x1="%s" y1="%s" x2="%s" y2="%s"/>'
                           % (_fmt(px, 2), _fmt(B, 2), _fmt(px, 2), _fmt(B + 7, 2)))
            labels_g.append('<text x="%s" y="%s" text-anchor="middle">%s</text>'
                            % (_fmt(px, 2), _fmt(B + 22, 2), _esc(_fmt(t))))
    yticks = meta["y"].get("ticks")
    if yticks:
        for t in yticks:
            try:
                t = float(t)
            except (TypeError, ValueError):
                continue
            py = cal["py_of"](t)
            if py < T - 1 or py > B + 1:
                continue
            ticks_g.append('<line x1="%s" y1="%s" x2="%s" y2="%s"/>'
                           % (_fmt(L, 2), _fmt(py, 2), _fmt(L - 7, 2), _fmt(py, 2)))
            labels_g.append('<text x="%s" y="%s" text-anchor="end" dominant-baseline="middle">%s</text>'
                            % (_fmt(L - 10, 2), _fmt(py, 2), _esc(_fmt(t))))
    ticks_g.append('</g>')
    labels_g.append('</g>')
    parts += ticks_g
    parts += labels_g
    # category labels
    cats = meta["x"].get("categories")
    if cats and not xticks:
        parts.append('<g fill="#000000" font-size="13">')
        n = len(cats)
        for i, c in enumerate(cats):
            px = L + (i + 0.5) / n * (R - L)
            parts.append('<text x="%s" y="%s" text-anchor="middle">%s</text>'
                         % (_fmt(px, 2), _fmt(B + 22, 2), _esc(c)))
        parts.append('</g>')
    elif cats:
        parts.append('<g fill="#000000" font-size="13">')
        for i, c in enumerate(cats):
            px = cal["px_of"](float(i))
            parts.append('<text x="%s" y="%s" text-anchor="middle">%s</text>'
                         % (_fmt(px, 2), _fmt(B + 22, 2), _esc(c)))
        parts.append('</g>')
    # axis labels
    parts.append('<g fill="#000000" font-size="15">')
    parts.append('<text x="%s" y="%s" text-anchor="middle">%s</text>'
                 % (_fmt((L + R) / 2, 2), _fmt(H - 10, 2), _esc(meta["x"].get("label") or "x")))
    parts.append('<text x="16" y="%s" text-anchor="middle" transform="rotate(-90 16 %s)">%s</text>'
                 % (_fmt((T + B) / 2, 2), _fmt((T + B) / 2, 2), _esc(meta["y"].get("label") or "y")))
    parts.append('</g>')
    if meta.get("title"):
        parts.append('<text x="%s" y="22" text-anchor="middle" font-size="16" fill="#000000">%s</text>'
                     % (_fmt(W / 2, 2), _esc(meta["title"])))
    # clipping region for data
    parts.append('<clipPath id="plotclip"><rect x="%s" y="%s" width="%s" height="%s"/></clipPath>'
                 % (_fmt(L, 2), _fmt(T, 2), _fmt(R - L, 2), _fmt(B - T, 2)))
    # series
    parts.append('<g clip-path="url(#plotclip)">')
    legend = []
    for s, pts in ex_series:
        color = s.get("color")
        hexc = "#%02x%02x%02x" % color if color else "#333333"
        if s.get("type") == "bar":
            bw = None
            if len(pts) > 1:
                xs = sorted(p[2] for p in pts)
                bw = 0.7 * min(abs(xs[i + 1] - xs[i]) for i in range(len(xs) - 1)) if len(xs) > 1 else None
            parts.append('<g fill="%s">' % hexc)
            for (xv, yv, cxpix, toppix) in pts:
                w = bw if bw else 24
                xpx = cal["px_of"](xv)
                ytop = cal["py_of"](yv)
                yb = cal["py_of"](cal["ymn"]) if cal["ytype"] != "log" else cal["py_of"](cal["ymn"])
                parts.append('<rect x="%s" y="%s" width="%s" height="%s"/>'
                             % (_fmt(xpx - w / 2, 2), _fmt(ytop, 2), _fmt(w, 2), _fmt(yb - ytop, 2)))
            parts.append('</g>')
        else:
            poly = " ".join("%s,%s" % (_fmt(cal["px_of"](p[0]), 2), _fmt(cal["py_of"](p[1]), 2)) for p in pts)
            lw = s.get("width") or 2.2
            parts.append('<polyline fill="none" stroke="%s" stroke-width="%s" '
                         'stroke-linejoin="round" stroke-linecap="round" points="%s"/>'
                         % (hexc, _fmt(float(lw), 2), poly))
        legend.append((s.get("name"), hexc, s.get("type")))
    parts.append('</g>')
    # legend
    if len(legend) > 0:
        lx = L + 12; ly = T + 14
        parts.append('<g font-size="13" fill="#000000">')
        for i, (name, hexc, typ) in enumerate(legend):
            yy = ly + i * 20
            if typ == "bar":
                parts.append('<rect x="%s" y="%s" width="14" height="12" fill="%s"/>'
                             % (_fmt(lx, 2), _fmt(yy - 10, 2), hexc))
            else:
                parts.append('<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="%s" stroke-width="2.4"/>'
                             % (_fmt(lx, 2), _fmt(yy - 4, 2), _fmt(lx + 16, 2), _fmt(yy - 4, 2), hexc))
            parts.append('<text x="%s" y="%s" dominant-baseline="middle">%s</text>'
                         % (_fmt(lx + 22, 2), _fmt(yy - 4, 2), _esc(name)))
        parts.append('</g>')
    parts.append('</svg>')
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts) + "\n")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# main pipeline
# ---------------------------------------------------------------------------

def _rgb_to_hex(c):
    return "#%02x%02x%02x" % c if c else None


def _write_failure(out_dir, image_path, meta, reason):
    """Always leave an honest result behind when the pipeline cannot finish."""
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "data.csv"), "w", newline="", encoding="utf-8") as f:
        f.write("series,x,y\n")
    svg = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="40" viewBox="0 0 100 40" '
           'font-family="DejaVu Sans, Arial, sans-serif">\n'
           '<rect x="0" y="0" width="100" height="40" fill="#ffffff"/>\n'
           '<text x="5" y="24" font-size="11" fill="#000000">digitize failed</text>\n</svg>\n')
    with open(os.path.join(out_dir, "figure.svg"), "w", encoding="utf-8") as f:
        f.write(svg)
    res = {
        "case_id": meta.get("case_id") if meta else None,
        "challenge_id": "challenge-c429b75d",
        "status": "failed",
        "image": os.path.basename(image_path),
        "artifacts": {"data": "data.csv", "figure": "figure.svg"},
        "outputs": [
            {"path": "data.csv", "role": "recovered_data", "format": "csv"},
            {"path": "figure.svg", "role": "editable_figure", "format": "svg"},
        ],
        "series": [],
        "svg": {"text_elements": 1, "vector_elements": 1, "raster_embedded": False,
                "editable_text": True, "well_formed": True},
        "warnings": [reason],
        "_meta": {"generator": "digitize.py", "schema": "series,x,y"},
    }
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    return res


def digitize(image_path, meta_path, out_dir, box_override=None):
    meta = load_meta(meta_path)
    img = load_image(image_path)
    # choose the correct axis box (best-matching aspect, then one in the image)
    box = meta.get("box")
    if not box or any(box.get(k) is None for k in ("left", "top", "right", "bottom")):
        box = detect_box(img)
    if box_override:
        box = box_override
    if box is None:
        return _write_failure(out_dir, image_path, meta,
                              "could not determine plot box from meta.json or the image")
    box, swapped = normalize_box(box)
    if swapped:
        meta.setdefault("_note", "plot box order was normalized (left<right, top<bottom)")
    cal = make_calibration(meta, box)

    series_meta = meta["series"]
    # resolve colors that are missing by sampling the image for distinct colors
    resolved, warnings = _resolve_series_colors(img, meta, box, cal)
    # competitive nearest-colour labelling keeps overlapping hues apart
    labels = build_label_map(img, [s.get("color") for s in resolved], box)
    extracted = []
    for idx, s in enumerate(resolved):
        if s.get("color") is None:
            warnings.append("no color resolved for series %s" % s["name"])
            extracted.append((s, []))
            continue
        test = make_label_test(labels, img, idx + 1)
        if s.get("type") == "bar":
            xcat = None
            cats = meta["x"].get("categories")
            if cats:
                n = len(cats)
                xcat = lambda px, L=box["left"], R=box["right"], n=n, cal=cal: cal["x_of"](px)
            pts = extract_bar(img, test, box, cal, xcat)
        else:
            pts = extract_line(img, test, box, cal)
        if not pts:
            warnings.append("series '%s' produced no points (color not found in image or axis mismatch)"
                            % s["name"])
        extracted.append((s, pts))

    os.makedirs(out_dir, exist_ok=True)
    data_path = os.path.join(out_dir, "data.csv")
    _write_csv(data_path, resolved, extracted)
    svg = write_svg(os.path.join(out_dir, "figure.svg"), img, meta, cal, extracted)
    res = _build_result(image_path, meta_path, img, meta, cal, resolved, extracted, warnings, svg)
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    return res


def _resolve_series_colors(img, meta, box, cal):
    """Fill in missing colors and disambiguate similar colors by sampling the image."""
    series = meta["series"]
    warnings = []
    if not series:
        # no series declared: discover saturated colors in the plot area
        series = _discover_colors(img, box)
        warnings.append("no series in meta.json; discovered %d colors" % len(series))
        meta["series"] = series
    # for declared series without color, discover colors and assign in order
    missing = [s for s in series if not s.get("color")]
    if missing:
        found = _discover_colors(img, box)
        found = [c for c in found if not any(_close(c, s.get("color")) for s in series if s.get("color"))]
        for s, c in zip(missing, found):
            s["color"] = c["color"]
        if len(found) < len(missing):
            warnings.append("could not resolve colors for %d series" % (len(missing) - len(found)))
    return series, warnings


def _close(c1, c2, tol=60):
    if not c1 or not c2:
        return False
    return sum((a - b) ** 2 for a, b in zip(c1[:3], c2[:3])) <= tol * tol


def _discover_colors(img, box, max_colors=6):
    """Cluster strongly saturated pixels inside the plot box into candidate colors."""
    x0 = max(0, int(box["left"]) + 2); x1 = min(img.w - 1, int(math.ceil(box["right"])) - 2)
    y0 = max(0, int(box["top"]) + 2); y1 = min(img.h - 1, int(math.ceil(box["bottom"])) - 2)
    hist = {}
    step = max(1, (x1 - x0) // 300)
    for y in range(y0, y1 + 1, step):
        for x in range(x0, x1 + 1, step):
            i = (y * img.w + x) * 3
            r, g, b = img.px[i], img.px[i + 1], img.px[i + 2]
            h, s, v = _to_hsv(r, g, b)
            if s < 0.35 or v < 0.25:
                continue
            key = (r // 24, g // 24, b // 24)
            e = hist.setdefault(key, [0, 0, 0, 0])
            e[0] += r; e[1] += g; e[2] += b; e[3] += 1
    cands = []
    for k, e in hist.items():
        n = e[3]
        if n < 15:
            continue
        cands.append((n, (e[0] // n, e[1] // n, e[2] // n)))
    cands.sort(reverse=True)
    out = []
    for n, c in cands:
        if any(_close(c, o["color"], 50) for o in out):
            continue
        out.append({"name": "S%d" % (len(out) + 1), "color": c, "type": "line", "width": None,
                    "values": None, "x_values": None})
        if len(out) >= max_colors:
            break
    return out


def _write_csv(path, series, extracted):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["series", "x", "y"])
        for s, pts in extracted:
            for p in pts:
                w.writerow([s["name"], _fmt(p[0], 6), _fmt(p[1], 6)])


def _build_result(image_path, meta_path, img, meta, cal, series, extracted, warnings, svg):
    import re as _re
    texts = len(_re.findall(r"<text", svg))
    vectors = (len(_re.findall(r"<polyline", svg)) + len(_re.findall(r"<rect", svg))
               + len(_re.findall(r"<line", svg)))
    rasters = len(_re.findall(r"<image", svg))
    out_series = []
    for s, pts in extracted:
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
        out_series.append({
            "name": s["name"], "type": s.get("type", "line"),
            "color": _rgb_to_hex(s.get("color")), "points": len(pts),
            "x_min": min(xs) if xs else None, "x_max": max(xs) if xs else None,
            "y_min": min(ys) if ys else None, "y_max": max(ys) if ys else None,
        })
    status = "success"
    if extracted:
        all_have = all(p for _, p in extracted)
        any_have = any(p for _, p in extracted)
        status = "success" if all_have else ("partial" if any_have else "failed")
    try:
        import xml.etree.ElementTree as _ET
        _ET.fromstring(svg)
        well_formed = True
    except Exception:
        well_formed = False
    res = {
        "case_id": meta.get("case_id"),
        "challenge_id": "challenge-c429b75d",
        "status": status,
        "image": os.path.basename(image_path),
        "artifacts": {"data": "data.csv", "figure": "figure.svg"},
        "outputs": [
            {"path": "data.csv", "role": "recovered_data", "format": "csv"},
            {"path": "figure.svg", "role": "editable_figure", "format": "svg"},
        ],
        "axes": {
            "x": {"label": meta["x"].get("label"), "type": meta["x"].get("type", "linear"),
                  "min": cal["xmn"], "max": cal["xmx"]},
            "y": {"label": meta["y"].get("label"), "type": cal["ytype"],
                  "min": cal["ymn"], "max": cal["ymx"]},
        },
        "calibration": {
            "plot_box_px": {k: cal["box"][k] for k in ("left", "top", "right", "bottom")},
            "x": {"type": meta["x"].get("type", "linear"), "value_min": cal["xmn"], "value_max": cal["xmx"]},
            "y": {"type": cal["ytype"], "value_min": cal["ymn"], "value_max": cal["ymx"]},
        },
        "series": out_series,
        "svg": {"text_elements": texts, "vector_elements": vectors,
                "raster_embedded": bool(rasters), "editable_text": texts > 0,
                "well_formed": well_formed},
        "warnings": warnings,
        "_meta": {"generator": "digitize.py", "schema": "series,x,y"},
    }
    return res


def _probe(image_path, meta_path):
    meta = load_meta(meta_path)
    img = load_image(image_path)
    box = meta.get("box")
    detected = detect_box(img)
    if not box or any(box.get(k) is None for k in ("left", "top", "right", "bottom")):
        box = detected
    info = {"image": {"width": img.w, "height": img.h},
            "box_from_meta": meta.get("box"), "box_detected": detected,
            "box_used": box,
            "x": {k: meta["x"].get(k) for k in ("label", "type", "min", "max", "ticks", "categories")},
            "y": {k: meta["y"].get(k) for k in ("label", "type", "min", "max", "ticks", "categories")},
            "series": [{"name": s["name"], "color": s.get("color"), "type": s.get("type")}
                       for s in meta["series"]]}
    sys.stdout.write(json.dumps(info, ensure_ascii=False, indent=2) + "\n")
    return 0


def main(argv):
    args = [a for a in argv[1:]]
    box_override = None
    if "--probe" in args:
        rest = [a for a in args if not a.startswith("--")]
        if len(rest) < 2:
            sys.stderr.write("usage: digitize.py --probe <image> <meta.json>\n")
            return 2
        return _probe(rest[0], rest[1])
    if "--box" in args:
        i = args.index("--box")
        b = args[i + 1]
        vals = [float(v) for v in b.split(",")]
        if len(vals) != 4:
            sys.stderr.write("--box needs left,top,right,bottom\n")
            return 2
        box_override = {"left": vals[0], "top": vals[1], "right": vals[2], "bottom": vals[3]}
        args = args[:i] + args[i + 2:]
    if len(args) != 3:
        sys.stderr.write("usage: digitize.py <image> <meta.json> <output_dir> "
                         "[--box l,t,r,b] [--probe]\n")
        return 2
    try:
        res = digitize(args[0], args[1], args[2], box_override=box_override)
    except Exception as exc:  # never leave the harness without a result
        meta = None
        try:
            meta = load_meta(args[1])
        except Exception:
            pass
        res = _write_failure(args[2], args[0], meta, "unhandled error: %s: %s" % (type(exc).__name__, exc))
    sys.stdout.write(json.dumps({"status": res["status"], "series": len(res["series"]),
                                 "points": sum(s["points"] for s in res["series"])},
                                ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
