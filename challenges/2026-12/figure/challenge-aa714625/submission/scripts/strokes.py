"""Post-raster samples normal to known visible straight line segments."""

from __future__ import annotations
import numpy as np
from PIL import Image


def locate(fig):
    # Use coordinates only to locate strokes. No requested or artist width enters the estimate.
    out = []
    for ax in fig.axes:
        if not ax.get_visible():
            continue
        artists = [*ax.lines] + (list(ax.spines.values()) if ax.axison else [])
        for a in artists:
            if not a.get_visible() or a.get_linestyle() in ("None", "none", " ", "", None):
                continue
            v = a.get_transform().transform(a.get_path().vertices)
            if len(v) < 2:
                continue
            pieces = np.diff(v, axis=0)
            lengths = np.linalg.norm(pieces, axis=1)
            # Sample a few central tangents even for densely sampled curves.
            for index in np.unique(np.linspace(0, len(pieces) - 1, min(7, len(pieces)), dtype=int)):
                if lengths[index] < 0.01 or not np.isfinite(lengths[index]):
                    continue
                u = pieces[index] / lengths[index]
                for f in [0.25, 0.5, 0.75] if lengths[index] > 60 else [0.5]:
                    x, y = v[index] + f * pieces[index]
                    if np.isfinite(x + y):
                        out.append(
                            [float(x), float(fig.bbox.height - y), float(-u[1]), float(-u[0])]
                        )
            if len(out) > 200:
                break
    return out[:240]


def estimate(image, coords, dpi):
    if not coords or not dpi:
        return {}
    if image.mode in ("RGBA", "LA"):
        rgba = image.convert("RGBA")
        image = Image.alpha_composite(Image.new("RGBA", image.size, "white"), rgba)
    gray = np.asarray(image.convert("L"))
    radius = max(7, round(4 * dpi / 72))
    steps = np.arange(-radius, radius + 0.1, 0.25)
    values = []
    for x, y, nx, ny in coords:
        xx = np.floor(x + nx * steps).astype(int)
        yy = np.floor(y + ny * steps).astype(int)
        if xx.min() < 0 or yy.min() < 0 or xx.max() >= image.width or yy.max() >= image.height:
            continue
        profile = gray[yy, xx].astype(float)
        bg = np.median([*profile[:6], *profile[-6:]])
        contrast = np.abs(profile - bg)
        center = len(steps) // 2
        pos = center - 4 + int(np.argmax(contrast[center - 4 : center + 5]))
        peak = contrast[pos]
        if peak < 36 or contrast[:6].max() > 12 or contrast[-6:].max() > 12:
            continue
        a = b = pos
        while a > 0 and contrast[a - 1] > peak * 0.06:
            a -= 1
        while b + 1 < len(profile) and contrast[b + 1] > peak * 0.06:
            b += 1
        if a == 0 or b == len(profile) - 1:
            continue
        values.append(float(np.minimum(1, contrast[a : b + 1] / peak).sum()) * 0.25 * 72 / dpi)
    if not values:
        return {}
    return {
        "sample_count": len(values),
        "sample_p10_pt": round(float(np.percentile(values, 10)), 4),
        "sample_median_pt": round(float(np.median(values)), 4),
        "pixel_pt": round(72 / dpi, 5),
        "method": "normal profiles on TIFF at source line and spine locations; approximate lower decile, not the exact global minimum",
    }
