"""Use an installed SVG rasterizer and read the resulting standalone PNG."""

import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import zlib


SIGNATURE = b"\x89PNG\r\n\x1a\n"


class Pixels:
    def __init__(self, size, rows, channels):
        self.size, self.rows, self.channels = size, rows, channels

    def getpixel(self, point):
        x, y = point
        start = x * self.channels
        return self.rows[y][start:start + 3]


def chunks(data):
    if not data.startswith(SIGNATURE):
        raise ValueError("Invalid PNG signature")
    offset = len(SIGNATURE)
    ended = False
    while offset + 12 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, offset)
        end = offset + 8 + length
        if end + 4 > len(data):
            raise ValueError("Truncated PNG chunk")
        payload = data[offset + 8:end]
        if zlib.crc32(kind + payload) != struct.unpack_from(">I", data, end)[0]:
            raise ValueError("PNG chunk checksum mismatch")
        yield kind, payload
        offset = end + 4
        if kind == b"IEND":
            ended = True
            break
    if not ended or offset != len(data):
        raise ValueError("Incomplete PNG")


def paeth(a, b, c):
    p = a + b - c
    da, db, dc = abs(p - a), abs(p - b), abs(p - c)
    return a if da <= db and da <= dc else b if db <= dc else c


def read_png(path):
    items = list(chunks(path.read_bytes()))
    if not items or items[0][0] != b"IHDR" or len(items[0][1]) != 13:
        raise ValueError("Missing PNG image header")
    w, h, depth, kind, compression, filter_method, interlace = struct.unpack(">IIBBBBB", items[0][1])
    if depth != 8 or kind not in {2, 6} or compression or filter_method or interlace:
        raise ValueError("PNG validation without Pillow needs 8-bit RGB or RGBA without interlacing")
    if not 0 < w <= 6000 or not 0 < h <= 6000:
        raise ValueError("PNG has invalid dimensions")
    channels = 4 if kind == 6 else 3
    stride = channels * w
    expected = (stride + 1) * h
    decoder = zlib.decompressobj()
    encoded = b"".join(data for tag, data in items if tag == b"IDAT")
    raw = decoder.decompress(encoded, expected + 1)
    if len(raw) != expected or not decoder.eof or decoder.unused_data:
        raise ValueError("Invalid PNG image stream")
    rows = []
    above = bytes(stride)
    for offset in range(0, expected, stride + 1):
        method, row = raw[offset], bytearray(raw[offset + 1:offset + stride + 1])
        if method > 4:
            raise ValueError("Unknown PNG row filter")
        if method:
            for i in range(stride):
                left = row[i - channels] if i >= channels else 0
                up = above[i]
                diagonal = above[i - channels] if i >= channels else 0
                if method == 1:
                    prior = left
                elif method == 2:
                    prior = up
                elif method == 3:
                    prior = (left + up) // 2
                else:
                    prior = paeth(left, up, diagonal)
                row[i] = (row[i] + prior) & 255
        above = bytes(row)
        rows.append(above)
    return Pixels((w, h), rows, channels)


def browser_binary():
    names = ("chromium", "chromium-browser", "google-chrome", "msedge", "chrome")
    installed = next((p for n in names if (p := shutil.which(n))), None)
    if installed or os.name != "nt":
        return installed
    relatives = ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe")
    roots = [Path(os.environ[var]) for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")
             if var in os.environ]
    return next((str(root / rel) for root in roots for rel in relatives if (root / rel).is_file()), None)


def png_with_density(data, dpi):
    def chunk(tag, payload):
        return (struct.pack(">I", len(payload)) + tag + payload
                + struct.pack(">I", zlib.crc32(tag + payload)))

    ppm = round(dpi / 0.0254)
    result = [SIGNATURE]
    for tag, payload in chunks(data):
        if tag != b"pHYs":
            result.append(chunk(tag, payload))
        if tag == b"IHDR":
            result.append(chunk(b"pHYs", struct.pack(">IIB", ppm, ppm, 1)))
    return b"".join(result)


def library_png(svg, out, size):
    from ctypes import (CDLL, POINTER, Structure, byref, c_char_p, c_double, c_int, c_void_p)
    from ctypes.util import find_library

    def bind(lib, name, result, *types):
        function = getattr(lib, name)
        function.restype, function.argtypes = result, types
        return function

    class Rectangle(Structure):
        _fields_ = [(name, c_double) for name in ("x", "y", "width", "height")]

    libraries = [find_library(name) for name in ("rsvg-2", "cairo", "gobject-2.0")]
    if not all(libraries):
        raise OSError("librsvg, Cairo and GObject must all be installed")
    rsvg, cairo, gobject = map(CDLL, libraries)
    open_svg = bind(rsvg, "rsvg_handle_new_from_file", c_void_p, c_char_p, c_void_p)
    render_svg = bind(rsvg, "rsvg_handle_render_document", c_int, c_void_p, c_void_p,
                      POINTER(Rectangle), c_void_p)
    release = bind(gobject, "g_object_unref", None, c_void_p)
    surface = bind(cairo, "cairo_image_surface_create", c_void_p, c_int, c_int, c_int)
    context = bind(cairo, "cairo_create", c_void_p, c_void_p)
    finish = bind(cairo, "cairo_destroy", None, c_void_p)
    destroy = bind(cairo, "cairo_surface_destroy", None, c_void_p)
    write = bind(cairo, "cairo_surface_write_to_png", c_int, c_void_p, c_char_p)
    handle = open_svg(os.fsencode(svg.resolve()), None)
    if not handle:
        raise ValueError("librsvg could not open the generated SVG")
    w, h = size
    raster = surface(0, w, h)  # CAIRO_FORMAT_ARGB32
    painter = context(raster)
    try:
        if not render_svg(handle, painter, byref(Rectangle(0, 0, w, h)), None):
            raise ValueError("librsvg could not draw the generated SVG")
        if write(raster, os.fsencode(out)):
            raise ValueError("Cairo PNG write failed")
    finally:
        finish(painter)
        destroy(raster)
        release(handle)


def export_png(svg, out, size, dpi=300):
    w, h = size
    with tempfile.TemporaryDirectory(prefix="relation-raster-") as raw:
        root = Path(raw)
        image = root / "output.png"
        source = str(svg.resolve())
        commands = [
            ("rsvg-convert", ["--width", str(w), "--height", str(h), "--output", str(image), source]),
            ("inkscape", ["--export-type=png", f"--export-filename={image}", source]),
        ]
        found = [([exe, *args], name) for name, args in commands if (exe := shutil.which(name))]
        failures = []
        if not found and os.name != "nt":
            try:
                library_png(svg, image, size)
                if read_png(image).size != size:
                    raise ValueError("Unexpected PNG dimensions")
                out.write_bytes(png_with_density(image.read_bytes(), dpi))
                return "librsvg"
            except (OSError, AttributeError, ValueError, zlib.error) as error:
                failures.append(f"librsvg: {type(error).__name__}")
        browser = browser_binary()
        if browser:
            markup = svg.read_text(encoding="utf-8").split("?>", 1)[-1]
            html = root / "figure.html"
            html.write_text("<!doctype html><meta charset='utf-8'>"
                            "<style>html,body{margin:0;overflow:hidden}svg{display:block}</style>"
                            + markup, encoding="utf-8")
            args = [browser, "--headless", "--disable-gpu", "--disable-background-networking",
                    "--no-first-run", "--no-default-browser-check", "--hide-scrollbars",
                    "--force-device-scale-factor=1", f"--user-data-dir={root / 'browser'}",
                    f"--window-size={w},{h}", f"--screenshot={image}", html.as_uri()]
            if os.name != "nt" and os.geteuid() == 0:
                args.insert(1, "--no-sandbox")
            found.append((args, "Chromium"))
        for command, name in found:
            try:
                image.unlink(missing_ok=True)
                subprocess.run(command, capture_output=True, check=True, timeout=50)
                if read_png(image).size != size:
                    raise ValueError("Unexpected PNG dimensions")
                out.write_bytes(png_with_density(image.read_bytes(), dpi))
                return name
            except (OSError, subprocess.SubprocessError, ValueError, zlib.error) as error:
                failures.append(f"{name}: {type(error).__name__}")
        detail = ", ".join(failures) or "no rsvg-convert, Inkscape or Chromium found"
        raise ValueError(f"PNG export needs Pillow or a working SVG rasterizer ({detail})")
