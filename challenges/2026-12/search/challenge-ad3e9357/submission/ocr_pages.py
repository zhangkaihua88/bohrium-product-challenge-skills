"""Render selected physical PDF pages and recover text with local Tesseract OCR."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def render(path, page, destination):
    renderer = shutil.which("pdftoppm")
    if renderer:
        subprocess.run(
            [renderer, "-f", str(page), "-l", str(page), "-singlefile", "-r", "210",
             "-gray", "-png", str(path), str(destination.with_suffix(""))],
            check=True, capture_output=True, timeout=25,
        )
        return
    try:
        import pymupdf
    except ImportError as exc:
        raise ValueError("No local PDF renderer. Use pdftoppm, PyMuPDF or the runtime PDF viewer.") from exc
    with pymupdf.open(path) as document:
        document[page - 1].get_pixmap(dpi=210, colorspace=pymupdf.csGRAY).save(destination)


def recognize(path, pages):
    """Return attempted text, backend and per-page issues. An OCR failure is local to the source."""
    tesseract = shutil.which("tesseract")
    if not tesseract:
        return {}, None, {page: "local_ocr_unavailable" for page in pages}

    text, issues = {}, {}
    with tempfile.TemporaryDirectory(prefix="patent-page-") as folder:
        folder = Path(folder)
        images = {}
        for page in pages:
            image = folder / f"p{page}.png"
            try:
                render(path, page, image)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                issues[page] = "page_render_failed"
            else:
                images[page] = image
        if not images:
            return text, None, issues

        def run(item):
            page, image = item
            try:
                result = subprocess.run(
                    [tesseract, str(image), "stdout", "-l", "eng", "--psm", "3"],
                    check=True, capture_output=True, timeout=25,
                    env=dict(os.environ, OMP_THREAD_LIMIT="1"),
                )
                return page, result.stdout.decode("utf-8", errors="replace").strip()
            except (OSError, subprocess.SubprocessError):
                return page, None

        with ThreadPoolExecutor(max_workers=2) as pool:
            for page, value in pool.map(run, images.items()):
                if value:
                    text[page] = value
                else:
                    issues[page] = "ocr_failed_or_empty"
        return text, "tesseract-eng", issues
