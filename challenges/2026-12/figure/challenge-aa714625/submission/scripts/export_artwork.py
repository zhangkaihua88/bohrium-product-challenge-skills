"""Export a matplotlib figure to TIFF/PDF/EPS and inspect the real file."""

from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

import matplotlib

matplotlib.use("Agg")

from .requirements import parse_requirements, requirements_summary
from .figure_ops import load_figure, prepare_figure, save_figure
from .preflight import build_preflight, write_preflight
from .result_writer import build_result, write_result
from .jsonutil import to_jsonable


def _resolve_file_name(req, output_dir: Path) -> str:
    name = (req.file_name or "").strip()
    fmt = (req.fmt or "tiff").lower()
    if not name:
        stem = req.case_id or "figure"
        name = f"{stem}.{fmt}"
    name = name.replace("\\", "/")
    # Keep the requested basename, but never let it escape the output dir.
    parts = [part for part in name.split("/") if part not in ("", ".", "..")]
    if not parts:
        parts = [f"figure.{fmt}"]
    if not Path(parts[-1]).suffix:
        parts[-1] = f"{parts[-1]}.{fmt}"
    return "/".join(parts)


def _review_counts(fig) -> dict[str, Any]:
    from matplotlib.collections import Collection
    from matplotlib.image import AxesImage
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    from matplotlib.text import Text

    texts = sum(1 for a in fig.findobj(Text) if a.get_text().strip())
    lines = sum(1 for a in fig.findobj(Line2D))
    patches = sum(1 for a in fig.findobj(Patch))
    collections = sum(1 for a in fig.findobj(Collection))
    images = sum(1 for a in fig.findobj(AxesImage))
    return {
        "axes": len(fig.axes),
        "texts": texts,
        "lines": lines,
        "patches": patches,
        "collections": collections,
        "images": images,
        "nodes": texts,
        "edges": lines + patches + collections,
    }


def _failure_report(req, output_dir: Path, error: str, trace: str = "") -> None:
    preflight_path = output_dir / "preflight.json"
    result_path = output_dir / "result.json"
    preflight = {
        "schema_version": "figure-export-preflight/v1",
        "file": None,
        "format": req.fmt if req else None,
        "case_id": req.case_id if req else None,
        "required": requirements_summary(req) if req else {},
        "metrics": {},
        "checks": [{
            "name": "export",
            "label": "figure export",
            "required": "a readable exported figure",
            "measured": "export failed",
            "pass": False,
            "applicable": True,
            "tolerance": None,
            "method": "export_artwork.py",
            "note": error,
        }],
        "checks_by_name": {},
        "all_pass": False,
        "applicable_check_count": 1,
        "passed_check_count": 0,
        "failed_checks": ["export"],
        "requirements_raw": req.raw if req else {},
        "notes": [error] + (list(req.notes) if req else []),
        "traceback": trace,
    }
    write_preflight(preflight, preflight_path)
    result = build_result(req, "", "preflight.json", "result.json", preflight, {}) if req else {
        "case_id": None,
        "status": "failed",
        "artifacts": {},
        "outputs": [],
        "all_pass": False,
        "preflight": "preflight.json",
    }
    result["status"] = "failed"
    result["error"] = error
    contract = req.output_contract if req else {}
    schema = contract.get("json_schema") if isinstance(contract, dict) else None
    if isinstance(schema, dict) and schema.get("additionalProperties") is False:
        allowed = set((schema.get("properties") or {}).keys())
        result = {key: value for key, value in result.items() if key in allowed}
    write_result(result, result_path)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 3:
        print(json.dumps({
            "status": "failed",
            "error": "usage: export_artwork.py <requirements.json> <figure_script.py> <output_dir>",
        }, ensure_ascii=False))
        return 2

    requirements_path = Path(argv[0]).resolve()
    script_path = Path(argv[1]).resolve()
    output_dir = Path(argv[2]).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    req = None
    fig = None
    try:
        req = parse_requirements(requirements_path)
        file_rel = _resolve_file_name(req, output_dir)
        figure_path = output_dir / file_rel
        figure_path.parent.mkdir(parents=True, exist_ok=True)
        reserved = {(output_dir / "preflight.json").resolve(), (output_dir / "result.json").resolve()}
        if figure_path.resolve() in reserved:
            raise ValueError("file_name collides with preflight.json/result.json")
        figure_name = str(figure_path.relative_to(output_dir)).replace("\\", "/")

        fig, module = load_figure(script_path)
        import warnings

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            prep, prep_notes = prepare_figure(fig, req)
            save_notes = save_figure(fig, figure_path, req, prep)
        caught_messages = [str(w.message) for w in caught]
        prep["warnings"] = list(dict.fromkeys(list(prep.get("warnings", [])) + caught_messages))

        preflight = build_preflight(figure_path, req, prep)
        preflight["preparation"] = prep
        preflight["notes"] = list(dict.fromkeys(list(req.notes) + prep_notes + save_notes + preflight.get("notes", [])))
        preflight_path = output_dir / "preflight.json"
        write_preflight(preflight, preflight_path)
        preflight["_file_size_bytes"] = preflight_path.stat().st_size

        review = _review_counts(fig)
        result = build_result(req, figure_name, "preflight.json", "result.json", preflight, review)
        if isinstance(result.get("_meta"), dict):
            result["_meta"]["notes"] = preflight["notes"]
        write_result(result, output_dir / "result.json")

        print(json.dumps(to_jsonable({
            "status": result.get("status"),
            "all_pass": preflight.get("all_pass"),
            "file": figure_name,
            "format": req.fmt,
            "failed_checks": preflight.get("failed_checks", []),
            "output_dir": str(output_dir),
            "preflight": "preflight.json",
            "result": "result.json",
        }, ), ensure_ascii=False))
        return 0
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        detail = traceback.format_exc()
        try:
            _failure_report(req, output_dir, message, detail)
        except Exception:
            pass
        print(json.dumps({
            "status": "failed",
            "error": message,
            "output_dir": str(output_dir),
        }, ensure_ascii=False))
        return 0
    finally:
        try:
            if fig is not None:
                import matplotlib.pyplot as plt

                plt.close(fig)
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
