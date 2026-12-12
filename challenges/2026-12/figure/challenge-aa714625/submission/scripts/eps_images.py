"""Handle only Matplotlib's explicit, hex-encoded, 8-bit PostScript image blocks."""

from __future__ import annotations

import math
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from PIL import Image

_N = r"[-+0-9.eE]+"
_BLOCK = re.compile(
    r"(?:(?:\[(?P<matrix>[0-9.eE +\-]+)\]\s+concat)\s+)?"
    rf"(?P<x>{_N})\s+(?P<y>{_N})\s+scale\s+"
    r"/DataString\s+\d+\s+string\s+def\s+"
    r"(?P<w>\d+)\s+(?P<h>\d+)\s+8\s+\[[^\]]+\]\s+"
    r"\{\s*currentfile\s+DataString\s+readhexstring\s+pop\s*\}\s+bind\s+"
    r"(?P<op>false\s+[34]\s+colorimage|image)\s+"
    r"(?P<hex>[0-9a-fA-F\s]+?)(?=\s+grestore)"
)


def _mode(m):
    return "gray" if m["op"] == "image" else ("cmyk" if "4" in m["op"] else "rgb")


def convert(text, target):
    def rewrite(m):
        if _mode(m) != "rgb" or target not in ("cmyk", "gray"):
            return m[0]
        size = int(m["w"]), int(m["h"])
        pixels = bytes.fromhex(m["hex"])
        if len(pixels) != size[0] * size[1] * 3:
            raise ValueError("unexpected RGB image length")
        image = Image.frombytes("RGB", size, pixels)
        mode, op = ("CMYK", "false 4 colorimage") if target == "cmyk" else ("L", "image")
        return (
            text[m.start() : m.start("op")]
            + op
            + "\n"
            + image.convert(mode).tobytes().hex("\n", -64)
        )

    return _BLOCK.sub(rewrite, text)


def read_images(text):
    page = re.search(rf"gsave\s+\[({_N}) 0 0 ({_N}) {_N} {_N}\] concat", text)
    sx, sy = (float(page[1]), float(page[2])) if page else (1.0, 1.0)
    rows = []
    for m in _BLOCK.finditer(text):
        a, b, c, d, _, _ = map(float, (m["matrix"] or "1 0 0 1 0 0").split())
        w, h = int(m["w"]), int(m["h"])
        pw = math.hypot(a * sx, b * sy) * abs(float(m["x"]))
        ph = math.hypot(c * sx, d * sy) * abs(float(m["y"]))
        mode = _mode(m)
        if (
            not pw
            or not ph
            or len(bytes.fromhex(m["hex"])) != w * h * {"rgb": 3, "cmyk": 4, "gray": 1}[mode]
        ):
            raise ValueError("invalid EPS image dimensions or data")
        rows.append(
            dict(
                width_px=w,
                height_px=h,
                width_pt=pw,
                height_pt=ph,
                color_mode=mode,
                effective_dpi=min(72 * w / pw, 72 * h / ph),
            )
        )
    return rows, min(abs(sx), abs(sy))


def render(path: Path):
    executable = next(
        (p for name in ("gs", "gswin64c", "gswin32c", "rungs") if (p := shutil.which(name))), None
    )
    if not executable:
        return {"render_ok": None, "render_ok_source": "No PostScript interpreter, structure only"}
    with tempfile.TemporaryDirectory() as tmp:
        try:
            proc = subprocess.run(
                [
                    executable,
                    "-dSAFER",
                    "-dBATCH",
                    "-dNOPAUSE",
                    "-dEPSCrop",
                    "-sDEVICE=png16m",
                    "-r108",
                    "-sOutputFile=proof.png",
                    "-f",
                    str(path.resolve()),
                ],
                cwd=tmp,
                capture_output=True,
                timeout=35,
            )
            if proc.returncode:
                return {
                    "render_ok": False,
                    "render_ok_source": "Ghostscript declined EPS",
                    "render_error": (proc.stdout + proc.stderr).decode(errors="replace")[-450:],
                }
            with Image.open(Path(tmp) / "proof.png") as im:
                hist = im.convert("L").histogram()
                fraction = sum(hist[:250]) / (im.width * im.height)
                return {
                    "render_ok": True,
                    "render_ok_source": "Ghostscript EPSCrop 108 dpi",
                    "render_size_px": list(im.size),
                    "is_blank": fraction == 0,
                    "content_fraction": fraction,
                }
        except Exception as err:
            return {"render_ok": False, "render_ok_source": "Ghostscript", "render_error": str(err)}
