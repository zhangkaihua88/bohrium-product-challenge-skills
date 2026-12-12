"""Move user-confirmed, arrow-free node crops and verify their decoded pixels."""

import base64
from dataclasses import dataclass
import hashlib
import json
import struct
import zlib

from raster import Pixels, SIGNATURE, read_png


def read_pixels(path):
    try:
        from PIL import Image
    except ImportError:
        return read_png(path)
    with Image.open(path) as image:
        rgba = image.convert("RGBA")
        width, height = rgba.size
        data = rgba.tobytes()
    size = width * 4
    return Pixels((width, height), [data[i:i + size] for i in range(0, len(data), size)], 4)


def crop_rgb(image, coords):
    left, top, right, bottom = coords
    width, height = image.size
    if not (0 <= left < right <= width and 0 <= top < bottom <= height):
        raise ValueError("Node crop extends beyond the raster")
    channels = image.channels
    rows = [row[left * channels:right * channels] for row in image.rows[top:bottom]]
    if channels == 4:
        if any(any(alpha != 255 for alpha in row[3::4]) for row in rows):
            raise ValueError("Node crop needs opaque source pixels to verify lossless preservation")
        rows = [b"".join(row[i:i + 3] for i in range(0, len(row), 4)) for row in rows]
    return b"".join(rows)


def png_bytes(size, rgb):
    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))

    stride = size[0] * 3
    rows = b"".join(b"\0" + rgb[i:i + stride] for i in range(0, len(rgb), stride))
    return (SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", *size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


@dataclass(frozen=True)
class Crop:
    size: tuple
    rgb: bytes

    @property
    def sha256(self):
        return hashlib.sha256(self.rgb).hexdigest()

    @property
    def uri(self):
        image = png_bytes(self.size, self.rgb)
        return "data:image/png;base64," + base64.b64encode(image).decode("ascii")


def read_crops(source, mapping, graph):
    if source is None and mapping is None:
        return {}
    if source is None or mapping is None:
        raise ValueError("Specify both the original image and the node crop coordinates")
    coordinates = json.loads(mapping.read_bytes())
    known = {row["id"] for row in graph["nodes"]}
    if not isinstance(coordinates, dict) or not coordinates or set(coordinates) - known:
        raise ValueError("Node crops must be keyed by an existing authoritative node ID")
    image = read_pixels(source)
    result = {}
    for key, rect in coordinates.items():
        if not isinstance(rect, list) or len(rect) != 4 or any(type(v) is not int for v in rect):
            raise ValueError(f"Use four integer edge coordinates for node crop {key!r}")
        left, top, right, bottom = rect
        result[key] = Crop((right - left, bottom - top), crop_rgb(image, rect))
    return result
