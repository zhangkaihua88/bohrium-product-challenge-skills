#!/usr/bin/env python3
"""Entry point required by the challenge.

Usage:
    python export_artwork.py <requirements.json> <figure_script.py> <output_dir>
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.export_artwork import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
