"""Use PDF backend output hooks only within a single, isolated export."""

from contextlib import contextmanager
from unittest.mock import patch


@contextmanager
def device_colors(mode):
    if mode not in ("rgb", "gray", "cmyk"):
        yield
        return
    from matplotlib.backends.backend_pdf import PdfFile, Name, Op, Verbatim
    from PIL import Image

    output = PdfFile.output
    image = PdfFile._writeImg

    def emit(self, *tokens):
        buf = []
        for obj in tokens:
            if isinstance(obj, Name) and obj.pdfRepr() == b"/DeviceRGB" and mode != "rgb":
                obj = Name("DeviceGray" if mode == "gray" else "DeviceCMYK")
            if isinstance(obj, Op) and obj in (
                Op.setgray_stroke,
                Op.setgray_nonstroke,
                Op.setrgb_stroke,
                Op.setrgb_nonstroke,
            ):
                stroke = obj in (Op.setgray_stroke, Op.setrgb_stroke)
                if obj in (Op.setgray_stroke, Op.setgray_nonstroke):
                    r = g = b = float(buf.pop())
                else:
                    r, g, b = map(float, buf[-3:])
                    del buf[-3:]
                if mode == "rgb":
                    buf.extend([r, g, b, Op.setrgb_stroke if stroke else Op.setrgb_nonstroke])
                elif mode == "gray":
                    buf.extend(
                        [
                            0.299 * r + 0.587 * g + 0.114 * b,
                            Op.setgray_stroke if stroke else Op.setgray_nonstroke,
                        ]
                    )
                else:
                    v = max(r, g, b)
                    buf.extend(
                        [
                            *(1 - c / v if v else 0.0 for c in (r, g, b)),
                            1 - v,
                            Verbatim(b"K" if stroke else b"k"),
                        ]
                    )
            else:
                buf.append(obj)
        return output(self, *buf)

    def raster(self, data, id, smask=None):
        h, w, n = data.shape
        if n != 3 or mode == "rgb":
            return image(self, data, id, smask)
        pixels = Image.fromarray(data).convert("L" if mode == "gray" else "CMYK")
        spec = dict(
            Type=Name("XObject"),
            Subtype=Name("Image"),
            Width=w,
            Height=h,
            ColorSpace=Name("DeviceGray" if mode == "gray" else "DeviceCMYK"),
            BitsPerComponent=8,
        )
        if smask:
            spec["SMask"] = smask
        self.beginStream(id, self.reserveObject("raster length"), spec)
        self.currentstream.write(pixels.tobytes())
        self.endStream()

    with patch.object(PdfFile, "output", emit), patch.object(PdfFile, "_writeImg", raster):
        yield
