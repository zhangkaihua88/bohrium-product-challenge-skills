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
        stem = str(req.case_id or "figure")
        name = f"{stem}.{fmt}"
    name = name.replace("\\", "/")
    from pathlib import PureWindowsPath

    win = PureWindowsPath(name)
    parts = name.split("/")
    if win.drive or win.root or any(part in {"", ".", ".."} or ":" in part for part in parts):
        raise ValueError("file_name must be a relative path under the output directory")
    if parts[0].lower() in {"preflight.json", "result.json"}:
        raise ValueError("file_name collides with a report")
    suffix = Path(parts[-1]).suffix.lower()
    if suffix and suffix not in ((".tif", ".tiff") if fmt == "tiff" else ("." + fmt,)):
        raise ValueError("file_name extension conflicts with format")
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
        "checks": [
            {
                "name": "export",
                "label": "figure export",
                "required": "a readable exported figure",
                "measured": "export failed",
                "pass": False,
                "applicable": True,
                "tolerance": None,
                "method": "export_artwork.py",
                "note": error,
            }
        ],
        "checks_by_name": {},
        "all_pass": False,
        "applicable_check_count": 1,
        "passed_check_count": 0,
        "failed_checks": ["export"],
        "requirements_raw": req.raw if req else {},
        "notes": [error] + (list(req.notes) if req else []),
        "traceback": trace,
    }
    preflight["checks_by_name"]["export"] = preflight["checks"][0]
    write_preflight(preflight, preflight_path)
    result = (
        build_result(req, "", "preflight.json", "result.json", preflight, {})
        if req
        else {
            "case_id": None,
            "status": "failed",
            "artifacts": {},
            "outputs": [],
            "all_pass": False,
            "preflight": "preflight.json",
        }
    )
    if "outputs" in result:
        result["outputs"] = [
            {
                "path": "preflight.json",
                "role": "preflight",
                "format": "json",
                "byte_size": preflight_path.stat().st_size,
            }
        ]
    if "artifacts" in result:
        result["artifacts"] = {"preflight": "preflight.json"}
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
        print(
            json.dumps(
                {
                    "status": "failed",
                    "error": "usage: export_artwork.py <requirements.json> <figure_script.py> <output_dir>",
                },
                ensure_ascii=False,
            )
        )
        return 2

    requirements_path = Path(argv[0]).resolve()
    script_path = Path(argv[1]).resolve()
    output_dir = Path(argv[2]).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    for name in ("preflight.json", "result.json"):
        report = output_dir / name
        if report.is_symlink() or report.resolve() in (requirements_path, script_path):
            raise ValueError("unsafe report path")

    req = None
    fig = None
    try:
        req = parse_requirements(requirements_path)
        file_rel = _resolve_file_name(req, output_dir)
        figure_path = output_dir / file_rel
        resolved = figure_path.resolve()
        if (
            not resolved.is_relative_to(output_dir)
            or resolved in {requirements_path, script_path}
            or figure_path.is_symlink()
        ):
            raise ValueError("file_name would escape the output directory or overwrite an input")
        figure_path.parent.mkdir(parents=True, exist_ok=True)
        reserved = {
            (output_dir / "preflight.json").resolve(),
            (output_dir / "result.json").resolve(),
        }
        if figure_path.resolve() in reserved:
            raise ValueError("file_name collides with preflight.json/result.json")
        figure_name = str(figure_path.relative_to(output_dir)).replace("\\", "/")

        fig, module = load_figure(script_path)
        w, h = fig.get_size_inches()
        if not req.width_in or not req.height_in:
            scale = req.width_in / w if req.width_in else req.height_in / h if req.height_in else 1
            req.width_in, req.height_in = float(w * scale), float(h * scale)
        import warnings

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            prep, prep_notes = prepare_figure(fig, req)
            # Isolate temporary encoders from user files, then expose the finished file.
            from tempfile import TemporaryDirectory

            with TemporaryDirectory(dir=figure_path.parent, prefix=".render-") as tmp:
                staged = Path(tmp) / figure_path.name
                save_notes = save_figure(fig, staged, req, prep)
                os.replace(staged, figure_path)
        caught_messages = [str(w.message) for w in caught]
        prep["warnings"] = list(dict.fromkeys(list(prep.get("warnings", [])) + caught_messages))

        prep["relative_file"] = figure_name
        preflight = build_preflight(figure_path, req, prep)
        prep.pop("stroke_coordinates", None)
        preflight["preparation"] = prep
        preflight["notes"] = list(
            dict.fromkeys(list(req.notes) + prep_notes + save_notes + preflight.get("notes", []))
        )
        preflight_path = output_dir / "preflight.json"
        write_preflight(preflight, preflight_path)
        preflight["_file_size_bytes"] = preflight_path.stat().st_size

        review = _review_counts(fig)
        result = build_result(req, figure_name, "preflight.json", "result.json", preflight, review)
        if isinstance(result.get("_meta"), dict):
            result["_meta"]["notes"] = preflight["notes"]
        write_result(result, output_dir / "result.json")

        print(
            json.dumps(
                to_jsonable(
                    {
                        "status": result.get("status"),
                        "all_pass": preflight.get("all_pass"),
                        "file": figure_name,
                        "format": req.fmt,
                        "failed_checks": preflight.get("failed_checks", []),
                        "unverified": preflight.get("unverified", []),
                        "output_dir": str(output_dir),
                        "preflight": "preflight.json",
                        "result": "result.json",
                    },
                ),
                ensure_ascii=False,
            )
        )
        return 0
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        detail = traceback.format_exc()
        try:
            _failure_report(req, output_dir, message, detail)
        except Exception:
            pass
        print(
            json.dumps(
                {
                    "status": "failed",
                    "error": message,
                    "output_dir": str(output_dir),
                },
                ensure_ascii=False,
            )
        )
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
